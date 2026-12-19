"""Templates in pieces (aic/markup.py): the splitter, the graph facts of the pieces, the upgrade of an index
made when a template was one unit, and what touch / tests / hover show for a piece. No model call: a fake
run_claude, as the other tests."""
import io
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from aic import cli, compiler, concepts, graph, markup, paths  # noqa: E402
from needs_engine import needs_engine  # noqa: E402

BASE = """<!doctype html>
<html>
<head>
  <meta name="viewport" content="width=device-width">
  <link rel="stylesheet" href="https://cdn.example.com/css/pico.min.css">
  <style>
    :root { --brand: #2563eb; }
    a { color: var(--brand); }
  </style>
</head>
<body>
  <nav>
    <a href="{{ url_for('auth.home') }}">Home</a>
    <a href="{{ url_for('auth.login') }}">Log in</a>
  </nav>
  <main>
    <h1>{% block title %}Notes{% endblock %}</h1>
    {% block content %}
      <p>nothing here</p>
    {% endblock %}
  </main>
</body>
</html>
"""
LOGIN = """{% extends "base.html" %}
{% import "macros.html" as m %}
{% block content %}
<h1>Log in</h1>
<form method="post" action="/auth/login">
  {{ m.field("username") }}
  {{ m.field("password") }}
  <button>Log in</button>
</form>
{% endblock %}
"""
MACROS = """{% macro field(name) %}
  <label>{{ name }}
    <input name="{{ name }}">
  </label>
{% endmacro %}

{% macro button(text) %}
  <button>
    {{ text }}
  </button>
{% endmacro %}
"""
HOME = """{% extends "base.html" %}
{% block content %}
{% include "_flash.html" %}
<p>home</p>
{% endblock %}
"""
WEB = '''from flask import Blueprint, render_template

bp = Blueprint("auth", __name__, url_prefix="/auth")


@bp.route("/login", methods=["GET", "POST"])
def login():
    return render_template("login.html")


@bp.route("/home")
def home():
    return render_template("home.html")
'''
TESTS = '''def test_login(client):
    client.post("/auth/login")


def test_home(client):
    client.get("/auth/home")
'''
DOC = """app
    log_in
        login_form
    layout
        nav
    home
"""


def split(text, rel="templates/x.html"):
    """{symbol: pieces} of markup.split (None: one unit)."""
    markup._cache.clear()
    parts = markup.split(rel, text)
    return None if parts is None else {p["symbol"]: p["pieces"] for p in parts}


def page(*blocks):
    """A page with enough lines of its own around `blocks` that none of them is the whole file."""
    return "<html>\n<body>\n<p>one</p>\n<p>two</p>\n<p>three</p>\n" + "\n".join(blocks) + "\n</body>\n</html>\n"


def three(tag, attrs=""):
    return "<%s%s>\n  <p>a</p>\n  <p>b</p>\n</%s>" % (tag, attrs, tag)


