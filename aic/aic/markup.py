"""Units inside template files: an HTML page with Jinja2/Django syntax, split
into the pieces a concept can point at, and each piece's references, for
concepts.scan (the units) and graph.facts (their facts).

Pieces: the `<head>`, each `<style>` and inline `<script>`, each `{% block %}`
and `{% macro %}`, each `<form>`, the landmarks `<nav> <header> <main> <footer>
<aside> <dialog>`, and any other element with an `id`. A piece spans at least
MIN_LINES non-blank lines and leaves the piece (or file) around it at least
KEEP non-blank lines of its own: a `{% block content %}` that is the whole
page, or a one-line form, is no piece, and a piece that only wraps another
gives way to it (a `<head>` holding just a `<style>`: `style`, the head's two
lines go to the file). A piece inside another is its own unit
and the outer one keeps the rest (in pieces, with their real lines); what no
piece holds is the file's own unit (`templates/x.html`, the id the whole file
had), like a Python `<module>`; when nothing is left (a file of macros), its
first non-blank line. A file with no piece stays one unit, as before.
Symbols: `head`, `style`, `script`, `nav`…, `TAG#ID` (an element's id),
`form NAME` (its name, else the endpoint or path it posts to), `block NAME`,
`macro NAME`; a repeat gets ` 2`, ` 3` in document order. Names from the file
are kept only when made of `[A-Za-z0-9_.#/-]` (at most 48), so nothing a
template says reaches a terminal or a prompt except as code.

Facts per unit (raw, resolved by graph.link): the pieces it holds
(`children`), `extends`, `includes`, `imports` ([path, alias, [[name, as]]]),
the `blocks` it opens (a child overriding its layout's block), macro `calls`,
`url_for` `endpoints` and `static` files, `forms` ([METHOD, path] of a literal
action), `assets` (a stylesheet's or script's literal URL) and `data`
(`meta:NAME`, `css:--var` defined or used in a style).

Deterministic and stdlib-only: the text is read, never run, and parsed by a
small lenient scanner of ours (not html.parser, whose behaviour moves between
Python versions: unit ids must not). Jinja's syntax is blanked out first
(comments, `{% comment %}`, then every `{{ }}` and `{% %}`, offsets and
newlines kept), so `>` in an expression or a tag in a Jinja comment never
reaches the HTML scanner; `{% raw %}` content is HTML, never Jinja. Broken
markup only loses pieces: an element or block never closed is no piece, and
one that crosses another is dropped. Over MAX_CHARS, or more than MAX_PARTS
pieces: one unit. ERB (`.erb`, `.html.erb`; EEx / HEEx, same delimiters) is the
other syntax: its `<% %>` / `<%= %>` / `<%# %>` tags are blanked (_erb) and its
pages split by the HTML side alone (ERB has no block tags). Twig is Jinja's
syntax. Another syntax (PHP: one unit each for now; Vue, Svelte and Astro are
read as code by the readers engine) would be one more entry in SYNTAXES (how to
blank it and its block tags); the HTML side is shared. See DESIGN.md "Concept
programming".
"""
import bisect
import hashlib
import re

