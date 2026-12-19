"""After a worker's turn: concept docs recompile (watch.TurnEnds, concepts.after_turn); and expand's cache."""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from test_concepts import ALL_OK, FIRST, Base  # noqa: E402

from aic import cli, compiler, concepts, docs, paths, userstate, watch  # noqa: E402
from needs_engine import needs_engine  # noqa: E402

BUILT = {"summary": "", "concepts": [{"line": 6, "code": ["server.py:export"], "status": "ok"},
                                     {"line": 7, "code": [], "status": "ok"}],
         "symbols": [{"id": "server.py:export", "what": "exports notes", "concepts": [6]}]}


@needs_engine
class AfterTurnTest(Base):
    def diag(self):
        return paths.read_json(os.path.join(self.root, ".aic/concepts/diagnostics.app.json"))

    def test_says_what_the_turn_built_from_the_index(self):
        self.compile(FIRST)  # export_notes (and its fields) to build
        self.put("server.py", paths.read_text(os.path.join(self.root, "server.py")) + "\n\ndef export():\n    return []\n")
        self.answers.append(BUILT)
        with self.fake():
            concepts.after_turn(self.root, "app", "S1")
        self.assertEqual(self.diag()["turn"]["built"], 1)  # export_notes, with its { fields }
        self.assertEqual(self.diag()["turn"]["pending"], 0)
        self.assertEqual(len(self.calls), 2)  # one call for the change, none for the notice
        self.assertFalse(os.path.exists(concepts.turn_path(self.root, "app")))

    def test_no_change_no_call(self):
        self.compile(ALL_OK)
        with self.fake():
            concepts.after_turn(self.root, "app", "S1")
        self.assertEqual(len(self.calls), 1)
        self.assertEqual((self.diag()["turn"]["built"], self.diag()["index"]["calls"]), (0, 0))

    def test_queued_while_the_doc_compiles(self):
        self.compile(ALL_OK)
        fd = compiler._try_lock(concepts.cdir(self.root), "compiling.app.lock")
        try:
            with self.fake():
                self.assertIsNone(concepts.after_turn(self.root, "app", "S1"))
        finally:
            os.close(fd)
        self.assertTrue(os.path.exists(os.path.join(concepts.cdir(self.root), "again.app")))
        self.assertTrue(os.path.exists(concepts.turn_path(self.root, "app")))
        with self.fake():  # the running compile's next pass takes it
            concepts.compile(self.root, "app")
        self.assertIn("turn", self.diag())
        self.assertEqual(len(self.calls), 1)

    def test_cli_records_errors_where_the_diagnostics_are(self):
        self.compile(ALL_OK)
        with mock.patch.object(paths, "find_root", lambda *a: self.root), \
                mock.patch.object(concepts, "compile", side_effect=compiler.CompilerError("model down")), \
                mock.patch("sys.stdout"):
            self.assertEqual(cli.main(["compile", "--after-turn", "S1"]), 1)
        self.assertEqual(self.diag()["error"], "model down")


@needs_engine
class TurnEndsTest(Base):
    def setUp(self):
        super().setUp()
        self.compile(ALL_OK)
        self.spawned = []
        p = mock.patch.object(watch.TurnEnds, "spawn", lambda s, sid: self.spawned.append(sid))
        p.start()
        self.addCleanup(p.stop)

    def stop(self, sid="S1", started=None):
        """What the hook writes at Stop, out of the tree (userstate turns/<sid>.json)."""
        now = paths.now()
        userstate.write_json(userstate.path(self.root, "turns", sid + ".json"),
                             {"from": now - 5 if started is None else started, "at": now})
        time.sleep(0.01)

    def touch(self):
        self.put("server.py", paths.read_text(os.path.join(self.root, "server.py")) + "\n# changed\n")

    def test_once_per_turn_end_when_files_changed(self):
        self.stop()  # before the watcher: not its
        t = watch.TurnEnds(self.root)
        self.assertEqual(t.check(), [])
        self.touch()
        self.stop()
        self.assertEqual(t.check(), ["S1"])
        self.assertEqual(t.check(), [])  # the same turn end: once
        self.stop(started=paths.now() + 60)  # a turn that changed nothing
        self.assertEqual(t.check(), [])
        self.assertEqual(self.spawned, ["S1"])

    def test_a_rewritten_doc_counts_as_a_change(self):
        t = watch.TurnEnds(self.root)
        self.stop(started=paths.now() - 1)
        self.put(".aic/docs/app.aic", docs.read(self.root, "app") + "    new_thing\n")
        self.assertEqual(t.check(), ["S1"])

    def test_off_switch_and_compiler_sessions(self):
        t = watch.TurnEnds(self.root, auto=False)
        self.touch()
        self.stop()
        self.assertEqual(t.check(), [])
        t = watch.TurnEnds(self.root)
        paths.write_json(os.path.join(self.root, ".aic", "settings.json"), {"auto_compile": False, "tests": True})
        self.stop()
        self.assertEqual(t.check(), [])
        paths.write_json(os.path.join(self.root, ".aic", "settings.json"), {"auto_compile": True})
        paths.add_compiler_id(self.root, "C1")
        self.touch()
        self.stop("C1")
        self.assertEqual(t.check(), [])
        self.assertEqual(self.spawned, [])

    def test_a_turn_that_only_deletes_or_renames(self):  # (second review, 2)
        self.put("extra.py", "x = 1\n")
        t = watch.TurnEnds(self.root)
        time.sleep(0.02)
        self.stop(started=paths.now())
        os.rename(os.path.join(self.root, "extra.py"), os.path.join(self.root, "renamed.py"))
        self.assertEqual(t.check(), ["S1"])
        t.last_spawn = 0
        self.stop(started=paths.now())
        os.unlink(os.path.join(self.root, "renamed.py"))
        self.assertEqual(t.check(), ["S1"])

    def test_two_turn_ends_between_polls_and_repeated_stops(self):  # (second review, 3)
        t = watch.TurnEnds(self.root)
        self.touch()  # turn A changes a file...
        self.stop("S1", started=paths.now() - 1)
        time.sleep(0.02)
        self.stop("S2", started=paths.now())  # ...turn B, after it, changes nothing; both before one poll
        self.assertEqual(t.check(), ["S2"])
        t.last_spawn = 0
        self.stop("S2", started=paths.now() - 60)  # Stop again for the same turn: nothing new since the last end
        self.assertEqual(t.check(), [])

    def test_no_concept_doc_with_an_index_no_compile(self):
        os.unlink(concepts.index_path(self.root, "app"))
        t = watch.TurnEnds(self.root)
        self.touch()
        self.stop()
        self.assertEqual(t.check(), [])


