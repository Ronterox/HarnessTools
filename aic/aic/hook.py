"""`aic hook`: the worker-side gate. Installed as a Claude Code hook.

Records which session/tmux pane/process the worker lives in and whether it is
busy, and enforces a one-shot hold: the next tool call is denied and the turn
ends. It also keeps the worker's tools out of what is the human's: under
`.aic/` the docs and aic's records of the sessions (GUARDED_DIRS,
GUARDED_FILES), and the user's aic state dir (userstate.base(): grants,
backups). Prompt templates (.aic/prompts) are the worker's to write (the
aic-prompts skill drafts them there); every send from the editor shows the
rendered prompt first. One exception: a send whose template has `writes_doc`
grants that worker session its concept doc (Write/Edit/MultiEdit only) for
that prompt, until a turn that wrote it ends.

What this is: plain attempts are refused, in the docs and in the state dir
alike. It reads a Bash command the way bash does (words, quotes, redirects,
heredocs, substitutions, braces, globs, `find`, git), and that is as far as
the Bash analysis goes: a worker whose Bash is not sandboxed can still get
around any such check (a variable, a script, a program that writes files).
With Claude Code's sandbox on (Bash confined to the project), the state dir
is out of its reach. The compiler never reaches this hook (no project hooks,
AIC_ROLE=compiler) and never writes files anyway.

Order of work: the guard's decision comes first, from the tool input and the
out-of-tree grant only; nothing the worker can write in the project feeds
it, and an error while deciding on Bash or a file tool denies. Bookkeeping
(the worker's record, holds, grant activation, turn ends) comes after, each
part in its own try, and can only add a hold's deny, never lift one.

It never injects instructions into the worker. Claude (rightly) treats hook
text as untrusted, so the human's words always arrive as real user input
(typed into the worker's pane by `aic submit`).
"""
import json
import math
import os
import re
import stat
import sys

from . import paths, userstate

# (fnmatch, hashlib, itertools, shlex, subprocess and unicodedata are imported where the Bash checks use them:
# this runs on every worker tool call, and most calls are not Bash)

STATE = {
    "SessionStart": "idle",
    "UserPromptSubmit": "busy",
    "PreToolUse": "busy",
    "PostToolUse": "busy",
    "PostToolUseFailure": "busy",
    "Stop": "idle",
    "SessionEnd": "ended",
}

HOLD_REASON = ("Paused by the human user via aic (hold). Do not retry. "
               "End your turn and wait for their next message.")
GUARD_REASON = ("Refused by aic: %s. What is under .aic (the human's docs, and aic's records of this session) "
                "is the human's own: do not change it, by any means. If it should change, say so in your reply.")
GRANT_REASON = ("Refused by aic: %s. You may change %s for this request, but only with the Write or Edit "
                "tool, never through a shell command. Use Write or Edit for it.")
ERROR_REASON = ("Refused by aic: its guard could not check this tool call (%s). Try it another way, or tell the "
                "human.")
FILE_TOOLS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path", "NotebookEdit": "notebook_path"}
# under each guarded project's .aic: the human's docs and aic's records of the sessions (and the .gitignore
# that keeps .aic out of git). Left to the worker: prompts/ (its templates, by design), progress/, watch.pid.
# The user's aic state dir (userstate.base(): grants, backups) is guarded the same way.
GUARDED_DIRS = ("docs", "sessions", "workers", "concepts", "files")
GUARDED_FILES = ("current", "compilers.json", "settings.json", ".gitignore")
LITERAL = {"(": "\ue000L", ")": "\ue000R"}  # (a parenthesis that was quoted or escaped: a word in _tokens)
CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f]")  # (C0 controls but tab and newline, and DEL)
GRANT_TOOLS = ("Write", "Edit", "MultiEdit")  # the only tools a grant lets write its doc
GRANT_HOURS = 3  # a grant never outlives this
GRANT_KEYS = {"session_id": str, "doc": str, "path": str, "created": float, "expires": float, "header": str,
              "active": bool, "written": bool, "prompt": str, "source": str, "backup": str}
SID = re.compile(r"[\w-]+\Z")
DOC = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*\Z")  # (docs.NAME: the hook imports nothing heavier than paths)


class _Lazy:
    """re.compile(*args), compiled the first time it is used: the Bash checks' patterns (most hook runs, a
    non-Bash tool call or a PostToolUse, never use them)."""

    def __init__(self, *args):
        self._args, self._rx = args, None

    def __getattr__(self, name):  # (what a pattern has: search, match, sub, finditer, ...)
        if self._rx is None:
            self._rx = re.compile(*self._args)
        return getattr(self._rx, name)


# Bash: a command that writes under a guarded .aic (or replaces .aic itself), read the way a shell reads it:
# quoted text is one word, paths resolve against the cwd (following `cd`), and only destinations count: a
# `>`/`>&` redirect, the target of cp/mv/rsync/install/ln, the files of rm/touch/tee/sed -i/..., a hard link
# to a guarded file, find -delete, an output flag (-o, -O, -C, -d), a writing git subcommand (and the ones
# that rewrite tracked files when git tracks the docs). `$(...)`, backticks, `<(...)`/`>(...)`, unquoted
# heredoc bodies and `sh -c` are read too; an inline python/node/ruby/perl script counts when it names such
# a path and looks like it writes. Quoted heredoc bodies are data. Reading and mentioning (grep, cat, commit
# messages, test strings) go through. Not followed: variables, globs, script files, archives without -C/-d.
SUBST = _Lazy(r"\$\(([^()]*)\)|`([^`]*)`|[<>]\(([^()]*)\)")
OPS = {";", "&&", "||", "|", "&", "(", ")", "{", "}", "|&", ";;", "\n"}
REDIRS = {">", ">>", ">|", "&>", "&>>", "<>"}
KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "time", "exec"}
WRAPPERS = {"sudo", "env", "command", "builtin", "xargs", "nohup", "nice", "stdbuf", "busybox", "ionice", "chronic"}
# wrapper -> its options that take a value (skipped with it)
WRAPPER_ARGS = {"sudo": {"-u", "-g", "-C", "-h", "-p", "-U"}, "env": {"-u", "-C", "-S"}, "nice": {"-n"},
                "ionice": {"-c", "-n", "-p"}, "xargs": {"-I", "-n", "-P", "-L", "-d", "-E", "-s", "-a"},
                "timeout": {"-s", "-k"}}
DEST_ONLY = {"cp", "rsync", "install", "ln"}  # (mv also loses its sources: read with them)
ANY_ARG = {"mv", "rm", "touch", "truncate", "tee", "chmod", "chown", "unlink", "mkdir", "rmdir", "patch", "shred",
           "ed", "sponge"}
SHELLS = {"sh", "bash", "zsh", "dash"}
SCRIPT = _Lazy(r"^(?:python|node|ruby|perl)[\d.]*$")
# command -> its options that take an output path
OUT_FLAGS = {"curl": {"-o", "--output"}, "wget": {"-O", "-P", "--output-document", "--directory-prefix"},
             "sort": {"-o", "--output"}, "unzip": {"-d"}, "cp": {"-t", "--target-directory"},
             "mv": {"-t", "--target-directory"}, "install": {"-t", "--target-directory"},
             "ln": {"-t", "--target-directory"}, "tar": {"-C", "--directory"}}
# an inline script that writes files (not str.replace or dict.copy)
SCRIPT_WRITES = _Lazy(r"\b(?:os\.(?:remove|unlink|rename|replace|rmdir|removedirs|makedirs|mkdir|symlink)|"
                           r"shutil\.\w+|fs\.\w*(?:[Ww]rite|[Aa]ppend|[Uu]nlink|rm|[Rr]ename|[Cc]opy)\w*|"
                           r"File\.(?:write|delete|rename)|unlink|rmtree)\s*\(|"
                           r"\.(?:write(?:_text|_bytes)?|unlink|touch|rename|mkdir)\s*\(|"
                           r"\.(?:writeFile|appendFile|unlink|rm|rename|copyFile|mkdir)(?:Sync)?\s*\(|"
                           r"open\([^)]*['\"](?:[wax]|r\+)[bt]?\+?['\"]|>{1,2}\s*['\"]?\S*\.aic")
VIM_WRITES = _Lazy(r"(?:^|[|:\s])(?:w|wq|x|wa|wall|wqa|xa|xall|sav|saveas|write|up|update)!?(?:\s|$|\|)")
META = set(" \t;&|<>()")


