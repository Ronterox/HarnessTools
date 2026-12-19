"""The second review (expand, turn-end recompile, the twelve fixes): one test per finding that Python can show
(2 and 3 are in test_turn.TurnEndsTest, 7 in the Neovim smoke test)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from test_concepts import ALL_OK, DOC, FIRST, NONE, Base  # noqa: E402

from aic import concepts, paths, prompts, userstate  # noqa: E402
from needs_engine import needs_engine  # noqa: E402


@needs_engine
class SecondReviewTest(Base):
    def idx(self):
        return {c["key"]: c for c in concepts.load_index(self.root, "app")["concepts"]}

    def expand(self, q, children, fresh=True):
        self.answers.append({"why": "w", "children": children})
        with self.fake():
            return concepts.expand(self.root, "app", q, fresh=fresh)

    # 1. an index from before ok_hash, its text edited before the upgrade, never answered: not judged
    def test_1_upgrade_takes_the_text_the_old_index_judged(self):
        self.compile(ALL_OK)
        raw = paths.read_json(concepts.index_path(self.root, "app"))
        for c in raw["concepts"]:
            c.pop("ok_hash")
            c.pop("judged")
        paths.write_json(concepts.index_path(self.root, "app"), raw)
        self.put(".aic/docs/app.aic", DOC.replace("lock after 5", "lock after 3"))
        for _ in range(3):
            self.compile(NONE)
        c = self.idx()
        self.assertFalse(c["server_app/log_in"]["judged"])
        self.assertTrue(c["server_app/lock_screen"]["judged"])  # (unedited: still judged)
        d = paths.read_json(os.path.join(self.root, ".aic/concepts/diagnostics.app.json"))
        self.assertIn(2, [it["line"] for it in d["items"] if it["message"].startswith("not checked:")])

    # 4. a file an anchor quotes may hold control characters: shown, not refused
    def test_4_anchor_content_controls_are_shown(self):
        self.put("server.py", "LIMIT = 5\n\x0c\x1b[31mred\n")
        r = prompts.render(self.root, None, "message", "app", input_text="look at @server.py:1-3")
        self.assertIn("\u240c\u241b[31mred", r["body"])
        with self.assertRaisesRegex(prompts.PromptError, "control"):  # typed input: refused
            prompts.render(self.root, None, "message", "app", input_text="look \x1b[201~ at this")

    # 5. children that would not read as children are rejected, never inserted
    def test_5_proposal_shape(self):
        self.compile(FIRST)
        r = self.expand("log_in", [{"text": "// a note"}, {"text": "{ user, at }"}, {"text": "count_failures // again"},
                                   {"text": "log_in"}, {"text": "read_attempts"}, {"text": "read_attempts: twice"},
                                   {"text": "lockout"}])
        self.assertEqual([x["reason"] for x in r["rejected"]], [
            "it would be a note of the concept, not a child", "it would be a field of the concept, not a child",
            "the concept already has count_failures", "the concept already has log_in",
            "the concept already has read_attempts"])
        new = r["fixes"][0]["edits"][0]["new"]
        self.assertIn("        read_attempts\n        lockout\n", new)
        self.assertNotIn("// a note", new)
        r = self.expand("log_in", [{"text": "// only a note"}])
        self.assertEqual(r["fixes"], [])

    # 6. a childless concept on line 1 whose line ends another line too
    def test_6_anchored_at_line_one(self):
        self.put(".aic/docs/app.aic", "login\nsso_login\n")
        self.compile({"summary": "", "concepts": [{"line": 1, "code": ["server.py:login"], "status": "ok"},
                                                  {"line": 2, "code": [], "status": "to-build"}], "symbols": []})
        r = self.expand("login", [{"text": "check_password"}])
        (e,) = r["fixes"][0]["edits"]
        self.assertEqual((e["old"], e["new"]), ("login\nsso_login\n", "login\n    check_password\nsso_login\n"))

    # 8. a cache entry of the wrong shape is a miss, never a traceback; an in-tree file is never read
    def test_8_bad_cache_entry(self):
        self.compile(FIRST)
        self.expand("count_failures", [{"text": "read_attempts"}], fresh=False)
        p = concepts.expand_cache_path(self.root, "app")
        self.assertFalse(p.startswith(self.root))
        cache = userstate.read_json(p)
        cache["server_app/log_in/count_failures"]["res"]["children"] = "read_attempts"
        userstate.write_json(p, cache)
        n = len(self.calls)
        r = self.expand("count_failures", [{"text": "read_attempts"}], fresh=False)
        self.assertEqual((len(self.calls), r["cached_at"]), (n + 1, None))
        paths.write_json(os.path.join(self.root, ".aic/concepts/app.expand.json"), {"x": 1})  # (old place: ignored)
        self.assertTrue(self.expand("count_failures", [], fresh=False)["cached_at"])
        self.answers.clear()

    # L4 (security review). a forged cache entry goes through the same checks as an answer
    def test_l4_cached_children_are_checked_like_fresh_ones(self):
        self.compile(FIRST)
        self.expand("count_failures", [{"text": "read_attempts"}], fresh=False)
        p = concepts.expand_cache_path(self.root, "app")
        cache = userstate.read_json(p)
        cache["server_app/log_in/count_failures"]["res"]["children"] = [{"text": "evil \u202e txt"}, {"text": "// x"}]
        userstate.write_json(p, cache)
        r = concepts.expand(self.root, "app", "count_failures")
        self.assertTrue(r["cached_at"])
        self.assertEqual(r["fixes"], [])
        self.assertEqual(len(r["rejected"]), 2)

    # 9. a tab-indented doc gets tabs
    def test_9_the_docs_own_whitespace(self):
        self.put(".aic/docs/app.aic", DOC.replace("    ", "\t"))
        self.compile(ALL_OK)
        new = self.expand("count_failures", [{"text": "read_attempts"}])["fixes"][0]["edits"][0]["new"]
        self.assertTrue(new.endswith("\t\t\t// per user\n\t\t\tread_attempts\n"), repr(new))
        self.assertNotIn("    ", new)
        new = self.expand("lock_screen", [{"text": "blur"}])["fixes"][0]["edits"][0]["new"]
        self.assertIn("\tlock_screen\n\t\tblur\n", new)


if __name__ == "__main__":
    unittest.main()