class ExpandCacheTest(Base):
    ANSWER = {"why": "w", "children": [{"text": "read_attempts", "more": False}]}

    def expand(self, q="count_failures", fresh=False):
        self.answers.append(dict(self.ANSWER))
        with self.fake():
            return concepts.expand(self.root, "app", q, fresh=fresh)

    @needs_engine
    def test_reused_while_the_line_and_its_code_are_the_same(self):
        self.compile(FIRST)
        a = self.expand()
        self.assertIsNone(a["cached_at"])
        b = self.expand()
        self.assertEqual((len(self.calls), b["fixes"][0]["edits"], bool(b["cached_at"])),
                         (2, a["fixes"][0]["edits"], True))
        self.put(".aic/docs/app.aic", "# a line elsewhere\n" + docs.read(self.root, "app"))  # (elsewhere: still)
        self.answers.append(dict(FIRST, concepts=[dict(c, line=c["line"] + 1) for c in FIRST["concepts"]]))
        with self.fake():
            concepts.compile(self.root, "app")
        self.assertTrue(self.expand()["cached_at"])
        n = len(self.calls)
        self.put("server.py", paths.read_text(os.path.join(self.root, "server.py")).replace("return 0", "return 1"))
        self.assertIsNone(self.expand()["cached_at"])  # its code changed: asked again
        self.assertEqual(len(self.calls), n + 1)
        self.assertIsNone(self.expand(fresh=True)["cached_at"])  # --fresh
        self.assertEqual(len(self.calls), n + 2)

    def test_keys(self):
        nodes = concepts.tree(docs.read(self.root, "app"))
        t = {"source": "built-in", "body": "x"}
        code = [{"id": "a.py:f", "hash": "1"}]
        k = concepts.expand_key(nodes[2], [], code, t)
        self.assertEqual(k, concepts.expand_key(nodes[2], [], list(code), dict(t)))
        for other in (concepts.expand_key(nodes[1], [], code, t), concepts.expand_key(nodes[2], [nodes[3]], code, t),
                      concepts.expand_key(nodes[2], [], [{"id": "a.py:f", "hash": "2"}], t),
                      concepts.expand_key(nodes[2], [], code, dict(t, body="y")),
                      concepts.expand_key(nodes[2], [], code, dict(t, source="project"))):
            self.assertNotEqual(k, other)
        renote = concepts.tree(docs.read(self.root, "app").replace("// per user", "// per ip"))
        self.assertNotEqual(k, concepts.expand_key(renote[2], [], code, t))  # its own note line

    @needs_engine
    def test_refusals(self):
        with self.assertRaisesRegex(docs.DocError, "not in the index yet"):
            concepts.expand(self.root, "app", "count_failures")
        self.compile(FIRST)
        with self.assertRaisesRegex(docs.DocError, "nothing to expand: server_app/export_notes has no code; build"):
            concepts.expand(self.root, "app", "export_notes")
        self.put(".aic/docs/app.aic", docs.read(self.root, "app").replace("after 5", "after 3"))
        with self.assertRaisesRegex(docs.DocError, "log_in changed since the last compile"):
            concepts.expand(self.root, "app", "log_in")
        self.assertEqual(self.calls[1:], [])


if __name__ == "__main__":
    unittest.main()
