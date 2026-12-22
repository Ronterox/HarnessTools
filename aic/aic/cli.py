"""aic command line. See PROTOCOL.md for the contract editors rely on."""
import importlib
import json
import os
import signal
import sys

from . import docs, live, paths, style


class _Lazy:
    """A module of aic, imported the first time this file uses it: `aic --help`, `aic status` or `aic run` need
    few of the twenty (every attribute is the module's own, looked up on each use: a test's patch is seen)."""

    def __init__(self, name):
        self._name = name

    def __getattr__(self, attr):
        return getattr(importlib.import_module("." + self._name, __package__), attr)


anchors, compiler, compiler_prompts, concepts, fixes, graph, guide, history, hook, prompts, readers, review, run, sources, \
    usage, watch, worker = (_Lazy(n) for n in (
        "anchors", "compiler", "compiler_prompts", "concepts", "fixes", "graph", "guide", "history", "hook",
        "prompts", "readers", "review", "run", "sources", "usage", "watch", "worker"))

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "bin", "aic")


def _root():
    root = paths.find_root()
    if not root:
        raise worker.WorkerError("no .aic/ here or above; run `aic init` in the project root")
    return root


def _sid(root, want=None):
    """The session a command is about: `want` (its --session), else the attached one."""
    if want is not None and (not hook.SID.match(want) or want in paths.compiler_ids(root)
                             or not (paths.worker(root, want) or paths.transcript_path(root, want))):
        raise worker.WorkerError("no session %s in this project (`aic sessions` lists them)" % want)
    sid = paths.canonical(root, want) if want else paths.attached(root)
    if not sid:
        raise worker.WorkerError("no worker session found for %s; start `claude` there, or `aic start`" % root)
    os.makedirs(paths.session_dir(root, sid), exist_ok=True)
    return sid


def _quiet(p):
    p.add_argument("-q", "--quiet", action="store_true", help="no live progress or Finished line on stderr")


def _shown(x):
    """x for text a person reads: no control characters (no escape sequences a model's text or a
    repo's file name could send) in any string, dict keys too. Lookups keep using the real x."""
    if isinstance(x, str):
        return style.printable(x)
    if isinstance(x, list):
        return [_shown(v) for v in x]
    if isinstance(x, dict):
        return {_shown(k): _shown(v) for k, v in x.items()}
    return x


def _for_terminal(x):
    """Model-written text as printed to a terminal: _shown. Elsewhere (a pipe, Neovim) it is printed as it is."""
    return _shown(x) if live.tty(sys.stdout) else x


def _show(a, r, text, so):
    """Print r: its JSON with --json (plus `text`, what it prints without --json, when --color is
    given: coloured with always), else text(so)."""
    if a.json:
        if a.color != "auto":
            r = dict(r, text=text(style.Style(sys.stdout, a.color)))
        print(json.dumps(r))
    else:
        print(text(so))


def _note(r, a, se):
    """A target that named a concept and code: which was chosen (on stderr; in the JSON as `note`)."""
    if r.get("note") and not a.json:
        sys.stderr.write("%s: %s\n" % (se("note", "note"), se.auto(style.printable(r["note"]))))


def _tests(p):
    """--tests / --no-tests: {{tests}} asks for tests or not (remembered for the project; default: tests)."""
    p.add_argument("--tests", dest="tests", action="store_const", const=True, default=None,
                   help="{{tests}}: ask for tests (the default; remembered)")
    p.add_argument("--no-tests", dest="tests", action="store_const", const=False,
                   help="{{tests}}: no tests, unless absolutely necessary (remembered)")


def _color(p):
    p.add_argument("--color", choices=["auto", "always", "never"], default="auto",
                   help="colour the text (with --json: add it as `text`, coloured with always)")


def _md(text, st):
    return st.md(text)


def _counts(doc, d, so):
    """"compiled D: 1 errors, 2 warnings, 0 info": the counts coloured when not zero."""
    n = {s: sum(it.get("severity") == s for it in d["items"]) for s in ("error", "warning", "info")}
    return "%s %s: %s, %s, %s" % (so("ok", "compiled"), so("bold", doc), *(
        so(name, "%d %s" % (n[sev], word)) if n[sev] else "%d %s" % (n[sev], word)
        for sev, word, name in (("error", "errors", "error"), ("warning", "warnings", "warning"),
                                ("info", "info", "cyan"))))


