import datetime, functools, json, os, subprocess, sys, tempfile, time, unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aipanel as g

R = g.RESET
# Fixture pane IDs like %1 can identify real panes on the developer's server.
NO_TMUX = ["/bin/false"]


class Fit(unittest.TestCase):
    def test_pads_plain(self):
        self.assertEqual(g.fit("abc", 5), "abc" + R + "  ")

    def test_truncates_and_resets(self):
        out = g.fit("\x1b[31mhello world", 5)
        self.assertEqual(out, "\x1b[31mhello" + R)
        self.assertEqual(g.dwidth(out), 5)

    def test_wide_chars(self):
        self.assertEqual(g.dwidth("日本"), 4)
        out = g.fit("日本語", 5)              # third wide char would need cells 5-6
        self.assertEqual(g.strip_ansi(out), "日本 ")
        self.assertEqual(g.dwidth(out), 5)

    def test_combining_zero_width(self):
        s = "e\u0301x"                        # e + combining acute
        self.assertEqual(g.dwidth(s), 2)
        self.assertEqual(g.strip_ansi(g.fit(s, 2)), s)

    def test_strips_non_sgr_and_controls(self):
        s = "\x1b]0;title\x07a\x1b[2Kb\x1b[?25lc\x07d\x1b(Be"
        out = g.fit(s, 6)
        self.assertEqual(out, "abcde" + R + " ")

    def test_keeps_sgr_reset_at_end(self):
        out = g.fit("\x1b[48;5;236mX", 3)
        self.assertTrue(out.startswith("\x1b[48;5;236mX" + R))   # reset before padding: no bg bleed

    def test_no_pad(self):
        s, used = g.fit("\x1b[1mab", 10, pad=False)
        self.assertEqual((s, used), ("\x1b[1mab" + R, 2))

    def test_zero_width(self):
        self.assertEqual(g.fit("abc", 0), R)


class Carry(unittest.TestCase):
    def test_carry_state_across_lines(self):
        out = g.carry_sgr(["\x1b[31mred", "still", "\x1b[0mplain", "x"])
        self.assertEqual(out[1], "\x1b[31mstill")
        self.assertEqual(out[3], "x")

    def test_default_color_cancels(self):
        out = g.carry_sgr(["\x1b[1m\x1b[38;5;248mA\x1b[39m", "x", "\x1b[0;3mB", "y"])
        self.assertEqual(out[1], "\x1b[1mx")
        self.assertEqual(out[3], "\x1b[3my")

    def test_background_survives_many_codes(self):
        # regression: a list of the last 16 codes dropped the early background
        first = "\x1b[48;5;236m" + "".join("\x1b[38;5;%dm\x1b[39m" % i for i in range(30)) + "\x1b[1mA"
        out = g.carry_sgr([first, "next"])
        self.assertEqual(out[1], "\x1b[1;48;5;236mnext")

    def test_slots(self):
        st = {}
        g.sgr_apply(st, "1;2;4;38;2;1;2;3;41")
        self.assertEqual(g.sgr_prefix(st), "\x1b[1;2;4;38;2;1;2;3;41m")
        g.sgr_apply(st, "22;24;49")
        self.assertEqual(g.sgr_prefix(st), "\x1b[38;2;1;2;3m")
        g.sgr_apply(st, "38:5:200")
        self.assertEqual(g.sgr_prefix(st), "\x1b[38:5:200m")
        g.sgr_apply(st, "")
        self.assertEqual(g.sgr_prefix(st), "")


class Cells(unittest.TestCase):
    def test_slice_keeps_state(self):
        s = "ab\x1b[31mcdef\x1b[0mgh"
        self.assertEqual(g.cells(s, 3, 6), "\x1b[31mdef" + R)
        self.assertEqual(g.strip_ansi(g.cells(s, 6, 10)), "gh  ")

    def test_wide_char_split_by_edge(self):
        self.assertEqual(g.strip_ansi(g.cells("a日b", 2, 4)), " b")
        self.assertEqual(g.strip_ansi(g.cells("a日b", 0, 2)), "a ")
        self.assertEqual(g.dwidth(g.cells("日本語", 1, 4)), 3)


class PromptCut(unittest.TestCase):
    def test_cuts_input_box(self):
        rule = "─" * 40
        screen = ["⏺ done", "", "❯ /model", "  ⎿  set", "", rule, "❯ ", rule, "  status line", "", ""]
        self.assertEqual(g.prompt_cut(screen), 5)

    def test_no_box(self):
        self.assertEqual(g.prompt_cut(["a", "b"]), 2)

    def test_screen_lines_colored(self):
        rule = "\x1b[38;5;244m" + "─" * 30 + "\x1b[39m"
        cap = "\x1b[1mhello\x1b[0m\n\n\n" + rule + "\n\x1b[2m❯\x1b[0m typing\n" + rule + "\nfoot\n"
        self.assertEqual(g.screen_lines(cap), ["\x1b[1mhello\x1b[0m"])

    def test_previous_prompt_echo_is_not_a_box(self):
        # a past prompt "❯ x" preceded by a blank line must not be cut
        self.assertEqual(g.prompt_cut(["a", "", "❯ x", "  ⎿ y"]), 4)


class Layout(unittest.TestCase):
    SIZES = [(80, 24), (120, 40), (200, 50), (300, 80)]

    def test_all_tiles_fit_equal_grid(self):
        for W, H in self.SIZES + [(100, 40), (60, 20)]:
            H -= 1
            for n in range(1, 21):
                cols, rows = g.choose_layout(n, W, H)
                rects = g.tile_rects(n, W, H, cols, rows)
                self.assertEqual(len(rects), n, (n, W, H))
                cells = set()
                for x, y, w, h in rects:
                    self.assertGreaterEqual(w, 3)
                    self.assertGreaterEqual(h, 3, (n, W, H, cols, rows))
                    self.assertLessEqual(x + w, W)
                    self.assertLessEqual(y + h, H)
                    for yy in range(y, y + h):
                        span = set((xx, yy) for xx in range(x, x + w))
                        self.assertFalse(cells & span, "overlap")
                        cells |= span
                # same size everywhere (split() differs by at most one cell)
                self.assertLessEqual(max(r[2] for r in rects) - min(r[2] for r in rects), 1)
                self.assertLessEqual(max(r[3] for r in rects) - min(r[3] for r in rects), 1)
                # the last row is not stretched: its tiles line up with the columns above
                xs = {r[0] for r in rects}
                self.assertLessEqual(len(xs), cols)

    def test_aspect_band_and_no_strips(self):
        for W, H in self.SIZES:
            H -= 1
            for n in range(1, 21):
                cols, rows = g.choose_layout(n, W, H)
                aspect = (W // cols) / (H // rows)
                self.assertTrue(1.2 <= aspect <= 5.0, (n, W, H, cols, rows, aspect))
                if n >= 3:
                    self.assertTrue(cols > 1 and rows > 1, ("strip", n, W, H, cols, rows))

    def test_examples(self):
        self.assertEqual(g.choose_layout(1, 200, 49), (1, 1))
        self.assertEqual(g.choose_layout(2, 200, 49), (2, 1))     # landscape-ish side by side
        self.assertEqual(g.choose_layout(2, 60, 59), (1, 2))      # square terminal: stacked
        self.assertEqual(g.choose_layout(3, 200, 49), (2, 2))
        self.assertEqual(g.choose_layout(4, 200, 49), (2, 2))
        self.assertEqual(g.choose_layout(3, 300, 23)[1], 1)       # very wide and short: forced strip

    def test_move(self):
        rects = g.tile_rects(5, 120, 30, 3, 2)   # 3 on top, 2 below (one empty cell)
        self.assertEqual(g.move(rects, 0, "right"), 1)
        self.assertEqual(g.move(rects, 0, "left"), 0)
        self.assertEqual(g.move(rects, 0, "down"), 3)
        self.assertEqual(g.move(rects, 2, "down"), 4)
        self.assertEqual(g.move(rects, 4, "up"), 1)
        self.assertEqual(g.move(rects, 1, "up"), 1)

    def test_compose_exact_width(self):
        tiles = [g.Tile("s:%d" % i, "main", "● 日本 title %d" % i, "busy" if i % 2 else "idle", "%0",
                        lines=["\x1b[31mred 日本語 " * 20, "plain"]) for i in range(7)]
        frame, rects = g.compose(tiles, 101, 30, 2, "x" * 101)
        self.assertEqual(len(frame), 31)
        for row in frame[:-1]:
            self.assertEqual(g.dwidth(row), 101)

    def test_tiny_and_zero_sizes(self):
        # regression: --size 5x0 with no tiles raised IndexError
        app = g.App(FakeSource([]), NO_TMUX)
        app.refresh()
        self.assertEqual(app.frame(5, 0), [])
        self.assertEqual([g.dwidth(r) for r in app.frame(5, 1)], [5])
        self.assertEqual([g.dwidth(r) for r in app.frame(1, 3)], [1, 1, 1])

    def test_bad_size_flag(self):
        for bad in ("foo", "80", "0x10", "10x0"):
            with self.assertRaises(SystemExit):
                with open(os.devnull, "w") as dn:
                    old, sys.stderr = sys.stderr, dn
                    try:
                        g.main(["--once", "--size", bad, "--claude-dir", "/nonexistent"])
                    finally:
                        sys.stderr = old


class Transcript(unittest.TestCase):
    def lines(self):
        ents = [
            {"type": "user", "parentUuid": None, "message": {"role": "user", "content": "INITIAL PROMPT noise"}},
            {"type": "assistant", "parentUuid": "a", "message": {"content": [
                {"type": "thinking", "thinking": "hidden"},
                {"type": "text", "text": "This is a long assistant message that must be wrapped fully, not cut."},
                {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls -la\n  /tmp", "description": "list"}},
            ]}},
            {"type": "user", "parentUuid": "b", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "line1\nline2\n\nline3"}]}},
            {"type": "assistant", "parentUuid": "c", "message": {"content": [
                {"type": "tool_use", "id": "t2", "name": "Read", "input": {"file_path": "/x/y.py"}}]}},
            {"type": "user", "parentUuid": "d", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t2", "is_error": True,
                 "content": [{"type": "text", "text": "File not found"}]}]}},
            {"type": "api-request-blob", "message": {"content": [{"type": "text", "text": "NOT SHOWN"}]}},
        ]
        return [json.dumps(e).encode() for e in ents] + [b"{broken"]

    def test_parse(self):
        ev = g.parse_events(self.lines())
        kinds = [e[0] for e in ev]
        self.assertEqual(kinds, ["text", "tool", "result", "tool", "result"])
        self.assertEqual(ev[1][1:3], ("Bash", "ls -la /tmp"))

    def test_render(self):
        out = g.render_events(g.parse_events(self.lines()), 30)
        plain = [g.strip_ansi(l) for l in out]
        joined = " ".join(p[2:] for p in plain if p.startswith(("⏺ This", "  ")) and "⎿" not in p and "…" not in p)
        self.assertIn("must be wrapped fully, not cut.", joined)
        self.assertTrue(all(g.dwidth(p) <= 30 for p in plain[:4]))
        self.assertTrue(plain[0].startswith("⏺ This"))
        self.assertIn("⏺ Bash(ls -la /tmp)", plain)
        self.assertIn("  ⎿  line1", plain)
        self.assertIn("     … +2 lines", plain)
        self.assertIn("  ⎿  File not found", plain)
        self.assertNotIn("INITIAL", " ".join(plain))
        self.assertNotIn("NOT SHOWN", " ".join(plain))
        bash = next(l for l in out if "Bash" in l)
        self.assertIn(g.BOLD + "Bash", bash)
        self.assertTrue(bash.startswith(g.GREEN))         # finished ok -> green dot
        read = next(l for l in out if "Read" in l)
        self.assertTrue(read.startswith(g.RED))           # error -> red dot

    def test_wrap(self):
        self.assertEqual(g.wrap("aaa bbb ccc", 7), ["aaa bbb", "ccc"])
        self.assertEqual(g.wrap("abcdefghij", 4), ["abcd", "efgh", "ij"])
        self.assertEqual(g.wrap("a\n\n\n\nb", 5), ["a", "", "b"])
        self.assertEqual(g.wrap("  - item one two", 10), ["  - item", "  one two"])
        for l in g.wrap("日本語の文章 です " * 5, 9):
            self.assertLessEqual(g.dwidth(l), 9)

    def test_tail_cache_and_partial_line(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.jsonl")
            with open(p, "wb") as f:
                f.write(b"\n".join(self.lines()) + b"\n")
            ev1 = g.transcript_events(p)
            self.assertIs(g.transcript_events(p), ev1)    # unchanged file: cached object
            with open(p, "ab") as f:
                f.write(json.dumps({"type": "assistant", "message": {"content": [
                    {"type": "text", "text": "more"}]}}).encode() + b"\n")
            ev2 = g.transcript_events(p)
            self.assertEqual(ev2[-1], ("text", "more"))


class Keys(unittest.TestCase):
    def test_parse_keys(self):
        self.assertEqual(g.parse_keys(b"\x1b[A\x1bOBjkhl\rqf"),
                         (["up", "down", "down", "up", "left", "right", "enter", "quit", "filter"], b""))
        self.assertEqual(g.parse_keys(b"j\x1b"), (["down"], b"\x1b"))
        self.assertEqual(g.parse_keys(b"\x1b["), ([], b"\x1b["))
        self.assertEqual(g.parse_keys(b"\x1b[1;"), ([], b"\x1b[1;"))

    def test_alt_key_and_unknown_sequences_do_not_quit(self):
        # regression: ESC + char (Alt-j) used to be read as Esc and quit
        self.assertEqual(g.parse_keys(b"\x1bj"), ([], b""))
        self.assertEqual(g.parse_keys(b"\x1b[15~\x1b[1;5C"), ([], b""))
        self.assertEqual(g.parse_keys(b"\x1b\x1b"), (["esc"], b"\x1b"))


class Discovery(unittest.TestCase):
    def test_fake_claude_dir(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "sessions"))
            proj = os.path.join(d, "projects", "-p")
            sub = os.path.join(proj, "S1", "subagents")
            os.makedirs(sub)
            live = {"pid": os.getpid(), "sessionId": "S1", "cwd": "/x/proj", "name": "nm", "status": "busy",
                    "startedAt": 1}
            dead = {"pid": 999999999, "sessionId": "S2", "cwd": "/x/dead", "status": "idle"}
            for s in (live, dead):
                with open(os.path.join(d, "sessions", f"{s['pid']}.json"), "w") as f:
                    json.dump(s, f)
            open(os.path.join(proj, "S1.jsonl"), "w").close()
            for aid, fin in (("agent-a1", False), ("agent-a2", True)):
                with open(os.path.join(sub, aid + ".meta.json"), "w") as f:
                    json.dump({"agentType": "plug:executor", "model": "opus", "description": "do it",
                               "finished": fin}, f)
                with open(os.path.join(sub, aid + ".jsonl"), "w") as f:
                    f.write(json.dumps({"type": "assistant", "message": {"content": [
                        {"type": "text", "text": "hi"}]}}) + "\n")
            tiles = g.Source(d, NO_TMUX).tiles()
            self.assertEqual([t.id for t in tiles], ["s:S1", "a:agent-a1"])
            self.assertEqual(tiles[0].lines, ["(no tmux pane)"])
            self.assertIn("executor", g.strip_ansi(tiles[1].title))
            self.assertEqual(tiles[1].parent, "s:S1")



class FakeSource:
    def __init__(self, tiles):
        self._tiles = tiles

    def tiles(self, capture=True):
        return list(self._tiles)


def T(tid, kind="main", status="busy", project="P", activity=None, text="", parent=None):
    return g.Tile(tid, kind, tid, status, "%0", parent=parent, lines=["x"], project=project,
                  activity=activity, text=text)


def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(obj if isinstance(obj, str) else json.dumps(obj))


class Robustness(unittest.TestCase):
    """Regression: wrong-typed fields in session/meta/transcript files used to crash the loop."""

    def build(self, d, session, meta=None, sub_lines=None):
        s = {"pid": os.getpid(), "sessionId": "S1", "cwd": "/x/p", "status": "busy", "startedAt": 1}
        s.update(session)
        write(os.path.join(d, "sessions", "1.json"), s)
        write(os.path.join(d, "projects", "-p", "S1.jsonl"), "")
        if meta is not None:
            write(os.path.join(d, "projects", "-p", "S1", "subagents", "agent-a.meta.json"), meta)
            write(os.path.join(d, "projects", "-p", "S1", "subagents", "agent-a.jsonl"),
                  "\n".join(json.dumps(x) for x in (sub_lines or [])) + "\n")

    def frame_ok(self, d):
        app = g.App(g.Source(d, ["tmux", "-S", os.path.join(d, "no-socket")]), NO_TMUX)
        app.refresh()
        for W, H in ((120, 30), (40, 10), (5, 3)):
            fr = app.frame(W, H)
            self.assertTrue(all(g.dwidth(r) == W for r in fr))
            app.key("down"); app.key("up")
        return app

    def test_wrong_typed_session_fields(self):
        cases = [{"tmux": 123}, {"name": 5}, {"cwd": 5}, {"cwd": None}, {"status": 3},
                 {"sessionId": None}, {"sessionId": [1]}, {"startedAt": "abc"}, {"pid": str(os.getpid())}]
        for c in cases:
            with tempfile.TemporaryDirectory() as d:
                self.build(d, c)
                app = self.frame_ok(d)
                self.assertEqual(len(app.tiles), 1, c)

    def test_wrong_typed_meta(self):
        for meta in ("null", "[1]", "{}", {"agentType": 5, "model": None, "description": None}):
            with tempfile.TemporaryDirectory() as d:
                self.build(d, {}, meta=meta, sub_lines=[{"type": "assistant", "message": {"content": [
                    {"type": "text", "text": "hi"}]}}])
                app = self.frame_ok(d)
                self.assertEqual([t.kind for t in app.tiles], ["main", "sub"], meta)

    def test_unhashable_tool_ids(self):
        lines = [{"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "name": "Bash", "id": [1], "input": None},
                    {"type": "text", "text": 5}]}},
                 {"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": [1], "content": "x"}]}},
                 {"type": "assistant", "message": "abc"}]
        with tempfile.TemporaryDirectory() as d:
            self.build(d, {}, meta={"agentType": "x"}, sub_lines=lines)
            app = self.frame_ok(d)
            self.assertEqual(len(app.tiles), 2)

    def test_render_error_becomes_text(self):
        class Bad(g.Tile):
            def body(self, width):
                raise ValueError("nope")
        frame, _ = g.compose([Bad("b", "main", "t", "busy", None)], 40, 10, 0, "")
        self.assertIn("render error", "".join(frame))


class ProcStart(unittest.TestCase):
    def test_pid_reuse_is_skipped(self):
        real = g.proc_start(os.getpid())
        self.assertTrue(real and real.isdigit())
        for ps, alive in ((real, True), (int(real), True), ("1", False), (None, True)):
            with tempfile.TemporaryDirectory() as d:
                s = {"pid": os.getpid(), "sessionId": "S", "cwd": "/x/p"}
                if ps is not None:
                    s["procStart"] = ps
                write(os.path.join(d, "sessions", "1.json"), s)
                self.assertEqual(bool(g.Source(d, NO_TMUX).sessions()), alive, ps)


class TailWindow(unittest.TestCase):
    def test_huge_last_record(self):
        # regression: a last record bigger than the tail window gave an empty tile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.jsonl")
            big = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Z" * 600_000}]}}
            write(p, json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "a"}]}})
                  + "\n" + json.dumps(big) + "\n")
            ev = g.transcript_events(p)
            self.assertEqual(ev[-1][0], "text")
            self.assertEqual(len(ev[-1][1]), 600_000)


class Activity(unittest.TestCase):
    def test_tools(self):
        A = g.tool_activity
        self.assertEqual(A("Edit", {}), "editing")
        self.assertEqual(A("Write", {}), "editing")
        self.assertEqual(A("NotebookEdit", {}), "editing")
        self.assertEqual(A("Read", {}), "researching")
        self.assertEqual(A("WebFetch", {}), "researching")
        self.assertEqual(A("Agent", {"subagent_type": "Explore"}), "researching")
        self.assertEqual(A("Agent", {"subagent_type": "oh-my-claudecode:executor"}), None)
        self.assertEqual(A("TodoWrite", {}), None)

    def test_bash(self):
        B = g.bash_activity
        for cmd, want in [
            ("cd /x && python3 -m pytest -q", "testing"),
            ("python3 -m unittest test_x 2>&1 | tail -3", "testing"),
            ("bun test", "testing"), ("npm test", "testing"), ("make check", "testing"),
            ("sed -i 's/a/b/' f.py", "editing"),
            ("cat > out.txt <<'EOF'\nhello > world\nEOF", "editing"),
            ("echo hi | tee log.txt", "editing"),
            ("echo x >> notes.md", "editing"),
            ("cd /x && grep -rn foo . | head", "researching"),
            ("rg pattern src/", "researching"),
            ("find . -name '*.py'", "researching"),
            ("sed -n 1,20p f.py", "researching"),
            ("cat file.txt 2>/dev/null", "researching"),
            ("python3 script.py > /dev/null 2>&1", "running"),
            ("python3 - <<'EOF'\nif a > b: print(x)\nEOF", "running"),
            ("echo 'a > b'", "running"),
            ("ls -la", "researching"),
            ("tmux list-panes", "running"),
        ]:
            self.assertEqual(B(cmd), want, cmd)

    def ev(self, *acts, last=None):
        e = [("tool", "X", "", str(i), a) for i, a in enumerate(acts)]
        if last:
            e.append(last)
        return e

    def test_classify(self):
        C = g.classify
        self.assertIsNone(C([]))
        self.assertEqual(C(self.ev("editing", last=("text", "done"))), "talking")
        self.assertEqual(C(self.ev("researching", "editing", "editing", "testing")), "editing")
        self.assertEqual(C(self.ev("editing", "testing")), "testing")           # tie: most recent
        self.assertEqual(C(self.ev("editing", "editing", "editing", "running", "running", "testing",
                                   "testing")), "testing")                     # only the last 4 count
        self.assertEqual(C(self.ev(None, "editing", None, last=("result", "2", "ok", False))), "editing")
        self.assertEqual(C([("tool", "TodoWrite", "", "1", None)]), None)


class Filters(unittest.TestCase):
    def tiles(self):
        return [T("s:a", status="busy", project="PinescriptLSP", activity="editing", text="VCX strat"),
                T("a:1", kind="sub", status="idle", project="PinescriptLSP", activity="researching",
                  text="find bugs executor", parent="s:a"),
                T("s:b", status="idle", project="aiblob", activity="talking", text="overview"),
                T("a:2", kind="sub", status="busy", project="aiblob", activity="testing", text="run tests",
                  parent="s:b")]

    def ids(self, match):
        return [t.id for t in self.tiles() if g.matches(match, t)]

    def test_matcher(self):
        self.assertEqual(self.ids({}), ["s:a", "a:1", "s:b", "a:2"])
        self.assertEqual(self.ids({"status": "busy"}), ["s:a", "a:2"])
        self.assertEqual(self.ids({"status": "BUSY", "project": "pinescriptlsp"}), ["s:a"])
        self.assertEqual(self.ids({"kind": "sub"}), ["a:1", "a:2"])
        self.assertEqual(self.ids({"activity": ["editing", "testing"]}), ["s:a", "a:2"])
        self.assertEqual(self.ids({"text": "BUG"}), ["a:1"])
        self.assertEqual(self.ids({"nosuchfield": "x"}), [])
        busy = set(self.ids({"status": "busy"}))
        waiting = set(self.ids({"status": "!busy"}))
        self.assertFalse(busy & waiting)
        self.assertEqual(busy | waiting, set(self.ids({})))
        self.assertEqual(self.ids({"kind": "!main"}), self.ids({"kind": "sub"}))

    def test_builtins(self):
        names = [f["name"] for f in g.builtin_filters(["PinescriptLSP", "aiblob"])]
        for n in ("All", "Working", "Idle", "Working · PinescriptLSP", "Working · aiblob", "Main sessions only",
                  "Subagents only", "Editing files", "Researching", "Testing"):
            self.assertIn(n, names)

    def test_load_missing_and_malformed(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "filters.json")
            self.assertEqual(g.load_user_filters(p), ([], None))
            write(p, "{not json")
            fl, err = g.load_user_filters(p)
            self.assertEqual(fl, [])
            self.assertIn("filters.json", err)
            write(p, {"name": "x"})
            self.assertIn("expected a JSON list", g.load_user_filters(p)[1])
            write(p, [{"name": "Mine", "match": {"project": ["a", "b"], "status": "busy"}},
                      {"name": "Bad", "match": {"colour": "red"}}, 5, {"match": {}}])
            fl, err = g.load_user_filters(p)
            self.assertEqual([f["name"] for f in fl], ["Mine"])
            self.assertIn("unknown field 'colour'", err)
            allf, err2 = g.all_filters(["P"], p)
            self.assertEqual(allf[0]["name"], "All")             # built-ins still there
            self.assertEqual(allf[-1]["name"], "Mine")
            write(p, [{"name": "working", "match": {"status": ["busy", "waiting"]}}])
            allf, _ = g.all_filters([], p)                          # same name replaces the built-in
            self.assertEqual([f["match"] for f in allf if f["name"].lower() == "working"],
                             [{"status": ["busy", "waiting"]}])

    def test_app_filtering_selection_and_picker(self):
        with tempfile.TemporaryDirectory() as d:
            app = g.App(FakeSource(self.tiles()), NO_TMUX, os.path.join(d, "none.json"))
            app.refresh()
            app.frame(120, 30)                                     # rects exist after a frame
            app.key("right")                                       # select a:1
            self.assertEqual(app.sel_id, "a:1")
            app.set_filter(app.find_filter("Working"))
            self.assertEqual([t.id for t in app.tiles], ["s:a", "a:2"])   # sub shown though parent is not
            self.assertEqual(app.sel_id, "s:a")
            frame = app.frame(120, 30)
            self.assertIn("Working", g.strip_ansi(frame[-1]))
            self.assertIn("f filter", g.strip_ansi(frame[-1]))
            # picker: open, move, apply
            app.key("filter")
            self.assertIsNotNone(app.picker)
            frame = app.frame(120, 30)
            self.assertTrue(all(g.dwidth(r) == 120 for r in frame))
            self.assertIn("Main sessions only", "".join(g.strip_ansi(r) for r in frame))
            names = [f["name"] for f in app.filters]
            while names[app.picker] != "Testing":
                app.key("down")
            app.key("enter")
            self.assertIsNone(app.picker)
            self.assertEqual([t.id for t in app.tiles], ["a:2"])
            # esc closes the picker without quitting; esc outside quits
            app.key("filter"); self.assertIsNone(app.key("esc")); self.assertIsNone(app.picker)
            app.key("filter"); app.key("filter"); self.assertIsNone(app.picker)
            self.assertEqual(app.key("esc"), "quit")

    def test_empty_result(self):
        app = g.App(FakeSource(self.tiles()[:1]), NO_TMUX, None)
        app.refresh()
        app.set_filter({"name": "Testing", "match": {"activity": "testing"}})
        frame = app.frame(80, 20)
        self.assertIn("no agents match Testing", "".join(g.strip_ansi(r) for r in frame))
        app.key("down"); app.key("enter")                          # no crash with no tiles
        self.assertTrue(all(g.dwidth(r) == 80 for r in frame))


def rec(typ, content, **kw):
    d = {"type": typ, "parentUuid": "p", "message": {"content": content}}
    d.update(kw)
    return json.dumps(d)


class FirstPrompt(unittest.TestCase):
    def test_skips_wrappers_and_tool_results(self):
        lines = [
            json.dumps({"type": "summary", "summary": "x"}),
            rec("user", "<local-command-caveat>Caveat: run locally</local-command-caveat>", isMeta=True),
            rec("user", "<command-name>/clear</command-name>\n  <command-message>clear</command-message>\n"
                        "  <command-args></command-args>"),
            rec("user", "<local-command-stdout></local-command-stdout>"),
            rec("user", [{"type": "tool_result", "tool_use_id": "t", "content": "Continue please"}]),
            rec("user", [{"type": "text", "text": "Base directory for this skill"}], isMeta=True),
            rec("user", "<system-reminder>be nice</system-reminder>"),
            rec("user", "<task-notification><task-id>1</task-id></task-notification>"),
            rec("user", "[Request interrupted by user]"),
            rec("assistant", [{"type": "text", "text": "Not a prompt"}]),
            rec("user", [{"type": "text", "text": "<system-reminder>ctx</system-reminder>\nContinue @plan.txt"}]),
            rec("user", "A later prompt"),
        ]
        self.assertEqual(g.first_prompt_in([l.encode() for l in lines]), "Continue @plan.txt")
        self.assertIsNone(g.first_prompt_in([b"{broken", rec("user", 5).encode(), b"null"]))

    def test_clean_prompt(self):
        self.assertIsNone(g.clean_prompt("<command-name>/model</command-name>"))
        self.assertIsNone(g.clean_prompt("Caveat: the messages below were generated by the user"))
        self.assertEqual(g.clean_prompt("<system-reminder>x</system-reminder> hello "), "hello")

    def test_head_window_grows_and_caches(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.jsonl")
            big = rec("user", [{"type": "tool_result", "tool_use_id": "t", "content": "x" * 200_000}])
            write(p, big + "\n" + rec("user", "The real start") + "\n" + rec("user", "later") + "\n")
            self.assertEqual(g.first_prompt(p), "The real start")
            self.assertEqual(g._head_cache[p][0], "The real start")
            q = os.path.join(d, "u.jsonl")
            write(q, rec("user", "<system-reminder>x</system-reminder>") + "\n")
            self.assertIsNone(g.first_prompt(q))
            with open(q, "a") as f:                     # grows: looked at again
                f.write(rec("user", "now a prompt") + "\n")
            self.assertEqual(g.first_prompt(q), "now a prompt")

    def test_followups_skip_wrappers(self):
        ev = g.parse_events([rec("user", "<command-name>/model</command-name>").encode(),
                             rec("user", "fix the bug").encode()])
        self.assertEqual(ev, [("user", "fix the bug")])


class Trail(unittest.TestCase):
    def test_per_item_classification(self):
        tx = [("tool", "Edit", "", "1", "editing"), ("result", "1", "ok", False),
              ("tool", "TodoWrite", "", "2", None),                     # ignored by the rules
              ("text", "hello"), ("tool", "Bash", "pytest", "3", "testing"),
              ("tool", "Bash", "ls", "4", "researching"), ("user", "more"),
              ("tool", "Bash", "make", "5", "running")]
        self.assertEqual(g.trail(tx), ["editing", "talking", "testing", "researching", "running"])
        self.assertEqual(g.trail(tx, 2), ["researching", "running"])   # newest last
        self.assertEqual(g.trail([]), [])
        self.assertEqual(g.trail(g.parse_events([rec("assistant", [
            {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "sed -i s/a/b/ f"}},
            {"type": "tool_use", "id": "b", "name": "Grep", "input": {}}]).encode()])),
            ["editing", "researching"])

    def test_glyphs_colors_and_alignment(self):
        s = g.trail_str(["editing", "talking"])
        self.assertEqual(g.strip_ansi(s), "        ✎ ✉")
        self.assertEqual(g.dwidth(s), 2 * g.TRAIL_LEN - 1)
        self.assertIn("\x1b[38;5;221m✎", s)
        self.assertIn("\x1b[38;5;252m✉", s)
        self.assertEqual(g.dwidth(g.trail_str([])), 2 * g.TRAIL_LEN - 1)
        self.assertEqual(g.strip_ansi(g.trail_str(["running"] * 9)), "▸ ▸ ▸ ▸ ▸ ▸")

    def test_one_color_table(self):
        cols = [v[2] for v in g.ACTIVITY_STYLE.values()]
        self.assertEqual(len(set(cols)), 5)
        self.assertFalse({214, 51, 203} & set(cols))              # busy, selection, error
        for act, (glyph, word, col) in g.ACTIVITY_STYLE.items():
            self.assertEqual(g.tag(act), f"\x1b[38;5;{col}m[{word}]{g.RESET} ")   # grid header tags
            self.assertIn(f"\x1b[38;5;{col}m{glyph} {word}", g.legend())


def CT(tid, project, status="idle", kind="main", parent=None, label=None, prompt="the start", tx=None,
       mtime=0, parent_label=""):
    return g.Tile(tid, kind, tid, status, "%0", parent=parent, project=project, label=label or tid,
                  prompt=prompt, tx=tx or [("tool", "Edit", "", "1", "editing"), ("text", "hi")],
                  mtime=mtime, model="opus" if kind == "sub" else "", parent_label=parent_label)