EXTS = {"html", "htm", "jinja", "jinja2", "j2", "twig"}  # HTML with Jinja2/Django (or Twig) syntax
ERB_EXTS = {"erb", "rhtml", "eex", "heex", "leex"}  # HTML with ERB's (or Elixir EEx's) `<% %>` tags
MAX_CHARS = 200000
MAX_PARTS = 120
MAX_DEPTH = 256  # open elements tracked (deeper ones are no pieces)
MIN_LINES = 3
KEEP = 3
MAX_FACTS = 64  # of each kind, per unit
LANDMARKS = {"head", "nav", "header", "main", "footer", "aside", "dialog", "form", "style", "script"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
RAW = {"script", "style", "textarea", "title"}  # their content is text, never tags
NAME = re.compile(r"[\w.#/-]{1,48}\Z", re.A)

TAG = re.compile(r"<(?:(!--)|(/?)([A-Za-z][A-Za-z0-9:._-]{0,63})|([!?]))")
ATTR = re.compile(r"""\s*([^\s"'<>/=]{1,256})(?:\s*=\s*("[^"]{0,4096}"|'[^']{0,4096}'|[^\s"'<>]{0,4096}))?""")
# (an unquoted value never takes a `<`: else `<a b=<a b=<a …` re-reads 256 attributes at every `<`)
TAG_END = re.compile(r"\s*(/?)>")
RAW_END = {t: re.compile(r"</%s\s*>" % t, re.I) for t in RAW}
OPEN = re.compile(r"\{([{%#])")
WORD = re.compile(r"[A-Za-z_]\w*")
LIT = r"""(?:"([^"\n]{1,512})"|'([^'\n]{1,512})')"""
REF = re.compile(r"\s*" + LIT + r"(.*)\Z", re.S)
IDENT = re.compile(r"[A-Za-z_]\w{0,63}", re.A)
URL_FOR = re.compile(r"""url_for\(\s*(?:"([^"\n]{1,200})"|'([^'\n]{1,200})')(?:\s*,\s*filename\s*=\s*"""
                     r"""(?:"([^"\n]{1,512})"|'([^'\n]{1,512})'))?""")
CALL = re.compile(r"(?<![\w.])([A-Za-z_]\w{0,63}(?:\.[A-Za-z_]\w{0,63})?)\s*\(", re.A)
CSS_DEF = re.compile(r"(?<![\w-])(--[A-Za-z_][\w-]{0,40})\s*:", re.A)
CSS_USE = re.compile(r"var\(\s*(--[A-Za-z_][\w-]{0,40})", re.A)
PATH = re.compile(r"/[\w./~@+-]{0,200}\Z", re.A)  # a form's literal action

# per syntax: its extensions, the tags whose content is never output (blanked with them), the tags whose content is
# text (not the syntax's), and the tags whose blocks are pieces. Comments `{# #}` and `{{ }}`/`{% %}` are Jinja's
# (_jinja); ERB's `<% %>` are blanked by _erb (`erb`: True), and it has no block tags.
SYNTAXES = {"jinja": {"exts": EXTS, "comment_tags": ("comment",), "raw_tags": ("raw", "verbatim"),
                      "blocks": ("block", "macro")},
            "erb": {"exts": ERB_EXTS, "erb": True, "comment_tags": (), "raw_tags": (), "blocks": ()}}

_cache = {}


def syntax(rel):
    """The template syntax of a file by its extension, or None (not split: one unit)."""
    ext = rel.rsplit("/", 1)[-1].rsplit(".", 1)[-1].lower() if "." in rel.rsplit("/", 1)[-1] else ""
    return next((k for k, s in SYNTAXES.items() if ext in s["exts"]), None)


def split(rel, text):
    """A template's units: [{symbol (None: the file's own), kind, pieces: [[start, end]]}], the file's first.
    None: not a template, nothing worth a piece, or too big (then it is one unit, as before)."""
    a = _analysis(rel, text)
    return [{k: p[k] for k in ("symbol", "kind", "pieces")} for p in a] if a and len(a) > 1 else None


def facts(rel, text):
    """{symbol ('' for the file's own unit): raw facts} of a template (see the module's docstring); a file not
    split has its facts under ''."""
    a = _analysis(rel, text)
    if a is None:
        return {"": _whole_facts(text)}
    return {p["symbol"] or "": p["facts"] for p in a}


def asset_name(url):
    """`pico.min.css` from `https://cdn…/css/pico.min.css?v=2`: what a stylesheet or script is called in `asset:`."""
    base = url.split("?", 1)[0].split("#", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    return base if NAME.match(base) else None


def _analysis(rel, text):
    syn = syntax(rel)
    if syn is None:
        return None
    key = (syn, hashlib.sha1(text.encode("utf-8", "replace")).hexdigest())
    if key not in _cache:
        if len(_cache) > 4096:
            _cache.clear()
        try:
            _cache[key] = _analyse(text, SYNTAXES[syn]) if len(text) <= MAX_CHARS else None
        except Exception:  # (untrusted input: a bug here must leave the file one unit, never stop a scan)
            _cache[key] = None
    return _cache[key]


# -- reading ------------------------------------------------------------------
def _blanked(s):
    return re.sub(r"[^\n]", " ", s)


def _jinja(text, syn):
    """(text with Jinja's syntax blanked, [(start, end, '{' | '%', inner)] of the tags and expressions that
    count: not in comments, not in raw sections). Unclosed `{{`/`{%`/`{#`: text."""
    out, tags, pos, last, quiet = [], [], 0, 0, -1
    closers = {"{": "}}", "%": "%}", "#": "#}"}
    gone = set()  # closers not found any more (so a file full of `{{` stays linear)
    n = len(text)
    while True:
        m = OPEN.search(text, pos)
        if not m:
            break
        a, c = m.start(), m.group(1)
        if closers[c] in gone:
            pos = a + 2
            continue
        b = text.find(closers[c], a + 2)
        if b < 0:
            gone.add(closers[c])
            pos = a + 2
            continue
        b += 2
        inner = text[a + 2:b - 2]
        word = _stmt(inner)[0] if c == "%" else ""
        end = b
        if a < quiet:  # inside a raw section: text that only looks like Jinja (blanked for the HTML scanner only)
            pass
        elif c == "%" and word in syn["comment_tags"]:  # {% comment %}…{% endcomment %}: not output at all
            e = re.compile(r"\{%[-+]?\s*end" + word + r"\b").search(text, b)  # (its opening only: a lazy
            e = text.find("%}", e.end()) if e else -1  # `.*?%\}` here is quadratic on `{% endcomment` x 14k)
            end = e + 2 if e >= 0 else n
        elif c == "%" and word in syn["raw_tags"]:  # up to its end tag, the content is text
            e = re.compile(r"\{%[-+]?\s*end" + word + r"\b").search(text, b)
            quiet = e.start() if e else n
        elif c != "#":
            tags.append((a, b, c, inner))
        out.append(text[last:a])
        out.append(_blanked(text[a:end]))
        last = pos = end
    out.append(text[last:])
    return "".join(out), tags


def _erb(text):
    """(text with ERB's tags blanked: `<% %>`, `<%= %>`, `<%- -%>`, `<%# %>`; `<%%` is a literal `<%`, [])."""
    out, pos, last = [], 0, 0
    while True:
        a = text.find("<%", pos)
        if a < 0:
            break
        if text.startswith("<%%", a):
            pos = a + 3
            continue
        b = text.find("%>", a + 2)
        if b < 0:  # (unclosed: text)
            break
        out.append(text[last:a])
        out.append(_blanked(text[a:b + 2]))
        last = pos = b + 2
    out.append(text[last:])
    return "".join(out), []


def _stmt(inner):
    """('block', 'content') from `- block content -`: a tag's first word and the rest (by string ops: a regex
    with a lazy middle and a trailing `\\s*` is quadratic on a long run of blanks)."""
    s = inner.strip()
    s = s[1:] if s[:1] in ("-", "+") else s
    s = s[:-1] if s[-1:] in ("-", "+") else s
    s = s.strip()
    m = WORD.match(s)
    return (m.group(), s[m.end():].strip()) if m else ("", s)


class _Cand:
    __slots__ = ("start", "end", "kind", "base", "qual", "sl", "el", "parent", "up", "kept", "symbol")

    def __init__(self, start, end, kind, base, qual=None):
        self.start, self.end, self.kind, self.base, self.qual = start, end, kind, base, qual
        self.parent = self.up = self.symbol = None
        self.kept = False


def _value(text, attrs, name):
    """An attribute's value as written in the file (quotes off), or None."""
    span = attrs.get(name)
    if span is None:
        return None
    v = text[span[0]:span[1]]
    return v[1:-1] if v[:1] in "\"'" and len(v) >= 2 and v[-1] == v[0] else v


def _static(text, attrs, name):
    """An attribute's value when it has no template syntax in it (a name to show), else None."""
    v = _value(text, attrs, name)
    return None if v is None or "{" in v or "<" in v else v.strip()


def _html(text, masked, facts):
    """The elements worth a piece, as _Cand, and the start tags' facts into `facts` [(offset, key, value)]."""
    out, stack, pos, n = [], [], 0, len(masked)
    opened = {}  # tag -> how many are on the stack (an end tag with none open is not searched for)
    while pos < n:
        m = TAG.search(masked, pos)
        if not m:
            break
        a = m.start()
        if m.group(1):  # <!-- … -->
            e = masked.find("-->", m.end())
            if e < 0:
                break
            pos = e + 3
            continue
        if m.group(4):  # <!doctype …>, <?xml …?>, <![CDATA[
            e = masked.find(">", m.end())
            if e < 0:
                break
            pos = e + 1
            continue
        tag = m.group(3).lower()
        if m.group(2):  # </tag>
            e = masked.find(">", m.end())
            if e < 0:
                break
            pos = e + 1
            for i in range(len(stack) - 1, max(len(stack) - 65, -1), -1) if opened.get(tag) else ():
                if stack[i][0] == tag:
                    t, s, attrs = stack[i]
                    for x in stack[i:]:  # (the ones above it were never closed: no pieces)
                        opened[x[0]] -= 1
                    del stack[i:]
                    if t in LANDMARKS or "id" in attrs:
                        _element(out, text, t, s, pos, attrs)
                    break
            continue
        p, attrs = m.end(), {}
        for _ in range(256):
            am = ATTR.match(masked, p)
            if not am or am.end() == p:
                break
            attrs.setdefault(am.group(1).lower(), am.span(2) if am.group(2) is not None else (am.end(1), am.end(1)))
            p = am.end()
        em = TAG_END.match(masked, p)
        if not em:  # not a tag after all: text
            pos = m.end()
            continue
        pos = em.end()
        _tag_facts(text, tag, attrs, a, facts)
        if tag in VOID or em.group(1):
            continue
        if tag in RAW:
            e = RAW_END[tag].search(masked, pos)
            if not e:
                break
            if tag == "style":
                _css(text[pos:e.start()], pos, facts)
            pos = e.end()
            _element(out, text, tag, a, pos, attrs)
            continue
        if len(stack) < MAX_DEPTH:
            stack.append((tag, a, attrs))
            opened[tag] = opened.get(tag, 0) + 1
    return out


def _element(out, text, tag, start, end, attrs):
    if not NAME.match(tag) or "#" in tag:  # (`x:y`: no clean name, no piece)
        return
    ident = _static(text, attrs, "id")
    ident = ident if ident and NAME.match(ident) and "#" not in ident else None
    if tag == "script" and "src" in attrs:
        return
    if ident:
        out.append(_Cand(start, end, "element", "%s#%s" % (tag, ident)))
    elif tag in LANDMARKS:
        qual = None
        if tag == "form":
            name = _static(text, attrs, "name")
            act = _value(text, attrs, "action") or ""
            ep = URL_FOR.search(act)
            qual = next((q for q in (name, (ep.group(1) or ep.group(2)) if ep else None,
                                     act.split("?", 1)[0] if PATH.match(act.split("?", 1)[0]) else None)
                         if q and NAME.match(q)), None)
        out.append(_Cand(start, end, "element", tag, qual))


def _tag_facts(text, tag, attrs, at, facts):
    if "style" in attrs:
        _css(_value(text, attrs, "style") or "", at, facts)
    if tag == "link" and "stylesheet" in (_static(text, attrs, "rel") or "").lower().split():
        url = _static(text, attrs, "href")
        if url:
            facts.append((at, "assets", url))
    elif tag == "script" and _static(text, attrs, "src"):
        facts.append((at, "assets", _static(text, attrs, "src")))
    elif tag == "meta":
        name = _static(text, attrs, "name") or _static(text, attrs, "property")
        if name and NAME.match(name):
            facts.append((at, "data", "meta:" + name))
    elif tag == "form":
        act = (_static(text, attrs, "action") or "").split("?", 1)[0]
        if PATH.match(act):
            facts.append((at, "forms", [(_static(text, attrs, "method") or "GET").upper()[:8], act]))


def _css(s, at, facts):
    for rx in (CSS_DEF, CSS_USE):
        for m in rx.finditer(s):
            facts.append((at + m.start(), "data", "css:" + m.group(1)))


def _jinja_cands(tags, syn, facts):
    """{% block %} / {% macro %} pieces, and the tags' facts into `facts`."""
    out, open_ = [], {k: [] for k in syn["blocks"]}
    for a, b, c, inner in tags:
        for m in URL_FOR.finditer(inner):
            ep = m.group(1) or m.group(2)
            if ep == "static":
                if m.group(3) or m.group(4):
                    facts.append((a, "static", m.group(3) or m.group(4)))
            else:
                facts.append((a, "endpoints", ep))
        word, rest = _stmt(inner) if c == "%" else ("", inner)
        if word != "macro":  # (a macro's own definition is no call of it)
            for m in CALL.finditer(rest if c == "%" else inner):
                if m.group(1) != "url_for":
                    facts.append((a, "calls", m.group(1)))
        if word in open_:
            name = WORD.match(rest)  # (the whole name: a cut one would make two long names one)
            name = name.group() if name and NAME.match(name.group()) else ""
            if len(open_[word]) >= MAX_DEPTH:  # (deeper: matched with its end, never a piece)
                name = ""
            open_[word].append((a, name))
            if word == "block" and name:
                facts.append((a, "blocks", name))
        elif word[:3] == "end" and word[3:] in open_ and open_[word[3:]]:
            s, name = open_[word[3:]].pop()
            if name:
                out.append(_Cand(s, b, word[3:], "%s %s" % (word[3:], name)))
        elif word in ("extends", "include", "import", "from"):
            r = REF.match(rest)
            if not r:
                continue
            lit, tail = r.group(1) or r.group(2), r.group(3)
            if word == "extends":
                facts.append((a, "extends", lit))
            elif word == "include":
                facts.append((a, "includes", lit))
            elif word == "import":
                alias = re.match(r"\s*as\s+([A-Za-z_]\w*)", tail)
                facts.append((a, "imports", [lit, alias.group(1) if alias else "", []]))
            else:  # {% from "x" import a, b as c [with context] %}
                ws = tail.replace(",", " , ").split()
                if ws[-2:] in (["with", "context"], ["without", "context"]):
                    ws = ws[:-2]
                pairs = []
                for x in " ".join(ws[1:]).split(",") if ws[:1] == ["import"] else ():
                    x = x.split()
                    if len(x) in (1, 3) and IDENT.fullmatch(x[0]) and (len(x) == 1 or x[1] == "as"
                                                                         and IDENT.fullmatch(x[2])):
                        pairs.append([x[0], x[-1]])
                facts.append((a, "imports", [lit, "", pairs[:MAX_FACTS]]))
    return out


def _whole_facts(text):
    """A file's references when it is not split (too big, or a bug): by pattern over the whole text."""
    f = {}
    for m in re.finditer(r"""\{%[-+]?\s*(extends|include|import|from)\s+""" + LIT, text):
        key = {"extends": "extends", "include": "includes"}.get(m.group(1), "imports")
        lit = m.group(2) or m.group(3)
        f.setdefault(key, []).append(lit if key != "imports" else [lit, "", []])
    for m in URL_FOR.finditer(text):
        ep = m.group(1) or m.group(2)
        if ep != "static":
            f.setdefault("endpoints", []).append(ep)
        elif m.group(3) or m.group(4):
            f.setdefault("static", []).append(m.group(3) or m.group(4))
    return {k: _uniq(v)[:MAX_FACTS] for k, v in f.items()}


def _uniq(xs):
    out = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out


def _analyse(text, syn):
    """[{symbol, kind, pieces, facts}], the file's own first: alone (all the facts) when no piece is kept, or
    more than MAX_PARTS would be."""
    masked, tags = _erb(text) if syn.get("erb") else _jinja(text, syn)
    facts = []
    cands = _html(text, masked, facts) + _jinja_cands(tags, syn, facts)
    lines = text.split("\n")
    if text.endswith("\n"):
        lines.pop()
    nl = max(len(lines), 1)
    starts = ([0] + [m.end() for m in re.finditer("\n", text)])[:nl]

    def line(off):
        return bisect.bisect_right(starts, off)

    pieces = _pieces(cands, lines, nl, line)
    kept = [c for c in cands if c.kept] if pieces else []
    pieces = pieces or {}
    taken = set()
    for c in kept:
        base = "%s %s" % (c.base, c.qual) if c.qual else c.base
        c.symbol, k = base, 2
        while c.symbol in taken:
            c.symbol, k = "%s %d" % (base, k), k + 1
        taken.add(c.symbol)
    own, at = {}, [c.start for c in kept]
    for off, key, v in facts:  # a fact is the innermost piece's that holds its offset (not its line's owner:
        i = bisect.bisect_right(at, off) - 1  # `{% block content %}<form>` on one line: the block's override)
        c = kept[i] if i >= 0 else None
        while c is not None and not c.start <= off < c.end:
            c = c.up
        f = own.setdefault(id(c) if c else None, {})
        if v not in f.setdefault(key, []) and len(f[key]) < MAX_FACTS:
            f[key].append(v)
    for c in kept:
        own.setdefault(id(c.up) if c.up else None, {}).setdefault("children", []).append(c.symbol)
    first = next((i + 1 for i, l in enumerate(lines) if l.strip()), 1)
    # nothing left for the file's own unit (a file of macros): its first line, shared with the piece there
    # (concepts.unit_at prefers the piece), so its source does not repeat every piece nor change with them
    out = [{"symbol": None, "kind": "file", "pieces": pieces.get(None) or [[first, first]],
            "facts": own.get(None, {})}]
    return out + [{"symbol": c.symbol, "kind": c.kind, "pieces": pieces[id(c)], "facts": own.get(id(c), {})}
                  for c in kept]


def _pieces(cands, lines, nl, line):
    """Which candidates are pieces (their `kept`, `up`: the piece or None, the file, around them) -> {id(piece)
    | None: its runs of lines}, a line going to the innermost piece holding it; None: no piece, or more than
    MAX_PARTS."""
    if not cands or nl < MIN_LINES + KEEP:
        return None

    nb = [0]  # non-blank lines up to each line
    for l in lines:
        nb.append(nb[-1] + (1 if l.strip() else 0))

    def count(a, b):
        return nb[b] - nb[a - 1]

    for c in cands:
        c.sl, c.el = line(c.start), min(line(max(c.end - 1, c.start)), nl)
    cands.sort(key=lambda c: (c.start, -c.end))
    nest, kept = [], []
    for c in cands:  # the tree by offsets; one that crosses the open one is dropped
        while nest and nest[-1][0].end <= c.start:
            nest.pop()
        if nest and c.end > nest[-1][0].end:
            continue
        size = count(c.sl, c.el)  # (before anything else: a deep nest of small ones costs nothing)
        p = nest[-1][1] if nest else None  # the nearest kept piece around c, carried on the stack
        while p is not None and not p.kept:  # (one that gave way since: its own `up`, already resolved)
            p = p.up
        nest.append((c, p))
        if size < MIN_LINES:
            continue
        if p is not None and count(p.sl, p.el) - size < KEEP:  # p only wraps c: c, the smaller, takes its place
            qa, qb = (p.up.sl, p.up.el) if p.up else (1, nl)
            if count(qa, qb) - size < KEEP:
                continue  # (… unless c would be all of p's own parent too: then p stays)
            p.kept = False
            kept.remove(p)
            p = p.up
        c.up = p
        a, b = (p.sl, p.el) if p else (1, nl)
        c.kept = count(a, b) - size >= KEEP
        if c.kept:
            nest[-1] = (c, c)
            kept.append(c)
    if not kept or len(kept) > MAX_PARTS:
        return None
    for _ in range(2):  # a piece left with no line of its own is no piece (its lines were its children's)
        _relink(kept)
        owner = _owners(kept, nl)
        pieces = _runs(owner, lines, nl)
        empty = [c for c in kept if not pieces.get(id(c))]
        for c in empty:
            c.kept = False
        kept = [c for c in kept if c.kept]
        if not kept:
            return None
        if not empty:
            break
    _relink(kept)
    return pieces


def _relink(kept):
    """Each piece's `up`: the nearest piece around it still kept (one gave way, or was dropped)."""
    for c in kept:
        while c.up is not None and not c.up.kept:
            c.up = c.up.up


def _owners(kept, nl):
    """The piece owning each line (None: the file): the innermost; of two sharing a line, the later (`kept` is
    in pre-order). One sweep over the lines, a stack of the open pieces."""
    owner, stack, i = [None] * (nl + 1), [], 0
    for ln in range(1, nl + 1):
        while i < len(kept) and kept[i].sl == ln:
            stack.append(kept[i])
            i += 1
        while stack and stack[-1].el < ln:  # (a sibling that ended under the later one goes when that one does)
            stack.pop()
        owner[ln] = stack[-1] if stack else None
    return owner


def _runs(owner, lines, nl):
    """{id(owner) | None: [[start, end]]}: each owner's runs of lines, blank lines at their ends left out."""
    out, i = {}, 1
    while i <= nl:
        c, j = owner[i], i
        while j < nl and owner[j + 1] is c:
            j += 1
        a, b = i, j
        while a <= b and not lines[a - 1].strip():
            a += 1
        while b >= a and not lines[b - 1].strip():
            b -= 1
        if a <= b:
            out.setdefault(id(c) if c else None, []).append([a, b])
        i = j + 1
    return out