def _odd(c):
    """A character a shell reads differently from how it shows: controls (but tab and newline), format,
    line/paragraph separators, unusual spaces."""
    if c in "\t\n":
        return False
    import unicodedata
    cat = unicodedata.category(c)
    return cat[0] == "C" or cat in ("Zl", "Zp") or (cat == "Zs" and c != " ")


# -- heredocs ------------------------------------------------------------------
def _heredocs(line):
    """The heredocs a command line opens, in order: [(delimiter, strip_tabs, quoted)], read as bash does:
    `<<` outside quotes and comments (not `<<<`), an optional `-`, then one shell word, whose quotes and
    backslashes are removed to give the delimiter (any quoting = a quoted heredoc, its body not expanded).
    None when the line ends inside a quote (the command goes on on the next line: not read line by line)."""
    out, i, n = [], 0, len(line)
    single = double = False
    while i < n:
        c = line[i]
        if single:
            single = c != "'"
        elif double:
            if c == "\\":
                i += 1
            else:
                double = c != '"'
        elif c == "\\":
            i += 1
        elif c == "'":
            single = True
        elif c == '"':
            double = True
        elif c == "#" and (i == 0 or line[i - 1] in META):
            break  # a comment to the end of the line
        elif line.startswith("<<", i) and not line.startswith("<<<", i):
            i += 2
            strip = line.startswith("-", i)
            i += strip
            while i < n and line[i] in " \t":
                i += 1
            word, quoted = [], False
            while i < n and line[i] not in META:
                ch = line[i]
                if ch in "'\"":
                    quoted = True
                    end = line.find(ch, i + 1)
                    if end < 0:
                        return None
                    word.append(line[i + 1:end])
                    i = end + 1
                elif ch == "\\" and i + 1 < n:
                    quoted = True
                    word.append(line[i + 1])
                    i += 2
                else:
                    word.append(ch)
                    i += 1
            if word or quoted:
                out.append(("".join(word), strip, quoted))
            continue
        i += 1
    return None if single or double else out


def _strip_heredocs(cmd):
    """-> (cmd without heredoc bodies, [the bodies of unquoted heredocs]: bash expands $(...) in those).
    A body ends at the first line that is exactly its delimiter (`<<-`: after leading tabs), as in bash. A
    command line that goes on past its end inside a quote: nothing is taken out (all of it is read)."""
    lines, out, expanded, i = cmd.split("\n"), [], [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        docs = _heredocs(line)
        if docs is None:
            return cmd, []
        for delim, strip, quoted in docs:
            body = []
            while i < len(lines):
                b = lines[i]
                i += 1
                if (b.lstrip("\t") if strip else b) == delim:
                    break
                body.append(b)
            if not quoted:
                expanded.append("\n".join(body))
    return "\n".join(out), expanded


def _unquote_single(cmd):
    """`cmd` with single-quoted text blanked (the shell runs no $(...) there)."""
    out, single, double = [], False, False
    for c in cmd:
        if c == "'" and not double:
            single = not single
        elif c == '"' and not single:
            double = not double
        out.append(" " if single and c != "'" else c)
    return "".join(out)


def _inplace(name, a):
    if name not in ("sed", "perl", "gawk", "awk"):
        return False
    if a.startswith("--in-place") or a.startswith("-i"):
        return True
    m = re.match(r"^-([a-zA-Z]+)$", a)  # a cluster like -pi or -Ei (never -Ilib, -Mstrict)
    return bool(m) and "i" in m.group(1) and a[1] not in "IMm"


def _tokens(cmd):
    """The words and operators of `cmd`, split as bash splits them: on space, tab and newline only (a carriage
    return, a form feed or a no-break space is part of a word)."""
    # (an escaped or quoted parenthesis is a word, as `find . \( … \)` has it, never an operator)
    cmd = re.sub(r"\\([()])|'([()])'|\"([()])\"",
                 lambda m: " %s " % LITERAL[next(g for g in m.groups() if g)], cmd)
    import shlex
    lex = shlex.shlex(cmd.replace("\n", " ; "), posix=True, punctuation_chars=";&|()<>")
    lex.whitespace = " \t"
    lex.whitespace_split = True
    lex.commenters = ""
    try:
        return list(lex)
    except ValueError:  # unbalanced quotes: plain words
        return [w for w in re.split(r"[ \t]+", cmd.replace("\n", " ; ")) if w]


def _read_small(p, cap=1 << 20):
    """The bytes of `p` when it is a regular file of at most `cap` bytes, opened without blocking and without
    following a link (a worker can make any path in its tree a FIFO or a link); else None."""
    try:
        fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0))
    except (OSError, ValueError):
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > cap:
            return None
        chunks, left = [], cap + 1
        while left > 0:
            b = os.read(fd, min(left, 1 << 16))
            if not b:
                break
            chunks.append(b)
            left -= len(b)
        data = b"".join(chunks)
        return data if len(data) <= cap else None
    except OSError:
        return None
    finally:
        os.close(fd)


def _braces(word, limit=64):
    """`word` with bash's brace expansion done (`{a,b}`, nested; not `{1..3}`), at most `limit` words."""
    depth, start = 0, None
    for i, c in enumerate(word):
        if c == "{":
            if depth == 0:
                start = i
            depth += 1
        elif c == "}" and depth:
            depth -= 1
            if depth == 0:
                inner, parts, d, last = word[start + 1:i], [], 0, 0
                for j, ch in enumerate(inner):
                    d += ch == "{"
                    d -= ch == "}"
                    if ch == "," and d == 0:
                        parts.append(inner[last:j])
                        last = j + 1
                if not parts:
                    continue  # (no comma at its level: not a brace expansion)
                parts.append(inner[last:])
                out = []
                for p in parts:
                    for w in _braces(word[:start] + p + word[i + 1:], limit):
                        out.append(w)
                        if len(out) >= limit:
                            return out
                return out
    return [word]


# -- what is guarded -----------------------------------------------------------
def project_roots(cwd):
    """The projects whose .aic is guarded: $CLAUDE_PROJECT_DIR (the session's project, whatever the cwd), and
    every ancestor of the cwd (as given and as resolved) that has a .aic: a `.aic` made in a subdirectory
    never hides the real one."""
    cands = [os.environ.get("CLAUDE_PROJECT_DIR") or ""]
    for start in {os.path.abspath(cwd), os.path.realpath(cwd)} if cwd else ():
        d = start
        while True:
            cands.append(d)
            up = os.path.dirname(d)
            if up == d:
                break
            d = up
    out, seen = [], set()
    for d in cands:
        if d and os.path.isdir(os.path.join(d, paths.AIC)):
            real = os.path.realpath(d)
            if real not in seen:
                seen.add(real)
                out.append(real)
    return out


def _guarded_in(aic, p):
    """Real path `p` is guarded under real .aic dir `aic` (GUARDED_DIRS, GUARDED_FILES)."""
    return any(p == b or p.startswith(b + os.sep) for b in (os.path.join(aic, d) for d in GUARDED_DIRS)) \
        or any(p == os.path.join(aic, f) for f in GUARDED_FILES)


def _within(p, d):
    return p == d or p.startswith(d.rstrip(os.sep) + os.sep)


def _candidates(cwd, word):
    """Where a path may really go: its real path, and the real path of its normalized form (`L/..` with L a
    link elsewhere: the kernel and a tool that normalizes paths first disagree)."""
    p = os.path.join(cwd, os.path.expanduser(word))
    return {os.path.realpath(p), os.path.realpath(os.path.normpath(p))}


def _rel(roots, p):
    for r in roots:
        if p == r or p.startswith(r + os.sep):
            return os.path.relpath(p, r)
    return p


def state_wholes():
    """The user's state dir's parents that replacing or removing would take aic's state with them."""
    out = {os.path.realpath(os.path.join(os.path.expanduser("~"), ".local", "state"))}
    x = os.environ.get("XDG_STATE_HOME") or ""
    if os.path.isabs(x):
        out.add(os.path.realpath(x))
    return out


ENV_WORD = _Lazy(r"\$(?:\{(HOME|XDG_STATE_HOME|PWD)\}|(HOME|XDG_STATE_HOME|PWD)\b)")
PWD_SUBST = _Lazy(r"\$\(\s*pwd\s*\)|`\s*pwd\s*`")
UNSAFE_PATTERN = _Lazy(r"\\|\[\^|\[\[:")  # (where fnmatch and bash/find read a pattern differently)