class SplitTest(unittest.TestCase):
    def test_each_piece_kind(self):
        got = split(BASE, "templates/base.html")
        self.assertEqual(got, {None: [[1, 2], [11, 11], [22, 23]], "head": [[3, 5], [10, 10]], "style": [[6, 9]],
                               "nav": [[12, 15]], "main": [[16, 17], [21, 21]], "block content": [[18, 20]]})
        kinds = {p["symbol"]: p["kind"] for p in markup.split("templates/base.html", BASE)}
        self.assertEqual(kinds, {None: "file", "head": "element", "style": "element", "nav": "element",
                                 "main": "element", "block content": "block"})
        got = split(MACROS)
        self.assertEqual(got, {None: [[1, 1]], "macro field": [[1, 5]], "macro button": [[7, 11]]})  # nothing
        # left over: the file's own unit is its first line (shared with the piece there), not every piece again
        text = page("<script>\n  let a = 1;\n  a < 2;\n</script>", '<script src="/static/app.js">\n</script>',
                    three("header"), three("footer"), three("aside"), three("dialog"), three("section", ' id="faq"'))
        self.assertEqual(sorted(k for k in split(text) if k), ["aside", "dialog", "footer", "header", "script",
                                                               "section#faq"])  # (a script with src: no piece)

    def test_small_or_whole_is_no_piece(self):
        self.assertIsNone(split(LOGIN.replace("<form", "<div").replace("</form>", "</div>")))  # block = whole page
        self.assertEqual(split(LOGIN), {None: [[1, 4], [10, 10]], "form /auth/login": [[5, 9]]})
        one_line = page('<form method="post"><button>x</button></form>', "<nav><a>x</a></nav>")
        self.assertIsNone(split(one_line))  # pieces span at least MIN_LINES lines
        self.assertIsNone(split("<nav>\n<a>\n</a>\n</nav>\n"))  # a file too small to split

    def test_nesting_the_outer_keeps_the_rest(self):
        text = page("{% block content %}", "<h1>Title</h1>", "<p>intro</p>", three("form"), "<p>outro</p>",
                    "{% endblock %}")
        got = split(text)
        self.assertEqual(got["form"], [[9, 12]])
        self.assertEqual(got["block content"], [[6, 8], [13, 14]])  # its own lines, in pieces, real numbers
        self.assertEqual(got[None], [[1, 5], [15, 16]])
        # the line two siblings share goes to the later one; an inner piece takes the line it starts on
        text = page("<nav>\n<a>1</a>\n<a>2</a>\n</nav><footer>\n<p>x</p>\n<p>y</p>\n</footer>")
        got = split(text)
        self.assertEqual((got["nav"], got["footer"]), ([[6, 8]], [[9, 12]]))
        # a piece that only wraps another gives way to it; its lines go to the piece (or file) around it
        text = page("<head>\n<style>\n  a { color: red; }\n  b { color: blue; }\n</style>\n</head>",
                    "{% block content %}\n" + three("form", ' id="f"') + "\n{% endblock %}")
        self.assertEqual(split(text), {None: [[1, 6], [11, 12], [17, 19]], "style": [[7, 10]], "form#f": [[13, 16]]})
        self.assertEqual(split("<head>\n<style>\n  a { color: red; }\n  b { color: blue; }\n</style>\n</head>\n"
                               "<p>1</p>\n<p>2</p>\n"), {None: [[1, 1], [6, 8]], "style": [[2, 5]]})  # (the
        # head would be all of the file: no piece; the style is one)

    def test_names_and_collisions(self):
        forms = [three("form", ' id="login"'), three("form", ' name="search"'),
                 three("form", ' action="{{ url_for(\'notes.delete\', id=n.id) }}"'),
                 three("form", ' action="{{ url_for(\'notes.delete\', id=m.id) }}"'),
                 three("form", ' action="/notes/new?x=1"'), three("form"), three("form"),
                 three("div", ' id="side bar"'), three("nav", ' id="x\x1b[31m"'), three("div", ' id="{{ x }}"')]
        got = [k for k in split(page(*forms)) if k]
        self.assertEqual(got, ["form#login", "form search", "form notes.delete", "form notes.delete 2",
                               "form /notes/new", "form", "form 2", "nav"])  # ids that are no clean name: none
        block = page("{% block content %}\n<p>a</p>\n<p>b</p>\n{% endblock content %}",
                     "{%- macro row(x) -%}\n<p>a</p>\n<p>b</p>\n{%- endmacro %}")
        self.assertEqual([k for k in split(block) if k], ["block content", "macro row"])
        self.assertEqual(graph.split_id("templates/x.html:block content", {"templates/x.html"}),
                         ("templates/x.html", "block content"))

    def test_broken_markup_loses_pieces_only(self):
        self.assertIsNone(split(page("<form>\n<p>a</p>\n<p>b</p>\n<p>c</p>")))  # never closed
        self.assertIsNone(split(page("{% block content %}\n<p>a</p>\n<p>b</p>\n<p>c</p>")))
        crossing = page("{% block a %}\n<div id=\"x\">\n<p>a</p>\n{% endblock %}\n<p>b</p>\n</div>")
        self.assertEqual([k for k in split(crossing) if k], ["block a"])  # the later one, crossing, is dropped
        unclosed_inside = page('<nav>\n<div id="d">\n<p>a</p>\n<p>b</p>\n</nav>')
        self.assertEqual([k for k in split(unclosed_inside) if k], ["nav"])
        for junk in ("<<<>>>\n" * 20, "</nav></nav>\n" * 10, "<a b='c>\n" * 30, "{{ {% #} %}}\n" * 20,
                     "\x00\x01\x7f\ufffd<nav>\n" * 10, "<nav\n" * 50):
            markup.split("templates/x.html", junk)
            markup.facts("templates/x.html", junk)

    def test_comments_raw_and_jinja_in_odd_places(self):
        self.assertIsNone(split(page("<!-- <nav>\n<a>1</a>\n<a>2</a>\n</nav> -->")))
        self.assertIsNone(split(page("{# <nav>\n<a>1</a>\n<a>2</a>\n</nav> #}")))
        self.assertIsNone(split(page("{% comment %}<nav>\n<a>1</a>\n<a>2</a>\n</nav>{% endcomment %}")))
        raw = page("{% raw %}", "{% block x %}\n<p>a</p>\n<p>b</p>\n{% endblock %}", "<nav>\n<a>1</a>\n<a>2</a>\n</nav>",
                   "{% endraw %}")
        self.assertEqual([k for k in split(raw) if k], ["nav"])  # raw content is HTML, never Jinja
        attrs = page("<nav class=\"{{ 'a' if n > 1 else 'b' }}\" {% if x %}hidden{% endif %}>\n<a>1</a>\n<a>2</a>\n</nav>")
        self.assertEqual([k for k in split(attrs) if k], ["nav"])
        script = page("<script>\n  if (a < b) { s = \"</div><nav>\"; }\n  {% if y %}x = {{ y|tojson }};{% endif %}\n"
                      "</script>", three("footer"))
        self.assertEqual([k for k in split(script) if k], ["script", "footer"])

    def test_a_piece_under_one_that_gave_way_keeps_a_parent(self):
        # (was: it hung on the block that gave way to it, an id never output: no parent called it)
        wrap = "<html>\n<body>\n<p>1</p>\n<p>2</p>\n<p>3</p>\n%s\n<p>4</p>\n<p>5</p>\n<p>6</p>\n</body>\n</html>\n"
        t = wrap % "{% block content %}<nav>\n<a>1</a>\n</nav><footer>\n<a>2</a>\n<a>3</a>\n</footer>{% endblock %}"
        markup._cache.clear()
        self.assertEqual(markup.facts("templates/x.html", t)[""]["children"], ["nav", "footer"])

    def test_names_follow_the_one_rule(self):
        # (48 at most, [A-Za-z0-9_.#/-]; else no piece. Was: block names cut at 64, `x:y#a`)
        long_a, long_b = "b" * 70 + "_one", "b" * 70 + "_two"
        t = page("{%% block %s %%}\n<p>a</p>\n<p>b</p>\n{%% endblock %%}" % long_a,
                 "{%% block %s %%}\n<p>a</p>\n<p>b</p>\n{%% endblock %%}" % long_b, three("x:y", ' id="a"'),
                 three("x-y", ' id="b"'))
        self.assertEqual([k for k in split(t) if k], ["x-y#b"])

    def test_a_tag_before_a_piece_on_its_line_is_not_the_pieces(self):
        # `{% block content %}<form>`: the block override is the file's (the block gave way), not the form's
        t = ('{% extends "base.html" %}\n<p>1</p>\n<p>2</p>\n<p>3</p>\n{% block content %}<form>\n<p>a</p>\n<p>b</p>\n'
             '</form>{% endblock %}\n<p>4</p>\n')
        markup._cache.clear()
        f = markup.facts("templates/x.html", t)
        self.assertEqual((f[""].get("blocks"), f["form"].get("blocks")), (["content"], None))

    def test_a_literal_url_is_the_route_it_names(self):
        # (was: also every route whose <var> it fits: a form posting to /notes/new linked /notes/<int:i>)
        routes = [("a", {"routes": [[["GET", "POST"], "/notes/new"]]}), ("b", {"routes": [[["GET"], "/notes/<int:i>"]]})]
        self.assertEqual(graph._routes_for(routes, "POST", "/notes/new"), ["a"])
        self.assertEqual(graph._routes_for(routes, "GET", "/notes/5"), ["b"])
        self.assertEqual(graph._routes_for(routes, "GET", "/notes/{}"), ["a", "b"])  # (an f-string: either)
        self.assertEqual(graph._routes_for(routes, "DELETE", "/notes/new"), ["a"])  # (no route with that method)

    def test_crlf_and_determinism(self):
        lf = page("{% block content %}", three("form"), "<p>x</p>", "{% endblock %}")
        self.assertEqual(split(lf.replace("\n", "\r\n")), split(lf))
        self.assertEqual(split(BASE), split(BASE))
        a = markup.facts("templates/base.html", BASE)
        markup._cache.clear()
        self.assertEqual(json.dumps(markup.facts("templates/base.html", BASE), sort_keys=True),
                         json.dumps(a, sort_keys=True))

    def test_caps_and_cost(self):
        big = page(three("nav")) + "<p>x</p>\n" * (markup.MAX_CHARS // 9)
        self.assertIsNone(split(big))
        self.assertEqual(markup.facts("templates/x.html", big + "{% extends 'base.html' %}"),
                         {"": {"extends": ["base.html"]}})  # too big: facts by pattern, one unit
        many = page(*[three("form", ' id="f%d"' % i) for i in range(markup.MAX_PARTS + 1)])
        self.assertIsNone(split(many))
        deep = "<div>" * 15000 + "\n<nav>\n<a>1</a>\n<a>2</a>\n</nav>\n" + "</div>" * 15000 + "\n" + "<p>x</p>\n" * 5
        # every tag kind, each built to make a scan restart or a regex backtrack; all under the cap
        for text in (deep, "<a '\n" * 40000, "{{" * 90000, "{%" * 90000, "<!--" * 40000, "{% raw %}" * 20000,
                     "<form>\n" * 25000, "<script>" * 20000, "<a " + "b=" * 60000 + ">",
                     "{% a " + (" " * 5000 + "x") * 20 + " %}", '{% from "m.html" import a' + (" " * 5000 + "x") * 20 + " %}",
                     "<a" + " " * 100000 + "b>", "{{ f" + " " * 100000 + "( }}",
                     "{% raw %}" + "{% endraw " * 14000,
                     "{% verbatim %}" + "{% endverbatim " * 12000, "{% comment %}x{% endcomment %}\n" * 6000,
                     "{% macro m() %}" * 8000 + "{% endmacro %}" * 8000,
                     "{% block a %}\n" * 6000 + "x\n" + "{% endblock %}\n" * 6000,
                     "".join('<div id="d%d">\n' % i for i in range(8000)) + "x\n" + "</div>\n" * 8000,
                     "".join("<nav>\n<p>a</p>\n" for _ in range(6000)) + "x\n" + "</nav>\n" * 6000,
                     "<a b=" * 40000, "{{ " + "m.f(" * 40000 + " }}", '{% from "m.html" import ' + "a, " * 60000 + "%}",
                     "<style>" + "--a: var(--b);" * 14000 + "</style>", "{{ url_for('a.b', filename='x') }}" * 5500,
                     "".join("<form>\n<p>a</p>\n<p>b</p>\n</form>\n" for _ in range(5000)),
                     "</div>" * 30000, "<div>" * 200 + "</span>" * 30000):
            text = text[:markup.MAX_CHARS - 100] + "\n<p>x</p>" * 10  # (under the cap, and lines enough to split)
            t0 = time.time()
            markup._cache.clear()
            markup.split("templates/x.html", text)
            markup.facts("templates/x.html", text)
            self.assertLess(time.time() - t0, 1, text[:30])

    def cheap(self, text):
        t0 = time.time()
        markup._cache.clear()
        markup.split("templates/x.html", text)
        return time.time() - t0

    def test_an_unclosed_end_tag_run_is_linear(self):
        self.assertLess(self.cheap("{% comment %}" + "{% endcomment " * 14214), 1)  # (was 37 s)

    def test_a_deep_nest_of_small_blocks_is_linear(self):
        text = "{%block a%}" * 8000 + "{%endblock%}" * 8000 + "\n<p>x</p>" * 10 + "\n"  # (lines: else no split)
        self.assertLess(len(text), markup.MAX_CHARS)
        self.assertLess(self.cheap(text), 1)  # (was 2.6 s)
        t = "{% block a %}\n" * 300 + "x\n" + "{% endblock %}\n" * 300  # (deeper than MAX_DEPTH: never a piece)
        self.assertEqual([p["pieces"] for p in markup.split("templates/x.html", t) if p["symbol"]], [[[256, 346]]])

    def test_other_syntaxes_stay_one_unit(self):
        for rel in ("x.vue", "x.svelte", "x.php", "x.txt", "templates/base"):
            self.assertIsNone(markup.split(rel, BASE), rel)
        self.assertEqual(markup.syntax("a/B.HTML"), "jinja")

    def test_erb_tags_are_blanked_and_the_html_split(self):
        page = ('<!DOCTYPE html>\n<html>\n<head>\n  <title><%= @title %></title>\n  <%= stylesheet_link_tag "app" %>\n'
                '</head>\n<body>\n  <nav>\n    <%= link_to "Home", root_path %>\n    <a href="/posts">Posts</a>\n'
                '  </nav>\n  <main>\n    <% @posts.each do |p| %> <%# a > in a comment %>\n'
                '      <p><%= p.title %></p>\n'
                '    <% end %>\n  </main>\n  <p><%% literal %></p>\n</body>\n</html>\n')
        for rel in ("app/views/layouts/application.html.erb", "x.rhtml", "lib/x_web/page.html.heex", "x.eex"):
            self.assertEqual(markup.syntax(rel), "erb", rel)
            self.assertEqual([(p["symbol"], p["pieces"]) for p in markup.split(rel, page)], [
                (None, [[1, 2], [7, 7], [17, 19]]), ("head", [[3, 6]]), ("nav", [[8, 11]]), ("main", [[12, 16]])])
        self.assertIsNone(markup.split("config/database.yml.erb", "production:\n  url: <%= ENV['DB'] %>\n"))
        self.assertEqual(markup.syntax("x.twig"), "jinja")  # (Twig is Jinja's syntax)


class Project(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        for rel, text in (("web.py", WEB), ("tests/test_web.py", TESTS), ("templates/base.html", BASE),
                          ("templates/login.html", LOGIN), ("templates/macros.html", MACROS),
                          ("templates/home.html", HOME), ("templates/_flash.html", "<p>flash</p>\n"),
                          (".aic/docs/app.aic", DOC)):
            self.put(rel, text)
        p = mock.patch.object(paths, "attached", lambda r: None)
        p.start()
        self.addCleanup(p.stop)
        self.calls, self.answers = [], []
        markup._cache.clear()

    def put(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def fake(self):
        def run(root, sdir, key, model, prompt, schema=None, **kw):
            self.calls.append(prompt)
            return {"structured_output": self.answers.pop(0), "total_cost_usd": 0.01}
        return mock.patch.object(compiler, "run_claude", run)

    def compile(self, answer=None):
        if answer is not None:
            self.answers.append(answer)
        with self.fake():
            return concepts.compile(self.root, "app")

    def answer(self, code):
        """A model answer: concept line -> code, and every unit answered."""
        return {"summary": "", "concepts": [{"line": n, "code": c, "status": "ok"} for n, c in code.items()],
                "symbols": [{"id": i, "what": "does " + i, "concepts": []} for i in concepts.scan(self.root)]}


FORM = "templates/login.html:form /auth/login"


@needs_engine
class GraphFactsTest(Project):
    def test_units_and_edges(self):
        units = concepts.scan(self.root)
        self.assertEqual(sorted(i for i in units if i.startswith("templates/")), [
            "templates/_flash.html", "templates/base.html", "templates/base.html:block content",
            "templates/base.html:head", "templates/base.html:main", "templates/base.html:nav",
            "templates/base.html:style", "templates/home.html", "templates/login.html", FORM,
            "templates/macros.html", "templates/macros.html:macro button", "templates/macros.html:macro field"])
        nav = units["templates/base.html:nav"]
        self.assertEqual((nav["start"], nav["end"], nav["kind"], nav["symbol"]), (12, 15, "element", "nav"))
        main = units["templates/base.html:main"]
        self.assertEqual([p[:2] for p in main["pieces"]], [(16, 17), (21, 21)])
        self.assertEqual(main["src"], "  <main>\n    <h1>{% block title %}Notes{% endblock %}</h1>\n…\n  </main>")
        u = graph.build(self.root, units)["units"]
        self.assertEqual(u["templates/base.html"]["calls"], ["templates/base.html:head", "templates/base.html:main",
                                                             "templates/base.html:nav"])
        self.assertEqual(u["templates/base.html:main"]["calls"], ["templates/base.html:block content"])
        self.assertEqual(u["templates/base.html:nav"]["refs"], ["web.py:home", "web.py:login"])  # url_for
        self.assertEqual(u["templates/base.html:head"]["data"], ["asset:pico.min.css", "meta:viewport"])
        self.assertEqual(u["templates/base.html:style"]["data"], ["css:--brand"])
        # a page: renders its own pieces, uses its layout, the layout's block it overrides, the macros it imports
        self.assertEqual(u["web.py:login"]["refs"], ["templates/login.html"])  # (render_template: the file)
        self.assertEqual(u["templates/login.html"]["calls"], [FORM])
        self.assertEqual(u["templates/login.html"]["uses"], ["templates/base.html", "templates/base.html:block content",
                                                             "templates/macros.html"])
        self.assertEqual(u[FORM]["calls"], ["templates/macros.html:macro field"])  # m.field(...)
        self.assertEqual(u[FORM]["refs"], ["web.py:login"])  # action="/auth/login", method post
        self.assertEqual(u["templates/home.html"]["refs"], ["templates/_flash.html"])  # {% include %}

    def test_a_file_of_pieces_only(self):
        # its own unit: its first line (was: the whole file, every macro again), a line lookup gives the piece
        units = concepts.scan(self.root)
        u = graph.build(self.root, units)["units"]
        self.assertEqual(units["templates/macros.html"]["src"], "{% macro field(name) %}")
        self.assertEqual(concepts.unit_at(units, "templates/macros.html", 1), "templates/macros.html:macro field")
        self.assertEqual(u["web.py:home"]["refs"], ["templates/home.html"])  # (the old id still resolves)

    def test_a_name_finds_what_it_found_before(self):
        # never a piece through a `/` or `.` inside its symbol (was: `login` named web.py:login and the form)
        g = graph.build(self.root, concepts.scan(self.root))
        self.assertEqual(graph.find_unit(g, "login"), "web.py:login")
        self.assertEqual(graph.find_unit(g, "base.html:nav"), "templates/base.html:nav")
        self.assertEqual(graph.find_unit(g, "nav"), "templates/base.html:nav")
        self.assertEqual(graph.find_unit(g, "form /auth/login"), FORM)
        self.assertEqual(graph.find_unit(g, "login.html"), "templates/login.html")

    def test_tests_reach_a_page_not_its_layout(self):
        g = graph.build(self.root, concepts.scan(self.root))
        self.assertEqual(graph.tests_reaching(g, [FORM]), {"tests/test_web.py:test_login": 3})
        self.assertEqual(graph.tests_reaching(g, ["templates/macros.html:macro field"]),
                         {"tests/test_web.py:test_login": 4})
        self.assertEqual(graph.tests_reaching(g, ["templates/macros.html:macro button"]), {})
        self.assertEqual(graph.tests_through_layouts(g, ["templates/macros.html:macro button"]),
                         ({"tests/test_web.py:test_login": 4}, [("import", "templates/macros.html")]))
        self.assertEqual(graph.tests_through_layouts(g, ["web.py:login"]), ({}, []))  # (Python: never)
        self.assertEqual(graph.tests_reaching(g, ["templates/_flash.html"]), {"tests/test_web.py:test_home": 3})
        self.assertEqual(graph.tests_reaching(g, ["templates/base.html:nav"]), {})  # (else: every test)
        self.assertEqual(graph.tests_reaching(g, ["templates/base.html"]),  # the layout itself: every page's
                         {"tests/test_web.py:test_home": 3, "tests/test_web.py:test_login": 3})
        self.assertEqual(graph.tests_reaching(g, ["templates/base.html:block content"]),
                         {"tests/test_web.py:test_home": 3, "tests/test_web.py:test_login": 3})
        self.assertEqual(g["units"][FORM]["reached_from"], {"web.py:login": 2})
        self.assertNotIn("reached_from", g["units"]["templates/base.html:nav"])
        line = graph.facts_line(g, "templates/login.html")
        self.assertIn("uses base.html, base.html:block content, macros.html", line.replace("templates/", ""))
        self.assertNotIn("data templates", line)

    def test_cache_keyed_by_the_splitter_too(self):
        self.assertNotEqual(graph.signature(), "")
        with open(markup.__file__, "rb") as f:
            src = f.read()
        graph._SIGNATURE.clear()
        try:
            with mock.patch("builtins.open", mock.mock_open(read_data=src + b"#")):
                other = graph.signature()
        finally:
            graph._SIGNATURE.clear()
        self.assertNotEqual(other, graph.signature())

    def test_a_scan_that_did_not_split_gets_the_facts_on_the_file(self):
        with mock.patch.object(markup, "split", lambda rel, text: None):
            units = concepts.scan(self.root)
        u = graph.build(self.root, units, cache=False)["units"]
        self.assertNotIn("templates/base.html:nav", u)
        self.assertEqual(u["templates/base.html"]["refs"], ["web.py:home", "web.py:login"])
        self.assertEqual(u["templates/login.html"]["refs"], ["web.py:login"])  # (its form's action)


@needs_engine
class UpgradeTest(Project):
    def old_index(self):
        """An index compiled when every template was one unit, by an older graph reader."""
        with mock.patch.object(markup, "split", lambda rel, text: None):
            ans = self.answer({1: [], 2: ["web.py:login", "templates/login.html"], 3: ["templates/login.html"],
                               4: ["templates/base.html"], 5: ["templates/base.html"],
                               6: ["web.py:home", "templates/home.html"]})
            self.compile(ans)
        p = concepts.index_path(self.root, "app")
        idx = paths.read_json(p)
        idx["graph_version"] = "2-older"
        paths.write_json(p, idx)
        return idx

    def test_only_concepts_on_split_templates_are_asked(self):
        old = self.old_index()
        self.assertIn("templates/base.html", {s["id"] for s in old["symbols"]})
        plan = concepts._plan(self.root, "app")
        self.assertEqual([n["key"] for n in plan["ask_nodes"]],
                         ["app/log_in", "app/log_in/login_form", "app/layout", "app/layout/nav"])
        self.assertEqual(sorted(u["id"] for u in plan["ask_units"]), [
            "templates/base.html", "templates/base.html:block content", "templates/base.html:head",
            "templates/base.html:main", "templates/base.html:nav", "templates/base.html:style",
            "templates/login.html", FORM, "templates/macros.html", "templates/macros.html:macro button",
            "templates/macros.html:macro field"])  # (home.html, _flash.html: not split, not asked)
        # the old mappings stay valid: a concept the model does not answer keeps its whole-file id
        d = self.compile({"summary": "", "concepts": [], "symbols": []})
        self.assertEqual(d["index"]["calls"], 1)
        idx = concepts.load_index(self.root, "app")
        self.assertEqual(next(c for c in idx["concepts"] if c["key"] == "app/layout/nav")["code"],
                         ["templates/base.html"])
        self.assertEqual(idx["graph_version"], graph.signature(self.root))

    def test_a_new_reader_alone_asks_nothing(self):
        for rel in ("templates/base.html", "templates/login.html", "templates/macros.html"):
            os.unlink(os.path.join(self.root, rel))  # (what is left is too small to split)
        self.old_index()
        self.assertEqual(self.compile()["index"]["calls"], 0)


@needs_engine
class ShowTest(Project):
    def setUp(self):
        super().setUp()
        # a partial the layout includes (not in a piece of it: the layout's own unit includes it)
        self.put("templates/base.html", BASE.replace("</body>", '{% include "_foot.html" %}\n</body>'))
        self.put("templates/_foot.html", "<p>foot</p>\n")
        self.compile(self.answer({1: [], 2: ["web.py:login"], 3: [FORM], 4: ["templates/base.html"],
                                  5: ["templates/base.html:nav"],
                                  6: ["web.py:home", "templates/home.html", "templates/_foot.html"]}))

    def run_cli(self, *argv):
        out = io.StringIO()
        with mock.patch.object(paths, "find_root", lambda *a: self.root), mock.patch("sys.stdout", out):
            rc = cli.main(list(argv))
        return rc, out.getvalue()

    def build_lines(self, key):
        nodes, by_key, syms, idx = concepts._current(self.root, "app")
        ctx = {"root": self.root, "doc": "app", "nodes": nodes, "by_key": by_key, "syms": syms, "idx": idx}
        return concepts._touches(ctx, concepts.find_node(nodes, key))

    def test_touch_tests_and_hover_show_the_piece(self):
        t = concepts.touch_text(concepts.touch(self.root, "app", "nav"))
        self.assertIn("code:\n  templates/base.html:12-15  nav\n", t)
        self.assertIn("shares code with:\n  (nothing)", t)
        self.assertIn("templates/base.html -> templates/base.html:nav  (L4 app/layout)", t)
        t = concepts.touch_text(concepts.touch(self.root, "app", "login_form"))
        self.assertIn("code:\n  templates/login.html:5-9  form /auth/login\n", t)
        self.assertIn("tests:\n  tests/test_web.py:1-2  test_login\nreached from:", t)  # (its own: no layout line)
        self.assertIn("reached from:\n  GET,POST /auth/login  web.py:login (2 hops)", t)
        rc, out = self.run_cli("tests", "layout")  # the layout: every page's tests, its own
        self.assertEqual(out.strip(), "tests reaching L4 app/layout\n  tests/test_web.py:5-6  test_home  (3 hops)\n"
                                      "  tests/test_web.py:1-2  test_login  (3 hops)")
        rc, out = self.run_cli("hover", "layout/nav")
        self.assertIn("templates/base.html:12-15  nav", out)
        self.assertIn("refs:          web.py:home, web.py:login", out)
        rc, out = self.run_cli("touch", "templates/base.html:13")  # a line in the piece: its concept
        self.assertTrue(out.startswith("app/layout/nav (line 5)"), out)
        self.assertEqual(concepts.unit_at(concepts.scan(self.root), "templates/base.html", 19),
                         "templates/base.html:block content")

    def test_tests_through_the_layout(self):
        # a layout's piece: every page renders it; one line in touch, hover and build, listed by `aic tests`
        line = "none of its own; 2 reach it through pages that extend templates/base.html"
        r = concepts.touch(self.root, "app", "layout/nav")
        self.assertEqual(r["tests"], [])
        self.assertEqual([(t["id"], t["hops"]) for t in r["layout_tests"]],
                         [("tests/test_web.py:test_home", 4), ("tests/test_web.py:test_login", 4)])
        self.assertIn("tests:\n  %s\ncalled from outside it:" % line, concepts.touch_text(r))
        self.assertNotIn("reached from", concepts.touch_text(r))  # (no layout tests or routes as noise there)
        rc, out = self.run_cli("hover", "layout/nav")
        self.assertIn("tests:\n  " + line, out)
        self.assertIn("- tests: " + line, self.build_lines("layout/nav"))
        rc, out = self.run_cli("tests", "layout/nav")
        self.assertEqual(out.strip(), "no test of its own reaches L5 app/layout/nav\n"
                                      "2 through pages that extend templates/base.html:\n"
                                      "  tests/test_web.py:5-6  test_home  (4 hops)\n"
                                      "  tests/test_web.py:1-2  test_login  (4 hops)")
        # a partial the layout includes: the same; with tests of its own, `+N` after them
        rc, out = self.run_cli("tests", "templates/_foot.html")
        self.assertTrue(out.startswith("no test of its own reaches templates/_foot.html\n"
                                       "2 through pages that extend templates/base.html:\n"), out)
        t = concepts.touch_text(concepts.touch(self.root, "app", "home"))
        self.assertIn("tests:\n  tests/test_web.py:5-6  test_home\n"
                      "  +1 reaches it through pages that extend templates/base.html\n", t)
        self.assertIn("- tests: test_home; +1 reaches it through pages that extend templates/base.html",
                      self.build_lines("home"))
        # a page's own piece: its tests only, no layout line
        self.assertEqual(concepts.touch(self.root, "app", "login_form")["layout_tests"], [])
        self.assertEqual(self.build_lines("login_form")[-1], "- tests: test_login")


if __name__ == "__main__":
    unittest.main()
