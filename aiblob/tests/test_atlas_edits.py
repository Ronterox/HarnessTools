"""Mechanical evidence for the live Atlas versus Git edit trial."""
from collections import Counter
from functools import partial
from http.server import ThreadingHTTPServer
import json
import shutil
import subprocess
from threading import Thread
import time

import pytest
import atlas_edits
import browser
from study_server import StudyHandler, WEB


def test_assignment_balances_case_class_family_order_and_view():
    counts = Counter()
    for arm in range(8):
        pair = atlas_edits.assignment(arm)
        assert len({case["family"] for case, _ in pair}) == 2
        assert {case["changed"] for case, _ in pair} == {True, False}
        assert {mode for _, mode in pair} == {"Atlas", "Git diff"}
        for i, (case, mode) in enumerate(pair):
            counts[i, mode, case["id"]] += 1
    assert len(counts) == 16 and set(counts.values()) == {1}


@pytest.mark.parametrize("arm", [0, 2, 4, 6])
def test_both_views_use_same_saved_patch_and_executed_http_outcomes(arm):
    case, _ = atlas_edits.assignment(arm)[0]
    atlas = atlas_edits.run_edit(arm, 0)
    git = atlas_edits.run_edit(arm + 1, 0)
    e = atlas["evidence"]
    assert e == git["evidence"]
    assert atlas["glance"] == case["glance"] and git["glance"] == e["diff"]
    assert {"before": e["before"], "after": e["after"]} == case["expected"]
    assert (e["before"] != e["after"]) == case["changed"]
    assert atlas["savedMs"] < atlas["preparedMs"]
    assert all(line in e["diff"] for edit in case["edits"] for line in edit["after"].splitlines())
    baseline = subprocess.check_output(["git", "-C", atlas_edits.PROJECT, "show",
                                        f'{e["revision"]}:{e["file"]}']).decode()
    assert all(edit["before"] in baseline for edit in case["edits"])


@pytest.fixture
def page():
    if not browser.CHROME or not shutil.which("node"):
        pytest.skip("requires Chrome and Node")
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(StudyHandler, directory=str(WEB))) as server:
        server.runs = None
        Thread(target=server.serve_forever, daemon=True).start()
        b = browser.Browser()
        try:
            b.goto(f"http://127.0.0.1:{server.server_port}/atlas/#trial")
            b.eval("""window.click = s => document.querySelector(s).click();
                      click('#edit-start')""")
            b.wait("document.querySelector('#edit-save') !== null")
            yield b
        finally:
            b.close()
            server.shutdown()


def expose(b):
    # Observe the rendered element independently of the trial's own frame clock.
    b.eval("""window.firstPaint = 0; window.firstMask = 0;
       function watchFrame(stamp) {
         const p = document.querySelector('#flash-panel');
         if (p && !p.hidden && !firstPaint) firstPaint = stamp;
         if ((!p || p.hidden) && firstPaint) { firstMask = stamp; return; }
         requestAnimationFrame(watchFrame);
       }
       requestAnimationFrame(watchFrame); click('#edit-save')""")
    b.wait("firstMask > 0 && document.querySelector('#edit-answer') !== null")
    assert 975 <= b.eval("firstMask - firstPaint") <= 1050
    assert b.eval("document.querySelector('#flash-panel, #edit-answer details') === null")
    t = b.eval("editItem().timing")
    assert 1000 <= t["exposureMs"] <= 1050 and not t.get("invalid")
    print(f'{b.eval("editItem().presentation")}: save to visible {t["latencyLowMs"]:.1f}–'
          f'{t["latencyHighMs"]:.1f} ms; measured exposure {t["exposureMs"]:.1f} ms')
    return t


def answer(b, judgment):
    b.eval(f"""(() => {{
      const f=document.querySelector('#edit-answer');
      f.elements.judgment.value={json.dumps(judgment)};
      for (const name of ['what','prediction','reason']) f.elements[name].value='Automated QA, '+name;
      f.requestSubmit();
    }})()""")
    assert b.eval("document.querySelector('#edit-answer')===null && document.querySelector('details')!==null")
    assert "diff --git" in b.eval("document.querySelector('details pre').textContent")


def test_real_first_exposures_lock_answers_and_export_separate_scores(page):
    b = page
    for _ in range(2):
        t = expose(b)
        assert t["latencyVerdict"] == "within 1 s"
        answer(b, "Same" if b.eval("editItem().evidence.changed") else "Changed")
        b.eval("click('#edit-next')")
    b.eval("""for(const s of document.querySelectorAll('[data-rating]')) {
      s.value='Miss'; s.dispatchEvent(new Event('change'));
    }
    window.exported=null; window.download = data=>window.exported=data; click('#edit-export')""")
    report = b.eval("exported")
    assert [v["Miss"] + v["False alarm"] for v in report["counts"].values()] == [1, 1]
    assert sum(v["Miss"] for v in report["counts"].values()) == 1
    assert all(item["ratings"] == dict.fromkeys(("what","prediction","reason"), "Miss")
               for item in report["items"])
    assert all(item["answer"]["reason"].startswith("Automated QA") for item in report["items"])
    assert b.eval("""editGrade({...editItem(),answer:{judgment:'Unknown'}})""") == "Unknown"
    assert b.eval("""Object.values(editCounts(editRun.items.map(x=>({...x,answer:{judgment:'Unknown'}})))).every(v=>v.Unknown===1)""")
    assert b.errors() == []


def test_slow_notification_does_not_consume_exposure(page, monkeypatch):
    original = atlas_edits.run_edit
    def slow(*args):
        result = original(*args)
        time.sleep(1.1)
        return result
    monkeypatch.setattr(atlas_edits, "run_edit", slow)
    t = expose(page)
    assert t["latencyLowMs"] > 1000 and t["latencyVerdict"] == "late"


def test_interrupted_glance_is_masked_and_excluded(page):
    page.eval("click('#edit-save')")
    page.wait("editItem().timing?.confirmedAt > 0")
    page.eval("window.dispatchEvent(new Event('blur'))")
    assert page.eval("editItem().timing.invalid && !document.querySelector('#flash-panel')")
    assert page.eval("editItem().timing.exposureMs") < 1000
    answer(page, "Unknown")
    assert page.eval("editCounts([editItem()])[editItem().presentation].Invalid") == 1


def test_joint_pass_requires_timely_visibility_and_three_correct_scores(page):
    # Exercise the report reducer with fixed grading inputs and varied timing.
    counts = page.eval("""(() => {
      const item = {presentation:'Atlas', evidence:{changed:true}, answer:{judgment:'Changed'},
                    ratings:{what:'Correct',prediction:'Correct',reason:'Correct'},
                    timing:{latencyVerdict:'within 1 s'}};
      return editCounts([
        item, {...item,ratings:{...item.ratings,reason:'Miss'}},
        {...item,ratings:{...item.ratings,what:'Unscored'}},
        {...item,timing:{latencyVerdict:'late'}}, {...item,timing:{latencyVerdict:'uncertain'}},
        {...item,answer:{judgment:'Unknown'}}, {...item,timing:{invalid:'hidden'}},
      ]).Atlas;
    })()""")
    assert counts["jointPass"] == counts["awaitingScores"] == 1
    assert counts["late"] == counts["uncertain"] == counts["Unknown"] == counts["Invalid"] == 1