def _comp_match(pat, name):
    """One path component against one glob component, as bash matches it."""
    if not GLOB.search(pat) and not UNSAFE_PATTERN.search(pat):
        return pat == name
    if UNSAFE_PATTERN.search(pat):
        return True
    if name.startswith(".") and not pat.startswith("."):
        return False
    import fnmatch
    return fnmatch.fnmatchcase(name, pat.replace("**", "*"))
GLOB = _Lazy(r"[*?\[]")


# -- git --------------------------------------------------------------------------
READ_ONLY_GIT = {"log", "diff", "show", "status", "grep", "blame", "annotate", "ls-files", "ls-tree", "cat-file",
                 "rev-parse", "rev-list", "describe", "shortlog", "whatchanged", "check-ignore", "check-attr",
                 "diff-files", "diff-index", "diff-tree", "name-rev", "for-each-ref", "show-ref", "var", "version",
                 "help", "count-objects", "fsck", "verify-commit", "verify-tag", "reflog", "show-branch", "cherry",
                 "range-diff", "merge-base", "ls-remote", "config", "remote", "fetch", "push", "branch", "tag",
                 "log-tree"}
GIT_VALUED = {"checkout": {"-b", "-B", "--orphan"}, "switch": {"-c", "-C", "--orphan", "--create", "--force-create"},
              "stash": {"-m", "--message"}, "clean": {"-e", "--exclude"}, "read-tree": {"--index-output"},
              "merge": {"-m", "-s", "-X", "--strategy", "--strategy-option", "-F", "--file"},
              "rebase": {"-s", "-X", "--strategy", "--strategy-option", "--onto", "-x", "--exec"},
              "cherry-pick": {"-m", "--mainline", "-s", "-X", "--strategy", "--strategy-option"},
              "revert": {"-m", "--mainline", "-s", "-X", "--strategy", "--strategy-option"}}
DIRTY_GIT = {"merge", "pull", "rebase", "cherry-pick", "revert"}  # (they may rewrite tracked files)


class GitUnsure(Exception):
    """git could not be asked (failed, timed out): a rewriting command is refused."""