def _dry(r, so):
    return "%s\n%s" % (so("dim", "(model %s)" % r["model"]), so.md(r["prompt"], True))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["run"]:  # (its own parser: everything after NAME goes to the command untouched)
        return run.main(argv[1:])
    ap = style.Parser(prog="aic", description="AI compiler: review a coding AI while it works",
                      epilog="New here? `aic help` shows how to work with aic (in Neovim: :help aic).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("help", help="how to work with aic: setup, the two ways in, the daily loop")
    p = sub.add_parser("init", help="create .aic/, install worker hooks and set up the readers engine (downloads "
                                    "it once)")
    p.add_argument("--allow", action="append", default=[], metavar="CMD",
                   help="let the worker run CMD (any arguments) without asking, e.g. './start test'; repeatable")
    p = sub.add_parser("sessions", help="list worker sessions")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("attach", help="pin a worker session (or --auto)")
    p.add_argument("sid", nargs="?")
    p.add_argument("--auto", action="store_true")
    p = sub.add_parser("start", help="attach to the live worker here; none: start `claude` in a detached tmux window")
    p.add_argument("--json", action="store_true")
    p.add_argument("--wait", action="store_true", help="while the new claude asks something (trust, login), wait for "
                                                       "your answer there")
    p.add_argument("--new", action="store_true", help="one more, even when a worker runs (that one stays attached)")
    p = sub.add_parser("show", help="bring your tmux client to the worker's window (elsewhere: how to attach to it)")
    p.add_argument("--session", metavar="SID", help="this worker (default: the one that asks you something, else the "
                                                    "attached one)")
    p = sub.add_parser("status")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("watch", help="tail worker transcript into the trace")
    p.add_argument("--no-auto-compile", dest="auto_compile", action="store_false",
                   help="do not recompile the concept docs when a worker's turn ends")
    p = sub.add_parser("docs", help="list docs")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("compile", help="compile FILE, answered like rustc (or --doc: a doc against worker activity)")
    _quiet(p)
    p.add_argument("file", nargs="?", help="any file; its context (compiler session, diagnostics) is kept per file")
    p.add_argument("--doc")
    p.add_argument("--print", dest="dry", action="store_true", help="print the prompt; ask nothing")
    p.add_argument("--reset", action="store_true", help="FILE: start its compiler session afresh")
    p.add_argument("--focus", help="FILE: what this compile should focus on, e.g. \"only my git diff\"")
    p.add_argument("--color", choices=["auto", "always", "never"], default="auto")
    p.add_argument("-v", "--verbose", action="store_true", help="FILE: show what the compiler reads and says as it works")
    p.add_argument("--after-turn", dest="after_turn", metavar="SID",
                   help="(aic watch) a worker's turn ended with files changed: every concept doc with an index")
    p = sub.add_parser("ask", help="ask the compiler")
    _quiet(p)
    p.add_argument("--doc", help="the doc it is about (default: %s; with --concept: the only concept doc)" % docs.DEFAULT)
    p.add_argument("--fork", action="store_true", help="ask a read-only copy of the worker, with all its context, "
                                                       "while it keeps working")
    p.add_argument("--session", metavar="SID", help="--fork: a copy of this worker (default: the attached one)")
    p.add_argument("--turn", metavar="N", help="--fork: the turn of the change (default: last)")
    p.add_argument("--concept", metavar="KEY", help="--fork: about this concept's edits in the turn")
    p.add_argument("--unit", metavar="ID", help="--fork: about this code's edits (no concept covers it)")
    p.add_argument("--dry-run", action="store_true", help="--fork: ask nothing; say whether a new copy would be made "
                                                          "(it costs the worker's whole context once)")
    p.add_argument("--json", action="store_true", help="--fork: the answer, or the dry run, as JSON")
    p.add_argument("--template", help="a `task: ask` compiler template (with --whatif: `task: whatif`)")
    p.add_argument("--print", dest="dry", action="store_true", help="print the prompt; ask nothing")
    p.add_argument("--context-file")
    p.add_argument("--whatif", action="store_true")
    p.add_argument("question", nargs="+")
    p = sub.add_parser("fix", help="apply FILE's suggestions hunk by hunk (or --doc: propose doc edits, never applied here)")
    _quiet(p)
    p.add_argument("file", nargs="?", help="a file compiled with `aic compile FILE`")
    p.add_argument("--all", dest="apply_all", action="store_true", help="FILE: apply every suggestion, no questions")
    p.add_argument("--warnings", action="store_true",
                   help="FILE: first ask the compiler for edits to the warnings that came without one")
    p.add_argument("-v", "--verbose", action="store_true", help="FILE --warnings: show what the compiler does")
    p.add_argument("--doc")
    p.add_argument("--from", dest="line_from", type=int)
    p.add_argument("--to", dest="line_to", type=int)
    p.add_argument("--content-file", help="the doc's text as the editor has it (default: the saved doc)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--print", dest="dry", action="store_true", help="print the prompt; ask nothing")
    p = sub.add_parser("concepts", help="write the app's first concept doc from the code (then it is yours)")
    _quiet(p)
    p.add_argument("--doc", default=None)  # (None: concepts.DEFAULT_DOC, set below: no import to build the parser)
    p.add_argument("--print", dest="dry", action="store_true", help="print the prompt; ask nothing")
    p = sub.add_parser("find", help="concepts that answer a plain-language question, with their code")
    _quiet(p)
    p.add_argument("--doc", help="the concept doc (default: the only one)")
    p.add_argument("--json", action="store_true")
    _color(p)
    p.add_argument("--print", dest="dry", action="store_true", help="print the prompt; ask nothing")
    p.add_argument("question", nargs="+")
    p = sub.add_parser("touch", help="what changing a concept touches: code, concepts sharing it, tests")
    p.add_argument("--doc", help="the concept doc (default: the only one; for code: those with an index)")
    p.add_argument("--json", action="store_true")
    _color(p)
    p.add_argument("concept", help="a doc line (L12), a name, or a path like notes/share; or code: auth.py:142, "
                                   "auth.py:login, a file (the concept covering it)")
    p = sub.add_parser("graph", help="the code graph, no model: entry points, calls, error paths, data, refs")
    p.add_argument("what", nargs="?", help="a concept or code (as --concept, else as --unit): the concept first")
    p.add_argument("--unit", help="one unit's facts: an id like auth.py:login, auth.py:142 (the unit at that line), "
                                  "a file, or a symbol naming one unit")
    p.add_argument("--concept", help="the facts of a concept's code (a doc line, a name or a path)")
    p.add_argument("--doc", help="the concept doc, for a concept (default: the only one)")
    p.add_argument("--why", action="store_true",
                   help="for each fact, the reader that made it: extension and query file:line (a file: all its units)")
    p.add_argument("--json", action="store_true")
    _color(p)
    p = sub.add_parser("readers", help="the reader extensions active here and why, the engine; new NAME, test [NAME]")
    p.add_argument("--json", action="store_true")
    _color(p)
    rsub = p.add_subparsers(dest="readers_cmd")
    q = rsub.add_parser("new", help="a new extension in your readers directory, to fill in")
    q.add_argument("name")
    q.add_argument("--language", required=True, help="an engine language (a grammar of queries/languages.json)")
    q.add_argument("--extends", help="the extension (or language base layer) it runs on top of")
    _color(q)
    q = rsub.add_parser("test", help="run every sample of an extension (default: all) and compare its facts")
    q.add_argument("name", nargs="?")
    q.add_argument("--update", action="store_true", help="write the facts found as the samples' expected.json")
    _color(q)
    p = sub.add_parser("tests", help="the tests that reach a concept's code or a unit, no model (a test: what it reaches)")
    p.add_argument("target", help="a concept, or code: auth.py:142, auth.py:login, a file")
    p.add_argument("--doc", help="the concept doc (default: the only one)")
    p.add_argument("--json", action="store_true")
    _color(p)
    p = sub.add_parser("hover", help="a concept at a glance: its status, note and diagnostics, touch and graph")
    p.add_argument("concept", help="a doc line (L12), a name, or a path like notes/share")
    p.add_argument("--doc", help="the concept doc (default: the only one)")
    p.add_argument("--json", action="store_true")
    _color(p)
    p = sub.add_parser("expand", help="propose a concept's children from its code (never applied here)")
    _quiet(p)
    p.add_argument("--doc", help="the concept doc (default: the only one)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--print", dest="dry", action="store_true", help="print the prompt; ask nothing")
    p.add_argument("--fresh", action="store_true", help="ask the model again, even when the last proposal still holds")
    p.add_argument("concept", help="a doc line (L12), a name, or a path like notes/share")
    p = sub.add_parser("prompts", help="list prompt templates (--compiler: the compiler's)")
    p.add_argument("--compiler", action="store_true")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("render", help="render a prompt template (what a submit would send)")
    p.add_argument("--prompt", required=True)
    p.add_argument("--doc", default=docs.DEFAULT)
    p.add_argument("--from", dest="line_from", type=int)
    p.add_argument("--to", dest="line_to", type=int)
    p.add_argument("--input", dest="input_text")
    _tests(p)
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("submit", help="send a doc (through a prompt template) to the worker")
    p.add_argument("--doc", default=docs.DEFAULT)
    p.add_argument("--prompt", help="built-in template, sent without a preview (default: selection with --from, "
                                    "else spec); project/user templates go through render + --rendered")
    p.add_argument("--input", dest="input_text")
    p.add_argument("--rendered", help="JSON file from `aic render --json`, header/body possibly edited")
    p.add_argument("--from", dest="line_from", type=int)
    p.add_argument("--to", dest="line_to", type=int)
    p.add_argument("--now", action="store_true", help="interrupt the running tool (Claude Code send-now)")
    p.add_argument("--wait", action="store_true", help="while the worker shows a dialog or has text in its input "
                                                       "box, wait until that is over")
    p.add_argument("--json", action="store_true", help="the session it was sent to, and the message")
    _tests(p)
    p = sub.add_parser("turn", help="what the AI did in one turn, by concept: its subagents' edits too, and whether it "
                                    "stayed in what was asked (no model)")
    p.add_argument("which", nargs="?", metavar="N", help="a turn's number, or last (the default)")
    p.add_argument("--session", metavar="SID", help="this worker's (default: the attached one's)")
    p.add_argument("--all", action="store_true", help="of every live worker, the attached one first: its last turn, "
                                                      "and what is not decided yet of its earlier ones")
    p.add_argument("--doc", help="the concept doc (default: every one with an index)")
    p.add_argument("--json", action="store_true")
    _color(p)
    p = sub.add_parser("review", help="accept a concept's edits of a turn, or render the prompt asking to put them back")
    p.add_argument("action", choices=["accept", "back"])
    p.add_argument("--session", metavar="SID", help="a turn of this worker (default: the attached one)")
    p.add_argument("--in-scope", action="store_true", help="accept: every pending change that is in the turn's scope")
    p.add_argument("--turn", default="last", metavar="N")
    p.add_argument("--concept", metavar="KEY")
    p.add_argument("--doc", help="the concept doc (default: the only one)")
    p.add_argument("--unit", metavar="ID", help="code no concept covers, instead of --concept")
    p.add_argument("--seen", metavar="EVENT", help="the last edit you saw: later ones stay pending (--in-scope: JSON, "
                                                   "{a change's id: that edit}: only these, and none with a later one)")
    p.add_argument("--undo", action="store_true", help="accept: make it pending again")
    p.add_argument("--reason", help="back: why (sent to the worker)")
    p.add_argument("--json", action="store_true", help="back: as `aic render --json`, for `aic submit --rendered`")
    sub.add_parser("hold", help="stop the worker at its next tool call")
    p = sub.add_parser("grant", help="the worker's write grants (a plan/grill send's): list them, or --end them")
    p.add_argument("--end", action="store_true", help="end every write grant of this project now")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("continue", help="release a hold and resume the worker")
    p.add_argument("message", nargs="*")
    p = sub.add_parser("usage", help="context/cost per session and account quota")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("compact", help="summarize-and-restart a compiler session (or --reset)")
    _quiet(p)
    p.add_argument("which", choices=["compile", "ask", "worker"])
    p.add_argument("--reset", action="store_true")
    p = sub.add_parser("anchor", help="resolve @anchors in TEXT")
    p.add_argument("--json", action="store_true")
    p.add_argument("text", nargs="+")
    sub.add_parser("skill", help="install the aic-prompts skill for the worker (/aic-prompts)")
    p = sub.add_parser("history", help="what the human asked: worker prompts and compiler questions")
    p.add_argument("--json", action="store_true")
    sub.add_parser("run", help="list the start file's commands, or run one: run [--tmux] NAME [ARGS...]")
    sub.add_parser("hook", help="(internal) Claude Code hook entry point")
    for name, p in sub.choices.items():  # (every command's output is coloured on a terminal, `hook`'s never)
        if name not in ("hook", "run") and not any(x.dest == "color" for x in p._actions):
            p.add_argument("--color", choices=["auto", "always", "never"], default="auto",
                           help="colour the output (default: auto, on a terminal)")
    a = ap.parse_args(argv)
    if a.cmd == "concepts" and a.doc is None:
        a.doc = concepts.DEFAULT_DOC

    if a.cmd == "hook":  # (Claude Code parses its output: never coloured)
        return hook.main()
    live.QUIET = getattr(a, "quiet", False)
    when = live.COLOR = style.WHEN = getattr(a, "color", "auto")
    so = style.Style(False if getattr(a, "json", False) else sys.stdout, when)  # stdout: plain for --json
    se = style.Style(sys.stderr, when)
    if a.cmd == "ask":
        if not a.fork and (a.session or a.turn or a.concept or a.unit or a.dry_run or a.json):
            ap.error("ask: --session, --turn, --concept, --unit, --dry-run and --json need --fork")
        if a.fork and (a.whatif or a.concept and a.unit or a.turn and not (a.concept or a.unit)):
            ap.error("ask: --fork takes --concept KEY or --unit ID (with --turn N), and no --whatif")
    if a.cmd in ("compile", "fix"):
        if a.file and a.doc:
            ap.error("%s: FILE or --doc, not both" % a.cmd)
        doc_only = ["line_from", "line_to", "content_file", "json"] if a.cmd == "fix" else []
        file_only = ["apply_all", "warnings", "verbose"] if a.cmd == "fix" else ["reset", "verbose", "focus"]
        wrong = [f for f in (doc_only if a.file else file_only) if getattr(a, f)]
        if wrong:
            flag = {"line_from": "from", "line_to": "to", "apply_all": "all"}.get(wrong[0], wrong[0].replace("_", "-"))
            ap.error("%s: --%s %s" % (a.cmd, flag, "is for --doc" if a.file else "needs FILE"))
        if a.cmd == "compile" and a.after_turn is not None and (a.file or a.doc or a.dry):
            ap.error("compile: --after-turn takes no FILE, --doc or --print")
        if not a.file and not getattr(a, "after_turn", None):
            a.doc = a.doc or docs.DEFAULT
    # the one-time note on stderr (generic languages, frameworks with no extension): never in --json output, and
    # never on --after-turn, whose stderr `aic watch` discards (the note would be marked said without being seen)
    hints = (a.cmd == "concepts" or a.cmd == "compile" and not a.file and not getattr(a, "after_turn", None)
             or a.cmd == "graph" and not a.json)
    if hints or __package__ + ".readers" in sys.modules:  # (not imported yet: its HINTS is the default, False)
        importlib.import_module(".readers", __package__).HINTS = hints
    try:
        if a.cmd in ("compile", "fix") and a.file:
            return _file_cmd(a)
        if a.cmd == "help":  # (needs no .aic/)
            print(guide.text(so))
            return 0
        if a.cmd == "init":  # (WorkerError on a broken settings file is reported below)
            root = paths.init_root()
            sp = worker.init(root, BIN, a.allow)
            print(so.say("initialized aic in %s/.aic (hooks: %s)" % (root, os.path.relpath(sp, root))))
            if a.allow:
                print(so.say("the worker runs these without asking: %s" % ", ".join(a.allow)))
            readers.ensure_venv(lambda m: print("%s: %s" % (so("note", "note"), so.auto(m))) or sys.stdout.flush())
            print("%s: restart running claude sessions there so they load the hooks" % so("note", "note"))
            hint = None if a.allow else worker.test_hint(root)
            if hint:
                print("%s: %s" % (so("note", "note"), so.auto(
                    "let the worker run the tests without asking: `%s`" % hint)))
            return 0
        if a.cmd == "readers":  # (needs no .aic/: which extensions are active is per project, when in one)
            return _readers(a, so)
        root = _root()
        if a.cmd == "sessions":
            ss = worker.sessions(root)
            if a.json:
                print(json.dumps(ss))
            else:
                for s in ss:
                    state = s["state"] or "-"
                    print("%s %s %s %s" % (so("ok", "*") if s["attached"] else " ", so("dim", s["session_id"]),
                                           so.pad({"busy": "yellow", "idle": "green", "held": "red", "asking": "red"}
                                                  .get(state, "dim"), state, 5), so("bold", _shown(s["title"]))))
        elif a.cmd == "attach":
            print(so.say("attached: %s" % worker.attach(root, None if a.auto else a.sid)))
        elif a.cmd == "start":
            worker.stoppable()
            r = worker.start(root, a.new, _waiting(a, se) if a.wait else None)
            if r["notice"] and not a.json:
                sys.stderr.write("%s: %s\n" % (se("note", "note"), r["notice"]))
            print(json.dumps(r) if a.json else so.say("%s: %s%s" % (
                "started a worker" if r["started"] else "attached to the running worker", r["session_id"],
                " (see it: %s)" % r["where"] if r["where"] else "")))
        elif a.cmd == "show":
            print(so.auto(style.printable(worker.show(root, a.session))))
        elif a.cmd == "status":
            st = worker.status(root)
            print(json.dumps(st) if a.json else "\n".join(
                "%s: %s" % (so("cyan", k), so.value(_shown(v))) for k, v in st.items()))
        elif a.cmd == "usage":
            rep = usage.report(root, paths.attached(root))  # (concept and file calls need no worker)
            print(json.dumps(rep) if a.json else usage.text(rep, so))
        elif a.cmd == "compact":
            print(so.say(compiler.compact(root, _sid(root), a.which, a.reset)))
        elif a.cmd == "anchor":
            text = " ".join(a.text)
            if a.json:
                sid = paths.attached(root)
                print(json.dumps([anchors.resolve(x, root, sid) for x in anchors.parse(text, root)]))
            else:
                print(_md(anchors.blocks(text, root, paths.attached(root)), so) or so("dim", "(no anchors)"))
        elif a.cmd == "docs":
            ds = docs.listing(root)
            if a.json:
                print(json.dumps(ds))
            else:
                for d in ds:
                    print(("%s %s" % (so.pad("bold", d["name"], 20), so("cyan", "concepts" if d["concepts"] else
                                                                          "compile" if d["compile"] else ""))).rstrip())
                    if d["old_concepts"]:
                        print("  " + so("warning", docs.OLD_CONCEPTS % (d["name"], d["name"])))
        elif a.cmd == "watch":
            return watch.main(root, a.auto_compile)
        elif a.cmd == "concepts":
            if a.dry:
                print(_dry(concepts.new_doc(root, a.doc, dry=True), so))
                return 0
            print(so.say("wrote %s: it is yours now; `aic compile --doc %s` indexes the code against it"
                         % (os.path.relpath(concepts.new_doc(root, a.doc), root), a.doc)))
        elif a.cmd in ("graph", "tests", "touch", "hover"):
            if a.cmd == "graph" and len([x for x in (a.what, a.unit, a.concept) if x]) > 1:
                ap.error("graph: one of WHAT, --unit, --concept")
            if a.doc:
                docs.resolve(root, a.doc)
            if a.cmd == "graph":
                r = concepts.graph_view(root, unit=a.unit, concept=a.concept, doc=a.doc, what=a.what, why=a.why)
                _note(r, a, se)
                _show(a, {k: x for k, x in r.items() if k != "graph"}, lambda st: graph.view_text(_shown(r), st), so)
            elif a.cmd == "tests":
                r = concepts.tests_of(root, a.doc, a.target)
                _note(r, a, se)
                _show(a, r, lambda st: concepts.tests_text(_shown(r), st), so)
            elif a.cmd == "hover":
                h = _shown(concepts.hover(root, a.doc, a.concept))  # (its comment and messages are text too)
                if a.json:
                    st = style.Style(sys.stdout, a.color) if a.color != "auto" else style.PLAIN
                    t, g = concepts.hover_parts(h, st)
                    print(json.dumps({"doc": h["doc"], "concept": h["concept"], "touch": t, "graph": g,
                                      "text": concepts.hover_text(h, st)}))
                else:
                    print(concepts.hover_text(h, so))
            else:
                try:
                    r = concepts.touch_any(root, a.doc, a.concept)
                except concepts.Choose as e:
                    if a.json:
                        print(json.dumps({"error": str(e), "choices": e.choices}))
                    raise
                _show(a, r, lambda st: concepts.touch_text(_shown(r), st), so)
        elif a.cmd in ("find", "expand"):
            doc = a.doc or concepts.default_doc(root)
            docs.resolve(root, doc)
            r = concepts.find(root, doc, " ".join(a.question), a.dry) if a.cmd == "find" else \
                concepts.expand(root, doc, a.concept, a.dry, a.fresh)
            if a.dry:
                print(_dry(r, so))
            elif a.json:
                _show(a, dict(r, doc=doc), lambda st: concepts.find_text(_shown(r), st), so) \
                    if a.cmd == "find" else print(json.dumps(r))
            else:
                r = _for_terminal(r)
                print(concepts.find_text(r, so) if a.cmd == "find" else fixes.describe(r, so))
                if a.cmd == "expand" and r.get("cached_at"):
                    print(so("dim", "(the proposal from %s: no model call; --fresh asks again)"
                                    % concepts._clock(r["cached_at"])))
        elif a.cmd == "turn":
            if a.all:
                if a.which or a.session:
                    ap.error("turn: --all takes no N or --session")
                r = review.turns(root, a.doc)
                _show(a, r, lambda st: review.turns_text(_shown(r), st), so)
                return 0
            r = review.turn(root, a.which or "last", a.doc, _sid(root, a.session) if a.session else None)
            _show(a, r, lambda st: review.text(_shown(r), st), so)
        elif a.cmd == "review":
            if a.in_scope:
                if a.action != "accept" or a.concept or a.unit or a.undo or a.reason:
                    ap.error("review: --in-scope is for accept, without --concept, --unit, --undo or --reason")
                try:
                    seen = json.loads(a.seen) if a.seen is not None else None
                except ValueError:
                    seen = a.seen
                if not isinstance(seen, (dict, type(None))):
                    ap.error("review: --in-scope takes --seen as JSON, {a change's id: the last edit you saw}")
                r = review.accept_in_scope(root, _sid(root, a.session), a.turn, a.doc, seen)
                print(json.dumps(r) if a.json else so.say("accepted %s%s" % (
                    ", ".join(r["accepted"]) or "nothing", "; not accepted, look again: %s" % ", ".join(r["skipped"])
                    if r["skipped"] else "")))
                return 0
            if bool(a.concept) == bool(a.unit):
                ap.error("review: --concept KEY or --unit ID")
            if a.action == "back" and a.undo or a.action == "accept" and a.reason:
                ap.error("review: --undo is for accept, --reason for back")
            sid, doc = _sid(root, a.session), (a.doc or concepts.default_doc(root)) if a.concept else None
            if a.action == "accept":
                msg = review.accept(root, sid, a.turn, a.concept, doc, a.unit, a.undo, a.seen)
                print(json.dumps({"message": msg}) if a.json else so.say(msg))
            else:
                r = review.back(root, sid, a.turn, a.reason, a.concept, doc, a.unit, a.seen)
                print(json.dumps(r) if a.json else _rendered(r, so))
        elif a.cmd == "compile" and a.after_turn is not None:
            return _after_turn(root, a.after_turn, so)
        elif a.cmd == "compile":
            docs.resolve(root, a.doc)
            if docs.is_concept(root, a.doc):
                return _concepts_compile(root, a, so)
            docs.check_not_old_concepts(a.doc, docs.read(root, a.doc))
            sid = _sid(root)
            if a.dry:
                print(_dry(compiler.compile_prompt(root, sid, a.doc), so))
                return 0
            d = compiler.compile_spec(root, sid, a.doc)
            if d is None:
                print("%s: %s runs again, as saved, when the current compile finishes" % (
                    so("warning", "compile queued"), so("bold", a.doc)))
                return 0
            print("%s — %s" % (_counts(a.doc, d, so), so.prose(d["summary"])))
        elif a.cmd == "ask":
            sid = _sid(root, a.session)
            ctx = paths.read_json(a.context_file) if a.context_file else None
            if a.fork:
                r = compiler.ask_fork(root, sid, " ".join(a.question), a.turn or "last", a.concept, (
                    a.doc or concepts.default_doc(root)) if a.concept else None, a.unit, ctx, a.template, a.dry or a.dry_run)
                if a.dry:
                    print(_dry(r, so))
                elif a.json:
                    print(json.dumps({k: v for k, v in r.items() if k != "prompt"}))
                elif a.dry_run:
                    print(so.auto("a new copy of the worker would be made: %s tokens of context, %s" % (
                        r["context_tokens"] or "unknown", r["model"]) if r["new"] else
                        "the copy made in this turn (%d) would answer" % r["turn"]))
                else:
                    print(_md(_for_terminal(r["answer"]), so))
                return 0
            a.doc = a.doc or docs.DEFAULT
            docs.check_name(a.doc)  # a question needs no doc file: it may not exist yet
            if a.dry:
                print(_dry(compiler.ask_prompt(root, sid, " ".join(a.question), ctx, a.whatif, a.doc, a.template), so))
                return 0
            print(_md(_for_terminal(compiler.ask(root, sid, " ".join(a.question), ctx, a.whatif, a.doc, a.template)),
                      so))
        elif a.cmd == "fix":
            sid = _sid(root)
            docs.resolve(root, a.doc)
            content = None
            if a.content_file:
                try:
                    with open(a.content_file, encoding="utf-8") as f:
                        content = f.read()
                except (OSError, UnicodeError) as e:
                    raise docs.DocError("can't read %s: %s" % (a.content_file, e))
            r = fixes.propose(root, sid, a.doc, content, a.line_from, a.line_to, a.dry)
            if a.dry:
                print(json.dumps(r) if a.json else _dry(r, so))
                return 0
            print(json.dumps(r) if a.json else fixes.describe(_for_terminal(r), so))
        elif a.cmd == "submit":
            waiting = _waiting(a, se) if a.wait else None
            if a.wait:
                worker.stoppable()
            if a.rendered:
                if a.rendered == "-":  # (the editor passes it on stdin: no file for anyone to swap)
                    try:
                        r = json.loads(sys.stdin.read())
                    except ValueError:
                        r = None
                else:
                    r = paths.read_json(a.rendered)
                if not isinstance(r, dict) or not isinstance(r.get("receipt"), dict):
                    raise worker.WorkerError("%s is not a rendered prompt (aic render --json)" % a.rendered)
                sid = worker.target(root, r["receipt"]) or _sid(root)
                msg = worker.send_rendered(root, sid, r.get("header") or "", r.get("body") or "", r["receipt"], a.now,
                                           waiting)
            else:
                sid = _sid(root)
                docs.resolve(root, a.doc)
                msg = worker.submit(root, sid, a.line_from, a.line_to, a.now, a.doc, a.prompt, a.input_text, a.tests,
                                    waiting)
            warning = getattr(msg, "warning", None)
            if warning and not a.json:
                sys.stderr.write("%s: %s\n" % (se("warning", "warning"), warning))
            print(json.dumps(dict({"session_id": sid, "title": worker.name(root, sid), "message": msg},
                                  **({"warning": warning} if warning else {}))) if a.json else so.say(msg))
        elif a.cmd == "prompts":
            ps = compiler_prompts.listing(root) if a.compiler else prompts.listing(root)
            if a.json:
                print(json.dumps(ps))
            else:
                for t in ps:
                    print("%s %s %s %s" % (so.pad("bold", t["name"], 14), so.pad("dim", t["source"], 9),
                                           so.pad("cyan", t.get("task", ""), 8),
                                           so("error", t["error"]) if t.get("error") else
                                           so.auto(t.get("description", ""))))
        elif a.cmd == "render":
            sid = paths.attached(root)  # (none yet: rendered from the doc alone)
            docs.check_name(a.doc)
            if prompts.needs_doc(root, a.prompt):  # (`start` renders in a project without docs)
                docs.resolve(root, a.doc)
            r = prompts.render(root, sid, a.prompt, a.doc, a.line_from, a.line_to, a.input_text, tests=a.tests)
            for w in r.get("warnings") or []:
                sys.stderr.write("%s: %s\n" % (se("warning", "warning"), se.auto(style.printable(str(w)))))
            # (a preview for a person: coloured only on a terminal; what is sent is the JSON's plain text)
            print(json.dumps(r) if a.json else _rendered(r, so))
        elif a.cmd == "skill":
            sp = worker.install_skill(root, BIN)
            print(so.say("installed %s: run /aic-prompts in the worker (restart it if /aic-prompts isn't listed)"
                         % os.path.relpath(sp, root)))
        elif a.cmd == "history":
            signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # `aic history | head` just stops
            items = history.prompts(root) + history.questions(root)
            print(json.dumps(items) if a.json else history.text(items, st=so))
        elif a.cmd == "grant":
            if a.end:
                n = worker.end_grants(root)
                print(so.say("ended %d write grant%s" % (n, "" if n == 1 else "s")))
            else:
                gs = worker.grants(root)
                print(json.dumps(gs) if a.json else "\n".join(
                    "%s  %s%s  %s  %s %s  %s %s" % (
                        so("dim", style.printable(g["session_id"])), so("bold", style.printable(g["doc"])),
                        so("dim", ".aic"),
                        so("good", "active") if g["active"] else so("yellow", "waiting for its prompt"),
                        so("dim", "until"), so("bold", concepts._clock(g["expires"])), so("dim", "backup"),
                        so.path(style.printable(str(g["backup"]))))
                    for g in gs) or so("dim", "no write grant"))
        elif a.cmd == "hold":
            print(so.say(worker.hold(root, _sid(root))))
        elif a.cmd == "continue":
            msg = worker.cont(root, _sid(root), " ".join(a.message) or None)
            if msg.warning:
                sys.stderr.write("%s: %s\n" % (se("warning", "warning"), msg.warning))
            print(so.say(msg))
    except _errors() as e:
        sys.stderr.write("%s: %s\n" % (se("error", "aic"), se.auto(style.printable(str(e)))))
        return 1
    return 0


def _waiting(a, se):
    """What --wait does with a question it waits on: a JSON line with --json, else a line on stderr."""
    def told(q):
        if a.json:
            print(json.dumps(q), flush=True)
        else:
            sys.stderr.write("%s: %s (answer it in %s)\n" % (
                se("note", "waiting"), se.auto(q["waiting"]), q.get("where") or "tmux pane %s" % q["pane"]))
    return told


def _rendered(r, so):
    return "%s\n%s\n%s" % (so("bold", r["header"]), so("dim", "----"), so.md(r["body"]))


def _errors():
    """The errors main() reports as `aic: MESSAGE` (exit 1): worker.WorkerError, compiler.CompilerError,
    docs.DocError, prompts.PromptError; those of modules not imported yet cannot have been raised."""
    return tuple(getattr(sys.modules[__package__ + m], c) for m, c in (
        (".worker", "WorkerError"), (".compiler", "CompilerError"), (".docs", "DocError"), (".prompts", "PromptError"))
        if __package__ + m in sys.modules)


def _readers(a, so):
    """aic readers [new NAME --language L [--extends X] | test [NAME] [--update]]."""
    try:
        if a.readers_cmd == "new":
            d = readers.scaffold(a.name, a.language, a.extends)
            print(so.say("created %s: its query %s.scm lists the captures; put a sample in samples/, then "
                         "`aic readers test %s --update` writes what it finds as expected" % (
                             readers._short(d), a.language, a.name)))
            return 0
        if a.readers_cmd == "test":
            res = readers.test(a.name, a.update)
            _show(a, {"results": res}, lambda st: readers.test_text(res, st), so)
            return 0 if all(x["ok"] for x in res) else 1
    except ValueError as e:
        raise worker.WorkerError(str(e))
    r = readers.listing(paths.find_root())
    _show(a, r, lambda st: readers.listing_text(r, st), so)
    return 0


def _concepts_compile(root, a, so):
    """aic compile --doc D on a concept doc: re-index, then match (no worker needed)."""
    if a.dry:
        c = concepts.compile_prompt(root, a.doc)
        print(_dry(c, so) if c["prompt"] else so("dim", "(nothing changed since the last index: no model call)"))
        return 0
    d = concepts.compile(root, a.doc)
    if d is None:
        print("%s: %s runs again, as saved, when the current compile finishes" % (so("warning", "compile queued"),
                                                                                 so("bold", a.doc)))
        return 0
    ix = d["index"]
    head, counts = _counts(a.doc, d, so).split(": ", 1)
    print("%s: %s — %s — %s" % (head, so.auto("asked about %d concepts and %d code units in %d model call(s), %.1fs" % (
        len(ix["asked"]["concepts"]), len(ix["asked"]["code"]), ix["calls"], ix["seconds"])), counts,
        so.prose(d["summary"])))
    return 0


def _after_turn(root, sid, so):
    """aic compile --after-turn SID (run by aic watch): compile each concept doc with an index once, its
    errors recorded in its diagnostics (no one reads this output)."""
    failed = 0
    for doc in concepts.indexed_docs(root):
        try:
            d = concepts.after_turn(root, doc, sid or None)
            print("%s: %s" % (so("bold", doc), so("dim", "queued") if d is None else so("good", "compiled")))
        except Exception as e:  # one doc's failure never costs the others their run
            compiler._record_error(concepts.cdir(root), doc, e)
            print("%s: %s" % (so("bold", doc), so("error", style.printable(str(e)))))
            failed += 1
    return 1 if failed else 0


def _file_cmd(a):
    """aic compile FILE / aic fix FILE: rustc-style, on stderr like rustc."""
    try:
        return _file_cmd_run(a)
    except OSError as e:
        raise compiler.CompilerError(str(e))


def _file_cmd_run(a):
    st = style.Style(sys.stderr, getattr(a, "color", "auto"))
    progress = (lambda ctx: sources.Progress(ctx, st)) if a.verbose else None
    if a.cmd == "fix":
        return sources.fix_file(a.file, a.apply_all, warnings=a.warnings, progress=progress)
    if a.dry:
        print(_dry(sources.compile_file(a.file, a.reset, dry=True, focus=a.focus),
                   style.Style(sys.stdout, getattr(a, "color", "auto"))))
        return 0
    if a.verbose or not live.showing():  # (on a terminal the live line says it)
        sys.stderr.write("%s %s\n" % (st("note", "   Compiling"), a.file))
        sys.stderr.flush()
    d = sources.compile_file(a.file, a.reset, progress=progress, focus=a.focus)
    sys.stderr.write(sources.render(d, a.file, st))
    return 1 if any(it["severity"] == "error" for it in d["items"]) else 0
