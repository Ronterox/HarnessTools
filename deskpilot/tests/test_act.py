"""act(text=) resolution, ambiguity refusal, the AFTER diff, marks numbering and run()'s api.act/ui.
No X, no AT-SPI: elements are fakes with fixed boxes."""
import textwrap
import time

import pytest

from deskpilot import a11y, policy, react, vision


def el(role, name, box=(10, 10, 80, 20), interactive=None, editable=False, depth=3, focused=False):
    if interactive is None:
        interactive = role in a11y.INTERACTIVE or editable
    return a11y.El(object(), 1, role, name, interactive, editable, focused, depth, box)


# ---------------------------------------------------------------- resolution order

def test_exact_name_beats_partial_match():
    page = [el("push button", "Login now", (10, 10, 80, 20)), el("push button", "Login", (10, 40, 80, 20))]
    assert a11y.resolve(page, "login").name == "Login"


def test_unique_partial_match():
    page = [el("link", "Go To Dashboard"), el("heading", "Acme")]
    assert a11y.resolve(page, "dashboard").name == "Go To Dashboard"


def test_controls_before_text_and_fields_first_when_typing():
    label, entry = el("label", "Email", (10, 10, 40, 20)), el("entry", "Email", (60, 10, 200, 20), editable=True)
    heading, button = el("heading", "Login", (10, 0, 90, 30)), el("push button", "Login", (10, 90, 60, 24))
    assert a11y.resolve([label, entry, heading, button], "Login") is button
    assert a11y.resolve([label, entry], "Email", editable=True) is entry
    assert a11y.resolve([heading], "Login") is heading  # no control: the text itself (mouse click)


def test_role_narrows_and_no_match_is_none():
    page = [el("push button", "Back", (0, 50, 30, 30)), el("menu item", "Back", (600, 460, 40, 20))]
    assert a11y.resolve(page, "Back", role="menuitem").role == "menu item"
    assert a11y.resolve(page, "Back", role="button").role == "push button"
    assert a11y.resolve(page, "Forward") is None


def test_names_compare_without_case_space_or_trailing_ellipsis():
    page = [el("menu item", "Save Page As…"), el("push button", "OK")]
    assert a11y.resolve(page, "save  page as").name == "Save Page As…"


# ---------------------------------------------------------------- ambiguity refusal

def test_two_distinct_matches_are_refused_with_candidates():
    page = [el("push button", "Save", (10, 10, 50, 20)), el("push button", "Save", (300, 10, 50, 20))]
    with pytest.raises(a11y.Ambiguous) as e:
        a11y.resolve(page, "Save")
    msg = str(e.value)
    assert "matches 2 elements; nothing done" in msg and msg.count('button "Save"') == 2
    assert "@35,20" in msg and "@325,20" in msg and len(e.value.cands) == 2


def test_partial_matches_must_be_unique():
    page = [el("link", "Sign in"), el("push button", "Sign in with GitHub", (10, 60, 120, 20)),
            el("push button", "Sign in with Google", (10, 90, 120, 20))]
    assert a11y.resolve(page, "sign in").name == "Sign in"  # the exact one
    with pytest.raises(a11y.Ambiguous):
        a11y.resolve(page, "sign in with")


def test_nested_copies_of_one_control_count_once():
    outer = el("list item", "Account settings", (10, 10, 200, 24), depth=4)
    inner = el("link", "Account settings", (11, 11, 198, 22), depth=5)
    assert a11y.resolve([outer, inner], "Account settings") is inner


def test_bogus_boxes_never_dedupe_or_print_as_coordinates():
    a, b = el("link", "Go", (-1, -1, 0, 0)), el("link", "Go", (-1, -1, 0, 0))
    with pytest.raises(a11y.Ambiguous) as e:
        a11y.resolve([a, b], "Go")
    assert "@?" in str(e.value) and "-2" not in str(e.value)
    assert not a11y.valid_box((-1, -1, 0, 0)) and not a11y.valid_box((5, 5, 0, 12)) and a11y.valid_box((0, 0, 4, 4))


# ---------------------------------------------------------------- after-action diff

def test_diff_reports_what_appeared_and_went():
    before = [el("push button", "Profile"), el("link", "Settings"), el("paragraph", "You are signed in.")]
    after = [el("push button", "Profile"), el("link", "Settings"), el("paragraph", "You are signed in."),
             el("paragraph", "Menu"), el("menu item", "Log out"), el("menu item", "Account settings")]
    appeared, gone = a11y.diff(before, after)
    assert [e.name for e in appeared] == ["Log out", "Account settings", "Menu"]  # controls first
    assert gone == []


def test_diff_keys_by_role_and_name_and_counts_copies():
    before = [el("push button", "Save"), el("entry", "Email", editable=True), el("menu", "")]
    after = [el("push button", "Save"), el("push button", "Save"), el("heading", "Done"), el("menu", "")]
    appeared, gone = a11y.diff(before, after)
    assert [(e.short, e.name) for e in appeared] == [("button", "Save"), ("heading", "Done")]
    assert [(e.short, e.name) for e in gone] == [("entry", "Email")]  # the unnamed menu says nothing