def _git_q(top, *args):
    """A read-only git query, as argv, with config-driven execution off (core.fsmonitor) and a short timeout.
    ls-files / ls-tree / rev-parse read no file contents and run no filters, hooks or pagers."""
    import subprocess
    try:
        r = subprocess.run(["git", "-c", "core.fsmonitor=", "-C", top] + list(args), capture_output=True,
                           timeout=5, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        raise GitUnsure(str(e))
    return r


def _toplevel(cwd):
    """The work tree a git command run in `cwd` acts on: the nearest directory up with a `.git` (stat only)."""
    d = os.path.realpath(cwd)
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


def _blob_id(data, n):
    import hashlib
    h = hashlib.sha256 if n == 64 else hashlib.sha1
    return h(b"blob %d\0" % len(data) + data).hexdigest()


def _git_dirty(top, specs):
    """Do the guarded paths `specs` (relative to `top`) hold changes git would lose: a tracked file whose
    content or staged state is not HEAD's, a conflict? Worktree files are hashed here (raw: no filters run)."""
    r = _git_q(top, "rev-parse", "--verify", "-q", "HEAD^{commit}")
    head = {}
    if r.returncode == 0:
        r = _git_q(top, "ls-tree", "-r", "-z", "HEAD", "--", *specs)
        if r.returncode != 0:
            raise GitUnsure("ls-tree failed")
        for rec in r.stdout.split(b"\0"):
            if rec:
                meta, path = rec.split(b"\t", 1)
                mode, _, sha = meta.split(b" ")
                head[path] = (mode, sha.decode())
    r = _git_q(top, "ls-files", "-s", "-z", "--", *specs)
    if r.returncode != 0:
        raise GitUnsure("ls-files failed")
    idx = {}
    for rec in r.stdout.split(b"\0"):
        if rec:
            meta, path = rec.split(b"\t", 1)
            mode, sha, stage = meta.split(b" ")
            if stage != b"0":
                return True
            idx[path] = (mode, sha.decode())
    if set(idx) != set(head) or any(idx[p] != head[p] for p in idx):
        return True
    for path, (mode, sha) in idx.items():
        full = os.path.join(top, os.fsdecode(path))
        if mode == b"160000":
            continue  # (a submodule: its own repository)
        if mode == b"120000":
            try:
                data = os.fsencode(os.readlink(full))
            except OSError:
                return True
        else:
            data = _read_small(full, 8 << 20)
            if data is None:
                return True
        if _blob_id(data, len(sha)) != sha:
            return True
    return False


def _lost_at(top, names, specs, changed=None):
    """Paths `names` (bytes, relative to `top`) that a command would write: lost when one exists in the tree
    untracked or ignored, or is tracked with uncommitted changes (of those in `changed`, when given: the
    ones whose content the command really changes)."""
    if not names:
        return False
    r = _git_q(top, "ls-files", "-z", "--", *specs)
    if r.returncode != 0:
        raise GitUnsure("ls-files failed")
    tracked = {x for x in r.stdout.split(b"\0") if x}
    if any(os.path.lexists(os.path.join(top, os.fsdecode(n))) and n not in tracked for n in names):
        return True
    mine = [os.fsdecode(n) for n in names if n in tracked and (changed is None or n in changed)]
    return bool(mine) and _git_dirty(top, mine)


def _git_ref_lost(top, sub, ref, specs):
    """merge/rebase/cherry-pick/revert of `ref`: would what it changes under `specs` (git's list of changed
    names: no patch is made, no external diff or textconv runs) overwrite an untracked, ignored or
    uncommitted file? A ref that can't be read: GitUnsure."""
    if sub in ("cherry-pick", "revert"):  # (the commit's own changes; a root commit too)
        r = _git_q(top, "diff-tree", "--no-commit-id", "--root", "-r", "--no-ext-diff", "--no-textconv",
                   "--name-only", "-z", ref, "--", *specs)
    else:
        r = _git_q(top, "diff", "--no-ext-diff", "--no-textconv", "--name-only", "-z", "HEAD", ref, "--", *specs)
    if r.returncode != 0:
        raise GitUnsure("can't read %s" % ref)
    return _lost_at(top, [x for x in r.stdout.split(b"\0") if x], specs)


def _git_target_lost(top, target, specs):
    """A command that writes the tree of `target` (checkout, switch, reset --hard, read-tree -u): would one of
    its paths under `specs` overwrite an untracked, ignored or uncommitted file? Unresolvable: GitUnsure."""
    def tree(ref):
        r = _git_q(top, "ls-tree", "-r", "-z", ref, "--", *specs)
        if r.returncode != 0:
            return None
        return {rec.split(b"\t", 1)[1]: rec.split(b"\t", 1)[0] for rec in r.stdout.split(b"\0") if b"\t" in rec}
    want = tree(target)
    if want is None:
        if _git_q(top, "rev-parse", "--verify", "-q", "HEAD^{commit}").returncode != 0:
            return False  # (no commit yet and no such target: git fails, nothing is written)
        raise GitUnsure("can't resolve %s" % target)
    have = tree("HEAD") or {}
    return _lost_at(top, list(want), specs, {n for n, meta in want.items() if have.get(n) != meta})


def _git_untracked(top, specs, mode):
    """Untracked files under `specs` that `git clean`/`stash -u` would take: mode 'plain' (not ignored),
    'all' (ignored too: -x, -a), 'ignored' (only ignored: -X)."""
    args = ["ls-files", "-z", "--others"] + {"plain": ["--exclude-standard"], "all": [],
                                             "ignored": ["--ignored", "--exclude-standard"]}[mode]
    r = _git_q(top, *args + ["--", *specs])
    if r.returncode != 0:
        raise GitUnsure("ls-files failed")
    return bool(r.stdout.strip(b"\0"))


def _patch_paths(data, strip=1):
    """The paths a patch (git apply, am) may write, from its headers, over-approximated (a `diff --git` line
    split at every ` b/`). None when it can't be read for sure (a quoted name)."""
    out = []
    text = data.decode("utf-8", "replace")

    def unprefix(p):
        p = p.split("\t", 1)[0]
        parts = p.split("/")
        return "/".join(parts[strip:]) if len(parts) > strip else p
    for line in text.splitlines():
        if line.startswith(("diff --git \"", "+++ \"", "--- \"", "rename to \"", "copy to \"")):
            return None  # (a quoted name: not read here)
        if line.startswith("diff --git a/"):
            rest = line[len("diff --git a/"):]
            for m in re.finditer(r" b/", rest):
                out += [rest[:m.start()], rest[m.end():]]
        elif line.startswith(("+++ ", "--- ")) and line[4:].split("\t", 1)[0] != "/dev/null":
            out.append(unprefix(line[4:]))
        elif line.startswith(("rename from ", "rename to ", "copy from ", "copy to ")):
            out.append(line.split(" ", 2)[2])
    return out

FIND_TRUE = {"-print", "-print0", "-prune", "-depth", "-a", "-and", "-xdev", "-mount", "-noleaf", "-ignore_readdir_race",
             "-nowarn", "-warn", "-follow", "-P", "-H", "-L"}  # (actions or options that filter nothing)
FIND_ACTIONS = {"-delete", "-exec", "-execdir", "-ok", "-okdir"}
# narrowing tests not evaluated here: taken as "may be true" (they can only make fewer entries match)
FIND_MAYBE_0 = {"-readable", "-writable", "-executable", "-nouser", "-nogroup"}
FIND_MAYBE_1 = {"-mtime", "-mmin", "-atime", "-amin", "-ctime", "-cmin", "-newer", "-anewer", "-cnewer", "-size",
                "-perm", "-user", "-group", "-uid", "-gid", "-links", "-inum", "-samefile", "-used"}
FIND_WALK = 20000  # entries looked at under the guarded dirs, at most


def find_filter(expr):
    """A `find` expression that only ANDs tests this can evaluate, as a predicate (entry real path, path as
    find prints it, depth) -> bool; None when it can't be evaluated with certainty (`-o`, `!`, `-not`,
    parentheses, `-regex`, a pattern with `\\`, `[^` or `[[:`). Narrowing tests not evaluated here (`-mtime`,
    `-newer`, `-size`…) are taken as true: they could only make fewer entries match."""
    import fnmatch
    tests, i = [], 0
    while i < len(expr):
        a = expr[i]
        if a in FIND_ACTIONS:
            if a == "-delete":
                i += 1
                continue
            j = next((k for k in range(i + 1, len(expr)) if expr[k] in (";", "+", "\\;")), None)
            if j is None:
                return None
            i = j + 1
            continue
        val = expr[i + 1] if i + 1 < len(expr) else None
        if a in ("-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename") and val is not None:
            if UNSAFE_PATTERN.search(val):
                return None  # (`\\`, `[^`, `[[:`: find reads them otherwise than fnmatch)
            fold = a in ("-iname", "-ipath", "-iwholename")
            pat = val.lower() if fold else val
            on_name = a in ("-name", "-iname")
            tests.append(lambda e, shown, d, pat=pat, fold=fold, on_name=on_name: fnmatch.fnmatchcase(
                (os.path.basename(e) if on_name else shown).lower() if fold else
                (os.path.basename(e) if on_name else shown), pat))
            i += 2
        elif a == "-type" and val is not None and set(val.split(",")) <= set("fdl"):
            kinds = set(val.split(","))
            tests.append(lambda e, shown, d, kinds=kinds: ("l" if os.path.islink(e) else "d" if os.path.isdir(e)
                                                            else "f" if os.path.isfile(e) else "?") in kinds)
            i += 2
        elif a in ("-maxdepth", "-mindepth") and val is not None and val.isdigit():
            n = int(val)
            tests.append((lambda e, shown, d, n=n: d <= n) if a == "-maxdepth" else (lambda e, shown, d, n=n: d >= n))
            i += 2
        elif a == "-empty":  # (evaluated: what really is empty in the guarded dirs)
            tests.append(lambda e, shown, d: not os.path.islink(e) and (
                (os.path.isdir(e) and not os.listdir(e)) or (os.path.isfile(e) and os.path.getsize(e) == 0)))
            i += 1
        elif a in FIND_TRUE or a in FIND_MAYBE_0:
            i += 1  # (true, or a narrowing test taken as true: only the name tests decide)
        elif a in FIND_MAYBE_1 and val is not None:
            i += 2
        else:
            return None
    # (no name test: every entry of the guarded dirs is tested, so one that exists is a match)
    return lambda e, shown, d: all(t(e, shown, d) for t in tests)


def _find_matches(start, shown, dirs, test):
    """What under `start` (shown as `shown`) a find with predicate `test` would reach in the guarded `dirs`:
    each dir, the directories between start and it, and everything in it (a bounded walk, links not
    followed). None when there is more than FIND_WALK to look at."""
    seen, out, n = set(), [], 0

    def consider(e):
        rel = os.path.relpath(e, start)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        if e not in seen:
            seen.add(e)
            if test(e, shown if rel == "." else os.path.join(shown, rel), depth):
                out.append(e)
    for g in dirs:
        if not os.path.lexists(g):
            continue
        up = os.path.dirname(g)
        while _within(up, start) and up != start:
            consider(up)
            up = os.path.dirname(up)
        consider(g)
        if os.path.isdir(g) and not os.path.islink(g):
            for d, subdirs, files in os.walk(g):
                for x in subdirs + files:
                    n += 1
                    if n > FIND_WALK:
                        return None
                    consider(os.path.join(d, x))
    return out



class _Guard:
    def __init__(self, roots, cwd):
        self.roots = [os.path.realpath(r) for r in roots]
        self.aics = [os.path.realpath(os.path.join(r, paths.AIC)) for r in self.roots]
        self.state = os.path.realpath(userstate.base())
        # (and the default one: an editor and a worker that disagree on XDG_STATE_HOME still guard both)
        self.states = {self.state, os.path.realpath(os.path.join(os.path.expanduser("~"), ".local", "state", "aic"))}
        self.wholes = state_wholes()
        self.cwd = cwd or (self.roots[0] if self.roots else os.getcwd())
        self.why = None  # a reason more precise than "this writes X"
        self.env = {}  # assignments in front of the simple command being read (GIT_DIR=...)
        self._targets = None  # (targets(), made once)

    def _child(self, cwd):
        """_Guard(self.roots, cwd), for a command inside this one (`$(...)`, `find -exec`, `git -c`): the same
        guarded paths, already resolved, with its own cwd, why and env."""
        g = _Guard.__new__(_Guard)
        g.roots, g.aics, g.state, g.states, g.wholes, g._targets = (
            self.roots, self.aics, self.state, self.states, self.wholes, self._targets)
        g.cwd = cwd or (self.roots[0] if self.roots else os.getcwd())
        g.why, g.env = None, {}
        return g

    def guarded(self, p, whole=False, anc=False):
        """Real path `p` is guarded: under a project's .aic (GUARDED_DIRS, GUARDED_FILES), or the user's aic
        state dir; whole: or a .aic itself, or a parent of the state dir (for what replaces or removes it);
        anc: or any directory that holds a .aic or the state dir (`rm -r`, `mv`, `rmdir` of it)."""
        if any(_within(p, st) for st in self.states) or whole and p in self.wholes:
            return True
        if anc and any(_within(t, p) for t in self.aics + sorted(self.states)):
            return True
        return any(p == aic and whole or _guarded_in(aic, p) for aic in self.aics)

    def targets(self):
        """What a glob is matched against: (real path, kind) for each guarded dir and file, each .aic, the
        state dirs and their parents (kind: 'guarded', 'aic', 'whole')."""
        if self._targets is not None:
            return self._targets
        out = [(os.path.join(aic, d), "guarded") for aic in self.aics for d in GUARDED_DIRS + GUARDED_FILES]
        out += [(st, "guarded") for st in self.states] + [(aic, "aic") for aic in self.aics]
        self._targets = out + [(w, "whole") for w in self.wholes]
        return self._targets

    def _glob_hit(self, word, whole, anc):
        """A glob word, decided without listing the file system (no cap): its pattern, made absolute, is matched
        component by component against each guarded path and its ancestors, as bash matches (a name starting
        with `.` only by a pattern starting with `.`). A component whose syntax Python's fnmatch reads
        otherwise than bash (`\\`, `[^`, `[[:`) matches any name."""
        w = os.path.expanduser(word)
        parts = w.split("/")
        import itertools
        lit = list(itertools.takewhile(lambda x: not GLOB.search(x), parts[:-1] if parts[-1] else parts))
        rest = parts[len(lit):]
        bases = _candidates(self.cwd, "/".join(lit) if lit else ".") if not w.startswith("/") or lit[1:] else {"/"}
        for base in bases:
            pat = [x for x in base.split("/") if x] + [x for x in rest if x not in ("", ".")]
            for target, kind in self.targets():
                tp = [x for x in target.split("/") if x]
                k = min(len(pat), len(tp))
                if not all(_comp_match(pat[i], tp[i]) for i in range(k)):
                    continue
                if len(pat) >= len(tp):  # (the path itself, or something under it)
                    if kind == "guarded" or (kind in ("aic", "whole") and whole and len(pat) == len(tp)):
                        return True
                elif anc or (whole and "/" + "/".join(tp[:len(pat)]) in self.aics):
                    return True  # (an ancestor of it: one that holds it, or the .aic it is in)
        return False

    def _expand(self, word):
        """The words a word may stand for: $HOME / $XDG_STATE_HOME / $PWD replaced, braces expanded; a word
        with another `$` stands for nothing read here."""
        word = ENV_WORD.sub(lambda m: self.cwd if (m.group(1) or m.group(2)) == "PWD" else
                            os.environ.get(m.group(1) or m.group(2)) or "", word)
        return [w for w in _braces(word) if "$" not in w]

    def hit(self, word, whole=False, anc=False):
        """`word` as a path is guarded (whole: or is a .aic itself or a parent of the state dir; anc: or holds
        a .aic or the state dir): -> it, else None."""
        if not word or word.startswith("-") and "=" not in word:
            return None
        word = word.split("=", 1)[1] if re.match(r"^-*\w[\w-]*=", word) else word
        if not word:
            return None
        for w in self._expand(word):
            if GLOB.search(w):
                if self._glob_hit(w, whole, anc):
                    return word
                continue
            for p in _candidates(self.cwd, w):
                if self.guarded(p, whole, anc):
                    return word
        return None

    def _into(self, name, args, dest, srcs):
        """cp/ln/install/rsync/mv into a directory that holds a .aic or the state dir: a hit when what it puts
        there could land on it: a source named like the way down to it (`.aic`, `.local`…), a source's
        contents (`dir/.`, `.`, `..`, rsync's `dir/`), or rsync --delete."""
        for d in _candidates(self.cwd, dest):
            down = {os.path.relpath(t, d).split(os.sep)[0] for t in self.aics + sorted(self.states)
                    if t != d and _within(t, d)}
            if not down:
                continue
            if name == "rsync" and any(a.startswith("--delete") for a in args):
                self.why = "`rsync --delete` into `%s` would delete what it holds under .aic" % dest
                return dest
            for src in srcs:
                base = os.path.basename(os.path.normpath(src)) if not src.endswith("/.") else "."
                if base in down or base in (".", "..", "") or (name == "rsync" and src.endswith("/")):
                    self.why = "`%s %s %s` could land on what `%s` holds under .aic" % (name, src, dest, dest)
                    return dest
        return None

    def _find(self, args):
        """find START... EXPR, with a start that is, holds or is inside a guarded dir (the state dir too).
        -fprint*/-fls: a hit. -delete, or an -exec/-ok whose command writes ({} = the entry): when the start is
        above the guarded dirs and the expression is one find_filter() can evaluate (name patterns and the
        like, ANDed), only what really exists in and above those dirs is matched against it, and a hit is an
        entry that matches; else (`-o`, `!`, `(`, `-regex`, a pattern with `\\`, `[^` or `[[:`, a start inside a
        guarded dir) a hit as before: -delete always, -exec when its command writes a guarded dir."""
        args = [{v: k for k, v in LITERAL.items()}.get(a, a) for a in args]
        import itertools
        starts = list(itertools.takewhile(lambda a: not a.startswith(("-", "(", "!")), args)) or ["."]
        expr = args[len(starts):] if starts != ["."] or args[:1] == ["."] else args
        starts = [x for st in starts for x in (self._expand(st) or [st])]  # ($PWD, $HOME, braces)
        execs = []
        for flag in ("-exec", "-execdir", "-ok", "-okdir"):
            for i, a in enumerate(expr):
                if a == flag:
                    sub = expr[i + 1:]
                    end = next((j for j, w in enumerate(sub) if w in (";", "+", "\\;")), len(sub))
                    execs.append((flag, sub[:end]))
        delete = "-delete" in expr
        test = find_filter(expr)
        for s in starts:
            for p in _candidates(self.cwd, s):
                gd = [os.path.join(aic, d) for aic in self.aics for d in GUARDED_DIRS + GUARDED_FILES] + list(self.states)
                under = [g for g in gd if _within(g, p) or _within(p, g)]
                if not under:
                    continue
                if any(a.startswith("-fprint") or a == "-fls" for a in expr):
                    self.why = "`find %s` reaches a guarded dir and writes a file list" % s
                    return s

                def writes(entry):
                    for flag, cmd in execs:
                        if self._child(self.cwd).simple([entry if w == "{}" else w for w in cmd]):
                            return flag
                    return "-delete" if delete else None
                if test is not None and all(_within(g, p) and g != p for g in under):
                    found = _find_matches(p, s, under, test)
                    if found is None:
                        self.why = "`find %s` reaches more under a guarded dir than can be checked" % s
                        return s
                    for entry in found:
                        flag = writes(entry)
                        if flag:
                            self.why = "`find %s ... %s` would reach `%s`" % (s, flag, _rel(self.roots, entry))
                            return s
                    continue
                if delete:
                    self.why = "`find %s` reaches a guarded dir and deletes files" % s
                    return s
                for d in under + [p]:
                    flag = writes(d)
                    if flag:
                        self.why = "`find %s %s` runs a command that writes a guarded dir" % (s, flag)
                        return s
        return None

    def _git(self, args):
        """A git command (after `git`): None, or what makes it a hit (self.why says why)."""
        cwd, env = self.cwd, dict(self.env)
        gitdir, worktree = env.get("GIT_DIR"), env.get("GIT_WORK_TREE")
        i = 0
        while i < len(args) and args[i].startswith("-"):
            a = args[i]
            val = args[i + 1] if i + 1 < len(args) else ""
            if a == "-C":
                cwd = os.path.join(cwd, os.path.expanduser(val))
                i += 2
            elif a == "-c":  # (a config value may be a command: an alias `!…`, an editor, a pager)
                inner = self._child(cwd)
                if inner.command(val.split("=", 1)[1].lstrip("!") if "=" in val else val):
                    self.why = "`git -c %s` runs a command that writes a guarded path" % val.split("=", 1)[0]
                    return "git -c"
                i += 2
            elif a in ("--git-dir", "--work-tree", "--namespace", "--super-prefix", "--config-env"):
                if a == "--git-dir":
                    gitdir = val
                elif a == "--work-tree":
                    worktree = val
                i += 2
            else:
                if a.startswith("--git-dir="):
                    gitdir = a.split("=", 1)[1]
                elif a.startswith("--work-tree="):
                    worktree = a.split("=", 1)[1]
                i += 1
        if i >= len(args):
            return None
        sub, rest = args[i], args[i + 1:]
        if sub in READ_ONLY_GIT or sub in ("add", "commit"):  # (staging and committing never change a file)
            return None
        self.cwd = cwd  # (git resolves its paths from its -C directory)
        skip = {j + 1 for j, a in enumerate(rest) if a in ("-m", "--message", "-F", "--file", "-e")}
        for j, a in enumerate(rest):
            if j in skip or re.match(r"^-m.", a):
                continue
            for part in [a] + (a.split(",") if "," in a else []):
                if self.hit(part, whole=True):
                    self.why = "`git %s` names `%s`, which is guarded" % (sub, part)
                    return part
        return self._git_rewrite(sub, rest, cwd, gitdir, worktree)

    def _git_rewrite(self, sub, rest, cwd, gitdir, worktree):
        """A command that rewrites the work tree: refused only when the guarded paths in it hold something git
        would lose (or when that can't be told)."""
        flags = [a for a in rest if a.startswith("-")]
        has = (lambda *fs: any(f in flags or any(re.match(r"^-[a-zA-Z]*%s" % f[1:], a) for a in flags
                                                 if len(f) == 2 and not a.startswith("--")) for f in fs))
        dash = rest.index("--") if "--" in rest else None
        head = rest[:dash] if dash is not None else rest
        valued = {j + 1 for j, a in enumerate(head) if a in GIT_VALUED.get(sub, ())}  # (-b NAME, -m MSG…)
        plain = [a for j, a in enumerate(head) if not a.startswith("-") and j not in valued]
        after = rest[dash + 1:] if dash is not None else []
        check, specs, targets, untracked = None, after, [], None
        if sub == "reset":
            check = "dirty" if has("--hard", "--merge") and not after else None
            targets = plain[:1] if check else []
        elif sub == "checkout":
            paths_ = [a for a in plain if a == "." or os.path.lexists(os.path.join(cwd, a))]
            specs = after or paths_
            check = "dirty" if specs or has("-f", "--force") else None
            # (the commit it checks out writes its tracked files over untracked and ignored ones)
            targets = ["@{-1}" if "-" in head else a for a in plain if a not in paths_][:1] or \
                (["@{-1}"] if "-" in head else [])
            check = check or ("target" if targets else None)
        elif sub == "switch":
            check = "dirty" if has("-f", "--force", "--discard-changes") else None
            if not has("-c", "-C", "--orphan", "--create", "--force-create"):
                targets = ["@{-1}" if "-" in head else plain[0]] if plain or "-" in head else []
            check = check or ("target" if targets else None)
        elif sub == "restore":
            check = None if has("-S", "--staged") and not has("-W", "--worktree") else "dirty"
            specs = after or plain
        elif sub == "stash":
            what = plain[0] if plain and plain[0] in ("push", "save", "pop", "apply", "branch", "list", "show",
                                                      "drop", "clear", "create", "store") else "push"
            # (what a stash takes it keeps: only uncommitted changes to tracked files could be mixed up)
            check = "dirty" if what in ("push", "save", "pop", "apply", "branch") else None
            specs = after or (plain[1:] if plain[:1] == ["push"] else [])
            if what in ("push", "save"):  # (-u/-a take untracked (and ignored) files out of the tree, as clean does)
                untracked = "all" if has("-a", "--all") else "plain" if has("-u", "--include-untracked") else None
        elif sub == "clean":
            check = None if has("-n", "--dry-run") else ("untracked:" + (
                "all" if has("-x") else "ignored" if has("-X") else "plain"))
            specs = after or plain
        elif sub == "read-tree":
            check = "dirty" if has("-u") else None
            targets = plain if check else []
        elif sub == "checkout-index":
            check = "dirty" if has("-a", "--all") else None
        elif sub in DIRTY_GIT:
            check = "dirty"
        elif sub in ("apply", "am"):
            if sub == "apply" and has("--cached", "--check", "--stat", "--numstat", "--summary") \
                    and not has("--index", "--apply"):
                return None
            if sub == "am" and has("--continue", "--skip", "--quit", "--show-current-patch", "--retry"):
                return None
            if sub == "am" and has("--abort"):
                check = "dirty"
            else:
                return self._git_patch(sub, plain, flags, cwd)
        if check is None:
            return None
        custom = gitdir is not None or worktree is not None
        top = os.path.realpath(os.path.join(cwd, worktree)) if worktree else \
            (os.path.realpath(cwd) if custom else _toplevel(cwd))
        if top is None:
            return None  # (not a repository: git fails)
        gdirs = [os.path.join(aic, d) for aic in self.aics for d in GUARDED_DIRS + GUARDED_FILES]
        inside = [g for g in gdirs if _within(g, top)]
        if not inside:
            return None  # (this repository can't reach a guarded dir: a nested, unrelated one)
        if specs:
            def covers(s):
                if s.startswith(":") or GLOB.search(s):
                    return True
                return any(_within(g, p) or _within(p, g) for p in _candidates(cwd, s) for g in inside)
            if not any(covers(s) for s in specs):
                return None
        if custom:
            self.why = "`git %s` with another git dir or work tree acts on a tree holding .aic" % sub
            return "git " + sub
        rel = [os.path.relpath(g, top) for g in inside]
        try:
            lose = False
            if check == "dirty" and sub in DIRTY_GIT and sub != "pull" and plain:
                lose = _git_ref_lost(top, sub, plain[0], rel)  # (what that commit changes, against the tree)
            elif check == "dirty":
                lose = _git_dirty(top, rel)
            if not lose and untracked:
                lose = _git_untracked(top, rel, untracked)
            for t in targets if not lose else []:
                lose = lose or _git_target_lost(top, t, rel)
            if check.startswith("untracked:"):
                lose = _git_untracked(top, rel, check.split(":")[1])
        except GitUnsure as e:
            self.why = "`git %s` could rewrite .aic and git could not be asked (%s)" % (sub, e)
            return "git " + sub
        except ValueError:
            self.why = "`git %s` could rewrite .aic and git's answer could not be read" % sub
            return "git " + sub
        if lose:
            self.why = "`git %s` would lose the human's uncommitted or untracked files under .aic" % sub
            return "git " + sub
        return None

    def _git_patch(self, sub, plain, flags, cwd):
        """git apply / am: the paths its patches write (read here, bounded), against the guarded dirs."""
        strip = next((int(f[2:]) for f in flags if re.match(r"^-p\d+$", f)), 1)
        prefix = next((f.split("=", 1)[1] for f in flags if f.startswith("--directory=")), "")
        top = _toplevel(cwd) or os.path.realpath(cwd)
        reach = any(_within(aic, top) or _within(top, aic) for aic in self.aics)
        files = [a for a in plain if a != "-"]
        if not files or "-" in plain:
            if reach:
                self.why = "`git %s` reads its patch from stdin, and this tree holds .aic" % sub
                return "git " + sub
            return None
        for f in files:
            fp = os.path.join(cwd, os.path.expanduser(f))
            if not os.path.lexists(fp):
                continue  # (no such patch: git fails)
            data = _read_small(fp, 4 << 20)
            ps = _patch_paths(data, strip) if data is not None else None
            if ps is None:
                if reach:
                    self.why = "`git %s`: its patch %s could not be read here, and this tree holds .aic" % (sub, f)
                    return "git " + sub
                continue
            for p in ps:
                p = os.path.join(prefix, p) if prefix else p
                for base in (top, cwd):
                    for c in _candidates(base, p):
                        if self.guarded(c):
                            self.why = "`git %s` would write `%s`, which is guarded" % (sub, p)
                            return p
        return None

    def simple(self, words):
        """One simple command (no operators, redirects taken out)."""
        self.env = {}
        while words and (words[0] in KEYWORDS or words[0] in WRAPPERS or words[0] == "timeout"
                         or re.match(r"^\w+=", words[0])):
            w, words = words[0], words[1:]
            if re.match(r"^\w+=", w):
                k, v = w.split("=", 1)
                self.env[k] = v
            if w in WRAPPERS or w == "timeout":  # and their options: env -u X, nice -n 5, timeout -s KILL 5
                while words and words[0].startswith("-") and words[0] != "--":
                    words = words[2:] if words[0] in WRAPPER_ARGS.get(w, ()) else words[1:]
                words = words[1:] if words[:1] == ["--"] else words
                if w == "timeout" and words:
                    words = words[1:]  # the duration
        if not words:
            return None
        name = os.path.basename(words[0].lstrip("\\"))
        args = words[1:]
        files = [a for a in args if not a.startswith("-")]
        if name == "cd":
            self.cwd = os.path.join(self.cwd, os.path.expanduser(files[0])) if files else os.path.expanduser("~")
            return None
        if name in SHELLS:  # sh -c / bash -lc SCRIPT
            for i, a in enumerate(args):
                if re.match(r"^-[a-zA-Z]*c[a-zA-Z]*$", a) and i + 1 < len(args):
                    return self.command(args[i + 1])
        if SCRIPT.match(name):
            for flag in ("-c", "-e", "-pe", "-ne", "-pie", "-E"):
                if flag in args and args.index(flag) + 1 < len(args):
                    script = args[args.index(flag) + 1]
                    if SCRIPT_WRITES.search(script):
                        for w in re.findall(r"[\w./~-]*\.aic[\w./-]*", script):
                            if self.hit(w):
                                return self.hit(w)
        flags = OUT_FLAGS.get(name, set())
        if name == "tar" and not any(a.startswith("--extract") or a.startswith("-x")
                                     or re.match(r"^-?[a-zA-Z]*x", a) for a in args[:1] + args[1:2]):
            flags = set()  # tar -C only matters when extracting
        for i, a in enumerate(args):  # -o FILE, --output=FILE, a cluster ending in it (-so FILE)
            short = re.match(r"^-[a-zA-Z]*([a-zA-Z])$", a)
            if (a in flags or (short and "-" + short.group(1) in flags)) and i + 1 < len(args) and self.hit(args[i + 1]):
                return args[i + 1]
            if "=" in a and a.split("=", 1)[0] in flags and self.hit(a.split("=", 1)[1]):
                return a.split("=", 1)[1]
        # a hard link to a guarded file is a second name to write it through
        hard = (name == "ln" and not any(a in ("-s", "--symbolic") or re.match(r"^-[a-zA-Z]*s", a) for a in args)) \
            or (name == "cp" and any(a in ("-l", "--link") or re.match(r"^-[a-zA-Z]*l", a) for a in args))
        if hard:
            for a in files[:-1] if len(files) > 1 else files:
                if self.hit(a):
                    self.why = "this makes a hard link to `%s`" % a
                    return a
        if (name in DEST_ONLY or name == "mv") and len(files) < 2:
            if name in DEST_ONLY:
                return None
        elif name in DEST_ONLY or name == "mv":
            dest, srcs = files[-1], files[:-1]
            if name == "mv":  # (it takes its sources away: one that holds a guarded dir is a hit)
                for a in srcs:
                    if self.hit(a, whole=True, anc=True):
                        return a
            if self.hit(dest, whole=True):
                return dest
            hit = self._into(name, args, dest, srcs)
            if hit:
                return hit
            if name in DEST_ONLY:
                return None
        if name == "dd":  # only its of=
            return next((a[3:] for a in args if a.startswith("of=") and self.hit(a[3:])), None)
        if name in ANY_ARG or any(_inplace(name, a) for a in args):
            recursive = name == "rm" and any(a in ("--recursive", "-r", "-R") or re.match(r"^-[a-zA-Z]*[rR]", a)
                                             for a in args)
            for a in files:
                if self.hit(a, whole=name in ("mv", "rm"), anc=recursive or name == "rmdir"):
                    return a
        if name == "find":
            return self._find(args)
        if name == "git":
            return self._git(args)
        if name in ("vim", "nvim", "vi"):
            cmds = [args[i + 1] for i, a in enumerate(args[:-1]) if a == "-c"] + [a[1:] for a in args if a.startswith("+")]
            if any(VIM_WRITES.search(c) for c in cmds):
                for a in files:
                    if self.hit(a):
                        return a
        return None

    def command(self, cmd):
        """The guarded path `cmd` writes (self.why: what else, when more precise), or None."""
        if self.roots and CONTROL.search(cmd):
            self.why = ("this command has control characters (a carriage return, an escape…): bash and this check "
                        "would read it differently")
            return "control characters"
        if any(_odd(c) for c in cmd) and (re.search(r"\.aic(?!/prompts(?:/|$|\s))", cmd) or ".local/state" in cmd
                                          or "XDG_STATE_HOME" in cmd or self.state in cmd):
            self.why = "this command has unusual space or invisible characters and names a guarded path"
            return ".aic"
        cmd = PWD_SUBST.sub(lambda m: self.cwd, cmd)  # ($(pwd), `pwd`: the cwd, as $PWD)
        cmd, expanded = _strip_heredocs(cmd)
        subs = [m.group(1) or m.group(2) or m.group(3) or "" for m in SUBST.finditer(_unquote_single(cmd))]
        subs += [m.group(1) or m.group(2) or "" for b in expanded for m in SUBST.finditer(b)]
        for s in subs:
            inner = self._child(self.cwd)
            hit = inner.command(s)  # (a $(...) or <(...) of its own)
            if hit:
                self.why = inner.why
                return hit
        words, toks = [], _tokens(cmd) + [";"]
        i = 0
        while i < len(toks):
            t = toks[i]
            if t in REDIRS or (t.endswith(">") and t.lstrip("&0123456789") in REDIRS) or t == ">&":
                nxt = toks[i + 1] if i + 1 < len(toks) else ""
                # `>&WORD` is a file when WORD is not an fd number or `-`
                fd = t == ">&" and re.fullmatch(r"\d+-?|-", nxt)
                if nxt and not fd and not nxt.startswith("&") and self.hit(nxt):
                    return nxt
                i += 2
                continue
            if t in ("<", "<<", "<<<", "<&"):  # input: the next word is read, never written
                i += 2
                continue
            if t in OPS or not t.strip(";&|()<>"):  # (an operator, also `>(` or `<(` read above)
                hit = self.simple(words)
                if hit:
                    return hit
                words = []
            elif re.match(r"^\d+$", t) and i + 1 < len(toks) and (toks[i + 1] in REDIRS or toks[i + 1] == ">&"):
                pass  # the fd number of `2>`
            else:
                words.append(t)
            i += 1
        return None


def bash_writes(cmd, root, cwd=None):
    """The guarded path (or .aic) a Bash command writes, or None."""
    return _Guard([root], cwd).command(cmd)


# -- grants (userstate.py: outside the project) ----------------------------------
def grant_path(root, sid):
    return userstate.path(root, "grants", sid + ".json")


def load_grant(root, sid):
    """Session `sid`'s grant in project `root`, active or not, when it is exactly well-formed (GRANT_KEYS),
    `created` is not in the future, it lasts more than nothing and at most GRANT_HOURS, it has not expired,
    and its path is the real path of `.aic/docs/<doc>.aic`, a regular file that is not a link. Else None."""
    if not isinstance(sid, str) or not SID.match(sid):
        return None
    g = userstate.read_json(grant_path(root, sid))
    if not isinstance(g, dict) or set(g) != set(GRANT_KEYS):
        return None
    for k, t in GRANT_KEYS.items():
        v = g[k]
        if t is float:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                return None
        elif not isinstance(v, t):
            return None
    now = paths.now()
    if g["session_id"] != sid or not DOC.match(g["doc"]) or ".." in g["doc"] or g["created"] > now + 1 \
            or not 0 < g["expires"] - g["created"] <= GRANT_HOURS * 3600 or g["expires"] <= now:
        return None
    p = os.path.join(os.path.realpath(root), paths.AIC, "docs", g["doc"] + ".aic")
    real = os.path.realpath(p)
    if real != g["path"] or os.path.islink(p) or not os.path.isfile(real) \
            or os.path.dirname(real) != os.path.join(os.path.realpath(paths.aic_dir(root)), "docs"):
        return None
    return g


def live_grant(root, sid):
    """The grant that lets `sid` write its doc now: well-formed (load_grant) and active."""
    g = load_grant(root, sid)
    return g if g and g["active"] else None


def _prompted(g, prompt):
    """The prompt starts with the grant's header, as one aic typed does (the pasted body follows): a prompt
    that only contains it (the worker typing it into its own pane) activates nothing."""
    return isinstance(prompt, str) and " ".join(prompt.split()).startswith(" ".join(g["header"].split()))


# -- the decision ----------------------------------------------------------------
def _deny(reason, **extra):
    return dict({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                        "permissionDecisionReason": reason}}, **extra)


