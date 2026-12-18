import json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aipanel as g

R = g.RESET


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
        app = g.App(FakeSource([]), ["tmux"])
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
            tiles = g.Source(d, ["tmux"]).tiles()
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
        app = g.App(g.Source(d, ["tmux", "-S", os.path.join(d, "no-socket")]), ["tmux"])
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
                self.assertEqual(bool(g.Source(d, ["tmux"]).sessions()), alive, ps)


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
            app = g.App(FakeSource(self.tiles()), ["tmux"], os.path.join(d, "none.json"))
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
        app = g.App(FakeSource(self.tiles()[:1]), ["tmux"], None)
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
        app = g.App(FakeSource(self.tiles()), ["tmux"], None)
        app.refresh()
        app.frame(120, 30)
        app.key("right")                                          # grid selection
        sel = app.sel_id
        app.key("tree")
        self.assertEqual((app.view, app.sel_id), ("tree", sel))
        fr = app.frame(120, 30)
        self.assertTrue(all(g.dwidth(r) == 120 for r in fr))
        self.assertIn("t tree/grid", g.strip_ansi(fr[-1]))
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

if __name__ == "__main__":
    unittest.main()