class Cards(unittest.TestCase):
    def tiles(self):
        return [CT("s:p1", "Pine", mtime=50, label="strat best/worst"),
                CT("s:p2", "Pine", mtime=10, label="NQ seconds"),
                CT("s:t1", "Tea", status="busy", mtime=5, label="good job transcript",
                   prompt="Continue @plan\nmore"),
                CT("a:1", "Tea", status="busy", kind="sub", parent="s:t1", label="D1 island physics"),
                CT("a:2", "Tea", kind="sub", parent="s:t1", label="D2 review"),
                CT("s:b", "blob", mtime=99, label="Codebase overview", prompt=None)]

    def plain(self, lines):
        return [g.strip_ansi(l) for l in lines]

    def test_card_order(self):
        t = self.tiles()
        self.assertEqual([p for p, _ in g.build_cards(t)], ["Tea", "blob", "Pine"])   # busy, then recent

    def test_rows_and_widths(self):
        t = self.tiles()
        for W, H in ((200, 40), (120, 30), (80, 24), (60, 10), (30, 8)):
            lines, pos = g.cards_view(t, W, H, 0)
            self.assertEqual(len(lines), H)
            for l in lines:
                self.assertEqual(g.dwidth(l), W, (W, H))
            self.assertEqual(sorted(p[0] for p in pos), list(range(len(t))))
        p = self.plain(g.cards_view(t, 120, 30, 2)[0])
        self.assertTrue(p[0].startswith("╭─ Tea ─"))
        row = next(l for l in p if "good job transcript" in l)
        self.assertIn("● good job transcript", row)
        self.assertIn("✎ ✉", row)
        self.assertIn("Continue @plan", row)
        self.assertNotIn("more", row)                             # first prompt line only
        self.assertTrue(any("├─ D1 island physics  opus" in l for l in p))
        self.assertTrue(any("└─ D2 review  opus" in l for l in p))
        self.assertTrue(any("○ Codebase overview" in l for l in p))
        self.assertIn("edit", p[-1])                              # legend when there is room
        sel = g.cards_view(t, 120, 30, 2)[0]
        self.assertTrue(any(l.startswith("\x1b[38;5;244m│\x1b[0m\x1b[7m") for l in sel))   # reverse video

    def test_trails_align(self):
        p = self.plain(g.cards_view(self.tiles(), 120, 30, 0)[0])
        cols = {l.index("✎ ✉") for l in p if "✎ ✉" in l}
        self.assertEqual(len(cols), 1)

    def test_columns_and_masonry(self):
        self.assertEqual(g.card_columns(3, 200)[0], 2)
        self.assertEqual(g.card_columns(3, 120)[0], 1)
        self.assertEqual(g.card_columns(1, 300)[0], 1)
        _, pos = g.cards_view(self.tiles(), 200, 40, 0)
        cols = {}
        for i, c, y in pos:
            cols.setdefault(c, []).append(y)
        self.assertEqual(sorted(cols), [0, 1])
        # Tea (4 rows) in column 0; blob goes to column 1, Pine under blob (shorter column)
        self.assertEqual(len(cols[0]), 3)
        self.assertEqual(len(cols[1]), 3)

    def test_scroll_keeps_selection_visible(self):
        many = [CT(f"s:{i}", f"P{i}", label=f"agent number {i}") for i in range(30)]
        for sel in (0, 15, 29):
            lines, pos = g.cards_view(many, 80, 12, sel)
            self.assertEqual(len(lines), 12)
            self.assertTrue(any("\x1b[7m" in l and f"agent number {sel} " in g.strip_ansi(l) for l in lines), sel)

    def test_navigation(self):
        t = self.tiles()
        _, pos = g.cards_view(t, 200, 40, 0)
        order = [p[0] for p in pos]
        self.assertEqual(g.card_move(pos, order[0], "down"), order[1])
        self.assertEqual(g.card_move(pos, order[0], "up"), order[0])
        self.assertEqual(g.card_move(pos, order[-1], "down"), order[-1])
        left_top = order[0]
        right = g.card_move(pos, left_top, "right")
        self.assertEqual([p[1] for p in pos if p[0] == right], [1])
        self.assertEqual(g.card_move(pos, right, "left"), left_top)
        self.assertEqual(g.card_move(pos, left_top, "left"), left_top)

    def test_orphan_and_footer(self):
        t = self.tiles()
        orphan = CT("a:9", "Tea", kind="sub", parent="s:gone", label="lonely helper", parent_label="good job")
        p = self.plain(g.cards_view([orphan], 100, 10, 0)[0])
        self.assertTrue(any("↳ lonely helper  opus of good job" in l for l in p))
        foot = g.hidden_footer([t[0], t[1], t[5], CT("s:x", "X", status="shell", label="sh")])
        self.assertEqual(foot, "idle · strat best/worst · NQ seconds · Codebase overview   shell · sh")
        lines, _ = g.cards_view(t[2:4], 80, 12, 0, footer=foot)
        self.assertIn("idle · strat best/worst", g.strip_ansi(lines[-2]))
        self.assertEqual(g.dwidth(lines[-2]), 80)

    def test_app_tree(self):
        app = g.App(FakeSource(self.tiles()), NO_TMUX, None)
        app.refresh()
        app.frame(120, 30)
        app.key("right")                                          # grid selection
        sel = app.sel_id
        app.key("tree")
        self.assertEqual((app.view, app.sel_id), ("tree", sel))
        fr = app.frame(120, 30)
        self.assertTrue(all(g.dwidth(r) == 120 for r in fr))
        self.assertIn("t grid", g.strip_ansi(fr[-1]))
        app.key("up")                                             # s:p2 is the last row: up moves
        self.assertEqual(app.sel_id, "s:p1")
        app.set_filter(app.find_filter("Working"))
        fr = [g.strip_ansi(r) for r in app.frame(120, 30)]
        self.assertTrue(any(r.startswith("idle · strat best/worst · NQ seconds") for r in fr))
        app.set_filter({"name": "None", "match": {"kind": "x"}})
        self.assertIn("no agents match None", "".join(g.strip_ansi(r) for r in app.frame(80, 10)))
        app.key("tree")
        self.assertEqual(app.view, "grid")
        self.assertEqual(g.parse_keys(b"t"), (["tree"], b""))

    def test_idle_filter(self):
        f = g.builtin_filters([])
        idle = next(x for x in f if x["name"] == "Idle")
        self.assertEqual(idle["match"], {"status": "!busy"})
        self.assertNotIn("Waiting", [x["name"] for x in f])


class FakeProc:
    """A fake /proc: write(pid, ppid, jiffies, start, cwd) and machine(busy, idle)."""

    def __init__(self, d):
        self.d = d

    def write(self, pid, ppid, jif=0, start=1, cwd=None, state="S", pgrp=0, tpgid=0):
        pd = os.path.join(self.d, str(pid))
        os.makedirs(pd, exist_ok=True)
        with open(os.path.join(pd, "stat"), "w") as f:
            f.write(f"{pid} (a (weird) name) {state} {ppid} {pgrp} 0 0 {tpgid} " + " ".join(["0"] * 5)
                    + f" {jif} 0 0 0 0 0 1 0 {start} 0 0\n")
        if cwd:
            link = os.path.join(pd, "cwd")
            if os.path.lexists(link):
                os.remove(link)
            os.symlink(cwd, link)

    def machine(self, busy, idle):
        with open(os.path.join(self.d, "stat"), "w") as f:
            f.write(f"cpu  {busy} 0 0 {idle} 0 0 0 0 0 0\ncpu0 1 2 3 4\n")


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class Cpu(unittest.TestCase):
    def test_delta_math_and_reuse(self):
        with tempfile.TemporaryDirectory() as d:
            fp, clk = FakeProc(d), Clock()
            fp.machine(100, 900)
            fp.write(10, 1, 1000); fp.write(11, 10, 50); fp.write(12, 10, 7, start=5)
            ps = g.ProcSampler(root=d, clk=100, clock=clk)
            ps.sample()
            self.assertIsNone(ps.pct({10}))                       # one sample: no rate yet
            clk.t += 2.0
            fp.machine(400, 1500)                                 # +300 busy of +900 -> 33%
            fp.write(10, 1, 1100); fp.write(11, 10, 350)          # +100 and +300 jiffies in 2 s
            fp.write(12, 10, 999, start=6)                        # pid reused: not counted
            ps.sample()
            self.assertAlmostEqual(ps.pct({10}), 50.0)            # 100 / (2 * 100) -> 50 % of a core
            self.assertAlmostEqual(ps.pct({10, 11}), 200.0)       # over 100 %: more than one core
            self.assertAlmostEqual(ps.pct({12}), 0.0)
            self.assertAlmostEqual(ps.total, 100 * 300 / 900)
            self.assertEqual(ps.tree(10), {10, 11, 12})
            self.assertEqual(list(ps.hist), [ps.total])

    def test_attribution(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as wt:
            fp, clk = FakeProc(d), Clock()
            fp.machine(0, 0)
            procs = [(10, 1, "/home"), (11, 10, wt + "/sub"), (13, 11, "/tmp"), (12, 10, "/elsewhere"),
                     (20, 1, "/x")]
            for pid, ppid, cwd in procs:
                fp.write(pid, ppid, 0, cwd=cwd)
            gpu = g.GpuSampler(cmd="/nonexistent")
            gpu.data = {"util": 10, "used": 100, "total": 6144, "procs": {13: (40.0, 512.0), 12: (5.0, 0.0)}}
            m = g.Metrics(g.ProcSampler(root=d, clk=100, clock=clk), gpu)
            main = g.Tile("s:m", "main", "m", "busy", "%0", pid=10)
            wsub = g.Tile("a:w", "sub", "w", "busy", "%0", parent="s:m", worktree=wt)
            sub = g.Tile("a:s", "sub", "s", "busy", "%0", parent="s:m")
            m.update([main, wsub, sub])
            clk.t += 1.0
            for pid, ppid, cwd in procs:
                fp.write(pid, ppid, {10: 10, 11: 20, 13: 30, 12: 40, 20: 99}[pid], cwd=cwd)
            m.update([main, wsub, sub])
            self.assertAlmostEqual(main.cpu, 50.0)                # 10 + 40: itself and pid 12
            self.assertAlmostEqual(wsub.cpu, 50.0)                # 11 + 13: cwd inside its worktree
            self.assertIsNone(sub.cpu)                            # inside the parent: not separable
            self.assertEqual(wsub.gpu, (40.0, 512.0))
            self.assertEqual(main.gpu, (5.0, 0.0))
            self.assertIsNone(sub.gpu)
            gpu.data = None
            m.update([main])
            self.assertIsNone(main.gpu)


class Gpu(unittest.TestCase):
    def test_parsers(self):
        self.assertEqual(g.parse_gpu("21, 63, 6144\n"), (21.0, 63.0, 6144.0))
        self.assertIsNone(g.parse_gpu(""))
        self.assertIsNone(g.parse_gpu("NVIDIA-SMI has failed\n[N/A], x"))
        self.assertEqual(g.parse_apps("123, 512\n123, 100\ngarbage\n456, [N/A]\n"), {123: 612.0})
        pmon = ("# gpu         pid   type     sm    mem    enc    dec    command\n"
                "# Idx           #    C/G      %      %      %      %    name\n"
                "    0       5454     G      -      -      -      -    Xorg\n"
                "    0        777     C     31      9      -      -    python3\n"
                "    0          -     -      -      -      -      -    -\n")
        self.assertEqual(g.parse_pmon(pmon), {5454: 0.0, 777: 31.0})
        self.assertEqual(g.parse_pmon("junk\n"), {})

    def test_missing_nvidia_smi(self):
        gs = g.GpuSampler(cmd="/nonexistent/nvidia-smi")
        gs.poll()
        self.assertTrue(gs.dead)
        self.assertIsNone(gs.data)

    def test_failing_nvidia_smi(self):
        gs = g.GpuSampler(cmd="false")
        gs.poll()
        self.assertFalse(gs.dead)
        self.assertIsNone(gs.data)


class GpuAdoptDetached(unittest.TestCase):
    """A GPU process an agent started detached (reparented to init) still counts on its card."""

    def run_case(self, env, pid=30, unreadable=False):
        with tempfile.TemporaryDirectory() as d:
            fp, clk = FakeProc(d), Clock()
            fp.machine(0, 0)
            fp.write(10, 1); fp.write(11, 10); fp.write(20, 1); fp.write(pid, 1)
            fp.write(31, pid)                                 # child of the detached process
            if not unreadable:
                with open(os.path.join(d, str(pid), "environ"), "wb") as f:
                    f.write(b"\0".join(f"{k}={v}".encode() for k, v in env.items()) + b"\0")
            gpu = g.GpuSampler(cmd="/nonexistent")
            gpu.data = {"util": 10, "used": 100, "total": 6144,
                        "procs": {11: (3.0, 10.0), pid: (0.0, 134.0), 31: (7.0, 20.0)}}
            m = g.Metrics(g.ProcSampler(root=d, clk=100, clock=clk), gpu)
            main = g.Tile("s:m", "main", "m", "busy", "%0", pid=10, sid="SESS")
            other = g.Tile("s:o", "main", "o", "busy", "%1", pid=20, sid="OTHER")
            m.update([main, other])
            return main, other

    def test_claude_pid(self):
        main, other = self.run_case({"HOME": "/h", "CLAUDE_PID": "10"})
        self.assertEqual(main.gpu, (10.0, 164.0))             # 11 + detached 30 and its child 31
        self.assertEqual(other.gpu, (0.0, 0.0))

    def test_session_id_fallback(self):
        main, other = self.run_case({"CLAUDE_PID": "999", "CLAUDE_CODE_SESSION_ID": "SESS"})
        self.assertEqual(main.gpu, (10.0, 164.0))
        self.assertEqual(other.gpu, (0.0, 0.0))

    def test_no_match(self):
        main, other = self.run_case({"CLAUDE_PID": "999", "CLAUDE_CODE_SESSION_ID": "ZZZ"})
        self.assertEqual(main.gpu, (3.0, 10.0))
        self.assertEqual(other.gpu, (0.0, 0.0))

    def test_unreadable_environ(self):
        main, other = self.run_case({}, unreadable=True)
        self.assertEqual(main.gpu, (3.0, 10.0))

    def test_environ_cache_follows_start_time(self):
        with tempfile.TemporaryDirectory() as d:
            fp = FakeProc(d)

            def put(val, start):
                fp.write(30, 1, start=start)
                with open(os.path.join(d, "30", "environ"), "wb") as f:
                    f.write(b"CLAUDE_PID=" + val + b"\0")
            put(b"10", 5)
            ps = g.ProcSampler(root=d, clk=100)
            ps.sample()
            self.assertEqual(ps.environ(30), {"CLAUDE_PID": "10"})
            put(b"20", 5)
            ps.sample()
            self.assertEqual(ps.environ(30), {"CLAUDE_PID": "10"})   # same process: cached
            put(b"20", 6)
            ps.sample()
            self.assertEqual(ps.environ(30), {"CLAUDE_PID": "20"})   # pid reused: read again
            self.assertEqual(ps.environ(999), {})

class SubGpuAttribution(unittest.TestCase):
    """A subagent has no process of its own: the shell of its Bash call (a child of the claude pid
    whose cmdline carries the command) is matched with its transcript, and its subtree is its."""

    def shell(self, d, pid, cmd):
        quoted = cmd.replace("'", "'\"'\"'")
        with open(os.path.join(d, str(pid), "cmdline"), "wb") as f:
            f.write(("/bin/bash\0-c\0source /s.sh 2>/dev/null || true && \\builtin shopt -u extglob && eval '"
                     + quoted + "' && pwd -P >| /tmp/claude-cwd\0").encode())

    def shell_env(self, d, pid, cmd):
        """The other wrapper form: cmdline is just an eval of $__CLAUDE_CC_COMMAND_TEXT."""
        with open(os.path.join(d, str(pid), "cmdline"), "wb") as f:
            f.write(b'/bin/bash\0-c\0\\eval "\\builtin unset -v __CLAUDE_CC_COMMAND_TEXT; ${__CLAUDE_CC_COMMAND_TEXT?}"\0')
        with open(os.path.join(d, str(pid), "environ"), "wb") as f:
            f.write(b"A=1\0__CLAUDE_CC_COMMAND_TEXT=source /s.sh && eval '" + cmd.encode()
                    + b"' && pwd -P >| /tmp/c\0B=2\0")

    def tiles(self, sub_cmds=("gpu-cli  embed\n--big",), main_cmds=("ls",), other_cmds=()):
        bash = lambda cmds: [("tool", "Bash", " ".join(c.split()), f"t{i}", "running") for i, c in enumerate(cmds)]
        main = g.Tile("s:m", "main", "m", "busy", "%0", pid=10, tx=bash(main_cmds))
        sub = g.Tile("a:s", "sub", "s", "busy", "%0", parent="s:m", events=bash(sub_cmds))
        other = g.Tile("a:o", "sub", "o", "busy", "%0", parent="s:m", events=bash(other_cmds))
        return main, sub, other

    def rig(self, d):
        fp, clk = FakeProc(d), Clock()
        fp.machine(0, 0)
        fp.write(10, 1)
        fp.write(11, 10); self.shell(d, 11, "gpu-cli  embed\n--big")   # subagent's command
        fp.write(21, 11)                                              # its GPU process
        fp.write(12, 10); self.shell(d, 12, "ls")                     # the main's own command
        fp.write(22, 12)
        fp.write(13, 10); self.shell(d, 13, "mystery")                # in no transcript
        fp.write(23, 13)
        gpu = g.GpuSampler(cmd="/nonexistent")
        gpu.data = {"util": 10, "used": 100, "total": 6144,
                    "procs": {21: (30.0, 134.0), 22: (5.0, 1.0), 23: (2.0, 3.0)}}
        return fp, g.Metrics(g.ProcSampler(root=d, clk=100, clock=clk), gpu)

    def test_sub_command_lands_on_sub(self):
        with tempfile.TemporaryDirectory() as d:
            fp, m = self.rig(d)
            main, sub, other = self.tiles()
            m.update([main, sub, other])
            self.assertEqual(sub.gpu, (30.0, 134.0))
            self.assertEqual(main.gpu, (7.0, 4.0))                # its own ls (22) and the unknown (23)
            self.assertIsNone(other.gpu)                          # nothing attributed: stays "·"
            self.assertIsNone(other.cpu)

    def test_environ_wrapper_form(self):
        with tempfile.TemporaryDirectory() as d:
            fp, m = self.rig(d)
            self.shell_env(d, 11, "gpu-cli  embed\n--big")
            main, sub, other = self.tiles()
            m.update([main, sub, other])
            self.assertEqual(sub.gpu, (30.0, 134.0))

    def test_command_in_both_transcripts_stays_on_main(self):
        with tempfile.TemporaryDirectory() as d:
            fp, m = self.rig(d)
            main, sub, other = self.tiles(main_cmds=("ls", "gpu-cli embed --big"))
            m.update([main, sub, other])
            self.assertIsNone(sub.gpu)
            self.assertEqual(main.gpu, (37.0, 138.0))
            main, sub, other = self.tiles(other_cmds=("gpu-cli embed --big",))   # two subagents ran it
            m.update([main, sub, other])
            self.assertIsNone(sub.gpu)
            self.assertIsNone(other.gpu)

    def test_quotes_and_sticky_owner_after_detach(self):
        with tempfile.TemporaryDirectory() as d:
            fp, m = self.rig(d)
            cmd = "echo 'hi' && nohup srv &"
            self.shell(d, 11, cmd)
            main, sub, other = self.tiles(sub_cmds=(cmd,))
            m.update([main, sub, other])
            self.assertEqual(sub.gpu, (30.0, 134.0))
            fp.write(21, 1)                                       # detached: reparented to init
            with open(os.path.join(d, "21", "environ"), "wb") as f:
                f.write(b"CLAUDE_PID=10\0")
            fp.write(11, 1)                                       # the shell is gone from the tree
            m.update([main, sub, other])
            self.assertEqual(sub.gpu, (30.0, 134.0))              # still the subagent's
            self.assertEqual(main.gpu, (7.0, 4.0))

    def test_worktree_rule_kept(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as wt:
            fp, m = self.rig(d)
            fp.write(23, 13, cwd=wt + "/x")
            main, sub, other = self.tiles()
            other.worktree = wt
            m.update([main, sub, other])
            self.assertEqual(other.gpu, (2.0, 3.0))
            self.assertEqual(sub.gpu, (30.0, 134.0))
            self.assertEqual(main.gpu, (5.0, 1.0))


class Context(unittest.TestCase):
    def test_usage(self):
        self.assertEqual(g.usage_tokens({"usage": {"input_tokens": 2, "cache_read_input_tokens": 100,
                                                    "cache_creation_input_tokens": 30, "output_tokens": 999}}), 132)
        self.assertIsNone(g.usage_tokens({"usage": "x"}))
        self.assertIsNone(g.usage_tokens({}))
        self.assertIsNone(g.usage_tokens({"usage": {"input_tokens": 0}}))

    def test_last_assistant_usage_from_transcript(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.jsonl")
            write(p, "\n".join([
                json.dumps({"type": "assistant", "message": {"model": "claude-opus-5-5", "content": [],
                            "usage": {"input_tokens": 5, "cache_read_input_tokens": 1000}}}),
                json.dumps({"type": "assistant", "message": {"model": "claude-haiku-5-5", "content": [],
                            "usage": {"input_tokens": 7, "cache_creation_input_tokens": 3}}}),
                json.dumps({"type": "assistant", "message": {"model": "<synthetic>", "content": [],
                            "usage": {"input_tokens": 1}}}),
                json.dumps({"type": "user", "message": {"content": "hi"}})]) + "\n")
            self.assertEqual(g.transcript_ctx(p), (10, "claude-haiku-5-5"))

    def test_window(self):
        self.assertEqual(g.context_window("claude-opus-5-5"), 1_000_000)
        self.assertEqual(g.context_window("claude-haiku-5-5"), 200_000)
        self.assertEqual(g.context_window(""), g.CONTEXT_DEFAULT)
        with tempfile.TemporaryDirectory() as d:
            write(os.path.join(d, "hud", "cache", "stdin.S1.json"),
                  {"context_window": {"context_window_size": 200000}})
            src = g.Source(d, NO_TMUX)
            self.assertEqual(src.hud_window("S1"), 200000)
            self.assertIsNone(src.hud_window("S2"))
            self.assertIsNone(src.hud_window(None))

    def test_human(self):
        self.assertEqual([g.human(n) for n in (999, 12_345, 612_000, 1_000_000, 1_840_000)],
                         ["999", "12k", "612k", "1M", "1.84M"])


def MT(cpu=None, gpu=None, ctx=None, ctx_max=1_000_000):
    t = g.Tile("s:x", "main", "x", "busy", "%0", ctx=ctx, ctx_max=ctx_max, label="agent x", project="P")
    t.cpu, t.gpu = cpu, gpu
    return t


class Gauges(unittest.TestCase):
    def test_bars_and_colors(self):
        self.assertEqual(g.bar(0), "▁")
        self.assertEqual(g.bar(1), "█")
        self.assertEqual(g.bar(5), "█")
        self.assertEqual(g.bar(-1), "▁")
        self.assertEqual(g.bar(0.5), "▅")
        self.assertEqual(g.load_color(49.9), "\x1b[38;5;108m")    # soft ramp
        self.assertEqual(g.load_color(50), "\x1b[38;5;179m")
        self.assertEqual(g.load_color(79), "\x1b[38;5;179m")
        self.assertEqual(g.load_color(80), "\x1b[38;5;167m")
        self.assertEqual(g.load_color(230), "\x1b[38;5;167m")
        load = {c for _, c in g.LOAD_COLORS}
        self.assertFalse(load & {v[2] for v in g.ACTIVITY_STYLE.values()})
        self.assertEqual(g.strip_ansi(g.spark([0, 50, 100])), "▁▅█")

    def test_agent_bars(self):
        self.assertEqual(g.strip_ansi(g.agent_bars(MT())), "· ─ ·")
        b = g.agent_bars(MT(cpu=230, gpu=(10, 0), ctx=500_000))
        self.assertEqual(g.strip_ansi(b), "█ ▁ ▅")
        self.assertIn("\x1b[38;5;167m█", b)                      # 230 % of a core: red, full bar
        self.assertEqual(g.dwidth(b), 5)

    def test_meter(self):
        self.assertEqual(g.strip_ansi(g.meter(41)), "▰▰▱▱▱")
        self.assertEqual(g.strip_ansi(g.meter(0)), "▱▱▱▱▱")
        self.assertEqual(g.strip_ansi(g.meter(100)), "▰▰▰▰▰")

    def test_border_degrades(self):
        t = MT(cpu=41, gpu=None, ctx=132_000)
        full = g.strip_ansi(g.tile_gauges(t, 200))
        self.assertEqual(full, "cpu ▰▰▱▱▱ 41% ── gpu ─ ── ctx ▰▱▱▱▱ 132k/1M")
        self.assertEqual(g.strip_ansi(g.tile_gauges(t, 31)), "cpu 41% ── gpu ─ ── ctx 132k/1M")
        self.assertEqual(g.strip_ansi(g.tile_gauges(t, 30)), "cpu 41% gpu ─ ctx 132k")
        self.assertEqual(g.strip_ansi(g.tile_gauges(t, 22)), "cpu 41% gpu ─ ctx 132k")
        self.assertEqual(g.strip_ansi(g.tile_gauges(t, 20)), "41% ─ 132k")
        self.assertEqual(g.tile_gauges(t, 9), "")
        for w in (3, 6, 12, 20, 30, 40, 60):
            lines = g.box("title", ["x"], w, 4, "busy", False, functools.partial(g.tile_gauges, t))
            self.assertTrue(all(g.dwidth(l) == w for l in lines), w)
            self.assertTrue(lines[-1].endswith(g.RESET))

    def test_strip_and_detail(self):
        with tempfile.TemporaryDirectory() as d:
            fp, clk = FakeProc(d), Clock()
            fp.machine(0, 100)
            ps = g.ProcSampler(root=d, clk=100, clock=clk)
            ps.sample(); clk.t += 1; fp.machine(38, 162); ps.sample()
            gs = g.GpuSampler(cmd="/nonexistent")
            strip = g.strip_ansi(g.machine_strip(ps, gs, [MT(ctx=600_000), MT(ctx=12_000)], 100))
            self.assertTrue(strip.startswith("── CPU ▄ 38% ── GPU ─ ── 2 agents · ctx 612k ──"), strip)
            self.assertTrue(strip.endswith("─"))
            gs.data = {"util": 20, "used": 102, "total": 6144, "procs": {}}
            gs.hist.extend([10, 20])
            strip = g.strip_ansi(g.machine_strip(ps, gs, [], 100))
            self.assertIn("GPU ▁▂ 20% 0.1/6 GB", strip)
            self.assertEqual(g.dwidth(g.machine_strip(ps, gs, [], 30)), 30)
        line = g.strip_ansi(g.detail_line(MT(cpu=83, gpu=(31, 1228.8), ctx=12_000), 80))
        self.assertTrue(line.startswith("── ▸ agent x ── cpu 83% ── gpu 31% 1.2 GB ── ctx 12k/1M ──"), line)
        self.assertEqual(g.dwidth(line), 80)
        self.assertTrue(g.strip_ansi(g.detail_line(MT(), 60)).startswith("── ▸ agent x ── cpu · ── gpu ─ ── ctx · ─"))

    def test_frames_with_metrics(self):
        with tempfile.TemporaryDirectory() as d:
            fp, clk = FakeProc(d), Clock()
            fp.machine(0, 100)
            tiles = [CT("s:a", "Tea", status="busy", label="good job"), CT("a:1", "Tea", kind="sub", parent="s:a"),
                     CT("s:b", "Pine", label="strat")]
            tiles[0].pid = os.getpid()
            m = g.Metrics(g.ProcSampler(root=d, clk=100, clock=clk), g.GpuSampler(cmd="/nonexistent"))
            for view in ("grid", "tree"):
                app = g.App(FakeSource(tiles), NO_TMUX, None, view, m)
                app.refresh()
                for W, H in ((200, 50), (120, 30), (80, 24), (40, 8), (20, 5)):
                    fr = app.frame(W, H)
                    self.assertEqual(len(fr), H, (view, W, H))
                    self.assertTrue(all(g.dwidth(r) == W for r in fr), (view, W, H))
                fr = [g.strip_ansi(r) for r in app.frame(120, 30)]
                self.assertTrue(fr[0].startswith("── CPU "), view)
                self.assertTrue(fr[-1].startswith("── " + view + " ── All ── "), fr[-1])
                if view == "tree":
                    self.assertTrue(fr[-2].startswith("── ▸ "))
                else:
                    self.assertTrue(any("ctx" in r and "└" in r or "┗" in r for r in fr))


def tu(name, **inp):
    return json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "x", "name": name, "input": inp}]}})


def git(root, *args):
    import subprocess
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
                   + list(args), check=True, capture_output=True)