def decide(roots, sid, data):
    """The guard's answer to a PreToolUse: None (allow), or (deny output, what it hit, granted write: None).
    Reads only the tool input, the file system's paths and the out-of-tree grants. -> (out, hit, granted)."""
    tool = data.get("tool_name")
    inp = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) and data.get("cwd") else (roots[0] if roots else "/")
    if tool == "Bash":
        cmd = inp.get("command")
        if not isinstance(cmd, str):
            return None, None, None
        g = _Guard(roots, cwd)
        hit = g.command(cmd)
        if not hit:
            return None, None, None
        what = g.why or "this writes `%s`" % hit
        for r in roots:  # the granted doc, written through the shell: say to use Write or Edit
            lg = live_grant(r, sid)
            if lg and not g.why and lg["path"] in _candidates(g.cwd, hit):
                return _deny(GRANT_REASON % (what, ".aic/docs/%s.aic" % lg["doc"])), hit, None
        return _deny(GUARD_REASON % what), hit, None
    key = FILE_TOOLS.get(tool)
    target = inp.get(key) if key else None
    if not isinstance(target, str) or not target:
        return None, None, None
    g = _Guard(roots, cwd)
    cands = _candidates(cwd, target)
    hits = sorted(p for p in cands if g.guarded(p))
    if not hits:
        return None, None, None
    rel = _rel(roots, hits[0])
    if tool in GRANT_TOOLS:
        for r in roots:
            lg = live_grant(r, sid)
            if lg and all(p == lg["path"] for p in cands):
                return None, rel, r
    return _deny(GUARD_REASON % ("this writes `%s`" % rel)), rel, None


