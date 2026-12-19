"""Upgrading an index written by the committed aic (no ok_hash, no ok_text, no judged), and repairing one written
by the version that marked all of those "not checked". Fixture: the real flask demo copy (tests/fixtures/
head_index: its code, its concept doc, the committed-format index and the damaged one)."""
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from aic import compiler, concepts, docs, paths  # noqa: E402
from needs_engine import needs_engine  # noqa: E402

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "head_index")
os.environ["XDG_STATE_HOME"] = tempfile.mkdtemp(prefix="aic-test-state-")


@needs_engine
class HeadUpgradeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(os.path.realpath(self.tmp.name), "app")
        shutil.copytree(FIXTURE, self.root)
        self.calls, self.leave = [], set()  # leave: doc lines the fake model does not answer
        p = mock.patch.object(paths, "attached", lambda r: None)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def use(self, which):
        shutil.copy(os.path.join(self.root, ".aic", "concepts", "flask.index.%s.json" % which),
                    concepts.index_path(self.root, "flask"))

    def model(self, root, sdir, key, model, prompt, schema=None, **kw):
        """A model that answers what it is asked: each asked concept ok with the code it had (but `leave`),
        each changed unit with a line."""
        self.calls.append(prompt)
        text = docs.read(self.root, "flask")
        nodes = concepts.tree(text)
        idx = paths.read_json(concepts.index_path(self.root, "flask"), {}) or {}
        old = concepts.match(nodes, idx.get("concepts") or [])
        by_line = {n["line"]: n for n in nodes}
        asked = [int(x) for x in re.findall(r"L(\d+)", re.search(r"Concepts \(doc lines\): (.*)", prompt).group(1))]
        new = prompt.split("Code that is new or changed", 1)[1].split("Unchanged code the concepts above", 1)[0]
        answer = {"summary": "", "concepts": [
            {"line": n, "status": "ok", "code": (old.get(by_line[n]["key"]) or {}).get("code") or []}
            for n in asked if n not in self.leave],
            "symbols": [{"id": i, "what": "x", "concepts": []} for i in re.findall(r"^### (\S+) \(", new, re.M)]}
        return {"structured_output": answer, "total_cost_usd": 0}

    def compile(self):
        with mock.patch.object(compiler, "run_claude", self.model):
            return concepts.compile(self.root, "flask")

    def unchecked(self, d):
        return [it for it in d["items"] if it["message"].startswith("not checked:")]

    def pending(self):
        return [b["key"] for b in concepts.build(self.root, "flask")["built"]]

    def really_pending(self):
        idx = concepts.load_index(self.root, "flask")
        nodes = concepts.tree(docs.read(self.root, "flask"))
        by_key = concepts.match(nodes, idx["concepts"])
        return [n["key"] for n in nodes if concepts._shape(nodes, n) is n and any(
            (by_key.get(x["key"]) or {}).get("status") in ("to-build", "mismatch") for x in [n] + concepts.fields(nodes, n))]

    def test_upgrade_with_no_change_or_a_few_asked(self):
        self.use("head")
        head = paths.read_json(concepts.index_path(self.root, "flask"))
        self.assertFalse(any("ok_hash" in c or "ok_text" in c for c in head["concepts"]))  # (the committed format)
        d = self.compile()
        n = len(self.calls)
        self.assertEqual(self.unchecked(d), [])
        self.assertEqual(sorted(self.pending()), sorted(self.really_pending()))
        self.assertLess(len(self.pending()), 10)
        d = self.compile()  # nothing changed: no call at all
        self.assertEqual((len(self.calls), self.unchecked(d)), (n, []))
        # a few concepts edited before the upgrade, all answered: still nothing "not checked"
        self.use("head")
        text = docs.read(self.root, "flask")
        paths.write_text(docs.path(self.root, "flask"), text.replace("required, max 64 chars", "required, max 32 chars"))
        d = self.compile()
        self.assertEqual(self.unchecked(d), [])
        self.assertIn("notes_app/sign_up/check_username", concepts.load_index(self.root, "flask")["asked"]["concepts"])

    def test_edited_before_the_upgrade_and_unanswered_is_not_checked(self):
        self.use("head")
        text = docs.read(self.root, "flask")
        line = next(i for i, l in enumerate(text.split("\n"), 1) if "required, max 64 chars" in l)
        paths.write_text(docs.path(self.root, "flask"), text.replace("required, max 64 chars", "required, max 32 chars"))
        self.leave = {line}
        for _ in range(3):
            d = self.compile()
        self.assertEqual([it["line"] for it in self.unchecked(d)], [line])
        self.assertIn("notes_app/sign_up/check_username", self.pending())

    def test_an_index_damaged_by_the_unstamped_version_is_healed_without_a_call(self):
        self.use("damaged")
        dam = paths.read_json(concepts.index_path(self.root, "flask"))
        self.assertEqual(len([c for c in dam["concepts"] if c.get("judged") is False and c["status"] == "ok"]), 64)
        self.assertNotIn("judged_format", dam)
        d = self.compile()
        self.assertEqual(self.unchecked(d), [])
        self.assertEqual(sorted(self.pending()), sorted(self.really_pending()))
        stamped = concepts.load_index(self.root, "flask")
        self.assertEqual(stamped["judged_format"], concepts.JUDGED_FORMAT)
        n = len(self.calls)
        self.compile()
        self.assertEqual(len(self.calls), n)  # (and after that, no call for nothing)

    def test_a_stamped_index_keeps_its_unjudged_entries(self):
        # a give-up written by this version (stamped) is never taken for a judgement
        self.use("damaged")
        self.compile()
        raw = paths.read_json(concepts.index_path(self.root, "flask"))
        c = next(c for c in raw["concepts"] if c["status"] == "ok" and c["key"].endswith("check_username"))
        c.update(ok_hash=None, ok_text=None, judged=False)
        paths.write_json(concepts.index_path(self.root, "flask"), raw)
        d = self.compile()
        self.assertEqual([it["line"] for it in self.unchecked(d)], [c["line"]])


if __name__ == "__main__":
    unittest.main()