# ---------------------------------------------------------------- marks

RECT = (0, 0, 1000, 700)


def item(role, name, box, interactive=True, ref="e1"):
    return {"box": box, "role": role, "name": name, "ref": ref, "interactive": interactive}


def test_marks_number_controls_in_reading_order_one_per_box():
    items = [item("button", "Login", (40, 300, 80, 30), ref="e9"),
             item("link", "Settings", (40, 200, 70, 20), ref="e7"),
             item("button", "Profile", (900, 100, 60, 25), ref="e5"),
             item("item", "Settings", (40, 201, 70, 19), ref="e8"),  # same box as the link
             item("document", "page", (0, 0, 1000, 700), ref="e2"),  # a whole area, not a target
             item("heading", "Dashboard", (30, 120, 200, 40), interactive=False)]
    marks = vision.number_marks(items, [], RECT)
    assert [(m["n"], m["name"], m["ref"]) for m in marks] == [(1, "Profile", "e5"), (2, "Settings", "e7"),
                                                              (3, "Login", "e9")]
    assert all(m["src"] == "a11y" for m in marks)


def test_marks_add_ocr_text_the_tree_lacks_and_place_bogus_elements_by_ocr():
    items = [item("heading", "Vault", (30, 100, 200, 40), interactive=False),
             item("link", "Go To Dashboard", (-1, -1, 0, 0), ref="e20")]
    labels = [(35, 110, 60, 20, "Vault"),                # covered by the heading: no mark
              (40, 240, 120, 18, "Fill password"),       # canvas / extension popup text: a mark
              (200, 240, 70, 18, "Generate"),
              (40, 400, 150, 20, "Go To Dashboard"),     # where the bogus-box link really is
              (500, 500, 10, 10, "|")]                    # no letters: noise
    marks = vision.number_marks(items, labels, RECT)
    got = [(m["n"], m["role"], m["name"], m["ref"], m["src"]) for m in marks]
    assert got == [(1, "text", "Fill password", None, "ocr"), (2, "text", "Generate", None, "ocr"),
                   (3, "link", "Go To Dashboard", "e20", "a11y")]
    assert marks[2]["box"] == (40, 400, 150, 20)


def test_marks_outside_the_shot_are_left_out_and_capped():
    items = [item("button", f"b{i}", (10 + i * 5, 10, 4, 4)) for i in range(10)] + \
            [item("button", "far", (2000, 10, 40, 20))]
    marks = vision.number_marks(items, [], RECT, max_marks=6)
    assert [m["n"] for m in marks] == [1, 2, 3, 4, 5, 6] and all(m["name"] != "far" for m in marks)


# ---------------------------------------------------------------- run(): api.act / api.ui / api.screenshot_marks

class Guard:
    rect = (0, 0, 640, 480)

    def check(self, held):
        return None

    def expect_pointer(self, x, y):
        pass


def run(code, guard=Guard()):
    calls = []

    def act(**kw):
        calls.append(kw)
        return f"acted {kw['ref'] or kw['mark'] or kw['text']}"
    sc = policy.Script(textwrap.dedent(code), timeout_s=10)
    api = react.ScriptApi(guard=guard, send=lambda a, b: None, grab=lambda: None, put_frame=sc.put_frame,
                          ocr=lambda r: [], wait_for=lambda *a: "", title=lambda: "t", take_image=sc.take_image,
                          ui=lambda q: f"[e3] button \"{q}\"", act=act,
                          marks=lambda: ("1 button 'Login'", None))
    try:
        res = sc.run(api.handlers())
    finally:
        sc.close()
    return res, calls


def test_api_act_takes_a_ref_a_mark_or_text():
    res, calls = run("""
        print(api.act("e12"))
        print(api.act(3, "right_click"))
        print(api.act("Email", "set_text", "me@x.test", verify=False))
        print(api.ui("Login"), api.screenshot_marks())
    """)
    assert res["kind"] == "done", res
    assert res["output"].splitlines() == ["acted e12", "acted 3", "acted Email",
                                          "[e3] button \"Login\" 1 button 'Login'"]
    assert [(c["ref"], c["mark"], c["text"], c["action"], c["value"], c["verify"]) for c in calls] == [
        ("e12", None, None, "click", None, True), (None, 3, None, "right_click", None, True),
        (None, None, "Email", "set_text", "me@x.test", False)]
    assert all(0 < c["timeout"] <= 3 for c in calls)


def test_api_act_is_refused_in_a_look_only_run():
    res, calls = run("""
        try:
            api.act("Login")
        except Exception as e:
            print("refused:", e)
        print(api.ui("x"))
    """, guard=None)
    assert res["kind"] == "done", res
    assert "refused: ValueError: api.act() sends input" in res["output"] and calls == []