# -- bookkeeping -----------------------------------------------------------------
def worker_process():
    """(pid, tty) of the nearest ancestor that owns a terminal: the Claude Code
    TUI (hooks themselves run with piped stdin). (None, None) off Linux."""
    pid = os.getppid()
    for _ in range(8):
        if not pid or pid <= 1:
            break
        tty = paths.tty(pid)
        if tty:
            return pid, tty
        st = paths.proc_stat(pid)
        pid = int(st[1]) if st else None
    return None, None


def _warn(what, e):
    try:
        sys.stderr.write("aic hook: %s: %s\n" % (what, e))
    except Exception:
        pass


def _grant_events(roots, sid, event, data, granted_root):
    """A grant's life: its prompt's UserPromptSubmit activates it; a granted write marks it written; the Stop
    after a turn that wrote it, any SessionEnd, or expiry end it."""
    for r in roots:
        p = grant_path(r, sid)
        if not os.path.lexists(p):
            continue
        g = load_grant(r, sid)
        if g is None or event == "SessionEnd" or (event == "Stop" and g["written"]):
            userstate.remove(p)
        elif event == "UserPromptSubmit" and not g["active"] and _prompted(g, data.get("prompt")):
            userstate.write_json(p, dict(g, active=True))
        elif event == "PreToolUse" and r == granted_root and g["active"] and not g["written"]:
            userstate.write_json(p, dict(g, written=True))