class FilesScan(unittest.TestCase):
    def lines(self):
        return [
            tu("Edit", file_path="/r/a.py", old_string="x\ny\nz", new_string="x\nY\nz\nw"),
            tu("MultiEdit", file_path="/r/a.py", edits=[{"old_string": "a", "new_string": "b"},
                                                        {"old_string": "", "new_string": "1\n2"}, 5]),
            tu("Write", file_path="rel/new.txt", content="1\n2\n3\n"),
            tu("NotebookEdit", notebook_path="/r/n.ipynb", new_source="print(1)"),
            tu("Read", file_path="/r/b.py"), tu("NotebookRead", notebook_path="/r/c.ipynb"),
            tu("Read", file_path="/r/a.py"),
            tu("Bash", command="sed -i s/a/b/ /r/z.py"),
            tu("Edit", file_path=5), tu("Edit"), "{broken", "null", json.dumps([1]),
            json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Edit",
                                                                       "input": "nope"}]}}),
            json.dumps({"type": "file-history-snapshot", "snapshot": {"trackedFileBackups": {
                "/r/a.py": {"backupFileName": "aa@v2", "version": 2},
                "rel/new.txt": {"backupFileName": None, "version": 1, "realParentDir": "/base/rel"},
                "bad": "x"}}}),
            json.dumps({"type": "file-history-delta", "trackingPath": "/r/a.py",
                        "backup": {"backupFileName": "bb@v1", "version": 1}}),
            json.dumps({"type": "file-history-delta", "trackingPath": "/r/a.py",
                        "backup": {"backupFileName": "cc@v3", "version": 3}}),
        ]

    def test_records(self):
        sc = g.TranscriptFiles()
        for l in self.lines():
            try:
                sc.record(json.loads(l))
            except ValueError:
                pass
        self.assertEqual(sc.edits, {"/r/a.py": 2, "rel/new.txt": 1, "/r/n.ipynb": 1})
        self.assertEqual(sc.delta["/r/a.py"], [2 + 1 + 2, 1 + 1])   # Edit +Y +w -y; MultiEdit +b -a, +1 +2
        self.assertEqual(sc.delta["rel/new.txt"], [3, 0])
        self.assertEqual(sc.delta["/r/n.ipynb"], [1, 0])
        self.assertEqual(list(sc.reads), ["/r/b.py", "/r/c.ipynb", "/r/a.py"])
        self.assertEqual(sc.backups["/r/a.py"], (1, "bb@v1"))          # earliest version wins
        self.assertEqual(sc.backups["/base/rel/new.txt"], (1, None))   # relative key + realParentDir

    def test_incremental_offsets(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.jsonl")
            with open(p, "w") as f:
                f.write(tu("Edit", file_path="/a", old_string="1", new_string="2") + "\n")
                f.write(tu("Read", file_path="/b")[:20])               # partial last line
            sc = g.TranscriptFiles().feed(p)
            self.assertEqual(sc.edits, {"/a": 1})
            off = sc.offset
            self.assertEqual(off, len(tu("Edit", file_path="/a", old_string="1", new_string="2")) + 1)
            with open(p, "a") as f:
                f.write(tu("Read", file_path="/b")[20:] + "\n")
            sc.feed(p)
            self.assertEqual(list(sc.reads), ["/b"])
            sc.feed(p)                                                # nothing new: no double count
            self.assertEqual(sc.edits, {"/a": 1})
            with open(p, "w") as f:                                   # truncated: start over
                f.write(tu("Write", file_path="/c", content="x") + "\n")
            sc.feed(p)
            self.assertEqual(sc.edits, {"/c": 1})

    def test_line_delta(self):
        self.assertEqual(g.line_delta("a\nb\nc", "a\nB\nc\nd"), (2, 1))
        self.assertEqual(g.line_delta(None, "x"), (1, 0))
        self.assertEqual(g.line_delta("x", ""), (0, 1))


class Git(unittest.TestCase):
    def test_numstat(self):
        self.assertEqual(g.parse_numstat("3\t1\ta.py\x0012\t0\tdir/b c.txt\x00-\t-\timg.png\x00"),
                         {"a.py": (3, 1), "dir/b c.txt": (12, 0), "img.png": (None, None)})
        self.assertEqual(g.parse_numstat(""), {})
        self.assertEqual(g.parse_numstat("garbage\x00x\ty\tz\x00"), {})

    def test_repo_states(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as out:
            root = os.path.realpath(d)
            git(root, "init", "-q")
            for name, text in (("mod.py", "a\nb\n"), ("clean.py", "x\n"), ("gone.py", "y\n"), ("bin.dat", "x")):
                write(os.path.join(root, name), text)
            write(os.path.join(root, ".gitignore"), "ign.txt\n")
            git(root, "add", "-A")
            git(root, "commit", "-q", "-m", "init")
            write(os.path.join(root, "mod.py"), "a\nB\nc\n")
            write(os.path.join(root, "new.py"), "1\n2\n3\n")
            write(os.path.join(root, "ign.txt"), "i\n")
            with open(os.path.join(root, "bin.dat"), "wb") as f:
                f.write(b"\x00\x01\x02")
            os.remove(os.path.join(root, "gone.py"))
            outside = os.path.join(out, "o.txt")
            write(outside, "o\n")
            gi = g.GitIndex()
            names = ["mod.py", "clean.py", "gone.py", "bin.dat", "new.py", "ign.txt", "never.py"]
            info = gi.info([os.path.join(root, n) for n in names] + [outside])
            st = {n: info[os.path.join(root, n)] for n in names}
            self.assertEqual(st["mod.py"], ("diff", 2, 1))
            self.assertEqual(st["clean.py"], ("committed", None, None))
            self.assertEqual(st["gone.py"], ("diff", 0, 1))
            self.assertEqual(st["bin.dat"], ("binary", None, None))
            self.assertEqual(st["new.py"], ("new", 3, 0))
            self.assertEqual(st["ign.txt"], ("ignored", None, None))
            self.assertEqual(st["never.py"], ("gone", None, None))
            self.assertEqual(info[outside], ("nogit", None, None))
            self.assertIn("+B", g.strip_ansi(gi.diff_text(os.path.join(root, "mod.py"), "diff")))
            newdiff = gi.diff_text(os.path.join(root, "new.py"), "new")
            self.assertIn("+++ b/new.py", newdiff)
            self.assertIn("+1\n+2\n+3\n", newdiff)
            self.assertNotIn("\x1b[", newdiff)               # plain: the user's pager colours it


def files_tile(d, cwd, kind="main", sid="S1"):
    return g.Tile("s:" + sid if kind == "main" else "a:x", kind, "t", "busy", "%0", label="agent",
                  project="proj", path=os.path.join(d, "t.jsonl"), cwd=cwd, sid=sid if kind == "main" else None)


class FilesModel(unittest.TestCase):
    def test_backup_diff_null_and_v1(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as work:
            claude = os.path.join(d, "claude")
            write(os.path.join(claude, "file-history", "S1", "aa@v1"), "1\n2\n3\n")
            write(os.path.join(work, "old.txt"), "1\nTWO\n3\n4\n")
            write(os.path.join(work, "new.txt"), "x\ny\n")
            write(os.path.join(d, "t.jsonl"), "\n".join([
                tu("Edit", file_path=os.path.join(work, "old.txt"), old_string="2", new_string="TWO"),
                tu("Write", file_path="new.txt", content="x\ny\n"),
                tu("Read", file_path="lib/r.py"),
                json.dumps({"type": "file-history-snapshot", "snapshot": {"trackedFileBackups": {
                    os.path.join(work, "old.txt"): {"backupFileName": "aa@v1", "version": 1},
                    os.path.join(work, "new.txt"): {"backupFileName": None, "version": 1}}}})]) + "\n")
            fi = g.FileIndex(claude)
            m = fi.model(files_tile(d, work))
            by = {os.path.basename(f["path"]): f for f in m["files"]}
            self.assertEqual(by["old.txt"]["agent"], (2, 1))          # v1 backup vs now: +TWO +4 -2
            self.assertEqual(by["new.txt"]["agent"], (2, 0))          # null backup: new file
            self.assertEqual(by["new.txt"]["path"], os.path.join(work, "new.txt"))   # relative -> cwd
            self.assertEqual(by["old.txt"]["state"], "nogit")
            self.assertEqual([r["path"] for r in m["reads"]], [os.path.join(work, "lib/r.py")])
            self.assertTrue(m["reads"][0]["missing"])
            txt = g.strip_ansi(fi.diff_text(files_tile(d, work), by["old.txt"]))
            self.assertIn("+TWO", txt)
            sub = fi.model(files_tile(d, work, kind="sub"))           # subagent: tool-input deltas
            self.assertEqual({os.path.basename(f["path"]): f["agent"] for f in sub["files"]},
                             {"old.txt": (1, 1), "new.txt": (2, 0)})


def F(rel, plus=None, minus=None, state="diff", edits=1, agent=None, missing=False):
    return {"path": "/r/" + rel, "rel": rel, "edits": edits, "state": state, "plus": plus, "minus": minus,
            "agent": agent, "missing": missing}


class FilesRender(unittest.TestCase):
    def model(self):
        return {"files": [F("aipanel/aipanel.py", 384, 40, edits=14, agent=(412, 52)),
                          F("aipanel/README.md", 61, 7, edits=5), F("aipanel/.gitignore", 2, 0, state="new"),
                          F("docs/notes.md", state="committed"), F("x/gone.py", state="gone", missing=True),
                          F("~/out.txt", state="nogit", agent=(5, 1))],
                "reads": [{"path": "/r/aic/hook.py", "rel": "aic/hook.py", "missing": False},
                          {"path": "/r/aic/watch.py", "rel": "aic/watch.py", "missing": False}], "root": "/r"}

    def tile(self):
        t = g.Tile("a:1", "sub", "t", "busy", "%0", parent="s:gone", project="HarnessTools",
                   label="Build live agentgrid TUI", model="opus", prompt="Build it\nmore",
                   tx=[("tool", "Edit", "", "1", "editing"), ("text", "done")], ctx=40_000, ctx_max=1_000_000)
        t.cpu, t.gpu = None, None
        return t

    def plain(self, lines):
        return [g.strip_ansi(l) for l in lines]

    def test_cards_grouping(self):
        cards = g.files_cards(self.model(), "tree", False)
        self.assertEqual([g.strip_ansi(c[0]) for c in cards], ["aipanel/", "docs/", "x/", "~/"])
        self.assertEqual([n for _, _, n in cards[0][1]], [".gitignore", "README.md", "aipanel.py"])
        cards = g.files_cards(self.model(), "tree", True)
        self.assertEqual(g.strip_ansi(cards[-1][0]), "⌕ aic/")
        self.assertEqual([k for k, _, _ in cards[-1][1]], [("r", "/r/aic/hook.py"), ("r", "/r/aic/watch.py")])
        flat = g.files_cards(self.model(), "flat", False)
        self.assertEqual(len(flat), 1)
        self.assertEqual(g.strip_ansi(flat[0][0]), "all files")
        self.assertEqual([n for _, _, n in flat[0][1]][:2], ["aipanel/aipanel.py", "aipanel/README.md"])

    def test_look_and_widths(self):
        for W, H in ((160, 30), (140, 30), (80, 24), (40, 8), (20, 4)):
            for mode in ("tree", "flat"):
                for reads in (False, True):
                    lines, pos = g.files_view(self.model(), W, H, None, mode, reads, self.tile())
                    self.assertEqual(len(lines), H)
                    self.assertTrue(all(g.dwidth(l) == W for l in lines), (W, H, mode, reads))
        lines, pos = g.files_view(self.model(), 160, 30, ("f", "/r/aipanel/aipanel.py"), "tree", False, self.tile())
        p = self.plain(lines)
        self.assertTrue(p[0].startswith("── files ── 6 modified · 2 read ── by directory ──"))   # header rule
        self.assertTrue(p[1].startswith("╭─ HarnessTools ─"))                 # the agent's own card on top
        self.assertIn("↳ Build live agentgrid TUI  opus", p[2])
        self.assertIn("Build it", p[2])
        self.assertTrue(any(l.startswith("╭─ aipanel/ ─") for l in p))
        row = next(l for l in p if "aipanel.py" in l)
        self.assertIn("✎ aipanel.py", row)
        self.assertIn("✎×14", row)
        self.assertIn("+384 −40", row)
        self.assertIn("agent +412 −52", row)
        self.assertIn("█", row)
        self.assertTrue(any("✎ ✎ ✎ ✎ ✎" in l and "README.md" in l for l in p))
        self.assertTrue(any("+ .gitignore" in l and "+2" in l for l in p))  # new file glyph
        self.assertTrue(any("committed" in l for l in p))
        self.assertTrue(any("gone.py" in l and "deleted" in l for l in p))
        self.assertTrue(any(l.startswith("read · hook.py · watch.py") and "not tracked" in l for l in p))
        self.assertIn("edit", p[-1])                                          # legend like the tree
        sel = next(l for l in lines if "aipanel.py" in g.strip_ansi(l))
        self.assertIn("\x1b[7m", sel)
        gone = next(l for l in lines if "gone.py" in g.strip_ansi(l))
        self.assertIn(g.GRAY, gone)
        self.assertEqual([p[0] for p in pos if p[0][0] == "r"], [])           # reads folded
        readme = next(l for l in lines if "README.md" in g.strip_ansi(l))   # not selected: colored
        self.assertIn("\x1b[38;5;114m+61", readme)
        self.assertIn("\x1b[38;5;203m−7", readme)
        lines, pos = g.files_view(self.model(), 160, 30, None, "tree", True, self.tile())
        self.assertTrue(any("╭─ ⌕ aic/" in g.strip_ansi(l) for l in lines))
        self.assertEqual(len([k for k, _, _ in pos if k[0] == "r"]), 2)
        empty = {"files": [], "reads": [], "root": None}
        self.assertTrue(any("no files touched yet" in l for l in self.plain(
            g.files_view(empty, 80, 20, None, "tree", False, self.tile())[0])))

    def test_scroll_keeps_selection(self):
        many = {"files": [F(f"d{i // 5}/f{i}.py", i, 1) for i in range(60)], "reads": [], "root": "/r"}
        for i in (0, 30, 59):
            lines, pos = g.files_view(many, 80, 14, ("f", f"/r/d{i // 5}/f{i}.py"), "tree", False, self.tile())
            self.assertTrue(any("\x1b[7m" in l and f"f{i}.py" in g.strip_ansi(l) for l in lines), i)

    def test_edit_trail(self):
        self.assertEqual(g.strip_ansi(g.edit_trail(2)), "        ✎ ✎")
        self.assertEqual(g.strip_ansi(g.edit_trail(14)).strip(), "✎×14")
        self.assertEqual(g.dwidth(g.edit_trail(3)), g.dwidth(g.edit_trail(99)))

    def test_stat_bar(self):
        self.assertEqual(g.strip_ansi(g.stat_bar(10, 0, 10, 16)), "█" * 16)
        self.assertEqual(g.dwidth(g.stat_bar(3, 1, 10, 16)), 7)
        self.assertEqual(g.stat_bar(0, 0, 10), "")
        self.assertEqual(g.strip_ansi(g.stat_bar(1, 0, 1000, 16)), "▏")    # tiny change still visible

    def test_tree_view_unchanged_by_refactor(self):
        t = [CT("s:a", "Tea", status="busy", label="good job"), CT("a:1", "Tea", kind="sub", parent="s:a")]
        lines, pos = g.cards_view(t, 120, 10, 0)
        p = self.plain(lines)
        self.assertTrue(p[0].startswith("╭─ Tea ─"))
        self.assertTrue(p[1].startswith("│ ● good job"))
        self.assertEqual([x[0] for x in pos], [0, 1])


class FilesKeys(unittest.TestCase):
    def test_open_close_toggle(self):
        with tempfile.TemporaryDirectory() as d:
            root = os.path.realpath(d)
            git(root, "init", "-q")
            write(os.path.join(root, "a.py"), "1\n")
            git(root, "add", "-A"); git(root, "commit", "-q", "-m", "i")
            write(os.path.join(root, "a.py"), "1\n2\n")
            write(os.path.join(root, "t.jsonl"), "\n".join([
                tu("Edit", file_path=os.path.join(root, "a.py"), old_string="1", new_string="1\n2"),
                tu("Read", file_path=os.path.join(root, "b.py"))]) + "\n")
            t = files_tile(root, root)
            other = g.Tile("s:o", "main", "o", "idle", "%1", label="other", project="p")
            app = g.App(FakeSource([other, t]), NO_TMUX, None)
            app.src.dir = os.path.join(root, "claude")
            app.refresh()
            app.frame(120, 30)
            app.key("right")
            self.assertEqual(app.sel_id, "s:S1")
            app.key("files")
            self.assertIsNotNone(app.files)
            fr = app.frame(120, 30)
            self.assertTrue(all(g.dwidth(r) == 120 for r in fr))
            fr = [g.strip_ansi(r) for r in fr]
            self.assertTrue(any("a.py" in r and "+1" in r for r in fr))
            self.assertIn("m back", fr[-1])
            self.assertEqual(app.files["sel"], ("f", os.path.join(root, "a.py")))
            app.key("tree"); self.assertEqual(app.files["mode"], "flat")
            app.key("reads"); self.assertTrue(app.files["reads"])
            app.frame(120, 30)
            app.key("down"); self.assertEqual(app.files["sel"], ("r", os.path.join(root, "b.py")))
            self.assertIsNone(app.key("enter"))                       # no diff for a read file
            app.key("up")
            res = app.key("enter")
            self.assertEqual(res[0], "pager")
            self.assertIn("+2", g.strip_ansi(res[1]))
            app.refresh()                                             # live: model refreshed, still open
            self.assertIsNotNone(app.files)
            self.assertIsNone(app.key("esc"))
            self.assertIsNone(app.files)
            self.assertEqual(app.sel_id, "s:S1")                      # selection unchanged
            app.key("files"); app.key("files"); self.assertIsNone(app.files)
            app.key("files"); app.key("quit"); self.assertIsNone(app.files)
            self.assertEqual(g.parse_keys(b"mr"), (["files", "reads"], b""))


NOW = 1_800_000_000.0


def usage_dir(d, plugin=None, huds=()):
    if plugin is not None:
        write(os.path.join(d, "plugins", "oh-my-claudecode", ".usage-cache-anthropic.json"), plugin)
    for k, (body, age) in enumerate(huds):
        p = os.path.join(d, "hud", "cache", f"stdin.S{k}.json")
        write(p, body)
        os.utime(p, (NOW - age, NOW - age))


def plugin_doc(pct=71, age=60, error=False, buckets=(("Fable", 45),), resets=NOW + 9 * 3600 + 120):
    return {"timestamp": (NOW - age) * 1000, "error": error,
            "data": {"weeklyPercent": pct, "weeklyResetsAt": datetime.datetime.fromtimestamp(
                resets, datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
                "scopedWeeklyBuckets": [{"id": b.lower(), "label": b, "percent": v} for b, v in buckets]}}


class UsageRead(unittest.TestCase):
    def usage(self, d):
        return g.Usage(d, clock=lambda: NOW).get()

    def test_plugin_cache(self):
        with tempfile.TemporaryDirectory() as d:
            usage_dir(d, plugin_doc())
            u = self.usage(d)
            self.assertEqual((u["pct"], u["buckets"], u["stale"]), (71.0, [("fable", 45)], False))
            seg = g.strip_ansi(g.week_segment(u, NOW))
            self.assertEqual(seg, "week ▰▰▰▰▰▰▱▱ 71% · fable 45% · resets 9h")

    def test_stale_and_error(self):
        with tempfile.TemporaryDirectory() as d:
            usage_dir(d, plugin_doc(age=2 * 3600))
            u = self.usage(d)
            self.assertTrue(u["stale"])
            self.assertEqual(g.strip_ansi(g.week_segment(u, NOW)), "week 71% · 2h old")
            self.assertTrue(g.week_segment(u, NOW).startswith(g.GRAY))     # dim
        with tempfile.TemporaryDirectory() as d:
            usage_dir(d, plugin_doc(error=True))
            self.assertTrue(self.usage(d)["stale"])

    def test_hud_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            usage_dir(d, "{broken", huds=[
                ({"rate_limits": {"seven_day": {"used_percentage": 50, "resets_at": NOW + 2 * 86400 + 4 * 3600}}}, 600),
                ({"rate_limits": {"seven_day": {"used_percentage": 66, "resets_at": NOW + 3600},
                                  "five_hour": {"used_percentage": 12}}}, 30),
                ({"rate_limits": None}, 5),                                   # newest but useless
                ({"model": {}}, 1)])
            u = self.usage(d)
            self.assertEqual((u["pct"], u["five"], u["stale"]), (66.0, 12.0, False))
            self.assertEqual(g.strip_ansi(g.week_segment(u, NOW)), "week ▰▰▰▰▰▱▱▱ 66% · 5h 12% · resets 1h")
            self.assertEqual(g.ago_short(2 * 86400 + 4 * 3600 + 59), "2d 4h")

    def test_missing_and_malformed(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(self.usage(d))
            usage_dir(d, {"data": {"weeklyPercent": "x"}}, huds=[("[1]", 1)])
            self.assertIsNone(self.usage(d))
            self.assertIsNone(g.week_segment(None, NOW))

    def test_reread_interval(self):
        with tempfile.TemporaryDirectory() as d:
            t = [NOW]
            u = g.Usage(d, clock=lambda: t[0])
            self.assertIsNone(u.get())
            usage_dir(d, plugin_doc())
            t[0] += 5
            self.assertIsNone(u.get())                                    # cached for USAGE_EVERY
            t[0] += g.USAGE_EVERY
            self.assertEqual(u.get()["pct"], 71.0)


class Bars(unittest.TestCase):
    def strip(self, W, usage=True):
        with tempfile.TemporaryDirectory() as d:
            fp, clk = FakeProc(d), Clock()
            fp.machine(0, 100)
            ps = g.ProcSampler(root=d, clk=100, clock=clk)
            ps.sample(); clk.t += 1; fp.machine(38, 162); ps.sample()
            ps.hist.clear(); ps.hist.extend([20, 40, 70, 38])
            gs = g.GpuSampler(cmd="/nonexistent")
            gs.data = {"util": 20, "used": 102, "total": 6144, "procs": {}}
            gs.hist.extend([10, 20])
            usage_dir(d, plugin_doc())
            u = g.Usage(d, clock=lambda: NOW) if usage else None
            return g.machine_strip(ps, gs, [MT(ctx=2_300_000)], W, u, now=NOW)

    def test_top_drop_order(self):
        full = g.strip_ansi(self.strip(200))
        self.assertTrue(full.startswith("── CPU ▂▄▆▄ 38% ── GPU ▁▂ 20% 0.1/6 GB ── 1 agent · ctx 2.3M ── "
                                        "week ▰▰▰▰▰▰▱▱ 71% · fable 45% · resets 9h ──"), full)
        seen = []
        for W in range(200, 20, -1):
            s = self.strip(W)
            self.assertEqual(g.dwidth(s), W)
            p = g.strip_ansi(s)
            seen.append(("fable" in p, "resets" in p, "GB" in p, "▂▄▆" in p, "week" in p, "agent" in p))
        # each thing disappears for good, in order: buckets, reset, GPU memory, sparklines, week, agents
        first_gone = [next((k for k, v in enumerate(seen) if not v[j]), 999) for j in range(6)]
        self.assertEqual(first_gone, sorted(first_gone))
        for j in range(6):
            self.assertTrue(all(not v[j] for v in seen[first_gone[j]:]), j)

    def test_rule_style(self):
        r = g.rule(["a", "b"], 20, "12:00")
        self.assertEqual(g.strip_ansi(r), "── a ── b ──── 12:00")
        self.assertEqual(g.dwidth(r), 20)
        self.assertTrue(r.startswith(g.RULE_C))
        self.assertNotIn("\x1b[48", r)                                    # no background
        self.assertIsNone(g.rule(["a" * 30], 20))
        self.assertEqual(g.dwidth(g.fit_rule([["x" * 50]], 10)), 10)

    def test_bottom_bar(self):
        app = g.App(FakeSource([CT("s:a", "Tea", status="busy")]), NO_TMUX, None)
        app.refresh()
        bar = app.status_bar(160)
        p = g.strip_ansi(bar)
        self.assertTrue(p.startswith("── grid ── All ── 1 main · 0 sub ── ⏎ jump  tab zoom  p prompt  a ask  A asks  f filter  t tree  m files  S stash  q quit  ? keys ──"), p)
        self.assertRegex(p, r"─ \d\d:\d\d:\d\d$")
        self.assertIn(g.MODE_C + "grid", bar)
        self.assertIn("\x1b[38;5;214mAll", bar)                           # filter in busy orange
        self.assertIn("\x1b[38;5;51mf" + g.RESET + " " + g.SECOND_C + "filter", bar)
        self.assertNotIn("\x1b[48", bar)
        narrow = g.strip_ansi(app.status_bar(136))
        self.assertNotRegex(narrow, r"\d\d:\d\d")                         # the clock goes first
        self.assertIn("q quit  ? keys", narrow)
        self.assertNotIn("…", narrow)                                      # everything fits: nothing hidden
        app.say("jump to %3 failed: no server", True)
        p = app.status_bar(160)
        self.assertIn("\x1b[38;5;203mjump to %3 failed", p)
        self.assertTrue(g.strip_ansi(p).endswith("no server"))
        app.say("jumped to %3")
        self.assertIn("\x1b[38;5;114mjumped to %3", app.status_bar(160))
        for W in (160, 120, 80, 40, 12, 3):
            self.assertEqual(g.dwidth(app.status_bar(W)), W)

    def test_all_views_widths(self):
        with tempfile.TemporaryDirectory() as d:
            fp, clk = FakeProc(d), Clock()
            fp.machine(0, 100)
            tiles = [CT("s:a", "Tea", status="busy", label="good job"), CT("a:1", "Tea", kind="sub", parent="s:a"),
                     CT("s:b", "Pine", label="strat")]
            m = g.Metrics(g.ProcSampler(root=d, clk=100, clock=clk), g.GpuSampler(cmd="/nonexistent"))
            usage_dir(d, plugin_doc())
            for view in ("grid", "tree", "files", "picker"):
                app = g.App(FakeSource(tiles), NO_TMUX, None, "tree" if view == "tree" else "grid", m)
                app.usage = g.Usage(d, clock=lambda: NOW)
                app.refresh()
                if view == "files":
                    app.findex = g.FileIndex(d)
                    app.open_files(tiles[0])
                if view == "picker":
                    app.key("filter")
                for W in (160, 120, 80, 40):
                    fr = app.frame(W, 30)
                    self.assertTrue(all(g.dwidth(r) == W for r in fr), (view, W))
                    self.assertTrue(all(r.endswith(g.RESET) or r.endswith(" ") or r.endswith("─") for r in fr))
                    self.assertTrue(g.strip_ansi(fr[0]).startswith("── CPU") or W < 20, (view, W))
                    self.assertTrue(g.strip_ansi(fr[-1]).startswith("── " + ("filter" if view == "picker" else view)),
                                    (view, W, g.strip_ansi(fr[-1])))


RULE120 = "─" * 120
STATUS_LINES = ["   ◆ WO  [OMC#5.8.4L] | Model: Haiku 5.5 | effort:medium", "  ctx:[----------]0%",
                "  ⏵⏵ auto mode on (shift+tab to cycle)", " " * 110 + "0 tokens"]


def screen(box_lines, above=("❯ reply with just OK", "● OK", "", "✻ Sautéed for 2s · done 23:29", "")):
    """A real Claude Code screen (captured from 2.1.353 at 120 columns)."""
    return list(above) + [RULE120] + list(box_lines) + [RULE120] + STATUS_LINES


class InputBox(unittest.TestCase):
    def test_single_and_empty(self):
        self.assertEqual(g.input_box(screen(["❯\xa0hello there"]))["text"], "hello there")
        b = g.input_box(screen(["❯\xa0"]))
        self.assertEqual((b["text"], b["opaque"], b["width"]), ("", False, 120))

    def test_multiline_and_wrap(self):
        b = g.input_box(screen([
            "❯\xa0first pending line",
            "  second line with some more words to see how wrapping works when the text gets quite long, longer than the pane width",
            "  of one hundred twenty columns for sure",
            "  third"]))
        self.assertEqual(b["text"], "first pending line\nsecond line with some more words to see how wrapping works when "
                                    "the text gets quite long, longer than the pane width of one hundred twenty columns "
                                    "for sure\nthird")
        b = g.input_box(screen(["❯\xa0" + "x" * 118, "  yyy"]))           # a long word cut mid-way
        self.assertEqual(b["text"], "x" * 118 + "yyy")
        b = g.input_box(screen(["❯\xa0# Heading", "  ", "    indented code"]))
        self.assertEqual(b["text"], "# Heading\n\n  indented code")

    def test_opaque_and_none(self):
        self.assertTrue(g.input_box(screen(["❯\xa0[Pasted text #1 +3 lines]"]))["opaque"])
        self.assertTrue(g.input_box(screen(["❯\xa0look [Image #2] here"]))["opaque"])
        self.assertIsNone(g.input_box(["just output", "no box here"]))
        self.assertIsNone(g.input_box([RULE120, "❯\xa0unterminated"]))
        # a previous prompt echo (no rule above) is not the input box
        self.assertEqual(g.input_box(screen(["❯\xa0now"], above=("❯ old prompt", "● reply")))["text"], "now")


def PT(tid="s:1", kind="main", status="busy", label="good job", project="Tea", sid="S1", pane="%1", parent=None,
       tx=None, prompt="Start it all", model=""):
    return g.Tile(tid, kind, tid, status, pane, parent=parent, project=project, label=label, sid=sid if kind == "main"
                  else None, prompt=prompt, model=model, ctx=164_000, ctx_max=1_000_000,
                  tx=tx if tx is not None else [
                      ("user", "Please fix\nthe bug\nnow\nand more"), ("text", "\n".join(f"line {i}" for i in range(20))),
                      ("tool", "Read", "packages/a.ts", "1", "researching")])


class Template(unittest.TestCase):
    def test_build_and_parse(self):
        t = PT()
        txt = g.build_template("# My heading\n\nfix **this**", t)
        self.assertTrue(txt.startswith("# My heading\n\nfix **this**\n\n" + g.SCISSORS + "\n"))
        self.assertIn("# Target: Tea · good job (busy → it will be queued)", txt)
        self.assertIn("Last from Claude:\n  line 8\n", txt)                 # last 12 lines
        self.assertNotIn("  line 7\n", txt)
        self.assertIn("Your previous prompt:\n  Please fix\n  the bug\n  now\n", txt)
        self.assertIn("Now: ⌕ Read packages/a.ts · ctx 164k/1M", txt)
        self.assertEqual(g.parse_template(txt), "# My heading\n\nfix **this**")   # markdown '#' survives
        self.assertEqual(g.parse_template("a  \n\n  \n" + g.SCISSORS + "\nignored"), "a")
        self.assertEqual(g.parse_template("no scissors\n"), "no scissors")
        sub = PT("a:1", "sub", label="D1 island physics", parent="s:1", model="opus")
        txt = g.build_template("", t, sub, note="something")
        self.assertIn("# Re: subagent D1 island physics (opus)", txt)
        self.assertIn("# Note: something", txt)
        self.assertEqual(g.parse_template(txt), "")


class FakeIO:
    """Scripted pane: box text; keys and pastes are recorded and applied. Failure modes:
    problems: reasons returned by successive problem() calls (None = OK; the last one repeats);
    paste_mode: normal | ignore | dialog | placeholder | garble; fail: {"paste", "keys", "enter"};
    stuck: Enter doesn't submit."""

    def __init__(self, text="", width=120):
        self.text, self.width, self.log, self.boxless = text, width, [], False
        self.problems, self.paste_mode, self.fail, self.stuck = [None], "normal", set(), False

    def problem(self, pane, pid, strict=True):
        self.log.append(("check", strict))
        return self.problems.pop(0) if len(self.problems) > 1 else self.problems[0]

    def box(self, pane):
        if self.boxless:
            return None
        lines = self.text.split("\n")
        return g.input_box(screen(["❯\xa0" + lines[0]] + ["  " + l for l in lines[1:]]))

    def keys(self, pane, *keys):
        if keys == ("Enter",):
            if "enter" in self.fail:
                return False
            self.log.append(("keys", pane) + keys)
            if not self.stuck:
                self.log.append(("sent", self.text))
                self.text = ""
            return True
        if "keys" in self.fail:
            return False
        self.log.append(("keys", pane) + keys)
        for k in keys:                        # a crude C-u / C-k model: each pair removes one line
            if k == "C-k":
                self.text = "\n".join(self.text.split("\n")[:-1])
        return True

    def paste(self, pane, text):
        if "paste" in self.fail:
            return False
        self.log.append(("paste", pane, text))
        if self.paste_mode == "normal":
            self.text += text
        elif self.paste_mode == "placeholder":
            self.text += "[Pasted text #3 +4 lines]"
        elif self.paste_mode == "dialog":
            self.boxless = True
        elif self.paste_mode == "garble":
            self.text += text[: len(text) // 2]
        return True

    def keys_after(self, n):
        return [e for e in self.log[n:] if e[0] in ("keys", "paste")]


class PromptFlow(unittest.TestCase):
    def app(self, io, tiles=None, stash_dir=None):
        tiles = tiles or [PT(), PT("a:1", "sub", label="D1 helper", parent="s:1", model="opus")]
        app = g.App(FakeSource(tiles), NO_TMUX, None)
        app.io = io
        app.stash = g.Stash(os.path.join(stash_dir, "stash.jsonl")) if stash_dir else None
        app.refresh()
        app.frame(120, 30)
        return app

    def edit(self, app, res, new=None):
        """Play the editor: new=None quits without saving."""
        self.assertEqual(res[0], "edit")
        self.assertEqual(oct(os.stat(res[1]).st_mode & 0o777), "0o600")
        if new is not None:
            with open(res[1]) as f:
                body = f.read()
            with open(res[1], "w") as f:
                f.write(new(body))
            st = os.stat(res[1])
            os.utime(res[1], ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        return app.after_edit()

    def test_quit_without_saving_cancels(self):
        with tempfile.TemporaryDirectory() as d:
            io = FakeIO("half typed")
            app = self.app(io, stash_dir=d)
            res = app.key("prompt")
            with open(res[1]) as f:
                self.assertTrue(f.read().startswith("half typed\n\n" + g.SCISSORS))
            self.edit(app, res)
            self.assertFalse(app.action)
            self.assertIsNone(app.job)
            self.assertFalse(os.path.exists(res[1]))
            self.assertEqual(io.text, "half typed")                     # untouched
            self.assertEqual(io.keys_after(0), [])
            self.assertEqual(app.stash.load(), [])

    def test_save_send(self):
        with tempfile.TemporaryDirectory() as d:
            io = FakeIO("half typed\nsecond")
            app = self.app(io, stash_dir=d)
            res = app.key("prompt")
            self.edit(app, res, lambda b: b.replace("half typed\nsecond", "# Plan\nfinished prompt", 1))
            self.assertTrue(app.action)
            bar = g.strip_ansi(app.frame(120, 30)[-1])
            self.assertTrue(bar.startswith("── send to good job? ── ⏎ send  s stash  e edit again  esc stash  ^C discard"), bar)
            app.send_job(sleep=lambda s: None)
            self.assertIn(("sent", "# Plan\nfinished prompt"), io.log)
            self.assertIn(("paste", "%1", "# Plan\nfinished prompt"), io.log)
            self.assertFalse(app.action)
            self.assertIn("sent to good job (queued)", app.msg)

    def test_subagent_targets_parent(self):
        with tempfile.TemporaryDirectory() as d:
            io = FakeIO("")
            app = self.app(io, stash_dir=d)
            app.sel = 1
            res = app.key("prompt")
            with open(res[1]) as f:
                body = f.read()
            self.assertIn("# Re: subagent D1 helper (opus)", body)
            self.assertEqual(app.job["target"].id, "s:1")
            self.edit(app, res, lambda b: "go on\n" + b)
            app.key("enter")
            self.assertIn(("paste", "%1", "go on"), io.log)

    def test_empty_save_cancels_and_ctrl_c_discards(self):
        with tempfile.TemporaryDirectory() as d:
            io = FakeIO("x")
            app = self.app(io, stash_dir=d)
            self.edit(app, app.key("prompt"), lambda b: "\n\n" + b[b.index(g.SCISSORS):])
            self.assertIsNone(app.job)
            self.assertIn("empty", app.msg)
            self.edit(app, app.key("prompt"), lambda b: "new text\n" + b)
            app.key("ctrl-c")
            self.assertIsNone(app.job)
            self.assertEqual(app.stash.load(), [])
            self.assertEqual(io.text, "x")
            self.assertEqual(g.parse_keys(b"\x03"), (["ctrl-c"], b""))

    def test_stash_keys_and_edit_again(self):
        with tempfile.TemporaryDirectory() as d:
            io = FakeIO("")
            app = self.app(io, stash_dir=d)
            self.edit(app, app.key("prompt"), lambda b: "draft one\n" + b)
            res = app.key("e")                                          # edit again
            self.assertFalse(app.action)
            self.edit(app, res)                                         # :q -> back to the bar
            self.assertTrue(app.action)
            app.key("esc")                                              # esc = stash
            st = app.stash.load()
            self.assertEqual([(e["text"], e["sid"], e["pane"], e["project"], e["session"]) for e in st],
                             [("draft one", "S1", "%1", "Tea", "good job")])
            self.edit(app, app.key("prompt"), lambda b: "draft two\n" + b)
            app.key("s")
            self.assertEqual(len(app.stash.load()), 2)
            self.assertEqual(io.keys_after(0), [])                       # nothing sent

    def test_recapture_abort_stashes(self):
        with tempfile.TemporaryDirectory() as d:
            io = FakeIO("orig")
            app = self.app(io, stash_dir=d)
            self.edit(app, app.key("prompt"), lambda b: b.replace("orig", "orig plus more", 1))
            io.text = "user typed meanwhile"
            app.key("enter")
            self.assertEqual(io.text, "user typed meanwhile")           # not touched
            self.assertEqual([e["text"] for e in app.stash.load()], ["orig plus more"])
            self.assertIn("input changed", app.msg)
            self.assertTrue(app.msg_err)
            # opaque pending input: never overwritten
            io.text = "[Pasted text #1 +3 lines]"
            res = app.key("prompt")
            with open(res[1]) as f:
                self.assertIn("pasted text", f.read())
            self.edit(app, res, lambda b: "mine\n" + b)
            app.key("enter")
            self.assertEqual(io.text, "[Pasted text #1 +3 lines]")
            self.assertEqual(len(app.stash.load()), 2)
            # session gone
            self.edit(app, app.key("prompt"), lambda b: "late\n" + b)
            app.all, app.tiles = [], []
            app.key("enter")
            self.assertIn("ended", app.msg)
            self.assertEqual(len(app.stash.load()), 3)

    def test_clear_box(self):
        io = FakeIO("a\nb\nc")
        self.assertTrue(g.clear_box(io, "%1", sleep=lambda s: None))
        self.assertEqual(io.text, "")
        keys = [k for entry in io.log if entry[0] == "keys" for k in entry[2:]]
        self.assertEqual(set(keys), {"C-u", "C-k"})
        io = FakeIO("x")
        io.boxless = True
        self.assertFalse(g.clear_box(io, "%1", sleep=lambda s: None))


class StashFile(unittest.TestCase):
    def test_crud_atomic_malformed(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sub", "stash.jsonl")
            st = g.Stash(path, clock=lambda: 1000.0)
            self.assertEqual(st.load(), [])
            e1 = st.add("first\nprompt", PT())
            e2 = st.add("second", PT("s:2", sid="S2", label="other", project="Pine"))
            self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
            with open(path, "a") as f:
                f.write("{broken\n[1]\n" + json.dumps({"id": 5, "text": "x"}) + "\n")
            self.assertEqual([e["text"] for e in st.load()], ["first\nprompt", "second"])
            st.update(e1["id"], "first edited")
            st.remove(e2["id"])
            self.assertEqual([(e["text"], e["created"]) for e in st.load()], [("first edited", 1000.0)])
            self.assertEqual(sorted(os.listdir(os.path.dirname(path))), ["stash.jsonl", "stash.jsonl.lock"])
            with open(path) as f:
                self.assertEqual(len(f.read().splitlines()), 1)        # malformed lines dropped on write

    def test_failed_write_keeps_old_file(self):
        with tempfile.TemporaryDirectory() as d:
            st = g.Stash(os.path.join(d, "stash.jsonl"))
            st.add("keep me", PT())

            class Boom:
                def __getattr__(self, k):
                    raise RuntimeError("boom")
            with self.assertRaises(Exception):
                st.save([{"id": "x", "text": Boom()}])
            self.assertEqual([e["text"] for e in st.load()], ["keep me"])
            self.assertEqual(sorted(os.listdir(d)), ["stash.jsonl", "stash.jsonl.lock"])


class StashView(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.st = g.Stash(os.path.join(self.d, "stash.jsonl"), clock=lambda: time.time() - 300)
        self.e1 = self.st.add("# Heading\nfirst prompt text", PT())
        self.e2 = self.st.add("for the gone one", PT("s:9", sid="S9", label="ended session", project="Old"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.d)

    def app(self, io=None):
        app = g.App(FakeSource([PT(), PT("s:2", sid="S2", label="other", project="Pine", pane="%2")]), NO_TMUX, None)
        app.io = io or FakeIO("")
        app.stash = self.st
        app.refresh()
        app.frame(120, 30)
        return app

    def test_render_and_badges(self):
        app = self.app()
        self.assertEqual([t.stash_n for t in app.all], [1, 0])
        grid = [g.strip_ansi(r) for r in app.frame(120, 30)]
        self.assertTrue(any("━ ✉1 s:1 ━" in r for r in grid))           # grid tile header
        app.view = "tree"
        tree = [g.strip_ansi(r) for r in app.frame(120, 30)]
        self.assertTrue(any("good job ✉1" in r for r in tree))
        app.key("stash")
        for W, H in ((160, 30), (120, 30), (80, 24), (40, 10)):
            fr = app.frame(W, H)
            self.assertEqual(len(fr), H)
            self.assertTrue(all(g.dwidth(r) == W for r in fr), (W, H))
        p = [g.strip_ansi(r) for r in app.frame(120, 30)]
        self.assertTrue(any("╭─ Tea ─" in r for r in p))
        row = next(r for r in p if "→ good job" in r)
        self.assertRegex(row, r"✉\s+5m  → good job  # Heading")
        ended = next(r for r in p if "ended session" in r)
        self.assertIn("(ended)", ended)
        self.assertTrue(p[-1].startswith("── stash ── "))

    def test_keys(self):
        io = FakeIO("")
        app = self.app(io)
        app.key("stash")
        app.frame(120, 30)
        sel = app.stash_open["sel"]
        app.key("down")
        self.assertNotEqual(app.stash_open["sel"], sel)
        while app.stash_open["sel"] != self.e2["id"]:
            app.key("up")
        self.assertIsNone(app.key("enter"))                         # its session ended
        self.assertIn("press a", app.msg)
        res = app.key("a")                                          # to the agent selected before S
        self.assertEqual(res[0], "edit")
        self.assertEqual(app.job["target"].id, "s:1")
        with open(res[1]) as f:
            self.assertTrue(f.read().startswith("for the gone one\n"))
        app.after_edit()                                            # :q -> stash entry as it was
        self.assertIsNone(app.job)
        self.assertEqual(len(self.st.load()), 2)
        while app.stash_open["sel"] != self.e1["id"]:
            app.key("down")
        res = app.key("enter")
        with open(res[1]) as f:
            body = f.read()
        with open(res[1], "w") as f:
            f.write(body.replace("first prompt text", "first prompt edited", 1))
        st = os.stat(res[1]); os.utime(res[1], ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 6))
        app.after_edit()
        app.key("s")                                                # update in place
        self.assertEqual({e["id"]: e["text"] for e in self.st.load()}[self.e1["id"]], "# Heading\nfirst prompt edited")
        res = app.key("enter")
        with open(res[1], "a") as f:
            f.write(" ")
        st = os.stat(res[1]); os.utime(res[1], ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 6))
        app.after_edit()
        app.key("ctrl-c")                                           # entry unchanged
        self.assertEqual(len(self.st.load()), 2)
        res = app.key("enter")
        with open(res[1], "a") as f:
            f.write(" ")
        st = os.stat(res[1]); os.utime(res[1], ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 6))
        app.after_edit()
        app.send_job(sleep=lambda s: None)                          # sent -> removed from the stash
        self.assertIn(("sent", "# Heading\nfirst prompt edited"), io.log)
        self.assertEqual([e["id"] for e in self.st.load()], [self.e2["id"]])
        app.frame(120, 30)
        app.key("d")
        self.assertTrue(g.strip_ansi(app.status_bar(120)).startswith("── delete this stash? ── y yes  n no"))
        app.key("n")
        self.assertEqual(len(self.st.load()), 1)
        app.key("d"); app.key("y")
        self.assertEqual(self.st.load(), [])
        # a stashed prompt never overwrites text waiting in the session's input box
        e3 = self.st.add("from stash", PT())
        io.text = "user's own draft"
        app.frame(120, 30)
        res = app.key("enter")
        with open(res[1]) as f:
            self.assertIn("already holds text", f.read())
        with open(res[1], "a") as f:
            f.write(" ")
        st = os.stat(res[1]); os.utime(res[1], ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 6))
        app.after_edit()
        app.key("enter")
        self.assertEqual(io.text, "user's own draft")
        self.assertEqual([e["id"] for e in self.st.load()], [e3["id"]])
        self.assertIn("isn't empty", app.msg)
        app.key("stash")
        self.assertIsNone(app.stash_open)
        self.assertEqual(g.parse_keys(b"pSseadyn"), (["prompt", "stash", "s", "e", "a", "d", "y", "n"], b""))



class Pager(unittest.TestCase):
    def test_env_keeps_user_settings(self):
        e = g.pager_env({"LESS": "FRS", "BAT_PAGER": "x"})
        self.assertEqual(e["LESS"], "FRS")
        self.assertNotIn("DELTA_PAGER", e)
        e = g.pager_env({})
        self.assertEqual((e["LESS"], e["DELTA_PAGER"]), ("RX", "less -R"))

    def test_git_pager_is_gits(self):
        p = subprocess.run(["git", "var", "GIT_PAGER"], capture_output=True, text=True)
        want = p.stdout.strip() if p.returncode == 0 and p.stdout.strip() not in ("", "cat") else "less -R"
        self.assertEqual(g.git_pager(), want)


class SendSafety(unittest.TestCase):
    """Every failure ends in 'not sent — stashed' with no key sent after the failing check."""

    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.d, ignore_errors=True)

    def ready(self, io, tiles=None):
        app = g.App(FakeSource(tiles or [PT()]), NO_TMUX, None)
        app.io = io
        app.stash = g.Stash(os.path.join(self.d, "stash.jsonl"))
        app.refresh()
        app.frame(120, 30)
        res = app.key("prompt")
        with open(res[1]) as f:
            body = f.read()
        with open(res[1], "w") as f:
            f.write("my prompt\n" + body)
        st = os.stat(res[1]); os.utime(res[1], ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 6))
        app.after_edit()
        self.assertTrue(app.action)
        return app, res[1]

    def send(self, app):
        app.send_job(sleep=lambda s: None)

    def assert_stashed(self, app, io, reason, n_log, path, text="my prompt"):
        self.assertIn("not sent — stashed", app.msg)
        self.assertIn(reason, app.msg)
        self.assertTrue(app.msg_err)
        self.assertNotIn(("keys", "%1", "Enter"), io.log[n_log:])
        self.assertEqual([e["text"] for e in app.stash.load()], [text])
        self.assertFalse(os.path.exists(path))                     # safely in the stash
        self.assertFalse(app.action)

    def test_owner_or_state_problem_before_anything(self):
        for reason in ("doesn't belong to this session", "is stopped", "copy mode", "synchronize-panes",
                       "isn't in the foreground"):
            io = FakeIO("")
            app, path = self.ready(io)
            io.problems = [reason]
            n = len(io.log)
            self.send(app)
            self.assert_stashed(app, io, reason, n, path)
            self.assertEqual(io.keys_after(n), [])                  # not a single key
            os.unlink(app.stash.path)

    def test_problem_appears_after_clear_or_paste(self):
        for seq, label in (([None, "copy mode"], "after clear"), ([None, None, "is stopped"], "after paste")):
            io = FakeIO("some text")
            app, path = self.ready(io)
            io.problems = list(seq)
            n = len(io.log)
            self.send(app)
            self.assert_stashed(app, io, seq[-1], n, path, "my prompt\nsome text")
            self.assertNotIn(("keys", "%1", "Enter"), io.log)
            self.assertIn("some text", app.stash.load()[0]["text"])   # the user's own words are in the stash
            if label == "after clear":
                self.assertFalse([e for e in io.log[n:] if e[0] == "paste"])
            os.unlink(app.stash.path)

    def test_paste_not_landing(self):
        for mode, reason in (("ignore", "didn't show up"), ("dialog", "a dialog"), ("garble", "didn't show up")):
            io = FakeIO("half typed")
            app, path = self.ready(io)
            io.paste_mode = mode
            n = len(io.log)
            self.send(app)
            self.assert_stashed(app, io, reason, n, path, "my prompt\nhalf typed")
            self.assertTrue(app.stash.load()[0]["text"].startswith("my prompt"))
            self.assertIn("half typed", app.stash.load()[0]["text"])   # cleared text preserved
            os.unlink(app.stash.path)

    def test_placeholder_counts_as_landed(self):
        io = FakeIO("")
        app, path = self.ready(io)
        io.paste_mode = "placeholder"
        self.send(app)
        self.assertIn(("keys", "%1", "Enter"), io.log)
        self.assertIn("sent to", app.msg)

    def test_tmux_failures(self):
        for fail, reason in (("paste", "paste failed"), ("enter", "Enter failed"), ("keys", "couldn't clear")):
            io = FakeIO("abc" if fail == "keys" else "")
            app, path = self.ready(io)
            io.fail = {fail}
            n = len(io.log)
            self.send(app)
            self.assertIn(reason, app.msg)
            self.assertIn("not sent — stashed", app.msg)
            self.assertNotIn(("keys", "%1", "Enter"), io.log[n:])
            self.assertEqual(len(app.stash.load()), 1)
            os.unlink(app.stash.path)

    def test_enter_not_submitting(self):
        io = FakeIO("")
        app, path = self.ready(io)
        io.stuck = True
        self.send(app)
        self.assertIn("couldn't confirm it was submitted", app.msg)
        self.assertNotIn("not sent", app.msg)               # it may well have been sent
        self.assertEqual([e["text"] for e in app.stash.load()], ["my prompt"])

    def test_stash_remove_failure_after_send_cannot_resend(self):
        io = FakeIO("")
        app, path = self.ready(io)
        app.job["stash_id"] = "x1"
        def boom(_id):
            raise OSError("disk full")
        app.stash.remove = boom
        self.send(app)
        self.assertIsNone(app.job)                          # a second enter has nothing to send
        self.assertIn("couldn't remove it from the stash", app.msg)
        n = len(io.log)
        # Back on the dashboard, Enter jumps directly, bypassing FakeIO.
        with patch.object(app, "jump") as jump:
            app.key("enter")
        jump.assert_called_once_with(app.tiles[app.sel])
        self.assertNotIn(("keys", "%1", "Enter"), io.log[n:])

    def test_duplicate_session_ids_refused(self):
        io = FakeIO("")
        a, b = PT("s:S1", label="dupA", pane="%1"), PT("s:S1@2", label="dupB", pane="%2")
        a.pid, b.pid = 1, 2
        app, path = self.ready(io, [a, b])
        n = len(io.log)
        self.send(app)
        self.assertIn("two live sessions share this session id", app.msg)
        self.assertEqual(io.keys_after(n), [])

    def test_restarted_session_refused(self):
        io = FakeIO("")
        t = PT()
        t.pid = 10
        app, path = self.ready(io, [t])
        t2 = PT()
        t2.pid = 11                                                 # same session id, new process
        app.src = FakeSource([t2]); app.refresh()
        n = len(io.log)
        self.send(app)
        self.assertIn("ended (or restarted)", app.msg)
        self.assertEqual(io.keys_after(n), [])

    def test_stash_write_failure_keeps_template(self):
        io = FakeIO("")
        app, path = self.ready(io)
        ro = os.path.join(self.d, "ro")
        os.makedirs(ro)
        os.chmod(ro, 0o500)
        try:
            app.stash = g.Stash(os.path.join(ro, "sub", "stash.jsonl"))
            app.key("s")
            self.assertIn("your prompt is kept in " + path, app.msg)
            self.assertTrue(os.path.exists(path))
            self.assertTrue(app.action)                               # still on the bar: can retry
            io.problems = ["copy mode"]
            app.key("enter")                                          # send -> stash fails -> no crash
            self.assertTrue(os.path.exists(path))
            self.assertIn("kept in", app.msg)
        finally:
            os.chmod(ro, 0o700)
            if os.path.exists(path):
                os.unlink(path)

    def test_q_does_not_discard(self):
        io = FakeIO("")
        app, path = self.ready(io)
        self.assertIsNone(app.key("quit"))
        self.assertTrue(app.action)
        self.assertTrue(os.path.exists(path))
        app.key("ctrl-c")
        self.assertFalse(app.action)
        self.assertFalse(os.path.exists(path))

    def test_control_chars_never_pasted(self):
        io = FakeIO("")
        app, path = self.ready(io)
        app.job["prompt"] = g.clean_prompt_text("look: \x1b[201~\nsecond\x1b[Z\r\nthird\x07")
        self.assertEqual(app.job["prompt"], "look: [201~\nsecond[Z\nthird")
        self.send(app)
        pasted = [e[2] for e in io.log if e[0] == "paste"][0]
        self.assertNotIn("\x1b", pasted)

    def test_editor_outcomes(self):
        io = FakeIO("")
        app = g.App(FakeSource([PT()]), NO_TMUX, None)
        app.io, app.stash = io, g.Stash(os.path.join(self.d, "stash.jsonl"))
        app.refresh(); app.frame(120, 30)
        res = app.key("prompt")
        with open(res[1], "a") as f:
            f.write("changed")
        app.after_edit(rc=1)                                          # :cq
        self.assertIn("status 1: cancelled", app.msg)
        self.assertFalse(os.path.exists(res[1]))
        res = app.key("prompt")
        app.after_edit(error=FileNotFoundError("no such editor"))
        self.assertIn("couldn't run the editor", app.msg)
        self.assertTrue(app.msg_err)
        with self.assertRaises(FileExistsError):                      # O_EXCL
            g.write_private(os.path.join(self.d, "stash.jsonl.x"), "a") or \
                g.write_private(os.path.join(self.d, "stash.jsonl.x"), "b")
        os.symlink(os.path.join(self.d, "target"), os.path.join(self.d, "link"))
        with self.assertRaises(OSError):                              # never follows a symlink
            g.write_private(os.path.join(self.d, "link"), "x")
        self.assertFalse(os.path.exists(os.path.join(self.d, "target")))


class PaneOwnership(unittest.TestCase):
    def info(self, pane_pid, **kw):
        d = {"pane_pid": pane_pid, "in_mode": False, "dead": False, "sync": False}
        d.update(kw)
        return d

    def test_pane_problem(self):
        with tempfile.TemporaryDirectory() as d:
            fp = FakeProc(d)
            fp.write(1, 0); fp.write(100, 1)                          # 100: the pane's shell
            fp.write(200, 100, pgrp=200, tpgid=200)                   # 200: claude, foreground
            fp.write(300, 1, pgrp=300, tpgid=300)                     # a claude in another pane/server
            P = lambda info, pid, strict=True: g.pane_problem(info, pid, strict, d)
            self.assertIsNone(P(self.info(100), 200))
            self.assertIsNone(P(self.info(200), 200))                 # claude is the pane's process
            self.assertIn("doesn't belong", P(self.info(100), 300))
            self.assertIn("doesn't belong", P(self.info(100), None))
            self.assertIn("can't read", P(None, 200))
            self.assertIn("dead", P(self.info(100, dead=True), 200))
            self.assertIn("copy mode", P(self.info(100, in_mode=True), 200))
            self.assertIsNone(P(self.info(100, in_mode=True), 200, strict=False))   # jumping is fine
            self.assertIn("synchronize-panes", P(self.info(100, sync=True), 200))
            fp.write(200, 100, state="T", pgrp=200, tpgid=200)
            self.assertIn("stopped", P(self.info(100), 200))
            fp.write(200, 100, state="S", pgrp=200, tpgid=100)        # backgrounded: bash owns the tty
            self.assertIn("foreground", P(self.info(100), 200))
            self.assertIsNone(P(self.info(100), 200, strict=False))
            self.assertEqual(g.ancestors(200, d), [200, 100, 1])

    def test_jump_checks_ownership(self):
        io = FakeIO("")
        io.problems = ["that tmux pane doesn't belong to this session (another tmux server?)"]
        app = g.App(FakeSource([PT()]), NO_TMUX, None)
        app.io = io
        app.refresh()
        app.jump(app.all[0])
        self.assertIn("not jumping", app.msg)
        self.assertEqual(io.log, [("check", False)])

    def test_jump_quit_on_jump_and_client(self):
        ok = subprocess.CompletedProcess([], 0, "", "")
        fail = subprocess.CompletedProcess([], 1, "", "can't find pane")
        io = FakeIO("")
        app = g.App(FakeSource([PT(pane="%9")]), ["tmux"], None,
                    quit_on_jump=True, tmux_client="/dev/pts/4")
        app.io = io
        app.refresh()
        with patch.object(g.subprocess, "run", return_value=ok) as run:
            self.assertEqual(app.key("enter"), "quit")
        run.assert_called_once_with(
            ["tmux", "switch-client", "-c", "/dev/pts/4", "-t", "%9"],
            capture_output=True, text=True, timeout=3,
        )
        with patch.object(g.subprocess, "run", return_value=fail):
            self.assertIsNone(app.key("enter"))
            self.assertTrue(app.msg_err)

        # Default (quit_on_jump=False): stays open after jumping.
        app2 = g.App(FakeSource([PT(pane="%9")]), ["tmux"], None)
        app2.io = io
        app2.refresh()
        with patch.object(g.subprocess, "run", return_value=ok) as run:
            self.assertIsNone(app2.key("enter"))
        run.assert_called_once_with(
            ["tmux", "switch-client", "-t", "%9"],
            capture_output=True, text=True, timeout=3,
        )

    def test_duplicate_session_tiles_get_unique_ids(self):
        with tempfile.TemporaryDirectory() as d:
            for pid in (os.getpid(), os.getppid()):
                write(os.path.join(d, "sessions", f"{pid}.json"),
                      {"pid": pid, "sessionId": "DUP", "cwd": "/x/p", "status": "idle", "tmux": "s:@0.%1"})
            ids = [t.id for t in g.Source(d, NO_TMUX).tiles(capture=False)]
            self.assertEqual(len(ids), 2)
            self.assertEqual(len(set(ids)), 2)


class StashLocking(unittest.TestCase):
    def test_concurrent_adds_and_readd(self):
        import multiprocessing
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "stash.jsonl")
            ps = [multiprocessing.Process(target=_stash_worker, args=(path, n)) for n in range(3)]
            [p.start() for p in ps]; [p.join() for p in ps]
            self.assertEqual(len(g.Stash(path).load()), 150)
            st = g.Stash(path)
            st.update("gone-id", "re-added text", PT())
            self.assertIn(("gone-id", "re-added text"), [(e["id"], e["text"]) for e in st.load()])
            with self.assertRaises(ValueError):
                st.update("other-gone", "x")


def _stash_worker(path, n):
    st = g.Stash(path)
    for i in range(50):
        st.add(f"w{n}-{i}", PT())



class MultiFilter(unittest.TestCase):
    def tiles(self):
        return [T("s:a", status="busy", project="Pine", activity="editing", text="strat"),
                T("a:1", kind="sub", status="idle", project="Pine", activity="researching", parent="s:a"),
                T("s:b", status="idle", project="blob", activity="talking"),
                T("a:2", kind="sub", status="busy", project="blob", activity="testing", parent="s:b"),
                T("s:c", status="busy", project="Tea", activity="editing")]

    def ids(self, *names):
        fs = g.builtin_filters(["Pine", "blob", "Tea"])
        by = {f["name"]: f for f in fs}
        m = g.merge_filters([by[n] for n in names])
        return [t.id for t in self.tiles() if g.matches(m["match"], t)], m

    def test_merge_semantics(self):
        self.assertEqual(self.ids("Working", "Editing files")[0], ["s:a", "s:c"])      # different fields AND
        self.assertEqual(self.ids("Project · Pine", "Project · blob")[0], ["s:a", "a:1", "s:b", "a:2"])  # OR
        self.assertEqual(self.ids("Working · Pine", "Working · Tea")[0], ["s:a", "s:c"])
        self.assertEqual(self.ids("Working", "Idle")[0], [t.id for t in self.tiles()])  # busy OR !busy
        self.assertEqual(self.ids("All", "Testing")[0], ["a:2"])                         # All adds nothing
        ids, m = self.ids("All")
        self.assertEqual((ids, m["name"], m["match"]), ([t.id for t in self.tiles()], "All", {}))
        _, m = self.ids("Working", "Editing files", "Testing")
        self.assertEqual(m["match"], {"status": ["busy"], "activity": ["editing", "testing"]})
        self.assertEqual(m["name"], "Working + Editing files + Testing")
        m = g.merge_filters([{"name": "a", "match": {"status": ["busy", "!idle"]}},
                             {"name": "b", "match": {"status": "busy"}}])
        self.assertEqual(m["match"], {"status": ["busy", "!idle"]})                     # deduped

    def test_project_builtins(self):
        names = [f["name"] for f in g.builtin_filters(["Pine", "Tea"])]
        self.assertEqual(names[names.index("Working · Pine") + 1], "Project · Pine")
        self.assertIn("Project · Tea", names)

    def test_label(self):
        self.assertEqual(g.filter_label([], 30), "All")
        self.assertEqual(g.filter_label(["Working", "Editing files"], 40), "Working + Editing files")
        self.assertEqual(g.filter_label(["Working", "Editing files", "Testing"], 20), "Working + 2")
        self.assertEqual(g.dwidth(g.filter_label(["A very long filter name indeed", "x"], 10)), 10)

    def app(self, state=None):
        app = g.App(FakeSource(self.tiles()), NO_TMUX, None)
        app.state_path = state
        app.refresh()
        app.frame(120, 30)
        return app

    def goto(self, app, name):
        names = [f["name"] for f in app.filters]
        app.picker = names.index(name)

    def test_picker_keys_and_state(self):
        with tempfile.TemporaryDirectory() as d:
            st = os.path.join(d, "state", "state.json")
            app = self.app(st)
            app.key("filter")
            self.goto(app, "Working"); app.key("space")
            self.goto(app, "Editing files"); app.key("space")
            self.assertEqual(app.ticks, ["Working", "Editing files"])
            fr = [g.strip_ansi(r) for r in app.frame(120, 30)]
            self.assertTrue(all(g.dwidth(r) == 120 for r in app.frame(120, 30)))
            self.assertTrue(any("[x] Working " in r for r in fr))
            self.assertTrue(any("[ ] Idle" in r for r in fr))
            self.assertTrue(any("→ Working + Editing files" in r and r.rstrip(" ┃").endswith("2") for r in fr))
            self.assertIn("space tick  ⏎ apply  c clear  esc close", fr[-1])
            app.key("enter")
            self.assertIsNone(app.picker)
            self.assertEqual([t.id for t in app.tiles], ["s:a", "s:c"])
            self.assertIn("── grid ── Working + Editing files ──", g.strip_ansi(app.frame(120, 30)[-1]))
            self.assertEqual(g.load_state(st), ["Working", "Editing files"])
            # reopening keeps the combination ticked; space unticks; c clears; esc changes nothing
            app.key("filter")
            self.assertEqual(app.ticks, ["Working", "Editing files"])
            self.goto(app, "Working"); app.key("space")
            self.assertEqual(app.ticks, ["Editing files"])
            app.key("c")
            self.assertEqual(app.ticks, [])
            app.key("esc")
            self.assertEqual([t.id for t in app.tiles], ["s:a", "s:c"])
            # no ticks: Enter applies the filter under the cursor alone
            app.key("filter"); app.key("c")
            self.goto(app, "Testing"); app.key("enter")
            self.assertEqual([t.id for t in app.tiles], ["a:2"])
            self.assertEqual(g.load_state(st), ["Testing"])
            # ticking All clears the ticks
            app.key("filter"); self.goto(app, "Working"); app.key("space"); self.goto(app, "All"); app.key("space")
            self.assertEqual(app.ticks, [])
            self.assertEqual(g.parse_keys(b" c"), (["space", "c"], b""))
            # keys meant for the picker never reach the dashboard (p, S, m)
            app.key("p"); app.key("prompt"); app.key("stash"); app.key("files")
            self.assertIsNone(app.job); self.assertIsNone(app.stash_open); self.assertIsNone(app.files)

    def test_state_restore(self):
        with tempfile.TemporaryDirectory() as d:
            st = os.path.join(d, "state.json")
            self.assertEqual(g.load_state(st), [])                                    # missing
            write(st, "{broken")
            self.assertEqual(g.load_state(st), [])                                    # malformed
            write(st, {"filters": "Working"})
            self.assertEqual(g.load_state(st), [])
            write(st, {"filters": ["Working", 5, "Project · Gone", "Project · Pine"]})
            app = self.app()
            app.restore_filters(g.load_state(st))
            self.assertEqual(app.filter["names"], ["Working", "Project · Pine"])     # vanished name dropped
            self.assertEqual([t.id for t in app.tiles], ["s:a"])
            g.save_state(st, ["Idle"])
            self.assertEqual(g.load_state(st), ["Idle"])
            self.assertEqual(sorted(os.listdir(d)), ["state.json"])                   # no temp files

    def test_cli_filter_plus_and_override(self):
        import io as _io, contextlib
        with tempfile.TemporaryDirectory() as d:
            st = os.path.join(d, "state.json")
            write(st, {"filters": ["Idle"]})
            empty_claude = os.path.join(d, "claude")
            os.makedirs(empty_claude)
            out = _io.StringIO()
            with contextlib.redirect_stdout(out):
                g.main(["--once", "--size", "100x10", "--claude-dir", empty_claude, "--state-file", st,
                        "--stash-file", os.path.join(d, "s.jsonl"), "--filter", "Working+ Editing files"])
            self.assertIn("── Working + Editing files ──", g.strip_ansi(out.getvalue().splitlines()[-1]))
            self.assertEqual(g.load_state(st), ["Idle"])                              # --filter doesn't save
            out = _io.StringIO()
            with contextlib.redirect_stdout(out):
                g.main(["--once", "--size", "100x10", "--claude-dir", empty_claude, "--state-file", st,
                        "--stash-file", os.path.join(d, "s.jsonl")])
            self.assertIn("── Idle ──", g.strip_ansi(out.getvalue().splitlines()[-1]))   # restored
            with open(os.devnull, "w") as dn, contextlib.redirect_stderr(dn), self.assertRaises(SystemExit):
                g.main(["--once", "--claude-dir", empty_claude, "--filter", "Working+Nope", "--state-file", st])



FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "ask_stream.jsonl")


def AT(tid="s:1", kind="main", label="good job", project="Tea", sid="S1", model="claude-opus-5-5", parent=None,
       cwd="/repo", worktree=None, path=None):
    t = g.Tile(tid, kind, tid, "busy", "%1", parent=parent, project=project, label=label, sid=sid if kind == "main"
               else None, model=model, cwd=cwd, worktree=worktree, path=path, ctx=497_000, ctx_max=1_000_000,
               tx=[("text", "Done with the island.\nNext: brakes."), ("tool", "Read", "a.ts", "1", "researching")])
    return t


class AskCommand(unittest.TestCase):
    def test_main(self):
        argv, cwd = g.ask_command("draw it", AT(), None, "opus", 100, "claude")
        self.assertEqual(cwd, "/repo")
        self.assertEqual(argv[:9], ["claude", "-p", "--restricted", "--resume", "S1", "--fork-session",
                                    "--no-session-persistence", "--model", "opus"])
        for flag in ("--output-format", "--verbose", "--include-partial-messages", "--append-system-prompt"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Grep,Glob,Bash")
        allowed = argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")]
        self.assertIn("Bash(git diff:*)", allowed)
        self.assertNotIn("Bash", allowed)                                     # no unrestricted shell
        denied = argv[argv.index("--disallowedTools") + 1:argv.index("--append-system-prompt")]
        self.assertEqual(set(denied), {"Edit", "Write", "NotebookEdit", "MultiEdit"})
        self.assertEqual(argv[-2:], ["--", "draw it"])                         # a question starting with - is safe
        note = argv[argv.index("--append-system-prompt") + 1]
        self.assertIn("100 columns", note)
        self.assertIn("never images or mermaid", note)
        self.assertIn("Do not modify any files", note)

    def test_subagent(self):
        with tempfile.TemporaryDirectory() as wt:
            sub = AT("a:1", "sub", label="D1 island", model="opus", parent="s:1", worktree=wt,
                     path="/home/u/.claude/projects/p/S1/subagents/agent-1.jsonl")
            argv, cwd = g.ask_command("why?", AT(), sub, "sonnet")
            self.assertEqual(cwd, wt)                                         # its worktree
            self.assertEqual(argv[argv.index("--resume") + 1], "S1")           # the parent session
            self.assertEqual(argv[argv.index("--add-dir") + 1], "/home/u/.claude/projects/p/S1/subagents")
            note = argv[argv.index("--append-system-prompt") + 1]
            self.assertIn("subagent 'D1 island' (opus)", note)
            self.assertIn("agent-1.jsonl", note)
        sub = AT("a:1", "sub", parent="s:1", worktree="/gone/worktree")
        self.assertEqual(g.ask_command("q", AT(cwd="/parent"), sub)[1], "/parent")   # no worktree: parent cwd

    def test_template_and_model_line(self):
        txt = g.build_ask_template(AT(), None, "opus")
        self.assertIn("forks the session (~497k tokens of context) — that context is billed as input", txt)
        self.assertIn("\nmodel: opus\n", txt)
        self.assertIn("Last from Claude:\n  Done with the island.", txt)
        q, m = g.parse_ask_template("# Draw\nthe graph of X\n" + txt.replace("model: opus", "model:  haiku "), "opus")
        self.assertEqual((q, m), ("# Draw\nthe graph of X", "haiku"))
        self.assertEqual(g.parse_ask_template(txt, "opus"), ("", "opus"))
        self.assertEqual(g.parse_ask_template("q\nmodel: x\n", "opus"), ("q\nmodel: x", "opus"))  # above: question
        self.assertEqual([g.model_family(m) for m in ("claude-opus-5-5", "claude-haiku-5-5", "", "custom")],
                         ["opus", "haiku", "opus", "custom"])
        sub = AT("a:1", "sub", label="D1", model="sonnet", parent="s:1")
        self.assertIn("# Re: subagent D1 (sonnet)", g.build_ask_template(AT(), sub, "sonnet"))


class AskStream(unittest.TestCase):
    def test_fixture(self):
        a = g.Ask(question="q")
        partial = []
        with open(FIXTURE) as f:
            for line in f:
                a.feed(line)
                partial.append(a.text)
        self.assertEqual(a.status, "done")
        self.assertAlmostEqual(a.cost, 0.00686451)
        self.assertEqual([t[0] for t in a.tools], ["Bash", "Read", "Glob"])
        self.assertEqual(a.denied, 1)
        self.assertIn("9196d68 add notes with the secret word", a.text)
        self.assertTrue(a.text.endswith("| notes.txt |\n+-----------+\n```"))
        growing = [p for p in partial if p and "box diagram" in p and "+---" not in p]
        self.assertTrue(growing, "text streams in before the message is complete")
        a.feed("not json"); a.feed("[1]"); a.feed('{"type": "stream_event"}')   # ignored

    def test_finish_codes(self):
        a = g.Ask(); a.finish(0); self.assertEqual(a.status, "done")
        a = g.Ask(); a.finish(-15); self.assertEqual(a.status, "stopped")
        a = g.Ask(); a.finish(1, "boom\n"); self.assertEqual((a.status, a.error), ("error", "boom"))
        a = g.Ask(); a.feed('{"type":"result","is_error":true,"result":"bad","subtype":"error"}')
        self.assertEqual((a.status, a.error), ("error", "bad"))
        a.finish(0); self.assertEqual(a.status, "error")                      # the result event wins


class AskStoreTest(unittest.TestCase):
    def test_roundtrip_atomic_malformed(self):
        with tempfile.TemporaryDirectory() as d:
            st = g.AskStore(os.path.join(d, "asks"))
            a = g.Ask(question="why", target_id="s:1", target={"label": "x", "project": "P"}, model="haiku")
            with open(FIXTURE) as f:
                for line in f:
                    a.feed(line)
            st.save(a)
            r = g.Ask(question="still going", status="running")
            st.save(r)
            write(os.path.join(d, "asks", "bad.json"), "{nope")
            write(os.path.join(d, "asks", "list.json"), [1])
            got = {x.id: x for x in st.load()}
            self.assertEqual(set(got), {a.id, r.id})
            self.assertEqual((got[a.id].text, got[a.id].tools), (a.text, a.tools))
            self.assertEqual(got[r.id].status, "error")                       # was running when aipanel quit
            self.assertIn("interrupted", got[r.id].error)
            self.assertFalse([n for n in os.listdir(os.path.join(d, "asks")) if n.endswith(".tmp")])
            st.delete(a.id); st.delete("nope")
            self.assertEqual([x.id for x in st.load()], [r.id])


class AskRender(unittest.TestCase):
    TEXT = ("# Answer\nSome `code` and a long paragraph " + "word " * 40 + "\n\n```\n" + "x" * 150 +
            "\n  indented   spaced\n```\n┌──────┐\n│ box " + "y" * 100 + "│\n└──────┘\n+---+---+\n| a | b |\n")

    def test_wrap_keeps_fences_and_boxes(self):
        lines = [g.strip_ansi(l) for l in g.render_answer(self.TEXT, 60)]
        self.assertEqual(lines[0], "Answer")                                  # heading bold, # dropped
        self.assertTrue(all(len(l) <= 60 for l in lines[1:4]))
        self.assertIn("x" * 150, lines)                                       # fenced: never wrapped
        self.assertIn("  indented   spaced", lines)
        self.assertIn("│ box " + "y" * 100 + "│", lines)                      # box drawing untouched
        self.assertIn("| a | b |", lines)
        self.assertIn(g.CODE + "code", g.render_answer("Some `code`", 60)[0])

    def test_output_view_widths_and_follow(self):
        a = g.Ask(question="draw the graph", target={"label": "good job", "project": "Tea"})
        a.text = self.TEXT * 3
        for W, H in ((160, 30), (80, 24), (40, 10)):
            lines, n, top = g.ask_output(a, W, H, None, time.time())
            self.assertEqual(len(lines), H)
            self.assertTrue(all(g.dwidth(l) == W for l in lines), (W, H))
            self.assertEqual(top, max(0, n - (H - 1)))                        # following: the tail
        lines, n, top = g.ask_output(a, 80, 24, 0, time.time())
        self.assertEqual(top, 0)
        self.assertRegex(g.strip_ansi(lines[0]), r"^── ask ── [◐◓◑◒] running ── good job ── draw the graph ──")
        self.assertIn("Answer", g.strip_ansi(lines[1]))
        lines, n, top = g.ask_output(a, 80, 24, None, time.time())
        self.assertIn("thinking", g.strip_ansi(lines[-1]))                     # spinner at the tail


class FakeRunner:
    def __init__(self):
        self.started, self.stopped = [], []

    def start(self, ask, argv, cwd, stdin_text=None):
        self.started.append((ask, argv, cwd))
        self.stdin = getattr(self, "stdin", []) + [stdin_text]

    def stop(self, ask):
        self.stopped.append(ask.id)
        ask.status = "stopped"


class ForeignAsk(unittest.TestCase):
    def tiles(self, cli):
        main = AT("x:1")
        main.cli = cli
        sub = AT("x:2", "sub", label="D1", model="gpt", parent="x:1")
        sub.cli = cli
        return [main, sub]

    def app(self, d, cli="codex"):
        app = g.App(FakeSource(self.tiles(cli)), NO_TMUX, None)
        app.ask_store = g.AskStore(os.path.join(d, "asks"))
        app.runner = FakeRunner()
        app.refresh(); app.frame(120, 30)
        return app

    def ask(self, app, question="why the brakes?\n"):
        res = app.key("a")
        self.assertEqual(res[0], "edit")                                      # not refused
        with open(res[1]) as f:
            body = f.read()
        with open(res[1], "w") as f:
            f.write(question + body)
        st = os.stat(res[1]); os.utime(res[1], ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 6))
        return app.after_edit()

    def test_argv_and_stdin(self):
        for cli in ("codex", "agy"):
            with tempfile.TemporaryDirectory() as d, patch.object(g, "foreign_ask_context",
                                                                        return_value="USER: hi\nAI: yo"):
                app = self.app(d, cli)
                self.ask(app)
                ask, argv, cwd = app.runner.started[0]
                self.assertEqual(cwd, "/repo")
                self.assertNotIn("--resume", argv)
                self.assertNotIn("--fork-session", argv)
                self.assertNotIn("--", argv)
                self.assertNotIn("USER: hi", " ".join(argv))
                self.assertNotIn("why the brakes?", " ".join(argv))
                for flag in ("--restricted", "--no-session-persistence", "--include-partial-messages"):
                    self.assertIn(flag, argv)
                self.assertIn(f"{g.CLI_NAME[cli]} session", argv[argv.index("--append-system-prompt") + 1])
                self.assertEqual(app.runner.stdin[0], f'<transcript cli="{cli}">\nUSER: hi\nAI: yo\n</transcript>'
                                                      "\n\nQuestion: why the brakes?")
                self.assertEqual(ask.target["cli"], cli)
                self.assertIn("asking", app.msg)

    def test_subagent_asks_about_the_sub(self):
        with tempfile.TemporaryDirectory() as d, patch.object(g, "foreign_ask_context",
                                                                    return_value="T") as m:
            app = self.app(d, "agy")
            app.sel = 1
            self.ask(app)
            self.assertEqual(m.call_args[0][0].id, "x:2")
            self.assertEqual(app.runner.started[0][0].target_id, "x:2")

    def test_claude_argv_unchanged(self):
        with tempfile.TemporaryDirectory() as d:
            app = g.App(FakeSource([AT()]), NO_TMUX, None)
            app.ask_store = g.AskStore(os.path.join(d, "asks"))
            app.runner = FakeRunner()
            app.refresh(); app.frame(120, 30)
            self.ask(app, "q\n")
            ask, argv, cwd = app.runner.started[0]
            self.assertEqual(argv[3:6], ["--resume", "S1", "--fork-session"])
            self.assertEqual(argv[-2:], ["--", "q"])
            self.assertEqual(app.runner.stdin, [None])

    def test_empty_context_is_an_error(self):
        with tempfile.TemporaryDirectory() as d, patch.object(g, "foreign_ask_context", return_value=""):
            app = self.app(d)
            self.ask(app)
            self.assertEqual(app.runner.started, [])
            self.assertIn("can't read this agent's transcript", app.msg)
            self.assertIsNone(app.job)

    def test_default_model_is_a_claude_one(self):
        with tempfile.TemporaryDirectory() as d:
            for cli in ("codex", "agy"):
                for sel in (0, 1):                    # main (its own model) and sub ("gpt")
                    app = self.app(d, cli)
                    app.tiles[0].model = "gpt-6-luna"
                    app.sel = sel
                    app.key("a")
                    self.assertEqual(app.job["model"], "opus", (cli, sel))
                    with open(app.job["path"]) as f:
                        self.assertIn("\nmodel: opus\n", f.read())
                    app.end_job("")

    def test_template_wording(self):
        t = AT(); t.cli = "codex"
        txt = g.build_ask_template(t, None, "opus")
        self.assertIn("The transcript (~497k tokens) is sent as input to a separate `claude -p` — billed as input.", txt)
        self.assertNotIn("forks the session", txt)

    def test_store_roundtrip_and_views(self):
        with tempfile.TemporaryDirectory() as d:
            st = g.AskStore(d)
            a = g.Ask(question="q", target_id="x:1", target={"label": "L", "project": "P", "cli": "codex",
                                                              "sid": "x:1"})
            st.save(a)
            b = st.load()[0]
            self.assertEqual(b.target["cli"], "codex")
            app = g.App(FakeSource([AT("x:1")]), NO_TMUX, None)
            app.ask_store = st
            app.asks = {b.id: b}
            app.refresh()
            app.key("asks"); app.key("enter")
            self.assertTrue(all(g.dwidth(r) == 100 for r in app.frame(100, 24)))

    def test_runner_delivers_stdin(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "fakeclaude.py")
            with open(fake, "w") as f:
                f.write("import sys, json\n"
                        "t = sys.stdin.read()\n"
                        "print(json.dumps({'type': 'result', 'result': str(len(t)) + ':' + t[-6:], "
                        "'total_cost_usd': 0.0}))\n")
            events = []
            runner = g.AskRunner(g.AskStore(os.path.join(d, "asks")), lambda a, done: events.append(done))
            a = g.Ask(question="q")
            big = "x" * 3_000_000 + "ENDING"                                  # far past the pipe buffer
            runner.start(a, [sys.executable, fake], d, big)
            for _ in range(200):
                if events and events[-1]:
                    break
                time.sleep(0.05)
            self.assertEqual(a.status, "done")
            self.assertEqual(a.text, f"{len(big)}:ENDING")


class AskApp(unittest.TestCase):
    def app(self, d):
        tiles = [AT(), AT("a:1", "sub", label="D1 island", model="opus", parent="s:1")]
        app = g.App(FakeSource(tiles), NO_TMUX, None)
        app.ask_store = g.AskStore(os.path.join(d, "asks"))
        app.runner = FakeRunner()
        app.refresh(); app.frame(120, 30)
        return app

    def edit(self, app, res, question):
        with open(res[1]) as f:
            body = f.read()
        with open(res[1], "w") as f:
            f.write(question + body)
        st = os.stat(res[1]); os.utime(res[1], ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 6))
        return app.after_edit()

    def test_ask_flow_keys_and_badge(self):
        with tempfile.TemporaryDirectory() as d:
            app = self.app(d)
            res = app.key("a")
            self.assertEqual(res[0], "edit")
            app.after_edit()                                                  # :q
            self.assertIn("cancelled", app.msg)
            self.assertEqual(app.runner.started, [])
            res = app.key("a")
            app.after_edit(rc=1)                                              # :cq
            self.assertEqual(app.runner.started, [])
            app.sel = 1                                                       # the subagent
            res = app.key("a")
            with open(res[1]) as f:
                self.assertIn("model: opus", f.read())
            self.edit(app, res, "explain the brake design\n")
            self.assertFalse(os.path.exists(res[1]))                          # launched at once, file gone
            ask, argv, cwd = app.runner.started[0]
            self.assertEqual(argv[argv.index("--resume") + 1], "S1")
            self.assertEqual(ask.target_id, "a:1")
            self.assertIn("asking D1 island", app.msg)
            app.refresh()
            self.assertEqual([t.ask_n for t in app.all], [0, 1])
            self.assertIn("?1", "".join(g.strip_ansi(r) for r in app.frame(120, 30)))
            # asks view and output view
            app.key("asks")
            fr = app.frame(120, 30)
            self.assertTrue(all(g.dwidth(r) == 120 for r in fr))
            self.assertTrue(any("explain the brake design" in g.strip_ansi(r) for r in fr))
            app.key("enter")
            self.assertIsNotNone(app.ask_out)
            ask.text = "\n".join(f"line {i}" for i in range(100))
            fr = [g.strip_ansi(r) for r in app.frame(120, 30)]
            self.assertIn("line 99", fr[-3])                                  # following the tail
            app.key("up"); app.key("up")
            self.assertIsNotNone(app.ask_out["top"])
            ask.text += "\nline 100"
            fr = [g.strip_ansi(r) for r in app.frame(120, 30)]
            self.assertNotIn("line 100", "".join(fr))                         # scrolled up: no follow
            app.key("G")
            fr = [g.strip_ansi(r) for r in app.frame(120, 30)]
            self.assertIn("line 100", "".join(fr))
            app.key("g"); app.frame(120, 30)
            self.assertEqual(app.ask_out["top"], 0)
            app.key("pgdn"); app.frame(120, 30)
            self.assertGreater(app.ask_out["top"], 0)
            self.assertEqual(app.key("o"), ("pager_text", ask.text))
            app.key("x")
            self.assertEqual(app.runner.stopped, [ask.id])
            ask.status = "done"
            app.key("d"); app.key("n")
            self.assertIn(ask.id, app.asks)
            app.key("d"); app.key("y")
            self.assertNotIn(ask.id, app.asks)
            self.assertIsNone(app.ask_out)
            app.key("asks")
            self.assertIsNone(app.asks_open)
            self.assertEqual(g.parse_keys(b"aAgGoxy\x1b[5~\x1b[6~"),
                             (["a", "asks", "g", "G", "o", "x", "y", "pgup", "pgdn"], b""))

    def test_done_message(self):
        with tempfile.TemporaryDirectory() as d:
            app = self.app(d)
            a = g.Ask(question="what changed in the physics", target_id="s:1", target={"label": "good job"})
            a.status = "done"
            app.asks[a.id] = a
            app.ask_event(a, True)
            app.refresh()
            self.assertIn("ask done: what changed in the physics — A to read", app.msg)

    def test_real_runner_with_fake_claude(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, "fakeclaude")
            with open(fake, "w") as f:
                f.write(f"#!/bin/sh\ncat {FIXTURE}\n")
            os.chmod(fake, 0o755)
            events = []
            st = g.AskStore(os.path.join(d, "asks"))
            runner = g.AskRunner(st, lambda a, done: events.append(done))
            a = g.Ask(question="q")
            runner.start(a, [fake], d)
            for _ in range(100):
                if events and events[-1]:
                    break
                time.sleep(0.05)
            self.assertEqual(a.status, "done")
            self.assertEqual(st.load()[0].text, a.text)
            self.assertTrue(events[-1])

    def test_ask_children_are_not_agents(self):
        with tempfile.TemporaryDirectory() as d:
            p = subprocess.Popen(["sleep", "30"], env=dict(os.environ, AIPANEL_ASK="1"))
            try:
                self.assertTrue(g.is_ask_process(p.pid))
                self.assertFalse(g.is_ask_process(os.getpid()))
                write(os.path.join(d, "sessions", f"{p.pid}.json"),
                      {"pid": p.pid, "sessionId": "ASK", "cwd": "/x", "status": "busy"})
                write(os.path.join(d, "sessions", "me.json"),
                      {"pid": os.getpid(), "sessionId": "ME", "cwd": "/x", "status": "busy"})
                self.assertEqual([t.id for t in g.Source(d, NO_TMUX).tiles(capture=False)], ["s:ME"])
            finally:
                p.kill(); p.wait()

class HelpPanel(unittest.TestCase):
    def app(self, n=11, view="grid"):
        app = g.App(FakeSource([T(f"s:{i}") for i in range(n)]), NO_TMUX, None, view)
        app.refresh(); app.frame(130, 30)
        return app

    def text(self, app, W=130, H=30):
        return [g.strip_ansi(r) for r in app.frame(W, H)]

    def test_no_move_hint_in_any_bar(self):
        app = self.app()
        for W in (200, 130):
            self.assertNotIn("move", g.strip_ansi(app.status_bar(W)))
        app.key("tree")
        self.assertNotIn("move", g.strip_ansi(app.status_bar(200)))
        app.key("asks")
        self.assertNotIn("move", g.strip_ansi(app.status_bar(200)))
        app.key("asks"); app.key("stash")
        self.assertNotIn("move", g.strip_ansi(app.status_bar(200)))
        app.key("stash"); app.key("tree"); app.key("tab")
        self.assertIn("prev/next", g.strip_ansi(app.status_bar(200)))      # real navigation stays

    def test_ellipsis_only_when_hints_were_dropped(self):
        app = self.app()
        full = g.strip_ansi(app.status_bar(200))
        self.assertIn("S stash  q quit  ? keys", full)
        self.assertNotIn("…", full)
        cut = g.strip_ansi(app.frame(130, 30)[-1])
        self.assertIn("S stash  …  ? keys", cut)
        self.assertNotIn("q quit", cut)
        self.assertEqual(g.dwidth(app.frame(130, 30)[-1]), 130)
        for W in range(40, 200, 7):                                        # ? keys is the last hint to go
            bar = g.strip_ansi(app.status_bar(W))
            if "jump" in bar:
                self.assertIn("? keys", bar)
        tiny = g.strip_ansi(app.status_bar(70))
        self.assertIn("tab zoom  …  ? keys", tiny)
        self.assertIn(g.DIM + "…" + g.RESET, app.status_bar(130))

    def test_question_mark_key(self):
        self.assertEqual(g.parse_keys(b"?"), (["help"], b""))

    def test_opens_panel_over_the_grid(self):
        app = self.app()
        self.assertNotIn(" keys ", "\n".join(self.text(app)[:-1]))
        self.assertIsNone(app.key("help"))
        rows = self.text(app)
        body = "\n".join(rows[:-1])
        self.assertIn("┏━ keys ━", body)
        self.assertIn("stash", body)
        self.assertIn("quit aipanel", body)
        self.assertIn("p     write a prompt to the selected agent", body)
        self.assertIn("a     ask a side question (read-only fork)", body)
        self.assertIn("\x1b[38;5;51mp" + g.RESET, "\n".join(app.frame(130, 30)))   # keys coloured like the bar
        self.assertTrue(all(g.dwidth(r) == 130 for r in app.frame(130, 30)))
        self.assertIn("s:0", body)                                          # drawn over the grid, not instead of it

    def test_panel_lists_every_key_the_bar_shows(self):
        app = self.app()
        for setup in (lambda: None, lambda: app.key("tab"), lambda: (app.key("tab"), app.key("tree")),
                      lambda: app.key("tree")):
            setup()
            mode, entries = app.key_help()
            bar = g.strip_ansi(app.status_bar(300))
            for k, word, desc in entries:
                self.assertTrue(desc)
                if word:
                    self.assertIn(f"{k} {word}", bar)

    def test_q_closes_panel_without_quitting(self):
        app = self.app()
        app.key("help")
        self.assertIsNone(app.key("quit"))
        self.assertIsNone(app.help)
        self.assertEqual(app.key("quit"), "quit")                           # now it quits as before

    def test_esc_and_question_mark_close(self):
        app = self.app()
        app.key("help"); self.assertIsNone(app.key("esc")); self.assertIsNone(app.help)
        app.key("help"); self.assertIsNone(app.key("help")); self.assertIsNone(app.help)
        self.assertNotIn(" keys ", "\n".join(self.text(app)[:-1]))

    def test_other_keys_are_swallowed(self):
        app = self.app()
        app.key("help")
        sel = app.sel
        for k in ("right", "tab", "tree", "filter", "stash", "asks", "files", "prompt", "a", "enter"):
            self.assertIsNone(app.key(k))
        self.assertIsNotNone(app.help)
        self.assertEqual((app.sel, app.zoom, app.view, app.picker, app.stash_open, app.asks_open),
                         (sel, None, "grid", None, None, None))

    def test_panel_in_stash_mode_lists_its_keys(self):
        app = self.app()
        app.key("stash"); app.frame(130, 30)
        app.key("help")
        rows = self.text(app)
        body = "\n".join(rows[:-1])
        self.assertIn("┏━ keys ━", body)
        self.assertIn("edit the stashed prompt", body)
        self.assertIn("delete the stashed prompt", body)
        self.assertIn("a     send it to the agent that was selected", body)
        self.assertNotIn("zoom the selected", body)                         # not the grid's list
        self.assertIsNone(app.key("quit"))
        self.assertIsNotNone(app.stash_open)                                # q closed the panel only
        app.key("help"); app.key("esc")
        self.assertIsNotNone(app.stash_open)

    def test_panel_mode_is_the_one_active_when_opened(self):
        app = self.app()
        app.key("asks"); app.key("help")
        self.assertEqual(app.help[0], "asks")
        app.key("help"); app.key("asks")
        app.key("tab"); app.key("help")
        self.assertEqual(app.help[0], "zoom")
        self.assertIn("←→", [k for k, _, _ in app.help[1]])

    def test_files_and_picker_and_answer_modes(self):
        app = self.app()
        app.files = {"tile": app.tiles[0], "mode": "flat", "reads": False, "sel": None, "pos": [], "model": None}
        mode, entries = app.key_help()
        self.assertEqual(mode, "files")
        self.assertEqual({k for k, _, _ in entries}, {"←↓↑→", "⏎", "t", "r", "p", "a", "A", "S", "m"})
        self.assertIn(("t", "tree", "show the files as a tree"), entries)
        app.files = None
        app.key("filter")
        self.assertEqual(app.key_help()[0], "filter")
        self.assertIn("c", [k for k, _, _ in app.key_help()[1]])
        app.picker = None
        app.ask_out = {"id": "x", "top": None, "n": 0, "h": 20}
        mode, entries = app.key_help()
        self.assertEqual((mode, [k for k, _, _ in entries]), ("answer", ["↑↓", "g/G", "o", "y", "x", "d", "esc"]))


class ZoomTab(unittest.TestCase):
    def app(self, view="grid", n=3):
        app = g.App(FakeSource([T(f"s:{i}") for i in range(n)]), NO_TMUX, None, view)
        app.refresh(); app.frame(120, 30)
        return app

    def test_tab_key(self):
        self.assertEqual(g.parse_keys(b"\t"), (["tab"], b""))

    def test_tab_zooms_and_fills_area(self):
        app = self.app()
        self.assertEqual(len(app.rects), 3)
        app.key("right"); app.key("tab")
        self.assertEqual(app.zoom, "s:1")
        rows = app.frame(120, 30)
        self.assertEqual(app.rects, [(0, 0, 120, 29)])
        self.assertEqual(sum("s:1" in g.strip_ansi(r) for r in rows[:29]), 1)
        self.assertNotIn("s:0", g.strip_ansi("".join(rows[:29])))
        self.assertIn("zoom", g.strip_ansi(rows[-1]))
        app.key("tab")
        self.assertIsNone(app.zoom)
        app.frame(120, 30)
        self.assertEqual(len(app.rects), 3)
        self.assertIn("tab zoom", g.strip_ansi(app.frame(120, 30)[-1]))

    def test_arrows_cycle_while_zoomed(self):
        app = self.app()
        app.key("tab")
        for k, want in [("right", "s:1"), ("down", "s:2"), ("right", "s:0"), ("left", "s:2"), ("up", "s:1")]:
            app.key(k)
            self.assertEqual((app.zoom, app.sel_id, app.tiles[app.sel].id), (want, want, want))
        app.frame(120, 30)
        self.assertEqual(len(app.rects), 1)

    def test_esc_unzooms_instead_of_quitting(self):
        app = self.app()
        app.key("tab")
        self.assertIsNone(app.key("esc"))
        self.assertIsNone(app.zoom)
        self.assertEqual(app.key("esc"), "quit")
        app.key("tab")
        self.assertEqual(app.key("quit"), "quit")

    def test_vanished_tile_drops_zoom(self):
        app = self.app()
        app.key("right"); app.key("tab")
        app.src._tiles = [t for t in app.src._tiles if t.id != "s:1"]
        app.refresh()
        self.assertIsNone(app.zoom)
        app.frame(120, 30)
        self.assertEqual(len(app.rects), 2)
        app.key("tab")                        # zoom the survivor, then make everything vanish
        app.src._tiles = []
        app.refresh()
        self.assertIsNone(app.zoom)
        app.frame(120, 30)
        app.key("tab")
        self.assertIsNone(app.zoom)

    def test_tab_in_tree_is_a_noop_and_t_clears_zoom(self):
        app = self.app("tree")
        app.key("tab")
        self.assertIsNone(app.zoom)
        app = self.app()
        app.key("tab"); app.key("tree")
        self.assertIsNone(app.zoom)
        self.assertEqual(app.view, "tree")


# ---------------------------------------------------------------- codex / agy

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
TID, KID = "01aa0000-0000-7000-8000-000000000001", "01aa0000-0000-7000-8000-000000000002"


class OtherCliCuts(unittest.TestCase):
    def test_codex_composer_cut(self):
        screen = ["› old prompt", "  answer", "", "  Worked for 2s", "", "› Ask Codex to do anything", "",
                  "  model · proj", "  ? for shortcuts"]
        self.assertEqual(g.codex_cut(screen), 5)

    def test_codex_menu_choice_and_far_prompt_kept(self):
        self.assertEqual(g.codex_cut(["Allow?", "› 1. Yes", "  2. No"]), 3)
        far = ["› old prompt"] + [f"line {i}" for i in range(20)]
        self.assertEqual(g.codex_cut(far), len(far))

    def test_agy_box_needs_its_bottom_rule(self):
        rule = "─" * 40
        screen = ["answer", rule, "> past prompt", "  more", "", "● Ran", rule, "> ", rule, "? for shortcuts"]
        self.assertEqual(g.SCREEN_CUTS["agy"](screen), 6)
        self.assertEqual(g.SCREEN_CUTS["agy"](screen[:6]), 6)     # past prompt only: nothing cut

    def test_screen_lines_per_cli(self):
        cap = "out\n\n› typing\n  footer\n"
        self.assertEqual(g.screen_lines(cap, "codex"), ["out"])
        self.assertEqual(g.screen_lines(cap), ["out", "", "› typing", "  footer"])


class CodexParse(unittest.TestCase):
    def lines(self):
        with open(os.path.join(FIX, "codex_rollout.jsonl")) as f:
            return f.read().split("\n")

    def test_events(self):
        info = {}
        ev = g.parse_codex(self.lines(), info)
        self.assertEqual([e[:2] for e in ev if e[0] in ("user", "text")],
                         [("user", "Fix the parser"), ("text", "Found it."), ("user", "and the docs"),
                          ("text", "Docs updated.")])        # no developer / env / duplicate messages
        tools = [(e[1], e[2], e[4]) for e in ev if e[0] == "tool"]
        self.assertEqual(tools, [("Bash", "rg -n parse src", "researching"),
                                 ("Edit", "/work/demo/src/a.py", "editing"),
                                 ("Bash", "python3 -m pytest -q", "testing"),
                                 ("WebSearch", "python json speed", "researching"),
                                 ("Bash", "cat README.md", "researching"),
                                 ("Edit", "README.md", "editing"),
                                 ("Bash", "make check", "testing")])   # code-mode exec + sleep skipped
        errs = {e[1]: e[3] for e in ev if e[0] == "result"}
        self.assertEqual(errs, {"e1": False, "e2": False, "e3": True, "f1": False, "f2": False, "f3": True})
        self.assertEqual(info, {"model": "gpt-test", "busy": True, "ctx": 41500, "ctx_max": 258400})
        self.assertEqual(g.classify(ev), "talking")

    def test_busy_follows_task_events(self):
        cut = [l for l in self.lines() if '"task_started"' not in l or '"u1"' in l]
        info = {}
        g.parse_codex(cut, info)
        self.assertFalse(info["busy"])                    # u1 completed, u2 never started
        info = {}
        g.parse_codex([], info)
        self.assertNotIn("busy", info)
        self.assertEqual(g.codex_status({}, time.time() - 5, time.time()), "busy")    # mtime fallback
        self.assertEqual(g.codex_status({}, time.time() - 500, time.time()), "idle")

    def test_first_prompt(self):
        self.assertEqual(g.codex_prompt_in(self.lines()), "Fix the parser")
        self.assertEqual(g.first_prompt(os.path.join(FIX, "codex_rollout.jsonl"), g.codex_prompt_in),
                         "Fix the parser")

    def test_odd_records_are_skipped(self):
        junk = ["{", "[]", '{"type":"response_item","payload":5}', '{"type":"event_msg","payload":{"type":"item_completed","item":5}}',
                '{"type":"event_msg","payload":{"type":"item_completed","item":{"type":"CommandExecution","command":5}}}',
                '{"type":"response_item","payload":{"type":"function_call","name":"exec_command","arguments":"{bad"}}',
                '{"type":"event_msg","payload":{"type":"token_count","info":{"last_token_usage":5}}}',
                '{"type":"response_item","payload":{"type":"message","role":"assistant","content":7}}']
        ev = g.parse_codex(junk, {})
        self.assertEqual([e[0] for e in ev], ["tool", "result", "tool"])


class TmuxSocket(unittest.TestCase):
    def test_socket_paths(self):
        uid = os.getuid()
        self.assertEqual(g.tmux_socket(["tmux", "-S", "/s/x"], {}), "/s/x")
        self.assertEqual(g.tmux_socket(["tmux", "-L", "t"], {"TMUX_TMPDIR": "/r"}), f"/r/tmux-{uid}/t")
        self.assertEqual(g.tmux_socket(["tmux"], {"TMUX": "/tmp/tmux-1/default,99,0"}), "/tmp/tmux-1/default")
        self.assertEqual(g.tmux_socket(["tmux"], {}), f"/tmp/tmux-{uid}/default")


def fake_proc(root, pid, comm, cwd, held=(), env=None, ppid=1):
    d = os.path.join(root, str(pid))
    os.makedirs(os.path.join(d, "fd"))
    write(os.path.join(d, "comm"), comm + "\n")
    write(os.path.join(d, "stat"), f"{pid} ({comm}) S {ppid} {pid} {pid} 0 {pid} 0")
    with open(os.path.join(d, "environ"), "wb") as f:
        f.write(b"\0".join(f"{k}={v}".encode() for k, v in (env or {}).items()) + b"\0")
    os.symlink(cwd, os.path.join(d, "cwd"))
    for k, p in enumerate(held):
        os.symlink(p, os.path.join(d, "fd", str(3 + k)))


def codex_home(d, rollouts, rows=(), edges=()):
    """A codex dir: thread lock files, rollouts (thread id -> lines) and a state db."""
    import sqlite3
    home = os.path.join(d, "codex")
    os.makedirs(os.path.join(home, "thread-writer-locks"))
    paths = {}
    for tid, lines in rollouts.items():
        p = os.path.join(home, "sessions", "2026", "12", "19", f"rollout-2026-12-19T01-00-00-{tid}.jsonl")
        write(p, "".join(l + "\n" for l in lines))
        paths[tid] = p
        open(os.path.join(home, "thread-writer-locks", tid + ".lock"), "w").close()
    if rows:
        con = sqlite3.connect(os.path.join(home, "state_5.sqlite"))
        con.execute("create table threads (id text, rollout_path text, cwd text, title text, name text, model text,"
                    " first_user_message text, source text, thread_source text, agent_nickname text,"
                    " agent_role text, agent_path text, updated_at integer)")
        con.execute("create table thread_spawn_edges (parent_thread_id text, child_thread_id text, status text)")
        for r in rows:
            r = dict({"rollout_path": paths.get(r["id"]), "updated_at": 1}, **r)
            con.execute(f"insert into threads ({','.join(r)}) values ({','.join('?' * len(r))})", list(r.values()))
        con.executemany("insert into thread_spawn_edges values (?, ?, 'open')", edges)
        con.commit(); con.close()
    return home


class ClaudeDiscovery(unittest.TestCase):
    """Which live Claude sessions get a tile, with which pane, and under which agent."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.sock, self.proc = os.path.join(self.d, "sock"), os.path.join(self.d, "proc")
        self.src = g.Source(os.path.join(self.d, "claude"), ["tmux", "-S", self.sock], proc_root=self.proc)

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, pid, start, ppid=1, env=None, session=True, **extra):
        fake_proc(self.proc, pid, "claude", self.d, env=env, ppid=ppid)
        write(os.path.join(self.proc, str(pid), "stat"),
              f"{pid} (claude) S {ppid} " + " ".join(["0"] * 17) + f" {start} 0")
        if session:
            write(os.path.join(self.d, "claude", "sessions", f"{pid}.json"), json.dumps(dict(
                {"pid": pid, "sessionId": f"s{pid}", "cwd": f"/w/p{pid}", "name": f"n{pid}", "status": "idle",
                 "procStart": str(start), "startedAt": start}, **extra)))

    def tmux(self, pane, sock=None):
        return {"TMUX": f"{sock or self.sock},1,0", "TMUX_PANE": pane}

    def tiles(self):
        snap = g.ProcSampler(self.proc)
        snap.sample()
        self.snap = snap
        return self.src.tiles(capture=False, proc_snapshot=snap)

    def test_pane_of_another_tmux_server(self):
        self.add(10, 100, env=self.tmux("%1"), tmux="u:@1.%1")
        self.add(20, 110, env=self.tmux("%1", "/other"), tmux="x:@1.%1")   # not our server's %1
        self.assertEqual({t.pid: t.pane for t in self.tiles()}, {10: "%1", 20: None})

    def test_unused_spare_is_hidden(self):
        self.add(10, 100, spare=True, kind="bg")
        self.assertEqual(self.tiles(), [])

    def test_nested_under_the_top_session(self):
        self.add(10, 100, env=self.tmux("%1"), tmux="u:@1.%1")
        self.add(20, 110, env=self.tmux("%2"), tmux="u:@2.%2")
        # a private tmux server started by 10's shell; its pane id exists on the user's server too
        self.add(30, 200, env=dict(self.tmux("%2", "/other"), CLAUDE_PID="10"), tmux="day:@0.%2")
        self.add(31, 210, ppid=30, session=False)            # daemon of 30 -> background session
        self.add(32, 220, ppid=31, kind="bg")
        self.add(40, 230, session=False, env={"CLAUDE_CODE_SESSION_ID": "s10"})   # detached rig, scrubbed child
        self.add(41, 240, ppid=40)
        ts = self.tiles()
        self.assertEqual([(t.id, t.kind) for t in ts], [("s:s10", "main"), ("s:s30", "sub"), ("s:s32", "sub"),
                                                        ("s:s41", "sub"), ("s:s20", "main")])
        for t in ts[1:4]:
            self.assertEqual((t.parent, t.pane, t.project, t.parent_label), ("s:s10", "%1", "p10", "n10"))
            self.assertIsNotNone(t.events)

    def test_inherited_pane_is_not_its_own(self):
        """claude -p / codex exec from an agent's shell carry that agent's TMUX_PANE."""
        inherited = self.tmux("%1")
        self.src.codex_dir = os.path.join(self.d, "codex")
        fake_proc(self.proc, 10, "codex", "/w/p10", env=inherited)      # the user's codex, in %1
        write(os.path.join(self.proc, "10", "stat"), "10 (codex) S 1 " + " ".join(["0"] * 17) + " 100 0")
        self.add(20, 200, ppid=10, env=inherited, tmux="u:@1.%1")        # its claude -p
        self.add(30, 300, ppid=20, env=dict(inherited, CLAUDE_PID="20"), tmux="u:@1.%1")   # and one by that
        self.add(40, 400, env=dict(self.tmux("%4"), CLAUDE_PID="20"), tmux="u:@4.%4")      # in its own window
        ts = {t.pid: t for t in self.tiles()}
        self.assertEqual({p: (t.kind, t.parent) for p, t in ts.items()},
                         {10: ("main", None), 20: ("sub", ts[10].id), 30: ("sub", ts[10].id), 40: ("main", None)})

    def test_stays_main(self):
        self.add(10, 100, env=dict(self.tmux("%1"), CLAUDE_PID="20"), tmux="u:@1.%1")   # has a pane here
        self.add(20, 90)                                      # plain terminal, started by nobody
        self.add(30, 80, env={"CLAUDE_PID": "20"})            # 20 is younger: a reused pid
        self.add(40, 120, env=dict(self.tmux("%1", "/other"), CLAUDE_PID="999"), tmux="x:@1.%1")   # launcher gone
        ts = {t.pid: t for t in self.tiles()}
        self.assertEqual({t.kind for t in ts.values()}, {"main"})
        self.assertEqual(ts[10].pane, "%1")

    def test_cpu_is_not_counted_twice(self):
        self.add(10, 100, env=self.tmux("%1"), tmux="u:@1.%1")
        self.add(20, 200, ppid=10)
        ts = self.tiles()
        self.snap.pct = lambda pids: sorted(pids)
        g.Metrics(self.snap, None).update(ts, sample=False)
        self.assertEqual([t.cpu for t in ts], [[10], [20]])


class CodexDiscovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        with open(os.path.join(FIX, "codex_rollout.jsonl")) as f:
            self.lines = f.read().split("\n")[:-1]
        self.sock = os.path.join(self.d, "tmux-sock")

    def tearDown(self):
        self.tmp.cleanup()

    def source(self, home, proc):
        return g.Source(os.path.join(self.d, "claude"), ["tmux", "-S", self.sock], codex_dir=home, proc_root=proc)

    def test_pid_to_thread_rollout_and_subagent(self):
        home = codex_home(self.d, {TID: self.lines, KID: self.lines[:12]},
                          rows=[{"id": TID, "name": "parser fix", "first_user_message": "Fix the parser",
                                 "model": "gpt-db", "thread_source": "user"},
                                {"id": KID, "agent_nickname": "Kant", "agent_path": "/root/fixtures",
                                 "thread_source": "subagent", "source": '{"subagent":{}}'}],
                          edges=[(TID, KID)])
        proc = os.path.join(self.d, "proc")
        lock = lambda t: os.path.join(home, "thread-writer-locks", t + ".lock")
        fake_proc(proc, 500, "codex", "/work/demo", held=[lock(TID)],
                  env={"TMUX": self.sock + ",1,0", "TMUX_PANE": "%7", "HOME": "/x"})
        fake_proc(proc, 501, "codex", "/work/demo", ppid=500)            # helper child: skipped
        fake_proc(proc, 502, "codex-code-mode", "/work/demo")            # other comm: ignored
        fake_proc(proc, 503, "codex", "/work/other", env={"TMUX": "/elsewhere,1,0", "TMUX_PANE": "%7"})
        tiles = self.source(home, proc).tiles(capture=False)
        self.assertEqual([t.id for t in tiles], ["x:" + TID, "xa:" + KID, "x:pid503"])
        main, sub, other = tiles
        self.assertEqual((main.cli, main.pane, main.pid, main.project, main.status), ("codex", "%7", 500, "demo", "busy"))
        self.assertEqual((main.label, main.prompt, main.model, main.ctx, main.ctx_max),
                         ("parser fix", "Fix the parser", "gpt-test", 41500, 258400))
        self.assertEqual(main.activity, "talking")
        self.assertIn("codex", g.strip_ansi(main.title))
        self.assertEqual((sub.kind, sub.parent, sub.label, sub.cli), ("sub", main.id, "Kant", "codex"))
        self.assertIsNone(other.pane)                     # its tmux server isn't ours
        self.assertIn("no thread yet", g.strip_ansi(other.title))

    def test_without_state_db_rollout_is_globbed(self):
        home = codex_home(self.d, {TID: self.lines})
        proc = os.path.join(self.d, "proc")
        fake_proc(proc, 500, "codex", "/work/demo", held=[os.path.join(home, "thread-writer-locks", TID + ".lock")])
        (t,) = self.source(home, proc).tiles(capture=False)
        self.assertEqual((t.id, t.prompt, t.label), ("x:" + TID, "Fix the parser", "demo"))
        self.assertTrue(t.path.endswith(TID + ".jsonl"))

    def test_disabled_and_broken(self):
        proc = os.path.join(self.d, "proc")
        fake_proc(proc, 500, "codex", "/work/demo")
        self.assertEqual(g.Source(os.path.join(self.d, "claude"), NO_TMUX, proc_root=proc).tiles(), [])
        src = self.source(os.path.join(self.d, "nocodex"), proc)
        with patch.object(src, "codex_tiles", side_effect=ValueError("odd")):
            (t,) = src.tiles(capture=False)
        self.assertEqual((t.id, t.status), ("err:codex500", "error"))


def agy_home(d, conv, statuses, summary=None):
    import sqlite3
    home = os.path.join(d, "agy")
    os.makedirs(os.path.join(home, "presence"))
    os.makedirs(os.path.join(home, "conversations"))
    open(os.path.join(home, "presence", conv + ".lock"), "w").close()
    db = os.path.join(home, "conversations", conv + ".db")
    con = sqlite3.connect(db)
    con.execute("create table steps (idx integer primary key, step_type integer, status integer, step_payload blob)")
    con.executemany("insert into steps values (?, 15, ?, x'0a00')", list(enumerate(statuses)))
    con.commit(); con.close()
    if summary is not None:
        con = sqlite3.connect(os.path.join(home, "conversation_summaries.db"))
        con.execute("create table conversation_summaries (conversation_id text, title text, status text,"
                    " not_fully_idle numeric)")
        con.execute("insert into conversation_summaries values (?, ?, ?, ?)", (conv,) + summary)
        con.commit(); con.close()
    write(os.path.join(home, "history.jsonl"), "\n".join(json.dumps(h) for h in [
        {"display": "/model", "conversationId": conv, "type": "slash_command"},
        {"display": "Check the exits", "conversationId": conv}]) + "\n")
    old = time.time() - 600
    os.utime(db, (old, old))
    return home, db


class AgyDiscovery(unittest.TestCase):
    CONV = "b7000000-0000-4000-8000-000000000001"

    def tiles(self, statuses, summary=None):
        with tempfile.TemporaryDirectory() as d:
            home, db = agy_home(d, self.CONV, statuses, summary)
            proc = os.path.join(d, "proc")
            fake_proc(proc, 700, "agy", "/work/Pine", held=[os.path.join(home, "presence", self.CONV + ".lock")])
            return g.Source(os.path.join(d, "claude"), NO_TMUX, agy_dir=home, proc_root=proc).tiles(capture=False)

    def test_idle_tile(self):
        (t,) = self.tiles([3, 3, 3], ("Exit study", "CASCADE_RUN_STATUS_IDLE", 0))
        self.assertEqual((t.id, t.cli, t.kind, t.status, t.project, t.label, t.prompt),
                         ("g:" + self.CONV, "agy", "main", "idle", "Pine", "Exit study", "Check the exits"))
        self.assertIn("3 steps", g.strip_ansi(t.title))
        self.assertEqual(t.tx, [])

    def test_busy_signals(self):
        self.assertEqual(self.tiles([3, 3, 8])[0].status, "busy")                           # step in progress
        self.assertEqual(self.tiles([3], ("t", "CASCADE_RUN_STATUS_RUNNING", 0))[0].status, "busy")
        self.assertEqual(self.tiles([3], ("t", "CASCADE_RUN_STATUS_IDLE", 1))[0].status, "busy")
        self.assertTrue(g.agy_busy([], {}, time.time() - 2, time.time()))                   # db just written

    def test_unreadable_db_is_idle_not_fatal(self):
        with tempfile.TemporaryDirectory() as d:
            home, db = agy_home(d, self.CONV, [3])
            write(db, "not a database")
            os.utime(db, (1, 1))
            proc = os.path.join(d, "proc")
            fake_proc(proc, 700, "agy", "/work/Pine", held=[os.path.join(home, "presence", self.CONV + ".lock")])
            (t,) = g.Source(os.path.join(d, "claude"), NO_TMUX, agy_dir=home, proc_root=proc).tiles(capture=False)
        self.assertEqual((t.status, t.label), ("idle", "Pine"))


def _vi(n):
    out = b""
    while True:
        b, n = n & 0x7f, n >> 7
        out += bytes([b | (0x80 if n else 0)])
        if not n:
            return out


def pb(*fields):
    """Tiny protobuf writer: (field number, value) pairs; int -> varint, str / bytes -> length-delimited."""
    out = b""
    for f, v in fields:
        if isinstance(v, int):
            out += _vi(f << 3) + _vi(v & ((1 << 64) - 1))
        else:
            v = v.encode() if isinstance(v, str) else v
            out += _vi(f << 3 | 2) + _vi(len(v)) + v
    return out


def agy_tool(cid, name, args, result=None, exit_code=None, error=None):
    """A GENERIC step body: metadata.tool_call (5.4) + generic (140) with result / terminal exit code."""
    res = []
    if result is not None:
        res.append((1, result))
    if exit_code is not None:
        res.append((3, pb((10, pb((3, pb((3, exit_code))))))))   # step_render_info.content_blocks.terminal
    body = [(5, pb((4, pb((1, cid), (2, name), (3, json.dumps(args)))))),
            (140, pb(*[(1, pb((1, k), (2, str(v)))) for k, v in args.items()], (2, pb(*res))))]
    if error:
        body.append((31, pb((2, error))))
    return body


def agy_rows():
    """Synthetic agy steps (idx, step_type, status, step_payload) covering every decoded kind."""
    S = lambda typ, status, *body: pb((1, typ), (4, status), *body)
    usage = (5, pb((9, pb((2, 1200), (5, 30000)))))          # metadata.model_usage
    return [
        (0, 14, 3, S(14, 3, (19, pb((2, "Check the exits"))))),
        (1, 15, 3, S(15, 3, usage, (20, pb((3, "thinking..."), (1, "Looking.\n"))))),
        (2, 132, 3, S(132, 3, *agy_tool("c1", "run_command", {"CommandLine": "rg -n exit src", "toolSummary": "x"},
                                         "Command exited with code 0.\n\nCommand output:\nsrc/a.py:1", 0))),
        (3, 132, 3, S(132, 3, *agy_tool("c2", "view_file", {"AbsolutePath": "file:///w/a.py"}, "Showing lines 1-3"))),
        (4, 132, 7, S(132, 7, *agy_tool("c3", "edit_file", {"Path": "/w/a.py"}, error="target not found"))),
        (5, 132, 3, S(132, 3, *agy_tool("c4", "run_command", {"CommandLine": "make check"},
                                         "Command exited with code 2.\n\nCommand output:\nFAIL", 2))),
        (6, 101, 3, S(101, 3, (114, pb((1, "[Message] task done"))))),          # task notification: skipped
        (7, 17, 3, S(17, 3, (24, pb((3, pb((2, "The stream was interrupted."))))))),
        (8, 132, 3, S(132, 3, *agy_tool("c5", "invoke_subagent", {"Subagents": [{"TypeName": "research"}],
                                                                  "toolSummary": "Launch 2 helpers"}, "ok"))),
        (9, 132, 3, S(132, 3, *agy_tool("c6", "manage_task", {"Action": "status"}, "Created At: t\nrunning"))),
        (10, 999, 3, b"\xff\xff\xff"),                                          # unknown type, junk blob
        (11, 132, 3, b"\x0a\x05ab"),                                            # truncated blob
        (12, 14, 3, S(14, 3, (19, pb((2, "and the docs"))))),
        (13, 15, 3, S(15, 3, (5, pb((9, pb((2, 900), (5, 40000))))), (20, pb((1, "Docs updated."))))),
        (14, 132, 2, S(132, 2, *agy_tool("c7", "search_web", {"query": "pine exits"}))),    # still running
    ]


class AgyParse(unittest.TestCase):
    def test_wire_reader(self):
        msg = pb((1, 150), (2, "hi"), (3, pb((4, -3))))
        self.assertEqual(g.pb_fields(msg), [(1, 150), (2, b"hi"), (3, pb((4, -3)))])
        self.assertEqual((g.pb_str(msg, 2), g.pb_int(msg, 3, 4), g.pb_int(msg, 9), g.pb_str(msg, 1)), ("hi", -3, None, ""))
        self.assertEqual(g.pb_fields(b"\x08\x96\x01\x12\x05ab"), [(1, 150)])     # truncated: stops, no raise
        self.assertEqual(g.pb_fields(b"\x0b\x08\x01"), [])                         # group wire type: stops
        self.assertEqual(g.pb_fields(b"\xff" * 12), [])                            # endless varint
        self.assertEqual(g.pb_fields(None), [])
        self.assertEqual(g.pb_fields(b"\x09" + b"\x01" * 8 + b"\x15\x02\x00\x00\x00"),
                         [(1, int.from_bytes(b"\x01" * 8, "little")), (2, 2)])      # fixed64, fixed32

    def test_events(self):
        info = {}
        ev = g.parse_agy(agy_rows(), info)
        self.assertEqual([e[:2] for e in ev if e[0] in ("user", "text")],
                         [("user", "Check the exits"), ("text", "Looking."), ("user", "and the docs"),
                          ("text", "Docs updated.")])                        # no thinking, no task notification
        self.assertEqual([(e[1], e[2], e[3], e[4]) for e in ev if e[0] == "tool"],
                         [("Bash", "rg -n exit src", "c1", "researching"), ("Read", "/w/a.py", "c2", "researching"),
                          ("Edit", "/w/a.py", "c3", "editing"), ("Bash", "make check", "c4", "testing"),
                          ("Agent", "Launch 2 helpers", "c5", "researching"), ("manage_task", "status", "c6", None),
                          ("WebSearch", "pine exits", "c7", "researching")])
        res = [(e[1], e[2], e[3]) for e in ev if e[0] == "result"]
        self.assertEqual(res, [("c1", "src/a.py:1", False), ("c2", "Showing lines 1-3", False),
                               ("c3", "target not found", True), ("c4", "FAIL", True),
                               (None, "The stream was interrupted.", True), ("c5", "ok", False), ("c6", "running", False)])
        self.assertEqual(info, {"ctx": 40900})                               # last model call: input + cache read
        self.assertEqual(g.classify(ev), "researching")                     # last event: the running web search
        self.assertEqual(g.parse_agy([(0, 132, 3, None), (1, 15, 3, "str")]), [])

    def test_db_cache_gen_metadata_and_first_prompt(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "c.db")
            con = sqlite3.connect(db)
            con.execute("create table steps (idx integer primary key, step_type integer, status integer, step_payload blob)")
            con.execute("create table gen_metadata (idx integer primary key, data blob)")
            con.executemany("insert into steps values (?, ?, ?, ?)", agy_rows()[:3])
            gen = pb((2, pb((1, 1))), (3, pb((1, 532), (28, "gem-test-high"))),
                     (1, pb((1, "system"), (19, "gem-test"), (9, pb((10, pb((1, 50000), (4, 400000))))))))
            con.execute("insert into gen_metadata values (0, ?)", (gen,))
            con.commit()
            ev, info = g.agy_transcript(db)
            self.assertEqual([e[0] for e in ev], ["user", "text", "tool", "result"])
            self.assertEqual((info["model"], info["ctx"], info["ctx_max"]), ("gem-test-high", 50000, 400000))
            self.assertEqual(info["steps"], [{"idx": 2, "status": 3}, {"idx": 1, "status": 3}, {"idx": 0, "status": 3}])
            self.assertIs(g.agy_transcript(db)[0], ev)                     # unchanged db: cached
            con.executemany("insert into steps values (?, ?, ?, ?)", agy_rows()[12:15])
            con.commit()
            os.utime(db, (time.time() + 5, time.time() + 5))
            with patch.object(g, "parse_agy", wraps=g.parse_agy) as p:
                ev2, info2 = g.agy_transcript(db)
            self.assertEqual(p.call_count, 3)                                # only the new steps decoded
            self.assertEqual(ev2[:4], ev)
            self.assertEqual(info2["steps"][0], {"idx": 14, "status": 2})
            self.assertEqual(g.agy_first_prompt(db), "Check the exits")
            con.close()


def agy_tree(d, conv, kid):
    """agy dir with a decoded main conversation and one subagent conversation (child summary row)."""
    import sqlite3
    home = os.path.join(d, "agy")
    os.makedirs(os.path.join(home, "presence"))
    os.makedirs(os.path.join(home, "conversations"))
    for c, rows in ((conv, agy_rows()), (kid, agy_rows()[:3])):
        open(os.path.join(home, "presence", c + ".lock"), "w").close()
        con = sqlite3.connect(os.path.join(home, "conversations", c + ".db"))
        con.execute("create table steps (idx integer primary key, step_type integer, status integer, step_payload blob)")
        con.executemany("insert into steps values (?, ?, ?, ?)", rows)
        con.commit(); con.close()
    con = sqlite3.connect(os.path.join(home, "conversation_summaries.db"))
    con.execute("create table conversation_summaries (conversation_id text, title text, status text, not_fully_idle numeric,"
                " agent_name text, parent_conversation_id text, last_modified_time datetime)")
    con.executemany("insert into conversation_summaries values (?, ?, ?, 0, ?, ?, 1)",
                    [(conv, "Exit study", "CASCADE_RUN_STATUS_IDLE", "", ""),
                     (kid, "", "CASCADE_RUN_STATUS_IDLE", "pine_helper", conv)])
    con.commit(); con.close()
    return home


class AgyTiles(unittest.TestCase):
    CONV, KID = "b7000000-0000-4000-8000-000000000001", "b7000000-0000-4000-8000-000000000002"

    def test_main_and_subagent_tiles(self):
        with tempfile.TemporaryDirectory() as d:
            home = agy_tree(d, self.CONV, self.KID)
            proc = os.path.join(d, "proc")
            locks = [os.path.join(home, "presence", c + ".lock") for c in (self.KID, self.CONV)]
            fake_proc(proc, 700, "agy", "/work/Pine", held=locks)   # also holds its subagent's lock
            tiles = g.Source(os.path.join(d, "claude"), NO_TMUX, agy_dir=home, proc_root=proc).tiles(capture=False)
        self.assertEqual([t.id for t in tiles], ["g:" + self.CONV, "ga:" + self.KID])
        main, sub = tiles
        self.assertEqual((main.status, main.activity, main.prompt, main.ctx, main.ctx_max, main.label),
                         ("busy", "researching", "Check the exits", 40900, g.CONTEXT_DEFAULT, "Exit study"))
        self.assertEqual(g.trail(main.tx)[-3:], ["researching", "talking", "researching"])
        self.assertIn("[read]", g.strip_ansi(main.title))
        self.assertEqual((sub.kind, sub.parent, sub.label, sub.cli, sub.prompt, sub.activity),
                         ("sub", main.id, "pine_helper", "agy", "Check the exits", "researching"))
        self.assertIn("pine_helper", g.strip_ansi(sub.title))


class ClaudeOnlyActions(unittest.TestCase):
    def app(self, cli="codex"):
        main = PT("x:1", sid=None, pane="%5")
        main.cli = cli
        sub = PT("xa:2", kind="sub", parent="x:1", pane="%5")
        sub.cli = cli
        app = g.App(FakeSource([main, sub]), NO_TMUX, None)
        app.io = FakeIO("")
        app.refresh()
        return app

    def test_files_refuse_ask_does_not(self):
        for cli in ("codex", "agy"):
            for sel in (0, 1):                        # the main tile and its subagent
                app = self.app(cli)
                app.sel = sel
                self.assertIsNone(app.key("files"), cli)
                self.assertTrue(app.msg_err)
                self.assertIn("Claude Code sessions only", app.msg)
                self.assertIn(cli, app.msg)
                self.assertIsNone(app.job)
                self.assertIsNone(app.files)
                self.assertEqual(app.key("a")[0], "edit")   # a works on them
                app.end_job("")

    def test_prompt_and_stash_send_open_the_editor(self):
        for cli in ("codex", "agy"):
            with tempfile.TemporaryDirectory() as d:
                app = self.app(cli)
                app.sel = 1                           # a subagent: its parent gets the prompt
                res = app.key("prompt")
                self.assertEqual(res[0], "edit", cli)
                self.assertEqual(app.job["target"].id, "x:1")
                app.end_job("")
                app.stash = g.Stash(os.path.join(d, "stash.jsonl"))
                app.stash.add("hello", PT())
                app.key("stash")
                app.stash_open["sel"] = app.stash.load()[0]["id"]
                res = app.key("a")
                self.assertEqual(res[0], "edit", cli)
                self.assertTrue(app.job["prefilled"] is False and app.job["stash_id"])
                app.end_job("")

    def test_cli_filter_field_and_tree_tag(self):
        app = self.app()
        self.assertTrue(g.matches({"cli": "codex"}, app.all[0]))
        self.assertFalse(g.matches({"cli": "claude"}, app.all[0]))
        self.assertTrue(g.matches({"cli": "claude"}, PT()))
        app.key("tree")
        self.assertIn("codex good job", g.strip_ansi("\n".join(app.frame(160, 30))))


# Codex / agy input boxes: synthetic screens in the shapes captured live (Codex 0.179.0, agy 1.6.1,
# 100 columns, coloured -e captures).
CX_BG = "\x1b[38;2;221;221;221m\x1b[48;2;44;44;44m"
CX_HINT = "\x1b[1m›\x1b[0m" + CX_BG + " \x1b[2mAsk Codex to do anything\x1b[0m" + CX_BG
CX_ABOVE = ["  >_ OpenAI Codex (v0.179.0)", "", "\x1b[48;2;54;54;54m",
            "\x1b[1;2m\x1b[38;2;221;221;221m› \x1b[0m\x1b[38;2;221;221;221m\x1b[48;2;54;54;54msay ok\x1b[39m",
            "", "", "\x1b[2m\x1b[49m• \x1b[0mok", "", "\x1b[2m  Worked for 5s • 8:16 PM", "\x1b[0m"]
CX_FOOTER = ["\x1b[39m\x1b[49m  GPT-6-Luna low · Read Only · 5h 96% left · Context 1% used · 14.1K in · 5 out",
             "  ← for agents · ? for shortcuts", "", ""]
RULE100 = "─" * 100
AG_ABOVE = ["      ▄▀▀▄        Antigravity CLI 1.6.1", "", "─" * 60, "> say ok", "", "  ok", ""]
AG_FOOTER = ["\x1b[38;5;109m? for shortcuts\x1b[39m" + " " * 57 + "auto · Gemini Hydrogen · low",
             "\x1b[2m\x1b[39mCtx\x1b[0m ░░░░░░░░ 3.8%/1.0M (in:19.5k out:19)", ""]


def cx_typed(text):
    """Codex composer lines for typed text (first line after the bold ›, then 2-space indents)."""
    lines = text.split("\n")
    return ["\x1b[1m›\x1b[0m" + CX_BG + " " + lines[0]] + ["  " + l if l else "" for l in lines[1:]]


def cx_screen(box, shaded=True, above=CX_ABOVE, footer=CX_FOOTER):
    if shaded:
        return list(above) + [CX_BG] + list(box) + [""] + list(footer)
    rule = "\x1b[38;2;128;128;128m" + RULE100
    return list(above) + [rule] + [l.replace(CX_BG, "\x1b[39m") for l in box] + [rule] + list(footer)


def ag_typed(text):
    lines = text.split("\n")
    return ["\x1b[38;5;111m>\x1b[39m " + lines[0]] + ["  " + l if l else "" for l in lines[1:]]


def ag_screen(box, above=AG_ABOVE, footer=AG_FOOTER):
    rule = "\x1b[38;5;238m" + RULE100
    return list(above) + [rule] + list(box) + [rule] + list(footer)


class CliBox(unittest.TestCase):
    def test_sgr_at(self):
        line = "\x1b[1m›\x1b[0m\x1b[48;5;1m ab\x1b[2mcd"
        self.assertEqual(g.sgr_at(line, 0), {"bold": "1"})
        self.assertEqual(g.sgr_at(line, 2), {"bg": "48;5;1"})
        self.assertEqual(g.sgr_at(line, 4), {"bg": "48;5;1", "dim": "2"})
        self.assertEqual(g.sgr_at("\x1b[48;5;1m", 0), {"bg": "48;5;1"})    # blank line: its escapes

    def test_codex_empty_typed_multiline(self):
        for shaded in (True, False):
            b = g.cli_box(cx_screen([CX_HINT], shaded), "codex", 100)       # the dim hint = empty
            self.assertEqual((b["text"], b["lines"], b["opaque"], b["cli"]), ("", ("",), False, "codex"), shaded)
            b = g.cli_box(cx_screen(cx_typed("Ask Codex to do anything"), shaded), "codex", 100)
            self.assertEqual(b["text"], "Ask Codex to do anything")         # typed: not dim
            b = g.cli_box(cx_screen(cx_typed("line one\nline two\n\nline four after blank"), shaded), "codex", 100)
            self.assertEqual(b["text"], "line one\nline two\n\nline four after blank", shaded)
            self.assertEqual(len(b["lines"]), 4)                             # padding line dropped

    def test_codex_wrap(self):
        cases = [("x" * 92 + " abcd\nefg", "x" * 92 + " abcd efg"),    # a word ends at the last column
                 ("x" * 90 + "\nabcdefg hij", "x" * 90 + " abcdefg hij"),
                 ("hello\n" + "a" * 97 + "\n" + "a" * 23 + " tail", "hello " + "a" * 120 + " tail"),
                 ("# Heading\n\n  indented code", "# Heading\n\n  indented code")]
        for screen_text, want in cases:
            self.assertEqual(g.cli_box(cx_screen(cx_typed(screen_text)), "codex", 100)["text"], want)

    def test_codex_placeholder_and_not_found(self):
        b = g.cli_box(cx_screen(cx_typed("[Pasted Content 2550 chars]")), "codex", 100)
        self.assertTrue(b["opaque"])
        self.assertTrue(g.paste_landed(b, "anything long"))
        self.assertFalse(g.paste_landed(g.cli_box(cx_screen(cx_typed("other")), "codex", 100), "mine"))
        # a dialog hides the composer: the bottom-most › is a past prompt, far from the footer
        dialog = CX_ABOVE + ["", "  Would you like to run the following command?", "", "  $ ls", "",
                             "› 1. Yes, proceed (y)", "  2. No (esc)", "", "  Press enter to confirm"]
        self.assertIsNone(g.cli_box(dialog, "codex", 100))
        self.assertIsNone(g.cli_box(["just output", "no box"], "codex", 100))
        # neither rules nor a background: not Codex's composer
        self.assertIsNone(g.cli_box(["› plain", "  GPT-6 · x"], "codex", 100))

    def test_agy(self):
        b = g.cli_box(ag_screen(["\x1b[38;5;111m>\x1b[39m"]), "agy")
        self.assertEqual((b["text"], b["width"], b["cli"]), ("", 100, "agy"))
        hint = "\x1b[38;5;111m>\x1b[39m \x1b[38;5;109mAuto mode: edits & safe commands auto-approved (shift+tab to cycle)\x1b[39m"
        self.assertEqual(g.cli_box(ag_screen([hint]), "agy")["text"], "")   # coloured hint = empty
        self.assertEqual(g.cli_box(ag_screen(ag_typed("say ok")), "agy")["text"], "say ok")
        b = g.cli_box(ag_screen(ag_typed("line one\nline two\n\nline four after blank")), "agy")
        self.assertEqual(b["text"], "line one\nline two\n\nline four after blank")
        # agy keeps a cell free after a word: 92 + space + 4 doesn't fit in 97, so it wrapped
        self.assertEqual(g.cli_box(ag_screen(ag_typed("x" * 92 + "\nabcd efg")), "agy")["text"], "x" * 92 + " abcd efg")
        self.assertEqual(g.cli_box(ag_screen(ag_typed("x" * 80 + " abcd\nefg")), "agy")["text"], "x" * 80 + " abcd\nefg")
        for ph in ("[Pasted text #1 +40 lines]", "[Pasted text #2 1500 chars]"):
            b = g.cli_box(ag_screen(ag_typed(ph)), "agy")
            self.assertTrue(b["opaque"] and g.paste_landed(b, "the long prompt"), ph)
        # an open slash-command menu below the box: no closing rule under its > line
        menu = AG_ABOVE + ["\x1b[38;5;238m" + RULE100, "> /model", "\x1b[38;5;238m" + RULE100,
                           "> /model  Set a model, or run a single prompt on another model",
                           "  ↑/↓ Navigate · enter Select · tab Complete"]
        self.assertIsNone(g.cli_box(menu, "agy"))

    def test_agy_queue_mode(self):
        with tempfile.TemporaryDirectory() as d:
            proc, agy = os.path.join(d, "proc"), os.path.join(d, "agy")
            os.makedirs(os.path.join(proc, "7"))
            os.makedirs(agy)
            os.symlink(d, os.path.join(proc, "7", "cwd"))

            def mode(argv, settings=None):
                with open(os.path.join(proc, "7", "cmdline"), "wb") as f:
                    f.write("\0".join(argv).encode() + b"\0")
                sp = os.path.join(agy, "settings.json")
                if settings is None:
                    if os.path.exists(sp):
                        os.unlink(sp)
                else:
                    with open(sp, "w") as f:
                        f.write(settings)
                return g.agy_queue_mode(7, agy, proc)
            self.assertEqual(mode(["agy"]), "queue")                         # no settings.json
            self.assertEqual(mode(["agy"], '{"model": "x"}'), "queue")
            self.assertEqual(mode(["agy"], '{"queuedMessages": "send-immediately"}'), "send-immediately")
            self.assertIsNone(mode(["agy"], '{"queuedMessages": "something-new"}'))
            self.assertIsNone(mode(["agy"], "{broken"))
            self.assertEqual(mode(["agy", "--settings", '{"queuedMessages":"queue"}'],
                                  '{"queuedMessages": "send-immediately"}'), "queue")   # --settings wins
            self.assertEqual(mode(["agy", "--settings", '{"queuedMessages":"send-immediately"}']), "send-immediately")
            with open(os.path.join(d, "mine.json"), "w") as f:
                f.write('{"queuedMessages": "send-immediately"}')
            self.assertEqual(mode(["agy", "--settings=mine.json"]), "send-immediately")   # relative to its cwd
            self.assertIsNone(mode(["agy", "--settings", "missing.json"]))

    def test_submit_key(self):
        t = PT()
        self.assertEqual(g.submit_key(t), "Enter")
        t.cli = "codex"
        self.assertEqual(g.submit_key(t), "Tab")
        t.cli = "agy"
        self.assertIsNone(g.submit_key(t))
        for m, k in (("queue", "Enter"), ("send-immediately", "M-m"), (None, None)):
            t.queue_mode = m
            self.assertEqual(g.submit_key(t), k)


class FakeCliIO(FakeIO):
    """FakeIO drawing a Codex / agy screen; submit keys record what was sent."""

    def __init__(self, cli, text=""):
        super().__init__(text, 100)
        self.cli = cli

    def box(self, pane):
        if self.boxless:
            return None
        if self.cli == "codex":
            return g.cli_box(cx_screen(cx_typed(self.text) if self.text else [CX_HINT]), "codex", 100)
        return g.cli_box(ag_screen(ag_typed(self.text)), "agy")

    def keys(self, pane, *keys):
        if keys in (("Enter",), ("Tab",), ("M-m",)):
            self.log.append(("keys", pane) + keys)
            self.log.append(("sent", self.text))
            self.text = ""
            return True
        self.log.append(("keys", pane) + keys)
        for k in keys:
            if k == "C-u":                    # agy: kills the last line (good enough here)
                self.text = "\n".join(self.text.split("\n")[:-1])
        return True


class CliPromptFlow(PromptFlow):
    def cli_app(self, io, cli, status, d, queue_mode="queue"):
        main = PT("x:1", sid="x:1", pane="%5", status=status)
        main.cli = cli
        main.queue_mode = queue_mode
        return self.app(io, tiles=[main], stash_dir=d)

    def send(self, cli, status, queue_mode="queue", text=""):
        with tempfile.TemporaryDirectory() as d:
            io = FakeCliIO(cli, text)
            app = self.cli_app(io, cli, status, d, queue_mode)
            self.assertEqual(app.io.clis, {"%5": cli})
            res = app.key("prompt")
            with open(res[1]) as f:
                body = f.read()
            self.edit(app, res, lambda b: b.replace(text, "say ok", 1) if text else "say ok\n" + b)
            app.send_job(sleep=lambda s: None)
            return io, app, body, app.stash.load()

    def test_codex_sends_with_tab_idle_and_busy(self):
        for status in ("idle", "busy"):
            io, app, body, stash = self.send("codex", status, text="half typed")
            self.assertIn("Last from Codex:", body)
            self.assertIn(("sent", "say ok"), io.log)
            self.assertIn(("keys", "%5", "Tab"), io.log)
            self.assertNotIn(("keys", "%5", "Enter"), io.log)               # Enter would steer a busy turn
            cleared = {k for e in io.log if e[0] == "keys" and len(e) > 3 for k in e[2:]}
            self.assertEqual(cleared, {"C-u", "C-k"})
            self.assertEqual(stash, [])
            self.assertEqual(app.msg, "sent to good job" + (" (queued)" if status == "busy" else ""))

    def test_agy_keys_by_queue_mode(self):
        for mode, key in (("queue", "Enter"), ("send-immediately", "M-m")):
            io, app, body, stash = self.send("agy", "busy", mode, text="a\nb")
            self.assertIn("Last from agy:", body)
            self.assertIn(("keys", "%5", key), io.log)
            self.assertIn(("sent", "say ok"), io.log)
            cleared = {k for e in io.log if e[0] == "keys" and len(e) > 3 for k in e[2:]}
            self.assertEqual(cleared, {"C-u"})                              # never C-k: approves a subagent
            self.assertEqual(stash, [])

    def test_agy_unknown_mode_refuses_while_busy(self):
        io, app, body, stash = self.send("agy", "busy", None, text="mine")
        self.assertIn("# Note: agy's queuedMessages setting can't be read", body)
        self.assertEqual(io.keys_after(0), [])                              # nothing typed or cleared
        self.assertEqual(io.text, "mine")
        self.assertEqual([e["text"] for e in stash], ["say ok"])
        self.assertTrue(app.msg_err and "not sending while it is busy" in app.msg)
        io, app, body, stash = self.send("agy", "idle", None)                # idle: Enter sends either way
        self.assertIn(("keys", "%5", "Enter"), io.log)
        self.assertEqual(stash, [])

    def test_codex_paste_placeholder_and_stuck(self):
        with tempfile.TemporaryDirectory() as d:
            io = FakeCliIO("codex")
            app = self.cli_app(io, "codex", "idle", d)
            io.paste = lambda pane, text: (setattr(io, "text", "[Pasted Content 2550 chars]"), True)[1]
            self.edit(app, app.key("prompt"), lambda b: "x" * 2550 + "\n" + b)
            app.send_job(sleep=lambda s: None)
            self.assertIn(("sent", "[Pasted Content 2550 chars]"), io.log)
            self.assertEqual(app.stash.load(), [])


def perf_sessions(d, panes):
    """A claude dir with one live session (this process) per pane."""
    for k, pane in enumerate(panes):
        write(os.path.join(d, "sessions", f"{k}.json"),
              {"pid": os.getpid(), "sessionId": f"S{k}", "cwd": "/x/p", "status": "idle",
               "tmux": f"s:@0.{pane}", "startedAt": k})


def perf_stat(root, pid, comm, ppid=1, start=7):
    """A full-length /proc/<pid>/stat (and comm) that ProcSampler can parse."""
    write(os.path.join(root, str(pid), "stat"),
          f"{pid} ({comm}) S {ppid} 0 0 0 0 " + " ".join(["0"] * 5) + f" 0 0 0 0 0 0 1 0 {start} 0 0\n")
    write(os.path.join(root, str(pid), "comm"), comm + "\n")


class TestPerfDataCapture(unittest.TestCase):
    PANES = ["%91", "%92", "%93", "%94"]

    def test_filter_picks_panes_and_others_get_placeholder(self):
        seen, calls = [], []
        def fake(self_, pane, cli="claude"):
            calls.append((pane, cli))
            return ("screen " + pane,)
        def pick(t):
            seen.append((t.id, t.lines))              # metadata only: not captured yet
            return t.pane in ("%91", "%93")
        with tempfile.TemporaryDirectory() as d:
            perf_sessions(d, self.PANES)
            with patch.object(g.Source, "capture", fake):
                tiles = g.Source(d, NO_TMUX).tiles(capture_filter=pick)
                self.assertEqual(sorted(calls), [("%91", "claude"), ("%93", "claude")])
                self.assertEqual([t.lines for t in tiles], [("screen %91",), ["(screen not captured)"],
                                                            ("screen %93",), ["(screen not captured)"]])
                self.assertEqual(len(seen), 4)
                self.assertTrue(all(lines is None for _, lines in seen))
                calls.clear()
                tiles = g.Source(d, NO_TMUX).tiles(capture=False, capture_filter=pick)
                self.assertEqual(calls, [])
                self.assertEqual(tiles[0].lines, ["(screen not captured in tree view)"])

    def test_captures_run_in_parallel(self):
        def slow(self_, pane, cli="claude"):
            time.sleep(0.2)
            return (pane,)
        with tempfile.TemporaryDirectory() as d:
            perf_sessions(d, self.PANES)
            with patch.object(g.Source, "capture", slow):
                t0 = time.monotonic()
                tiles = g.Source(d, NO_TMUX).tiles()
                took = time.monotonic() - t0
        self.assertEqual([t.lines for t in tiles], [(p,) for p in self.PANES])
        self.assertLess(took, 0.6)                            # serial would be >= 0.8 s

    def test_capture_errors_stay_per_tile(self):
        with tempfile.TemporaryDirectory() as d:
            perf_sessions(d, ["%91"])
            (t,) = g.Source(d, NO_TMUX).tiles()
        self.assertTrue(t.lines[0].startswith("(tmux capture failed"), t.lines)

    def test_tuple_lines_render(self):
        t = g.Tile("s:1", "main", "t", "idle", "%1", lines=("a", "b"))
        frame, _ = g.compose([t], 30, 6, 0, "")
        self.assertIn("a", "".join(frame))


class TestPerfDataScreenCache(unittest.TestCase):
    def test_unchanged_pane_reuses_lines(self):
        out = {"stdout": "hello\n\x1b[1mworld\n"}
        run = lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out["stdout"], stderr="")
        src = g.Source("/nonexistent", ["tmux", "-L", "aipanelperf"])
        with patch.object(g.subprocess, "run", side_effect=run), \
                patch.object(g, "carry_sgr", wraps=g.carry_sgr) as carry:
            a = src.capture("%1")
            b = src.capture("%1")
            self.assertIs(a, b)
            self.assertIsInstance(a, tuple)
            self.assertEqual(carry.call_count, 1)
            src.capture("%1", "codex")                        # another cli: its own entry
            self.assertEqual(carry.call_count, 2)
            out["stdout"] = "changed\n"
            self.assertEqual(src.capture("%1"), ("changed",))
            self.assertEqual(carry.call_count, 3)
            t = g.Tile("s:2", "main", "t", "idle", "%2")      # only %2 captured this tick
            src.capture_tiles([t])
            self.assertEqual(set(src.screens), {("%2", "claude")})


class TestPerfDataProc(unittest.TestCase):
    def test_sampler_reads_comm(self):
        with tempfile.TemporaryDirectory() as d:
            FakeProc(d).write(10, 1, 5, start=3)
            perf_stat(d, 11, "codex", ppid=10)
            ps = g.ProcSampler(root=d, clk=100, clock=Clock())
            ps.sample()
        self.assertEqual(ps.comm, {10: "a (weird) name", 11: "codex"})
        self.assertEqual(ps.cur[10], (1, 5, "3"))

    def test_cli_procs_from_snapshot(self):
        with tempfile.TemporaryDirectory() as d:
            proc = os.path.join(d, "proc")
            perf_stat(proc, 500, "codex")
            perf_stat(proc, 501, "codex", ppid=500)            # helper child: skipped
            perf_stat(proc, 502, "codex-code-mode")            # other comm: ignored
            perf_stat(proc, 503, "codex", ppid=502)
            src = g.Source(os.path.join(d, "claude"), NO_TMUX, codex_dir=os.path.join(d, "codex"), proc_root=proc)
            old = src.cli_procs()
            ps = g.ProcSampler(root=proc, clk=100, clock=Clock())
            ps.sample()
            with patch.object(g, "find_procs", side_effect=AssertionError("scanned")), \
                    patch.object(g, "proc_fields", side_effect=AssertionError("re-read")), \
                    patch.object(g.os, "listdir", side_effect=AssertionError("listdir")):
                new = src.cli_procs(ps)
        self.assertEqual(old, [(500, "codex"), (503, "codex")])
        self.assertEqual(new, old)

    def test_sessions_from_snapshot_and_cached_facts(self):
        class Snap:
            def __init__(self, root, cur):
                self.root, self.cur, self.comm = root, cur, {}
        with tempfile.TemporaryDirectory() as d:
            claude, proc = os.path.join(d, "claude"), os.path.join(d, "proc")
            write(os.path.join(claude, "sessions", "a.json"), {"pid": 4242, "sessionId": "A", "procStart": "77"})
            write(os.path.join(claude, "sessions", "b.json"), {"pid": 4243, "sessionId": "B", "procStart": "1"})
            write(os.path.join(claude, "sessions", "c.json"), {"pid": 4244, "sessionId": "C"})
            os.makedirs(os.path.join(proc, "4242"))
            with open(os.path.join(proc, "4242", "environ"), "wb") as f:
                f.write(b"A=1\0")
            src = g.Source(claude, NO_TMUX)
            snap = Snap(proc, {4242: (1, 0, "77"), 4243: (1, 0, "99")})
            with patch.object(g, "proc_start", side_effect=AssertionError("stat re-read")), \
                    patch.object(g, "is_ask_process", wraps=g.is_ask_process) as ask:
                got = [s["sessionId"] for _, s, _ in src.sessions(snap)]
                self.assertEqual(got, ["A"])                   # B: pid reused; C: not running
                src.sessions(snap)
                self.assertEqual(ask.call_count, 1)            # per (pid, starttime), not per tick
                src.tiles(capture=False, proc_snapshot=Snap(proc, {}))
                self.assertEqual(src.pfacts, {})               # pruned: the process is gone

    def test_metrics_update_without_sampling(self):
        ps = g.ProcSampler(root="/nonexistent", clk=100, clock=Clock())
        m = g.Metrics(ps)
        with patch.object(ps, "sample") as sample:
            m.update([], sample=False)
            sample.assert_not_called()
            m.update([])
            sample.assert_called_once()


class TestPerfDataSubagents(unittest.TestCase):
    def test_stale_meta_unopened_and_parsed_once(self):
        with tempfile.TemporaryDirectory() as d:
            sub = os.path.join(d, "projects", "-p", "S1", "subagents")
            write(os.path.join(d, "projects", "-p", "S1.jsonl"), "")
            for aid in ("agent-old", "agent-new"):
                write(os.path.join(sub, aid + ".meta.json"), {"agentType": "x", "description": aid})
                write(os.path.join(sub, aid + ".jsonl"), "")
            old = time.time() - g.SUB_MAX_AGE - 100
            os.utime(os.path.join(sub, "agent-old.jsonl"), (old, old))
            src = g.Source(d, NO_TMUX)
            opened = []
            real_open = open
            def spy(path, *a, **k):
                if "w" not in (a[0] if a else k.get("mode", "r")):
                    opened.append(str(path))              # reads only (the test's own write is not one)
                return real_open(path, *a, **k)
            with patch("builtins.open", spy):
                first = src.subagents("S1", time.time())
                second = src.subagents("S1", time.time())
                write(os.path.join(sub, "agent-new.meta.json"), {"agentType": "x", "description": "changed!"})
                third = src.subagents("S1", time.time())
        metas = [p for p in opened if p.endswith(".meta.json")]
        self.assertEqual([m[2]["description"] for m in first], ["agent-new"])
        self.assertEqual(second, first)
        self.assertEqual(third[0][2]["description"], "changed!")
        self.assertFalse(any("agent-old" in p for p in metas))
        self.assertEqual(len(metas), 2)                       # first call, then after the change


class TestPerfDataSqlite(unittest.TestCase):
    CONV, KID = AgyTiles.CONV, AgyTiles.KID

    def opens(self, spy, name):
        return sum(1 for c in spy.call_args_list if c.args[0].endswith(name))

    def test_agy_summaries_read_once_per_change(self):
        with tempfile.TemporaryDirectory() as d:
            home = agy_tree(d, self.CONV, self.KID)
            proc = os.path.join(d, "proc")
            fake_proc(proc, 700, "agy", "/work/Pine",
                      held=[os.path.join(home, "presence", c + ".lock") for c in (self.KID, self.CONV)])
            src = g.Source(os.path.join(d, "claude"), NO_TMUX, agy_dir=home, proc_root=proc)
            with patch.object(g, "ro_queries", wraps=g.ro_queries) as spy:
                a = src.tiles(capture=False)
                self.assertEqual(self.opens(spy, "conversation_summaries.db"), 1)
                b = src.tiles(capture=False)
                self.assertEqual(self.opens(spy, "conversation_summaries.db"), 1)
                db = os.path.join(home, "conversation_summaries.db")
                os.utime(db, (1, 1))
                src.tiles(capture=False)
                self.assertEqual(self.opens(spy, "conversation_summaries.db"), 2)
        self.assertEqual([t.id for t in a], ["g:" + self.CONV, "ga:" + self.KID])
        self.assertEqual([(t.id, t.label, t.status) for t in b], [(t.id, t.label, t.status) for t in a])

    def test_codex_state_db_cached_while_unchanged(self):
        with open(os.path.join(FIX, "codex_rollout.jsonl")) as f:
            lines = f.read().split("\n")[:-1]
        with tempfile.TemporaryDirectory() as d:
            home = codex_home(d, {TID: lines, KID: lines[:12]},
                              rows=[{"id": TID, "name": "parser fix", "thread_source": "user"},
                                    {"id": KID, "agent_nickname": "Kant", "thread_source": "subagent"}],
                              edges=[(TID, KID)])
            proc = os.path.join(d, "proc")
            fake_proc(proc, 500, "codex", "/work/demo", held=[os.path.join(home, "thread-writer-locks", TID + ".lock")])
            src = g.Source(os.path.join(d, "claude"), NO_TMUX, codex_dir=home, proc_root=proc)
            with patch.object(g, "ro_queries", wraps=g.ro_queries) as spy, \
                    patch.object(g, "codex_state_db", wraps=g.codex_state_db) as resolve:
                a = src.tiles(capture=False)
                n = self.opens(spy, "state_5.sqlite")
                self.assertGreater(n, 0)
                self.assertEqual(resolve.call_count, 1)        # once per tick, not per query
                b = src.tiles(capture=False)
                self.assertEqual(self.opens(spy, "state_5.sqlite"), n)
        self.assertEqual([t.id for t in a], ["x:" + TID, "xa:" + KID])
        self.assertEqual([(t.id, t.label) for t in b], [(t.id, t.label) for t in a])


class PerfUISource:
    """Source with the capture_filter / proc_snapshot contract: fresh tiles per call, captured
    screens as tuples, uncaptured ones marked; records (capture, capture_filter) per call."""

    def __init__(self, n=6, projects=("P1", "P2"), delay=0.0):
        self.n, self.projects, self.delay, self.calls, self.fail = n, projects, delay, [], 0
        self.started, self.ended = [], []

    def make(self):
        return [g.Tile(f"s:{i}", "main", f"tile {i}", "idle", f"%{i}", project=self.projects[i % len(self.projects)],
                       sid=f"S{i}", mtime=i) for i in range(self.n)]

    def tiles(self, capture=True, capture_filter=None, proc_snapshot=None):
        self.calls.append((capture, capture_filter))
        self.started.append(time.monotonic())
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            self.fail -= 1
            self.ended.append(time.monotonic())
            raise RuntimeError("boom")
        out = self.make()
        for t in out:
            if capture and (capture_filter is None or capture_filter(t)):
                t.lines = (f"screen of {t.id}", "second line")
            else:
                t.lines = ("(screen not captured)",)
        self.ended.append(time.monotonic())
        return out


class FakeStash:
    def __init__(self, entries):
        self.entries = entries

    def load(self):
        return list(self.entries)


class TestPerfUIRefreshSplit(unittest.TestCase):
    def app(self):
        app = g.App(PerfUISource(), NO_TMUX, filters_path="/nonexistent/filters.json")
        app.stash = FakeStash([{"id": "e1", "sid": "S1"}, {"id": "e2", "sid": "S1"}, {"id": "e3", "sid": "S4"}])
        app.asks = {"a1": g.Ask(id="a1", target_id="s:2")}
        return app

    def state(self, app):
        return ([t.id for t in app.all], [t.id for t in app.tiles], [f["name"] for f in app.filters],
                app.sel, app.sel_id, [(t.id, t.stash_n, t.ask_n, t.lines) for t in app.all])

    def test_apply_of_collect_is_refresh(self):
        a, b = self.app(), self.app()
        a.refresh()
        b.apply_refresh(b.collect_refresh())
        self.assertEqual(self.state(a), self.state(b))
        st = {t.id: (t.stash_n, t.ask_n) for t in a.all}
        self.assertEqual(st["s:1"], (2, 0))
        self.assertEqual(st["s:4"], (1, 0))
        self.assertEqual(st["s:2"], (0, 1))
        self.assertIn("Project · P2", [f["name"] for f in a.filters])

    def test_collect_leaves_ui_state_alone(self):
        app = self.app()
        app.refresh()
        app.sel, app.sel_id = 2, "s:2"
        done = g.Ask(id="d", question="why", status="done")
        app.done_queue.append(done)
        keys = ("all", "tiles", "filters", "filter", "active", "sel", "sel_id", "zoom", "view", "msg",
                "captured", "picker", "files", "card_pos")
        before = {k: getattr(app, k) for k in keys}
        lines = [t.lines for t in app.all]
        snap = app.collect_refresh(view="grid", filter_match={"project": "P1"}, zoom_id=None, capture_needed=True)
        for k in keys:
            self.assertIs(getattr(app, k), before[k], k)
        self.assertEqual([t.lines for t in app.all], lines)
        self.assertEqual(app.done_queue, [done])                # messages are apply_refresh's job
        self.assertEqual(snap["params"]["filter_match"], {"project": "P1"})
        self.assertTrue(snap["params"]["selective"])

    def test_refresh_after_collect_error_keeps_state(self):
        app = self.app()
        app.refresh()
        app.src.fail = 1
        with self.assertRaises(RuntimeError):
            app.collect_refresh()
        self.assertFalse(app.collect_lock.locked())
        self.assertEqual(len(app.all), 6)


class TestPerfUICapture(unittest.TestCase):
    def setUp(self):
        self.src = PerfUISource()
        self.app = g.App(self.src, NO_TMUX, filters_path="/nonexistent/filters.json")
        self.app.refresh()

    def captured(self, snap):
        return [t.id for t in snap["tiles"] if t.lines[0] != "(screen not captured)"]

    def test_only_filtered_tiles_captured(self):
        self.app.set_filters([{"name": "P2", "match": {"project": "P2"}}])
        snap = self.app.collect_refresh()
        cap, cf = self.src.calls[-1]
        self.assertTrue(cap)
        self.assertEqual(self.captured(snap), ["s:1", "s:3", "s:5"])
        self.assertFalse(cf(g.Tile("s:0", "main", "", "idle", "%0", project="P1")))

    def test_only_zoomed_tile_captured(self):
        self.app.zoom = "s:4"
        snap = self.app.collect_refresh()
        self.assertEqual(self.captured(snap), ["s:4"])

    def test_tree_and_overlays_capture_nothing(self):
        for setup in (lambda a: setattr(a, "view", "tree"), lambda a: setattr(a, "files", {"x": 1}),
                      lambda a: setattr(a, "asks_open", {"sel": None, "pos": []}),
                      lambda a: setattr(a, "stash_open", {"sel": None, "pos": []}),
                      lambda a: setattr(a, "ask_out", {"id": "x", "top": None})):
            app = g.App(self.src, NO_TMUX, filters_path="/nonexistent/filters.json")
            setup(app)
            snap = app.collect_refresh()
            self.assertEqual(self.src.calls[-1][0], False)
            self.assertEqual(self.captured(snap), [])
            self.assertFalse(snap["params"]["capture"])

    def test_stale_snapshot_triggers_a_refresh(self):
        hits = []
        self.app.trigger_refresh = lambda: hits.append(1)
        self.app.apply_refresh(self.app.collect_refresh(zoom_id="s:4"))   # collected while zoomed
        self.assertEqual(hits, [1])                             # the grid shows all 6 now
        self.app.apply_refresh(self.app.collect_refresh())
        self.assertEqual(hits, [1])
        self.app.apply_refresh(self.app.collect_refresh(view="tree"))
        self.assertEqual(hits, [1, 1])

    def test_unzoom_and_wider_filter_reveal_uncaptured(self):
        self.app.zoom = "s:4"
        self.app.refresh()
        self.assertFalse(self.app.capture_missing())
        self.app.key("tab")                                    # unzoom: 5 tiles without a screen
        self.assertTrue(self.app.capture_missing())
        self.app.set_filters([{"name": "P1", "match": {"project": "P1"}}])
        self.app.refresh()
        self.assertFalse(self.app.capture_missing())
        self.app.set_filters([])
        self.assertTrue(self.app.capture_missing())
        self.app.key("tree")                                   # the tree needs no screens
        self.assertFalse(self.app.capture_missing())

    def test_tree_key_triggers_instead_of_refreshing(self):
        hits = []
        self.app.trigger_refresh = lambda: hits.append(1)
        n = len(self.src.calls)
        self.app.key("tree")
        self.assertEqual((hits, len(self.src.calls)), ([1], n))
        self.app.trigger_refresh = None
        self.app.key("tree")                                   # no worker: synchronous as before
        self.assertEqual(len(self.src.calls), n + 1)
        self.assertEqual(self.app.view, "grid")

    def test_old_style_source_captures_all(self):
        app = g.App(FakeSource([T("s:a"), T("s:b", project="Q")]), NO_TMUX)
        app.refresh()
        app.set_filters([{"name": "Q", "match": {"project": "Q"}}])
        self.assertFalse(app.captured["selective"])
        app.set_filters([])
        self.assertFalse(app.capture_missing())


class TestPerfUIBoxCache(unittest.TestCase):
    def setUp(self):
        g._box_cache.clear()
        self.app = g.App(PerfUISource(n=20), NO_TMUX, filters_path="/nonexistent/filters.json")
        self.app.refresh()

    def misses(self, fn):
        with patch.object(g, "box", wraps=g.box) as spy:
            fn()
        return spy.call_count

    def test_selection_move_redraws_two_tiles(self):
        self.assertEqual(self.misses(lambda: self.app.frame(200, 50)), 20)
        self.assertEqual(self.misses(lambda: self.app.frame(200, 50)), 0)
        self.app.key("right")
        self.assertEqual(self.misses(lambda: self.app.frame(200, 50)), 2)
        self.app.key("down")                                   # tile 1 unselected is still cached
        self.assertEqual(self.misses(lambda: self.app.frame(200, 50)), 1)

    def test_every_input_invalidates(self):
        app = self.app
        app.frame(200, 50)
        t = app.tiles[5]
        changes = [lambda: setattr(t, "lines", ("new screen",)),
                   lambda: setattr(t, "title", "renamed"),
                   lambda: setattr(t, "status", "busy"),
                   lambda: setattr(t, "cpu", 42.0),
                   lambda: setattr(t, "gpu", (10.0, 512)),
                   lambda: setattr(t, "ctx", 1000) or setattr(t, "ctx_max", 200000),
                   lambda: setattr(t, "stash_n", 2),
                   lambda: setattr(t, "ask_n", 1)]
        for ch in changes:
            ch()
            self.assertEqual(self.misses(lambda: app.frame(200, 50)), 1)
        self.assertEqual(self.misses(lambda: app.frame(201, 50)), 4)    # one column got wider

    def test_cached_frame_equals_uncached(self):
        self.app.tiles[3].events = [("text", "hello **there**")]
        self.app.tiles[3].lines = None
        first = self.app.frame(200, 50)
        cached = self.app.frame(200, 50)
        g._box_cache.clear()
        self.assertEqual(cached, self.app.frame(200, 50))
        self.assertEqual(first, cached)
        self.assertTrue(all(g.dwidth(r) == 200 for r in cached))

    def test_tuple_bodies(self):
        lines = g.box("t", ("a", "b"), 10, 6, "idle", False)
        self.assertEqual(len(lines), 6)
        self.assertTrue(all(g.dwidth(l) == 10 for l in lines))


class TestPerfUIPositions(unittest.TestCase):
    def app(self, n=8):
        app = g.App(PerfUISource(n=n, projects=("P1", "P2", "P3")), NO_TMUX, filters_path="/nonexistent/f.json")
        app.refresh()
        return app

    def test_tree_move_reuses_frame_positions(self):
        app = self.app()
        app.key("tree")
        app.frame(160, 40)
        with patch.object(g, "cards_view", wraps=g.cards_view) as spy:
            app.key("down")
            self.assertEqual(spy.call_count, 0)
            moved = app.sel
            app.all[0].status = "busy"                         # reorders the cards: recompute
            app.key("down")
            self.assertEqual(spy.call_count, 1)
        self.assertNotEqual(moved, 0)

    def test_tree_key_before_any_frame(self):
        app = self.app()
        app.key("tree")
        with patch.object(g, "cards_view", wraps=g.cards_view) as spy:
            app.key("down")
        self.assertEqual(spy.call_count, 1)
        self.assertNotEqual(app.sel, 0)

    def test_files_move_reuses_frame_positions(self):
        app = self.app()
        files = [{"path": f"/r/d/f{i}.py", "rel": f"d/f{i}.py", "edits": 1, "state": "nogit", "plus": None,
                  "minus": None, "agent": (1, 0), "missing": False} for i in range(4)]
        app.files = {"tile": app.tiles[0], "mode": "tree", "reads": False, "sel": None, "pos": [],
                     "model": {"files": files, "reads": [], "root": "/r"}}
        app.frame(160, 40)
        first = app.files["sel"]
        with patch.object(g, "files_view", wraps=g.files_view) as spy:
            app.key("down")
            self.assertEqual(spy.call_count, 0)
            self.assertNotEqual(app.files["sel"], first)
            app.key("tree")                                    # flat mode: other positions
            app.key("down")
            self.assertGreater(spy.call_count, 0)

    def test_asks_move_reuses_frame_positions(self):
        app = self.app()
        app.asks = {f"a{i}": g.Ask(id=f"a{i}", question=f"q{i}", target={"project": "P"}, started=100 + i,
                                   status="done") for i in range(3)}
        app.key("asks")
        app.frame(160, 40)
        first = app.asks_open["sel"]
        with patch.object(g, "asks_view", wraps=g.asks_view) as spy:
            app.key("down")
            self.assertEqual(spy.call_count, 0)
        self.assertNotEqual(app.asks_open["sel"], first)

    def test_stash_move_reuses_frame_positions(self):
        app = self.app()
        app.stash = FakeStash([{"id": f"e{i}", "project": "P", "updated": 100 + i, "text": f"t{i}",
                                "sid": "S0", "session": "s"} for i in range(3)])
        app.key("stash")
        app.frame(160, 40)
        first = app.stash_open["sel"]
        with patch.object(g, "stash_view", wraps=g.stash_view) as spy:
            app.key("down")
            self.assertEqual(spy.call_count, 0)
            self.assertNotEqual(app.stash_open["sel"], first)
            app.stash.entries.append({"id": "e9", "project": "Q", "updated": 999, "text": "x", "sid": "S0"})
            app.key("down")
            self.assertEqual(spy.call_count, 1)


class TestPerfUIRunTty(unittest.TestCase):
    """run_tty on a pty: keys are handled while a slow refresh runs on the worker thread."""

    def drive(self, app, script, interval, **kw):
        import fcntl, io, struct, termios, threading
        master, slave = os.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 160, 0, 0))
        stdin = os.fdopen(slave, "rb", buffering=0)
        stdout = io.TextIOWrapper(os.fdopen(os.dup(slave), "wb"))
        stop = threading.Event()

        def drain():
            while not stop.is_set():
                try:
                    if not os.read(master, 65536):
                        return
                except OSError:
                    return
        threading.Thread(target=drain, daemon=True).start()
        th = threading.Thread(target=script, args=(lambda b: os.write(master, b),), daemon=True)
        sigs = {s: g.signal.getsignal(s) for s in (g.signal.SIGINT, g.signal.SIGWINCH, g.signal.SIGTERM)}
        try:
            with patch.object(sys, "stdin", stdin), patch.object(sys, "stdout", stdout):
                th.start()
                g.run_tty(app, interval, **kw)
        finally:
            for s, h in sigs.items():
                g.signal.signal(s, h)
            stop.set()
            th.join(3)
            stdout.close()
            stdin.close()
            os.close(master)

    def test_keys_handled_while_refresh_is_slow(self):
        src = PerfUISource(n=6)
        app = g.App(src, NO_TMUX, filters_path="/nonexistent/f.json")
        app.refresh()
        src.delay = 1.0
        log = []
        key, frame = app.key, app.frame
        app.key = lambda k: (log.append(("key", k, time.monotonic())), key(k))[1]
        app.frame = lambda W, H: (log.append(("frame", None, time.monotonic())), frame(W, H))[1]

        def script(send):
            deadline = time.monotonic() + 3
            while len(src.started) < 2 and time.monotonic() < deadline:   # the slow refresh began
                time.sleep(0.01)
            for _ in range(3):
                send(b"l")
                time.sleep(0.05)
            time.sleep(0.1)
            send(b"q")
        t0 = time.monotonic()
        self.drive(app, script, interval=0.05)
        self.assertLess(time.monotonic() - t0, 2.5)
        keys = [e for e in log if e[0] == "key"]
        self.assertEqual([k for _, k, _ in keys], ["right"] * 3 + ["quit"])
        slow_start = src.started[1]
        self.assertTrue(all(ts - slow_start < 0.7 for _, _, ts in keys))   # long before the 1 s refresh ends
        frames_after_keys = [ts for e, _, ts in log if e == "frame" and keys[0][2] < ts < slow_start + 0.7]
        self.assertGreaterEqual(len(frames_after_keys), 3)
        self.assertEqual(app.sel, 3)
        self.assertEqual(log[0][0], "frame")                   # drawn at once on entry

    def test_snapshots_applied_and_errors_survived(self):
        src = PerfUISource(n=4)
        app = g.App(src, NO_TMUX, filters_path="/nonexistent/f.json")
        app.refresh()
        src.fail = 1
        msgs = []
        say = app.say
        app.say = lambda m, err=False: (msgs.append(m), say(m, err))[1]

        def script(send):
            deadline = time.monotonic() + 3
            while len(src.ended) < 4 and time.monotonic() < deadline:   # an error, then good ones
                time.sleep(0.01)
            time.sleep(0.1)
            send(b"q")
        self.drive(app, script, interval=0.02)
        self.assertTrue(any(m.startswith("refresh failed: RuntimeError") for m in msgs))
        self.assertGreaterEqual(len(src.ended), 4)
        self.assertEqual(len(app.all), 4)


# ---------------------------------------------------------------- cold startup


def _ref_get(b, *path):
    """pb_get as it was before _pb_scan: pb_fields at every step (the reference)."""
    vals = [b]
    for f in path:
        vals = [v for x in vals if isinstance(x, bytes) for k, v in g.pb_fields(x) if k == f]
    return vals


def _ref_str(b, *path):
    v = [x for x in _ref_get(b, *path) if isinstance(x, bytes)]
    return v[-1].decode("utf-8", "replace") if v else ""


def _ref_int(b, *path):
    v = [x for x in _ref_get(b, *path) if isinstance(x, int)]
    return None if not v else (v[-1] - (1 << 64) if v[-1] >= 1 << 63 else v[-1])


def _ref_agy_step(idx, step_type, status, payload):
    """agy_step as it was (rescanning the payload per AGY_FIELDS path): the equivalence oracle."""
    kind, F = g.AGY_STEP_TYPES.get(step_type), g.AGY_FIELDS
    p = payload if isinstance(payload, bytes) else b""
    if kind == "user":
        txt = (_ref_str(p, *F["user"]) or _ref_str(p, *F["query"])
               or "\n".join(x.decode("utf-8", "replace") for x in _ref_get(p, *F["items"]) if isinstance(x, bytes)))
        return ([("user", txt.strip())] if txt.strip() else []), None
    if kind == "planner":
        txt = (_ref_str(p, *F["modified"]) or _ref_str(p, *F["response"])).strip()
        u = (_ref_get(p, *F["usage"]) or [b""])[-1]
        n = sum(_ref_int(u, k) or 0 for k in (2, 4, 5))
        return ([("text", txt)] if txt else []), (n or None)
    if kind == "error":
        d = (_ref_get(p, *F["error_msg"]) or [b""])[-1]
        txt = (_ref_str(d, 1) or _ref_str(d, 2)).strip()
        return ([("result", None, txt, True)] if txt else []), None
    if kind != "generic" or not (_ref_get(p, *F["call"]) or _ref_get(p, F["args"][0])):
        return [], None
    call = (_ref_get(p, *F["call"]) or [b""])[-1]
    name, cid = _ref_str(call, 2) or "?", _ref_str(call, 1) or f"agy-step-{idx}"
    try:
        inp = json.loads(_ref_str(call, 3))
    except Exception:
        inp = None
    if not isinstance(inp, dict):
        inp = {_ref_str(e, 1): _ref_str(e, 2) for e in _ref_get(p, *F["args"])}
    claude, keys = g.AGY_TOOLS.get(name, (name, ()))
    arg = next((g._str(inp.get(k)) for k in keys if g._str(inp.get(k)).strip()), "")
    arg = g.re.sub(r"^file://", "", arg) or g._str(inp.get("toolSummary")) or g.tool_arg(
        {k: v for k, v in inp.items() if k not in ("toolAction", "toolSummary")})
    if claude == "Bash":
        act = g.bash_activity(arg)
    elif claude == "Agent":
        subs = inp.get("Subagents") if isinstance(inp.get("Subagents"), list) else []
        act = g.tool_activity("Agent", {"subagent_type": " ".join(
            g._str(s.get("TypeName")) for s in subs if isinstance(s, dict))})
    else:
        act = g.tool_activity(claude, inp)
    ev = [("tool", claude, " ".join(arg.split()), cid, act)]
    if status in g.AGY_STEP_DONE:
        err = (_ref_get(p, *F["error"]) or [None])[-1]
        txt = _ref_str(p, *F["result"]) or (_ref_str(err, 2) or _ref_str(err, 1) if err is not None else "")
        code = _ref_int(p, *F["exit"])
        m = g._AGY_RESULT_HEAD.match(txt)
        if m and code is None and m.group(1):
            code = int(m.group(1))
        ev.append(("result", cid, txt[m.end():] if m else txt,
                   status in g.AGY_STEP_FAILED or err is not None or code not in (None, 0)))
    return ev, None


def _safe(fn, *a):
    try:
        return fn(*a)
    except Exception as e:
        return ("raised", type(e).__name__)


def _fixed(f, wt, v):
    return g_vi(f << 3 | wt) + v.to_bytes(8 if wt == 1 else 4, "little")


def g_vi(n):
    return _vi(n)


class PbScan(unittest.TestCase):
    def blobs(self):
        import random
        rnd = random.Random(7)
        msgs = [pb((1, 150), (2, "hi"), (3, pb((4, -3))), (2, "again"), (140, "far field"), (19, 5)),
                _fixed(1, 1, 2 ** 63 + 5) + _fixed(5, 5, 7) + pb((1, 1), (5, "x")) + _fixed(1, 1, 3),
                pb((2, "x" * 300), (1, 2 ** 64 - 1), (2, b"\x00\xff")),      # 2-byte length, max varint
                b"\x0b\x08\x01", b"\xff" * 12, b"\x08" + b"\x80" * 9 + b"\x01", b"\x08" + b"\x80" * 10 + b"\x01",
                b"\x00\x01", b"", b"\x12\x05ab", b"\x09\x01\x02"]
        msgs += [r[3] for r in agy_rows()]
        out = []
        for m in msgs:
            out += [m] + [m[:k] for k in range(len(m)) if k % 3 == 0 or len(m) < 40]   # truncations
        out += [bytes(rnd.randrange(256) for _ in range(rnd.randrange(1, 40))) for _ in range(400)]
        return out

    def test_scan_matches_pb_fields(self):
        for b in self.blobs():
            ref = g.pb_fields(b)
            for f in (1, 2, 3, 5, 19, 140):
                self.assertEqual(g._pb_scan(b, f), [v for k, v in ref if k == f], (b, f))
            want = {1, 2, 5, 140}
            self.assertEqual(g._pb_scan(b, want), {f: [v for k, v in ref if k == f] for f in want}, b)
        self.assertEqual(g._pb_scan(None, {1}), {1: []})
        self.assertEqual(g._pb_scan("str", 1), [])
        self.assertEqual(g._pb_scan(bytearray(pb((1, 5))), 1), [5])

    def test_get_str_int_match_reference(self):
        paths = [(1,), (2,), (3, 4), (5, 4, 2), (19, 2), (140, 2, 1), (140, 2, 3, 10, 3, 3), (20, 9, 5), ()]
        for b in self.blobs() + [bytearray(b"\x08\x01"), None, 5]:
            for path in paths:
                self.assertEqual(g.pb_get(b, *path), _ref_get(b, *path), (b, path))
                self.assertEqual(g.pb_str(b, *path), _ref_str(b, *path), (b, path))
                self.assertEqual(g.pb_int(b, *path), _ref_int(b, *path), (b, path))

    def test_unwanted_large_field_is_skipped_uncopied(self):
        big = b"z" * 2_000_000
        made = []

        class Spy(bytes):                                    # records every slice taken of it
            def __getitem__(self, k):
                if isinstance(k, slice):
                    made.append(k.stop - k.start)
                return super().__getitem__(k)
        msg = Spy(pb((2, big), (1, 7), (2, big), (1, 8)) + _fixed(3, 1, 9))
        self.assertEqual(g._pb_scan(msg, 1), [7, 8])
        self.assertEqual(made, [])                           # nothing sliced for fields 2 / 3
        self.assertEqual(g._pb_scan(msg, {1, 5}), {1: [7, 8], 5: []})
        self.assertEqual(made, [])
        self.assertEqual(g._pb_scan(msg, {2, 3}), {2: [big, big], 3: [9]})
        self.assertEqual(made, [len(big), len(big), 8])

    def test_agy_step_matches_reference(self):
        import random
        rnd = random.Random(3)
        rows = agy_rows()
        cases = []
        for idx, typ, st, p in rows:
            cases.append((idx, typ, st, p))
            for t in (14, 15, 17, 132):
                cases.append((idx, t, st, p))                # every decoder over every kind of blob
                cases.append((idx, t, 7, p))
            for k in range(0, len(p), 5):
                cases.append((idx, typ, st, p[:k]))          # truncated
            for _ in range(20):                              # one corrupted byte
                b = bytearray(p)
                if b:
                    b[rnd.randrange(len(b))] = rnd.randrange(256)
                cases.append((idx, typ, st, bytes(b)))
        dup = pb((1, 132), (5, pb((4, pb((1, "a"), (2, "run_command"), (3, '{"CommandLine": "ls"}'))))),
                 (5, pb((4, pb((1, "b"), (2, "view_file"))))), (31, pb((1, "first"))), (31, pb((2, "second"))),
                 (140, pb((1, pb((1, "AbsolutePath"), (2, "/x"))), (2, pb((1, "out1"))))),
                 (140, pb((2, pb((1, "out2"), (3, pb((10, pb((3, pb((3, 4))))))))))))
        cases += [(1, 132, 3, dup), (2, 132, 3, pb((140, pb((1, pb((1, "k"), (2, "v"))))))),
                  (3, 14, 3, pb((19, pb((3, pb((1, "a"))), (3, pb((1, "b"))))), (19, pb((3, pb((1, "c"))))))),
                  (4, 15, 3, pb((5, pb((9, pb((2, 1), (4, 2), (5, 3))))), (5, pb((9, pb((2, 10))))))),
                  (5, 17, 3, pb((24, pb((3, pb((1, " boom ")))))))]
        for c in cases:
            self.assertEqual(_safe(g.agy_step, *c), _safe(_ref_agy_step, *c), c)
        self.assertEqual(g.agy_step(1, 132, 3, dup)[0][1][2], "out2")

    def test_agy_gen_single_scan_matches_reference(self):
        import sqlite3
        F = g.AGY_FIELDS
        datas = [pb((2, pb((1, 1))), (3, pb((1, 532), (28, "gem-high"))),
                    (1, pb((1, "s" * 100_000), (19, "gem"), (9, pb((10, pb((1, 50000), (4, 400000)))))))),
                 pb((1, pb((19, "only-response"), (9, pb((10, pb((4, 9))))))), (1, pb((9, pb((10, pb((1, 3)))))))),
                 pb((1, pb((9, pb((10, pb((1, 0), (4, -1)))))))), b"\x0a\x05ab", b""]
        with tempfile.TemporaryDirectory() as d:
            for k, data in enumerate(datas):
                db = os.path.join(d, f"{k}.db")
                con = sqlite3.connect(db)
                con.execute("create table gen_metadata (idx integer primary key, data blob)")
                con.execute("insert into gen_metadata values (0, ?)", (data,))
                con.commit(); con.close()
                want = {}
                model = _ref_str(data, *F["model"]) or _ref_str(data, *F["response_model"])
                if model:
                    want["model"] = model
                for key in ("ctx", "ctx_max"):
                    n = _ref_int(data, *F[key])
                    if n and n > 0:
                        want[key] = n
                self.assertEqual(g.agy_gen(db), want, k)
        self.assertEqual(g._agy_gen[os.path.join(d, "0.db")][1],
                         {"model": "gem-high", "ctx": 50000, "ctx_max": 400000})


def agy_steps_db(path, rows):
    import sqlite3
    con = sqlite3.connect(path)
    con.execute("create table steps (idx integer primary key, step_type integer, status integer, step_payload blob)")
    con.executemany("insert into steps values (?, ?, ?, ?)", rows)
    con.commit(); con.close()


class AgyTail(unittest.TestCase):
    def rows(self, n):
        S = lambda typ, status, *body: pb((1, typ), (4, status), *body)
        out = []
        for i in range(n):
            if i % 3 == 0:
                out.append((i, 23, 3, b"\x99" * 50_000))      # checkpoint: big blob, never decoded
            else:
                out.append((i, 15, 3, S(15, 3, (20, pb((1, f"text {i}"))))))
        return out

    def test_limit_and_cache_per_limit(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "c.db")
            agy_steps_db(db, self.rows(60))
            ev10, info10 = g.agy_transcript(db, limit=10)
            self.assertEqual([s["idx"] for s in info10["steps"]], list(range(59, 49, -1)))
            self.assertEqual(ev10[-1], ("text", "text 59"))
            ev, info = g.agy_transcript(db)                   # the default tail: not the cached 10
            self.assertEqual(len(info["steps"]), 60)
            self.assertEqual(len(ev), 40)
            self.assertIs(g.agy_transcript(db, limit=10)[0], ev10)   # both stay cached
            self.assertIs(g.agy_transcript(db)[0], ev)
            self.assertEqual(g.AGY_TAIL_STEPS, 200)
            self.assertLess(g.AGY_MAIN_TAIL_STEPS, g.AGY_TAIL_STEPS)

    def test_other_step_types_counted_but_blob_never_read(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "c.db")
            rows = self.rows(9) + [(9, 23, 8, b"\x99" * 50_000)]   # newest: an unfinished checkpoint
            agy_steps_db(db, rows)
            sqls = []
            real = g.ro_queries
            with patch.object(g, "ro_queries", lambda path, qs: (sqls.extend(qs), real(path, qs))[1]):
                with patch.object(g, "parse_agy", wraps=g.parse_agy) as pa:
                    ev, info = g.agy_transcript(db)
            fetched = [a for q, a in sqls if "step_payload from steps where idx in" in q]
            self.assertEqual(sorted(i for a in fetched for i in a), [1, 2, 4, 5, 7, 8])
            self.assertEqual(pa.call_count, 6)
            self.assertEqual([s["idx"] for s in info["steps"]], list(range(9, -1, -1)))   # all 10 counted
            self.assertEqual(info["steps"][0], {"idx": 9, "status": 8})
            self.assertTrue(g.agy_busy(info["steps"], {}, 0, time.time()))   # the checkpoint keeps it busy
            self.assertEqual([e[1] for e in ev], [f"text {i}" for i in (1, 2, 4, 5, 7, 8)])

    def test_main_tile_reads_a_short_tail_subagent_the_full_one(self):
        with tempfile.TemporaryDirectory() as d:
            home = agy_tree(d, AgyTiles.CONV, AgyTiles.KID)
            proc = os.path.join(d, "proc")
            fake_proc(proc, 700, "agy", "/work/Pine", held=[os.path.join(home, "presence", AgyTiles.CONV + ".lock")])
            calls = []
            real = g.agy_transcript
            with patch.object(g, "agy_transcript", lambda db, limit=g.AGY_TAIL_STEPS: (
                    calls.append((os.path.basename(db), limit)), real(db, limit))[1]):
                tiles = g.Source(os.path.join(d, "claude"), NO_TMUX, agy_dir=home, proc_root=proc).tiles(capture=False)
        self.assertEqual([t.kind for t in tiles], ["main", "sub"])
        self.assertIn((AgyTiles.CONV + ".db", g.AGY_MAIN_TAIL_STEPS), calls)
        self.assertIn((AgyTiles.KID + ".db", g.AGY_TAIL_STEPS), calls)


class ForeignAskContext(unittest.TestCase):
    def codex(self):
        return g.Tile("x", "main", "t", "idle", None, project="demo", cwd="/work/demo", label="L",
                      cli="codex", path=os.path.join(FIX, "codex_rollout.jsonl"))

    def test_codex_text_and_header(self):
        out = g.foreign_ask_context(self.codex(), None)
        self.assertIn("transcript of a Codex session", out)
        self.assertIn("model: gpt-test", out)
        for want in ("## user\nFix the parser", "## assistant\nFound it.", "## user\nand the docs",
                     "→ tool(Bash): rg -n parse src", "← result(Bash) ERROR: 1 failed"):
            self.assertIn(want, out)
        self.assertNotIn("encrypted", out)
        self.assertLess(out.index("Fix the parser"), out.index("Docs updated."))

    def test_tool_output_truncated(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "r.jsonl")
            recs = [{"type": "event_msg", "payload": {"type": "user_message", "message": "go"}},
                    {"type": "response_item", "payload": {"type": "function_call", "name": "shell_command",
                     "call_id": "c1", "arguments": json.dumps({"command": "x" * 500})}},
                    {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "c1",
                     "output": "y" * 5000}}]
            with open(p, "w") as f:
                f.write("\n".join(json.dumps(r) for r in recs))
            t = self.codex()
            t.path = p
            out = g.foreign_ask_context(t, None)
            self.assertIn("[… 3500 chars cut]", out)
            self.assertIn("[… 200 chars cut]", out)
            self.assertNotIn("y" * 1501, out)

    def test_budget_keeps_first_prompt_and_newest(self):
        full = g.foreign_ask_context(self.codex(), None)
        out = g.foreign_ask_context(self.codex(), None, max_chars=len(full) // 2)
        self.assertLessEqual(len(out), len(full) // 2)
        self.assertIn("## user\nFix the parser", out)
        self.assertRegex(out, r"\[… \d+ earlier turns omitted\]")
        self.assertIn("Docs updated.", out)
        self.assertNotIn("rg -n parse src", out)
        self.assertLessEqual(len(g.foreign_ask_context(self.codex(), None, max_chars=50)), 50)

    def test_agy_sub(self):
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "c.db")
            agy_steps_db(db, agy_rows())
            t = g.Tile("y", "sub", "t", "idle", None, parent="x", parent_label="boss", cli="agy", path=db,
                       label="helper")
            out = g.foreign_ask_context(t, None)
            self.assertIn("transcript of an agy session", out)
            self.assertIn("subagent of: boss", out)
            for want in ("## user\nCheck the exits", "## assistant\nLooking.", "→ tool(Bash): rg -n exit src",
                         "## user\nand the docs", "## assistant\nDocs updated."):
                self.assertIn(want, out)
            self.assertNotIn("thinking", out)

    def test_missing_source(self):
        t = self.codex()
        t.path = "/nonexistent/r.jsonl"
        self.assertEqual(g.foreign_ask_context(t, None), "")
        t.path = None
        self.assertEqual(g.foreign_ask_context(t, None), "")
        t.cli, t.path = "agy", "/nonexistent/c.db"
        self.assertEqual(g.foreign_ask_context(t, None), "")


class AgyIndexOneQuery(unittest.TestCase):
    def summaries(self, d, rows, with_time=True):
        import sqlite3
        home = os.path.join(d, "agy")
        os.makedirs(home)
        con = sqlite3.connect(os.path.join(home, "conversation_summaries.db"))
        cols = "conversation_id text, parent_conversation_id text" + (", last_modified_time" if with_time else "")
        con.execute(f"create table conversation_summaries ({cols})")
        con.executemany(f"insert into conversation_summaries values ({','.join('?' * len(rows[0]))})", rows)
        con.commit(); con.close()
        return home

    def test_one_query_and_sqlite_order(self):
        with tempfile.TemporaryDirectory() as d:
            # mixed types sort like ORDER BY: NULL, numbers, text; ties keep row order
            home = self.summaries(d, [("k1", "P", "2026-01-02"), ("k2", "P", 5), ("k3", "P", None),
                                      ("k4", "P", 2.5), ("k5", "P", "2026-01-01"), ("k6", "P", 5),
                                      ("P", None, 1), ("k7", "Q", "b")])
            src = g.Source(os.path.join(d, "claude"), NO_TMUX, agy_dir=home)
            sqls = []
            real = g.ro_queries
            with patch.object(g, "ro_queries", lambda path, qs: (sqls.extend(q for q, _ in qs), real(path, qs))[1]):
                by_id, subs, kids = src.agy_index()
            self.assertEqual(sqls, ["select * from conversation_summaries"])
            self.assertEqual([r["conversation_id"] for _, r in kids["P"]], ["k3", "k4", "k2", "k6", "k5", "k1"])
            positions = [pos for _, rows in kids.items() for pos, _ in rows]
            self.assertEqual(sorted(positions), list(range(8)))
            self.assertEqual(subs, {"k1", "k2", "k3", "k4", "k5", "k6", "k7"})
            self.assertEqual(set(by_id), {"k1", "k2", "k3", "k4", "k5", "k6", "k7", "P"})

    def test_missing_time_column_no_subagents(self):
        with tempfile.TemporaryDirectory() as d:
            home = self.summaries(d, [("k1", "P"), ("P", "")], with_time=False)
            by_id, subs, kids = g.Source(os.path.join(d, "claude"), NO_TMUX, agy_dir=home).agy_index()
        self.assertEqual((set(by_id), subs, kids), ({"k1", "P"}, {"k1"}, {}))

    def test_missing_db_not_cached(self):
        with tempfile.TemporaryDirectory() as d:
            src = g.Source(os.path.join(d, "claude"), NO_TMUX, agy_dir=d)
            self.assertEqual(src.agy_index(), ({}, set(), {}))
            self.assertIsNone(src.agy_idx)


class ParallelTiles(unittest.TestCase):
    def claude_dir(self, d):
        """Two session files for the same live session (ids get @pid), one with a subagent, plus a
        session whose tiles raise."""
        now = time.time()
        tr = os.path.join(d, "projects", "p", "S1.jsonl")
        write(tr, json.dumps(rec("user", "hello")) + "\n")
        sub = os.path.join(d, "projects", "p", "S1", "subagents", "agent-x")
        write(sub + ".meta.json", {"agentType": "explore", "description": "look"})
        write(sub + ".jsonl", json.dumps(rec("user", "go")) + "\n")
        os.utime(sub + ".jsonl", (now, now))
        for k, sid in enumerate(["S1", "S2", "S1", "BAD", "S3"]):
            write(os.path.join(d, "sessions", f"{k}.json"),
                  {"pid": os.getpid(), "sessionId": sid, "cwd": f"/x/p{k}", "status": "idle",
                   "tmux": f"s:@0.%9{k}", "startedAt": k})

    def run_tiles(self, d, parallel):
        real = g.Source.session_tiles

        def st(self_, s, pid, now, capture=True, snap=None):
            if s.get("sessionId") == "BAD":
                raise ValueError("odd session")
            return real(self_, s, pid, now, capture, snap)
        with patch.object(g.Source, "session_tiles", st), patch.object(g.Source, "PARALLEL", parallel), \
                patch.object(g.Source, "PARALLEL_MIN", 1):
            tiles = g.Source(d, NO_TMUX).tiles(capture=False)
        return [(t.id, t.kind, t.parent, t.sid, t.project, t.title) for t in tiles]

    def test_parallel_is_identical_to_serial(self):
        with tempfile.TemporaryDirectory() as d:
            self.claude_dir(d)
            serial = self.run_tiles(d, False)
            for _ in range(5):
                self.assertEqual(self.run_tiles(d, True), serial)
        pid = os.getpid()
        self.assertEqual([x[:3] for x in serial],
                         [("s:S1", "main", None), ("a:agent-x", "sub", "s:S1"), ("s:S2", "main", None),
                          (f"s:S1@{pid}", "main", None), (f"a:agent-x@{pid}", "sub", f"s:S1@{pid}"),
                          ("err:" + os.path.join(d, "sessions", "3.json"), "main", None), ("s:S3", "main", None)])


class StartupFilters(unittest.TestCase):
    class PlanSource(PerfUISource):
        """PerfUISource with the capture_plan contract; records the captured tile ids."""

        def tiles(self, capture=True, capture_filter=None, proc_snapshot=None, capture_plan=None):
            if capture and capture_plan is not None:
                capture_filter = capture_plan(self.make())
            return super().tiles(capture, capture_filter, proc_snapshot)

    def captured(self, snap):
        return [t.id for t in snap["tiles"] if t.lines[0] != "(screen not captured)"]

    def test_saved_filter_resolved_before_capture(self):
        src = self.PlanSource()
        app = g.App(src, NO_TMUX, filters_path="/nonexistent/f.json")
        app.pending_filters = ["project · p2", "Gone"]       # find_filter matching; unknown dropped
        snap = app.collect_refresh()
        self.assertEqual(self.captured(snap), ["s:1", "s:3", "s:5"])   # P1 panes never captured
        self.assertEqual(snap["params"]["filter_match"], {"project": ["P2"]})
        app.apply_refresh(snap)
        self.assertEqual(app.filter["names"], ["Project · P2"])
        self.assertIsNone(app.pending_filters)
        self.assertEqual([t.id for t in app.tiles], ["s:1", "s:3", "s:5"])
        self.assertFalse(app.capture_missing())

    def test_choice_made_while_loading_wins(self):
        src = self.PlanSource()
        app = g.App(src, NO_TMUX, filters_path="/nonexistent/f.json")
        app.pending_filters = ["Project · P2"]
        snap = app.collect_refresh()
        app.set_filters([{"name": "Idle", "match": {"status": "!busy"}}])
        app.apply_refresh(snap)
        self.assertEqual(app.filter["names"], ["Idle"])

    def test_sources_without_capture_plan_still_get_the_filter(self):
        src = PerfUISource()
        app = g.App(src, NO_TMUX, filters_path="/nonexistent/f.json")
        app.pending_filters = ["Project · P1"]
        app.refresh()
        self.assertEqual([t.id for t in app.tiles], ["s:0", "s:2", "s:4"])

    def test_loading_message_until_first_refresh(self):
        src = self.PlanSource(n=0)
        app = g.App(src, NO_TMUX, filters_path="/nonexistent/f.json")
        app.loading = True
        self.assertIn("loading sessions…", "".join(g.strip_ansi(r) for r in app.frame(100, 10)))
        app.refresh()
        self.assertFalse(app.loading)
        text = "".join(g.strip_ansi(r) for r in app.frame(100, 10))
        self.assertNotIn("loading", text)
        self.assertIn("no live Claude Code / Codex / agy sessions", text)
        src.n = 2
        app.loading = True
        app.stash_open = {"sel": None, "pos": [], "agent": None}   # --stash before any tile existed
        app.refresh()
        self.assertEqual(app.stash_open["agent"].id, "s:0")

    def main_once(self, d, *extra, state=None):
        import io as _io, contextlib
        claude = os.path.join(d, "claude")
        for k, proj in enumerate(["Alpha", "Beta", "Alpha", "Beta"]):
            write(os.path.join(claude, "sessions", f"{k}.json"),
                  {"pid": os.getpid(), "sessionId": f"S{k}", "cwd": f"/x/{proj}", "status": "idle",
                   "tmux": f"s:@0.%8{k}", "startedAt": k})
        st = os.path.join(d, "state.json")
        if state is not None:
            write(st, {"filters": state})
        calls = []

        def fake(self_, pane, cli="claude"):
            calls.append(pane)
            return ("screen " + pane,)
        out = _io.StringIO()
        with patch.object(g.Source, "capture", fake), contextlib.redirect_stdout(out):
            g.main(["--once", "--size", "120x30", "--claude-dir", claude, "--state-file", st, "--no-codex",
                    "--no-agy", "--stash-file", os.path.join(d, "s.jsonl"), "--asks-dir", os.path.join(d, "asks"),
                    "--filters-file", os.path.join(d, "f.json")] + list(extra))
        return sorted(calls), out.getvalue()

    def test_main_captures_only_what_it_shows(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.main_once(d, state=["Project · Beta"])[0], ["%81", "%83"])
        with tempfile.TemporaryDirectory() as d:
            calls, out = self.main_once(d, "--filter", "project · alpha", state=["Project · Beta"])
            self.assertEqual(calls, ["%80", "%82"])
            self.assertIn("── Project · Alpha ──", g.strip_ansi(out.splitlines()[-1]))
        for extra in (["--stash"], ["--asks"], ["--view", "tree"], ["--files", "Beta"]):
            with tempfile.TemporaryDirectory() as d:
                self.assertEqual(self.main_once(d, *extra)[0], [], extra)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.main_once(d)[0], ["%80", "%81", "%82", "%83"])

    def test_main_once_overlaps_gpu_and_keeps_cpu_window(self):
        events = []
        with tempfile.TemporaryDirectory() as d:
            def poll(self_):
                events.append(("gpu start", time.monotonic()))
                time.sleep(0.2)
                events.append(("gpu end", time.monotonic()))
            real_sleep = time.sleep
            with patch.object(g.GpuSampler, "poll", poll), \
                    patch.object(g.time, "sleep", lambda s: (events.append(("sleep", s)), real_sleep(s))[1]):
                t0 = time.monotonic()
                self.main_once(d)
                took = time.monotonic() - t0
        names = [e[0] for e in events]
        self.assertIn("gpu end", names)
        sleeps = [e[1] for e in events if e[0] == "sleep" and e[1] != 0.2]
        self.assertEqual(len(sleeps), 1)
        self.assertLessEqual(sleeps[0], 0.3)
        self.assertLess(took, 1.2)                            # was poll + 0.3 s + refresh, one after another


class ProgressiveTty(TestPerfUIRunTty):
    def test_first_frame_before_any_refresh_then_populated(self):
        src = StartupFilters.PlanSource(n=4)
        app = g.App(src, NO_TMUX, filters_path="/nonexistent/f.json")
        app.loading, app.pending_filters = True, ["Project · P2"]
        log = []
        frame = app.frame
        app.frame = lambda W, H: (log.append((time.monotonic(), len(src.started),
                                              "".join(g.strip_ansi(r) for r in frame(W, H)))), log[-1][2])[1]

        def script(send):
            deadline = time.monotonic() + 3
            while not app.all and time.monotonic() < deadline:
                time.sleep(0.01)
            time.sleep(0.1)
            send(b"q")
        t0 = time.monotonic()
        self.drive(app, script, interval=5.0, initial_refresh=True)   # a 5 s interval: the poke starts it
        self.assertLess(time.monotonic() - t0, 2.5)
        self.assertEqual(log[0][1], 0)                         # drawn before the first refresh began
        self.assertIn("loading sessions…", log[0][2])
        self.assertEqual(len(src.calls), 1)                    # one refresh, no wasted second capture
        self.assertEqual([t.id for t in app.tiles], ["s:1", "s:3"])
        self.assertFalse(app.loading)
        self.assertIn("tile 1", log[-1][2])


if __name__ == "__main__":
    unittest.main()