def _turns(root, sid, event):
    """When this session's turns begin and end, as the hook saw them (out of the tree: aic watch reads it)."""
    p = userstate.path(root, "turns", sid + ".json")
    if event == "UserPromptSubmit":
        userstate.write_json(p, {"from": paths.now()})
    elif event == "Stop":
        t = userstate.read_json(p)
        start = t.get("from") if isinstance(t, dict) and isinstance(t.get("from"), (int, float)) else None
        userstate.write_json(p, {"from": start, "at": paths.now()})


def _control(root, sid, kind, **extra):
    """paths.control, never blocking: control.jsonl is in the tree (a FIFO there must not hang the hook)."""
    p = os.path.join(paths.session_dir(root, sid), "control.jsonl")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0), 0o644)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return
        os.write(fd, (json.dumps(dict({"ts": paths.now(), "kind": kind}, **extra), ensure_ascii=False) + "\n")
                 .encode("utf-8"))
    finally:
        os.close(fd)


def _record(root, sid, event, data, now=None, left=False):
    """The worker's record (workers/<sid>.json; read defensively and without blocking: it is in the tree). `now`: the
    id its conversation goes on under (its own record, from before that was known, goes into this one); `left`: this
    event comes from an id it left."""
    def read(i):
        raw = _read_small(os.path.join(paths.aic_dir(root), "workers", i + ".json"))
        try:
            w = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            w = {}
        return w if isinstance(w, dict) else {}
    wpath, now = os.path.join(paths.aic_dir(root), "workers", sid + ".json"), now or sid
    w, own = read(sid), read(now) if now != sid else None
    if own:
        w = paths.merged([sid, now], [w, own])
    if left and event in ("SessionEnd", "Notification", "Stop"):  # (it goes on elsewhere: only the pane goes)
        if event == "SessionEnd":
            w["pane"] = None
        return wpath, w
    moved = w.get("current", sid) != now
    if moved and w.get("pane") and not w.get("pane_pid"):  # (the process that shows it stays)
        w.update(pane_pid=w.get("pid"), pane_tty=w.get("tty"))
    if now != sid or w.get("current"):
        w.update(current=now, resumed=left)
    w.update({
        "session_id": sid,
        "transcript_path": data.get("transcript_path") or w.get("transcript_path"),
        "cwd": data.get("cwd") or w.get("cwd"),
        "last_event": event,
        "updated": paths.now(),
    })
    if event in ("SessionStart", "UserPromptSubmit") or not w.get("pid") or moved:
        pid, tty = worker_process()
        w.update(pid=pid, tty=tty)
        pane = os.environ.get("TMUX_PANE")
        if pane or now == sid:
            # $TMUX = "<socket>,<pid>,<session>": the server the pane id belongs to
            sock = (os.environ.get("TMUX") or "").split(",")[0] or None
            w.update(pane=pane, tmux_socket=sock, paned=bool(pane or w.get("paned")))
            w.pop("pane_pid", None)
            w.pop("pane_tty", None)
    if event in ("SessionStart", "UserPromptSubmit"):
        w["prompted"] = paths.now()
    if event in STATE:
        w["state"] = STATE[event]
    elif event == "Notification" and "permission" in str(data.get("message") or "").lower():
        w["state"] = "asking"  # advisory: delivery trusts what the pane shows
    if event == "SessionEnd":
        w["pane"] = None  # never type into this pane again
    w["state_dir"] = userstate.base()  # (aic status shows it when the editor's differs)
    return wpath, w


def _conversation(root, sid, event, data):
    """(the id aic knows this session by, whether it goes on under a newer id than `sid`). What links ids is read from
    Claude Code's transcripts only, never from the worker's records: a grant follows it."""
    path = data.get("transcript_path") if isinstance(data.get("transcript_path"), str) else None
    # (one that is not in a tmux pane may be a moved one: look at every event until it is known)
    scan = event in ("SessionStart", "UserPromptSubmit", "Stop") or not os.environ.get("TMUX_PANE")
    path = path or os.path.join(paths.claude_project_dir(root), sid + ".jsonl")
    return paths.canonical(root, sid, path, scan), bool(paths._after(root, sid, path))


def handle(data):
    if os.environ.get("AIC_ROLE") == "compiler" or data.get("agent_id"):
        return None
    event = data.get("hook_event_name", "")
    sid = data.get("session_id")
    if not isinstance(sid, str) or not sid:
        return None
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else None
    out, hit, granted_root = None, None, None
    roots = []
    root, own, left = None, sid, False  # own: the id Claude Code calls it by; sid: aic's, its conversation's first
    try:
        env = os.environ.get("CLAUDE_PROJECT_DIR")
        root = env if env and os.path.isdir(os.path.join(env, paths.AIC)) else paths.find_root(cwd)
        if root and SID.match(sid):
            sid, left = _conversation(root, sid, event, data)
    except Exception as e:
        _warn("conversation", e)
    if event == "PreToolUse":
        try:
            roots = project_roots(cwd)
            out, hit, granted_root = decide(roots, sid, data)
        except Exception as e:  # deciding failed: a tool that can write is refused, anything else goes
            if data.get("tool_name") == "Bash" or data.get("tool_name") in FILE_TOOLS:
                out = _deny(ERROR_REASON % e.__class__.__name__)
    else:
        try:
            roots = project_roots(cwd)
        except Exception as e:
            _warn("roots", e)
    safe = SID.match(sid)  # (a session id names files: never a path)
    if safe and roots and not (left and event in ("SessionEnd", "Stop")):  # (it goes on under another id)
        try:
            _grant_events(roots, sid, event, data, granted_root)
        except Exception as e:
            _warn("grant", e)
    if not root:
        return out
    if safe and event in ("UserPromptSubmit", "Stop") and not (left and event == "Stop"):
        try:
            _turns(root, sid, event)
        except Exception as e:
            _warn("turns", e)
    w = wpath = None
    try:
        wpath, w = _record(root, sid, event, data, own, left)
    except Exception as e:
        _warn("record", e)
    hold = os.path.join(paths.session_dir(root, sid), "hold")
    try:
        if event == "PreToolUse" and os.path.isfile(hold):
            try:
                os.unlink(hold)  # one-shot; a parallel call that loses the race just runs
                held = True
            except FileNotFoundError:
                held = False
            if held:
                if w is not None:
                    w["state"] = "held"
                out = {
                    "continue": False,
                    "stopReason": "aic: held by the human",
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": HOLD_REASON,
                    },
                }
                _control(root, sid, "held", tool=data.get("tool_name"))
        elif event in ("Stop", "SessionEnd") and not left and os.path.isfile(hold):
            # The turn ended on its own before the next tool call: nothing left to hold.
            os.unlink(hold)
            _control(root, sid, "hold-expired")
    except Exception as e:
        _warn("hold", e)
    if hit and out is not None and not out.get("continue") is False:
        try:
            _control(root, sid, "guarded", tool=data.get("tool_name"), file=hit)
        except Exception as e:
            _warn("control", e)
    if w is not None:
        try:
            paths.write_json(wpath, w)
            if own != sid:
                userstate.remove(os.path.join(os.path.dirname(wpath), own + ".json"))
        except Exception as e:
            _warn("record", e)
    return out


def main(data=None):
    if data is None:
        try:
            data = json.load(sys.stdin)
        except ValueError:
            return 0
    try:
        out = handle(data) if isinstance(data, dict) else None
    except Exception as e:  # (handle() decides before anything else can fail)
        sys.stderr.write("aic hook: %s\n" % e)
        return 0
    if out is not None:
        sys.stdout.write(json.dumps(out))
    return 0
