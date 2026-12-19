"""Reader extensions and the readers engine (aic/readers/, aic/aic/readers.py).

The engine's own tests (moved from aiblob's tests/test_generic_split.py with the engine) run the real engine
in its venv (${XDG_DATA_HOME}/aic/readers-venv, made by `aic init`); they are skipped without it. The rest
fakes the engine's answer where it can."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from aic import cli, compiler, concepts, graph, paths, readers, style  # noqa: E402

VENV = readers.venv_python()
HAVE_ENGINE = os.access(VENV, os.X_OK) and not readers.status()["missing"]
needs_engine = unittest.skipUnless(HAVE_ENGINE, "needs the readers venv (`aic init` makes it)")
FIXTURES = os.path.join(HERE, "tests", "fixtures", "readers")

GD = '''extends Area2D
signal hit
@export var speed = 400

func _ready():
\thide()

func start(pos):
\tposition = pos
\tshow()

class Inner:
\tvar x = 1
\tfunc bar(y):
\t\treturn start(y)
'''
RS = '''use std::io;

#[derive(Debug)]
struct Point { x: i32 }

impl Point {
    fn new() -> Point { Point { x: 1 } }
    fn area(&self) -> i32 {
        self.x
    }
}

fn main() {
    let p = Point::new();
    p.area();
}

#[test]
fn it_works() {
    main();
}
'''
JAVA = '''package a;
public class Main {
    int x;
    public Main() {}
    static void run(int a) { helper(); }
    static void run(String s) {}
    static void helper() {}
    public static void main(String[] args) { run(1); }
}
'''
CS = '''namespace App {
    public class Player {
        int hp;
        public Player() { hp = 3; }
        public void Hit(int d) { hp -= d; Log(); }
        void Log() { }
    }
}
'''
CPP = '''#include <x>
namespace ns {
class Foo {
public:
    void bar();
    int baz() { return 1; }
};
void Foo::bar() { baz(); }
}
int main() { ns::Foo f; f.bar(); }
'''
LUA = '''local M = {}
local function helper(x)
  return x
end
function M.start(a)
  return helper(a)
end
return M
'''
RB = '''module Util
  class Foo
    def initialize(x)
      @x = x
    end
    def self.make
      new(1)
    end
  end
end
'''
PHP = '''<?php
namespace App;
function helper($x) { return $x; }
class User {
    public function name() { return helper(1); }
}
'''
SWIFT = '''import UIKit
class View: UIView {
    func draw() { helper() }
}
func helper() {}
'''
KT = '''package a
class Foo(val x: Int) {
    fun bar(): Int = x
}
fun top() { Foo(1).bar() }
'''
EX = '''defmodule M do
  def f(x), do: g()
  defp g, do: 1
end
'''
TSCN = '''[gd_scene load_steps=3 format=3]

[ext_resource type="Script" path="res://main.gd" id="1"]

[sub_resource type="Curve2D" id="Curve2D_1"]
point_count = 2

[node name="Main" type="Node"]
script = ExtResource("1")

[node name="HUD" type="CanvasLayer" parent="."]

[node name="ScoreLabel" type="Label" parent="HUD"]
text = "0"
horizontal_alignment = 1

[node name="Mob" type="RigidBody2D" parent="." groups=["mobs"]]
mass = 2.0

[connection signal="hit" from="Player" to="." method="game_over"]
'''


def engine(files, rds=()):
    """The real engine's answer for `files`, with reader requests `rds`."""
    return readers.run({"files": files, "paths": sorted(files), "readers": list(rds), "version": "test"})


def recs(files, rds=()):
    return {r["id"]: r for r in engine(files, rds)["functions"]}


def venv_py(code):
    """Run `code` in the engine's venv with split.py importable: its stdout."""
    p = subprocess.run([VENV, "-I", "-c", "import sys; sys.path.insert(0, %r)\n%s" % (readers.TOP, code)],
                       capture_output=True, text=True, timeout=120)
    if p.returncode:
        raise AssertionError(p.stderr)
    return p.stdout.strip()


@needs_engine
class EngineTest(unittest.TestCase):
    """The base layer: the same rules for every language (moved from aiblob with the engine)."""

    def test_each_language_is_cut_into_its_definitions(self):
        got = recs({"x.gd": GD, "a.rs": RS, "Main.java": JAVA, "p.cs": CS, "f.cpp": CPP, "m.lua": LUA, "u.rb": RB,
                    "u.php": PHP, "v.swift": SWIFT, "k.kt": KT, "m.ex": EX})
        self.assertEqual(sorted(got), sorted([
            "x.gd", "x.gd:_ready", "x.gd:start", "x.gd:Inner", "x.gd:Inner.bar",
            "a.rs", "a.rs:Point", "a.rs:Point.new", "a.rs:Point.area", "a.rs:main", "a.rs:it_works",
            "Main.java", "Main.java:Main", "Main.java:Main.Main", "Main.java:Main.run", "Main.java:Main.helper",
            "Main.java:Main.main",
            "p.cs", "p.cs:App", "p.cs:App.Player", "p.cs:App.Player.Player", "p.cs:App.Player.Hit",
            "p.cs:App.Player.Log",
            "f.cpp", "f.cpp:ns.Foo", "f.cpp:ns.Foo.bar", "f.cpp:ns.Foo.baz", "f.cpp:main",
            "m.lua", "m.lua:helper", "m.lua:M.start",
            "u.rb", "u.rb:Util", "u.rb:Util.Foo", "u.rb:Util.Foo.initialize", "u.rb:Util.Foo.make",
            "u.php", "u.php:helper", "u.php:User", "u.php:User.name",
            "v.swift", "v.swift:View", "v.swift:View.draw", "v.swift:helper",
            "k.kt", "k.kt:Foo", "k.kt:Foo.bar", "k.kt:top",  # (Kotlin: no tags query, the node-type rule)
            "m.ex", "m.ex:M", "m.ex:M.f", "m.ex:M.g"]))
        self.assertEqual(got["x.gd:start"]["pieces"], [[8, 10]])
        self.assertEqual(got["x.gd:Inner"]["pieces"], [[12, 13]])  # (a container keeps what its members leave)
        self.assertEqual(got["a.rs:Point"]["pieces"], [[3, 4]])  # (its attribute is its line)
        self.assertEqual(got["Main.java:Main.run"]["pieces"], [[5, 6]])  # (overloads: one unit)
        self.assertEqual(got["f.cpp:ns.Foo.bar"]["pieces"], [[5, 5], [8, 8]])  # (declared in, defined outside)
        self.assertEqual((got["a.rs"]["lang"], got["x.gd"]["symbol"]), ("rust", ""))

    def test_calls_and_refs_by_a_name_one_unit_has(self):
        got = recs({"x.gd": GD, "a.rs": RS, "Main.java": JAVA, "p.cs": CS, "f.cpp": CPP, "m.lua": LUA,
                    "u.php": PHP, "v.swift": SWIFT, "m.ex": EX})
        for uid, calls in (("x.gd:Inner.bar", ["x.gd:start"]), ("a.rs:main", ["a.rs:Point.area", "a.rs:Point.new"]),
                           ("Main.java:Main.main", ["Main.java:Main.run"]),
                           ("p.cs:App.Player.Hit", ["p.cs:App.Player.Log"]), ("f.cpp:ns.Foo.bar", ["f.cpp:ns.Foo.baz"]),
                           ("m.lua:M.start", ["m.lua:helper"]), ("u.php:User.name", ["u.php:helper"]),
                           ("v.swift:View.draw", ["v.swift:helper"]), ("m.ex:M.f", ["m.ex:M.g"])):
            self.assertEqual(got[uid]["calls"], calls, uid)
        self.assertEqual(got["a.rs"]["refs"], ["a.rs:Point"])  # (`impl Point`: a reference, from the file's own)
        # a name two units have is no call; nor is a unit's call to itself
        two = recs({"a.lua": "function go()\n  helper()\nend\n", "b.lua": "function helper()\n  helper()\nend\n",
                    "c.lua": "function helper()\nend\nfunction other()\nend\n"})
        self.assertEqual((two["a.lua:go"]["calls"], two["b.lua:helper"]["calls"]), ([], []))

    def test_a_call_whose_arguments_do_not_fit_is_not_that_function_and_by_name_is_guessed(self):
        got = recs({"main.gd": "func go():\n\t$HUD.show_it(1)\n\t$Timer.start()\n\tlocal(1, 2)\n\n"
                               "func local(a, b = 1):\n\tpass\n",
                    "hud.gd": "func show_it(text):\n\tpass\n", "player.gd": "func start(pos):\n\tpass\n"})
        go = got["main.gd:go"]
        self.assertEqual(go["calls"], ["hud.gd:show_it", "main.gd:local"])  # (not player.gd:start: needs an arg)
        self.assertEqual(go["guessed"], ["hud.gd:show_it"])  # (on a node of unknown type, found by its name)
        # `Point::new()`: the receiver is the target's container; `p.area()`: a variable, found by name
        self.assertEqual(recs({"a.rs": RS})["a.rs:main"]["guessed"], ["a.rs:Point.area"])
        self.assertEqual(venv_py("import split as g; print(g._arity(g._parser('rust').parse("
                                 "b'fn f(&self, a: i32, b: &[u8]) {}').root_node.children[0]))"), "(2, 2)")

    def test_tests_and_mains(self):
        got = recs({"a.rs": RS, "Main.java": JAVA, "tests/player_test.gd": "func test_hit():\n\tpass\n\nfunc helper():"
                                                                             "\n\tpass\n",
                    "spec/util_spec.lua": "local function setup()\nend\nreturn 1\n"})
        self.assertEqual(got["a.rs:it_works"]["entry"], {"kind": "test", "label": "test it_works"})  # (#[test])
        self.assertEqual(got["a.rs:main"]["entry"], {"kind": "entry", "label": "main"})
        self.assertEqual(got["Main.java:Main.main"]["entry"], {"kind": "entry", "label": "main"})
        self.assertEqual(got["tests/player_test.gd:test_hit"]["entry"]["kind"], "test")
        self.assertNotIn("entry", got["tests/player_test.gd:helper"])
        # a test file with no test function: its own unit is one (so aic counts the whole file as tests)
        self.assertEqual(got["spec/util_spec.lua"]["entry"], {"kind": "test", "label": "test spec/util_spec.lua"})
        script = recs({"run.lua": "#!/usr/bin/env lua\nlocal function f()\nend\nf()\n"})
        self.assertEqual(script["run.lua"]["entry"], {"kind": "entry", "label": "run"})

    def test_the_file_keeps_its_id_and_a_file_with_nothing_is_not_cut(self):
        got = recs({"m.lua": LUA, "data.lua": "return { a = 1, b = 2 }\n", "only.gd": "func a():\n\tpass\n"})
        self.assertEqual(got["m.lua"]["pieces"], [[1, 1], [8, 8]])  # what no definition holds: the file's own
        self.assertFalse(any(r.startswith("data.lua") for r in got))  # no definition: no record (one unit)
        # nothing left to the file: its first non-blank line, shared with the unit there
        self.assertEqual((got["only.gd"]["pieces"], got["only.gd:a"]["pieces"]), ([[1, 1]], [[1, 2]]))

    def test_caps_leave_a_file_whole(self):
        many = "".join("func f%d():\\n\\tpass\\n" % i for i in range(30))
        self.assertEqual(venv_py("import split as g\ng.MAX_UNITS = 20\nprint(g.split('x.gd', '%s') is None)\n"
                                 "g.MAX_CHARS = 100\nprint(g.split('m.lua', %r) is None)" % (many, LUA)), "True\nTrue")

    def test_a_godot_scene_is_cut_into_its_nodes(self):
        got = recs({"main.tscn": TSCN})
        self.assertEqual({i: r["pieces"] for i, r in got.items()}, {
            "main.tscn": [[1, 6], [11, 11], [20, 20]],  # (HUD sets nothing: its header stays in the scene's unit)
            "main.tscn:Main": [[8, 9]], "main.tscn:HUD/ScoreLabel": [[13, 15]], "main.tscn:Mob": [[17, 18]]})
        self.assertEqual(got["main.tscn"]["lang"], "godot_scene")

    def test_without_the_pack_grammar_files_stay_whole(self):
        out = json.loads(venv_py(
            "import json, engine, split as g\ng.get_language = None\n"
            "d = engine.Engine({'files': {'x.gd': %r, 'main.tscn': %r}}).run({})\n"
            "print(json.dumps([sorted(r['id'] for r in d['functions']), d.get('unsplit')]))" % (GD, TSCN)))
        self.assertFalse(any(r.startswith("x.gd") for r in out[0]))
        self.assertIn("main.tscn:Main", out[0])  # (scenes need no grammar)
        self.assertEqual(out[1], {"files": 1, "why": "tree-sitter-language-pack is not installed in the readers venv"})

    def test_every_query_compiles_and_every_language_loads(self):
        got = json.loads(venv_py(
            "import json, os, split as g\nlangs = set(g.languages().values()) - g.NO_GRAMMAR\n"
            "dirs = [d for d in os.listdir(g.QUERIES) if os.path.isfile(os.path.join(g.QUERIES, d, 'tags.scm'))]\n"
            "print(json.dumps({'langs': sorted(langs), 'parsers': [l for l in langs if g._parser(l) is None],"
            " 'dirs': dirs, 'queries': [d for d in dirs if g._query(d) is None],"
            " 'licences': [d for d in dirs if not os.path.exists(os.path.join(g.QUERIES, d, 'LICENSE'))],"
            " 'ours': [d for d in dirs if 'written for aic' in open(os.path.join(g.QUERIES, d, 'tags.scm')).readline()]"
            "}))"))
        self.assertTrue({"gdscript", "rust", "java", "csharp", "cpp", "lua", "ruby", "php", "swift", "kotlin", "zig",
                         "erlang", "commonlisp", "haskell"} <= set(got["langs"]))
        # (a vendored tags query comes with its licence; one written for aic says so on its first line)
        self.assertEqual((got["parsers"], got["queries"], sorted(got["licences"])), ([], [], sorted(got["ours"])))
        self.assertIn("gdscript", got["ours"])
        self.assertTrue(set(got["dirs"]) <= set(got["langs"]))

    def test_the_split_is_cached_as_json_in_the_users_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.chmod(tmp, 0o700)
            cache = os.path.join(tmp, "c.split")
            req = {"files": {"a.rs": RS, "main.tscn": TSCN}, "readers": [], "version": "v1", "cache": cache,
                   "root": os.path.join(tmp, "proj")}
            first = readers.run(req)
            with open(cache) as f:
                saved = json.load(f)
            self.assertEqual(saved["version"], "v1")
            self.assertEqual(len(saved["files"]), 2)
            self.assertEqual(oct(os.stat(cache).st_mode & 0o777), "0o600")
            self.assertEqual(readers.run(req)["functions"], first["functions"])
            # inside the project: never read nor written
            inside = dict(req, cache=os.path.join(tmp, "proj", "c.split"), root=os.path.join(tmp, "proj"))
            os.makedirs(inside["root"])
            readers.run(inside)
            self.assertFalse(os.path.exists(inside["cache"]))

    def test_provenance_of_base_facts(self):
        got = recs({"a.rs": RS})
        why = {w["fact"]: (w["by"], w["at"]) for w in got["a.rs:main"]["why"]}
        self.assertEqual(why["calls a.rs:Point.new"], ("base rust", "queries/rust/extra.scm:3"))
        self.assertEqual(why["calls a.rs:Point.area"][1], "queries/rust/tags.scm:46")
        self.assertEqual(why["entry [main]"], ("base rust", "engine rule: main"))

    def test_every_language_is_cut_and_its_level_is_what_its_sample_shows(self):
        """Each language of languages.json with no vendored tags query and no reader of its own has a small
        real-looking sample (fixtures/readers/languages.json): it is cut into units (better than one per file), and
        it finds calls exactly when `aic readers` says it does (readers.level, NO_CALLS: measured, not hoped)."""
        with open(os.path.join(FIXTURES, "languages.json")) as f:
            samples = json.load(f)
        got = json.loads(venv_py(
            "import json, split as g\nsamples = %r\nout = {}\n"
            "for lang, text in samples.items():\n"
            "    g.OVERRIDE['x.sample'] = lang\n    r = g.split('x.sample', text)\n"
            "    out[lang] = [sorted(s for s in r[1] if s), sum(1 for c in r[2] if c[2] == 'call')] if r else None\n"
            "print(json.dumps(out))" % samples))
        langs = paths.read_json(os.path.join(readers.TOP, "queries", "languages.json"))
        vendored = {d for d in langs if os.path.exists(os.path.join(readers.TOP, "queries", d, "LICENSE"))}
        own = readers.ANALYZED | readers.LINES | {"python", "godot_scene", "gdscript"}
        self.assertEqual(sorted(set(langs) - vendored - own), sorted(samples))  # (a sample for each)
        for lang, (units, calls) in ((k, v or [[], 0]) for k, v in got.items()):
            self.assertGreaterEqual(len(units), 2, "%s: %s" % (lang, units))  # (more than the file's own)
            self.assertEqual(calls > 0, readers.level(lang) != "units only: calls aren't read", "%s: %d calls, %s" % (
                lang, calls, readers.level(lang)))
        self.assertEqual(readers.NO_CALLS - {"godot_scene"}, {k for k, v in got.items() if not v[1] and not
                                                              os.path.exists(os.path.join(readers.TOP, "queries", k,
                                                                                          "tags.scm"))})
        self.assertEqual(got["zig"][0], ["Point", "Point.norm", "add", "main"])
        self.assertEqual(got["commonlisp"][0], ["main", "neighbours", "step-grid", "with-grid"])  # (names with -)
        self.assertEqual(got["vim"][0], ["s.double", "shop.total"])  # (`s:double`, `shop#total`)
        self.assertEqual(got["hare"][0], ["double", "main", "total"])  # (its root, a `module`, is no container)

    def test_renpy_and_assembly_are_cut_line_by_line(self):
        rpy = paths.read_text(os.path.join(readers.TOP, "queries", "renpy", "samples", "game", "script.rpy"))
        got = recs({"game/script.rpy": "\ufeff" + rpy, "boot.asm": paths.read_text(os.path.join(
            readers.TOP, "queries", "asm", "samples", "boot", "boot.asm"))})
        self.assertEqual({i: r["pieces"] for i, r in got.items() if i.startswith("game/")}, {
            "game/script.rpy": [[1, 2]], "game/script.rpy:init python": [[4, 4]],
            "game/script.rpy:award": [[5, 6]], "game/script.rpy:Bag": [[8, 10]],
            "game/script.rpy:transform slide_in": [[12, 14]], "game/script.rpy:screen hud": [[16, 19]],
            "game/script.rpy:screen clock": [[21, 22]], "game/script.rpy:label start": [[24, 30]],
            "game/script.rpy:label middle": [[32, 34]], "game/script.rpy:label ending": [[36, 38]]})
        self.assertEqual(got["game/script.rpy:label start"]["calls"], [
            "game/script.rpy:award", "game/script.rpy:label ending", "game/script.rpy:label middle",
            "game/script.rpy:screen hud"])  # (not `jump right in`: that is dialogue)
        self.assertEqual(got["game/script.rpy:label start"]["refs"], ["game/script.rpy:transform slide_in"])
        self.assertEqual({i: r["pieces"] for i, r in got.items() if i.startswith("boot.asm")}, {
            "boot.asm": [[1, 5], [39, 39]], "boot.asm:_start": [[7, 11]], "boot.asm:print": [[13, 24]],
            "boot.asm:print_nl": [[26, 31]], "boot.asm:exit": [[33, 37]], "boot.asm:HELLO": [[40, 40]]})
        self.assertEqual(got["boot.asm:_start"]["calls"], ["boot.asm:print", "boot.asm:print_nl"])

    def test_components_and_bats_are_read_by_the_analyzer(self):
        top = os.path.join(readers.TOP, "builtin")
        texts = {rel: paths.read_text(os.path.join(top, d, "samples", sub, rel)) for d, sub, rel in (
            ("javascript", "components", "src/Counter.vue"), ("javascript", "components", "src/Toggle.svelte"),
            ("javascript", "components", "src/index.astro"), ("javascript", "components", "src/util.ts"),
            ("shell", ".bats", "test/math.bats"), ("shell", ".bats", "test/helper.bash"))}
        self.assertEqual({r: readers.language(r, t) for r, t in texts.items()}, {
            "src/Counter.vue": "typescript", "src/Toggle.svelte": "javascript", "src/index.astro": "typescript",
            "src/util.ts": "typescript", "test/math.bats": "bash", "test/helper.bash": "bash"})
        found = readers.discover()[0]
        req = readers._request(found, readers.activate(HERE, texts, found), sorted(texts), texts, texts)
        self.assertEqual(req["langs"], {"src/Counter.vue": "typescript", "src/Toggle.svelte": "javascript"})
        got = {r["id"]: r for r in readers.run(req)["functions"]}
        self.assertEqual(got["src/Counter.vue:increment"]["pieces"], [[15, 17]])
        self.assertEqual(got["src/Counter.vue:<module>"]["pieces"], [[1, 9], [18, 22]])  # (the template, the style)
        self.assertEqual(got["src/Counter.vue:increment"]["calls"], ["src/util.ts:clamp"])
        self.assertEqual(got["src/index.astro:title"]["calls"], ["src/util.ts:clamp"])  # (Astro's frontmatter)
        t = got["test/math.bats:<test adds two numbers>"]
        self.assertEqual((t["pieces"], t["calls"], t["entry"]["kind"]), ([[9, 12]], ["test/helper.bash:add"], "test"))
        self.assertNotIn("entry", got["test/math.bats:setup"])


class EngineCacheTest(unittest.TestCase):
    """engine.py's cache loader is stdlib: it never reads one inside the project or not the user's own."""

    def setUp(self):
        sys.path.insert(0, readers.TOP)
        self.addCleanup(sys.path.remove, readers.TOP)
        import engine
        self.engine = engine

    def test_refuses_the_project_and_writable_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.chmod(tmp, 0o700)
            p = os.path.join(tmp, "x.split")
            with open(p, "w") as f:
                json.dump({"version": "v", "files": {"k": [None]}}, f)
            os.chmod(p, 0o600)
            self.assertEqual(self.engine.load_cache(p, "v"), {"k": [None]})
            self.assertEqual(self.engine.load_cache(p, "other"), {})
            self.assertEqual(self.engine.load_cache(p, "v", root=tmp), {})  # (inside the project)
            os.chmod(p, 0o666)
            self.assertEqual(self.engine.load_cache(p, "v"), {})
            os.chmod(p, 0o600)
            os.symlink(p, os.path.join(tmp, "link"))
            self.assertEqual(self.engine.load_cache(os.path.join(tmp, "link"), "v"), {})


class PrivateCacheTest(unittest.TestCase):
    """The engine's answers (readers.export) live in the user's cache: 0600 files in a 0700 dir, never read when
    writable by others or a symlink, never in the project; unused for 30 days: removed at the next save."""

    def test_the_private_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": tmp}):
                path = readers._stem("/some/project") + ".json"
                self.assertTrue(path.startswith(os.path.join(tmp, "aic", "readers") + os.sep))
                readers.write_private(path, {"key": "k"})
            self.assertEqual(oct(os.stat(path).st_mode & 0o777), "0o600")
            self.assertEqual(oct(os.stat(os.path.dirname(path)).st_mode & 0o777), "0o700")
            self.assertEqual(readers.read_private(path), {"key": "k"})
            os.chmod(path, 0o622)  # writable by others: never read
            self.assertIsNone(readers.read_private(path))
            os.chmod(path, 0o600)
            link = path + ".link.json"
            os.symlink(path, link)  # a symlink: never followed
            self.assertIsNone(readers.read_private(link))
            stale = os.path.join(os.path.dirname(path), "0" * 64 + ".split")
            with open(stale, "w") as f:
                f.write("x")
            os.utime(stale, (1, 1))
            readers.write_private(path, {"key": "k2"})
            self.assertFalse(os.path.exists(stale))
            self.assertTrue(os.path.exists(path))
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": "rel/cache", "HOME": "/home/u"}):
            self.assertEqual(readers.cache_dir(), "/home/u/.cache/aic/readers")  # (relative: ignored, XDG spec)


# -- manifests and detection --------------------------------------------------
class XdgCase(unittest.TestCase):
    """A temporary user config (extensions) and cache; the project in self.root."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = os.path.realpath(self.tmp.name)
        self.root = os.path.join(base, "proj")
        os.makedirs(os.path.join(self.root, ".aic"))
        self.cfg = os.path.join(base, "config")
        self.cache = os.path.join(base, "cache")
        p = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.cfg, "XDG_CACHE_HOME": self.cache})
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(readers, "venv_python", lambda: VENV)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(paths, "attached", lambda r: None)
        p.start()
        self.addCleanup(p.stop)
        readers._said.clear()

    def put(self, rel, text, root=None):
        p = os.path.join(root or self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        return p

    def ext(self, name, manifest, files=None):
        """A user extension."""
        d = os.path.join(readers.user_dir(), name)
        self.put(os.path.join(d, readers.MANIFEST), json.dumps(manifest), "/")
        for rel, text in (files or {}).items():
            self.put(os.path.join(d, rel), text, "/")
        for p in (readers.user_dir(), d):
            os.chmod(p, 0o755)
        return d


class DetectTest(XdgCase):
    def test_imports_are_per_file_markers_and_packages_per_project(self):
        self.ext("sinatra", {"language": "ruby", "detect": {"imports": ["sinatra"]}})
        self.ext("rails", {"language": "ruby", "detect": {"imports": ["rails"]}})
        self.ext("flask", {"language": "python", "detect": {"imports": ["flask"]}})
        self.ext("game", {"language": ["gdscript", "godot_scene"], "detect": {"files": ["project.godot"]}})
        self.ext("react", {"language": "rust", "detect": {"package": ["react"]}})
        texts = {"web/app.rb": "require 'sinatra'\nget '/' do\nend\n", "web/admin.rb": "require 'rails/all'\n",
                 "lib/x.rb": "puts 1\n", "app.py": "from flask import Flask\n", "api.py": "import fastapi\n",
                 "a.gd": "func f():\n\tpass\n", "s.tscn": "[gd_scene]\n", "src/lib.rs": "fn main() {}\n",
                 "package.json": '{"dependencies": {"react": "18"}}'}
        act = readers.activate(self.root, texts, rels=list(texts) + ["project.godot", "art/x.png"])
        self.assertEqual((act["sinatra"]["files"], act["sinatra"]["why"]), (["web/app.rb"], "web/app.rb imports sinatra"))
        self.assertEqual(act["rails"]["files"], ["web/admin.rb"])  # (monorepo: each file its own meaning)
        self.assertEqual((act["game"]["state"], act["game"]["files"], act["game"]["why"]),
                         ("active", ["a.gd", "s.tscn"], "project.godot"))
        self.assertEqual((act["react"]["files"], act["react"]["why"]), (["src/lib.rs"], "package.json: react"))
        # Python is read by the engine: flask is active on the file that imports it
        self.assertEqual((act["flask"]["state"], act["flask"]["files"]), ("active", ["app.py"]))
        act = readers.activate(self.root, {"lib/x.rb": "puts 1\n"}, rels=["lib/x.rb"])
        self.assertEqual((act["sinatra"]["state"], act["game"]["state"]), ("inactive", "inactive"))

    def test_settings_switch_one_on_or_off(self):
        self.ext("game", {"language": "gdscript", "detect": {"files": ["project.godot"]}})
        texts = {"a.gd": "func f():\n\tpass\n"}
        self.assertEqual(readers.activate(self.root, texts)["game"]["state"], "inactive")
        self.put(".aic/settings.json", json.dumps({"readers": {"game": True, "godot": False, "nope": "x"}}))
        act = readers.activate(self.root, texts)
        self.assertEqual((act["game"]["state"], act["game"]["why"]), ("active", "on in .aic/settings.json"))
        self.assertEqual(act["godot"]["state"], "off")  # (the built-in, switched off)
        self.assertEqual(readers.settings(self.root), {"game": True, "godot": False})  # (a switch only)

    def test_imports_of_the_common_languages(self):
        for text, mod in (("import os\nfrom flask.views import X\n", "flask.views"), ("use actix_web::App;", "actix_web::App"),
                          ("import org.junit.Test;", "org.junit.Test"), ("using Godot;", "Godot"),
                          ("require 'sinatra'", "sinatra"), ("local x = require('lapis')", "lapis"),
                          ('#include <SDL2/SDL.h>', "SDL2/SDL.h"), ("import express from 'express'", "express"),
                          ('const p = preload("res://player.gd")', "res://player.gd")):
            self.assertIn(mod, readers.imports(text), text)
        self.assertEqual(readers._imports(["flask"], {"flask.views", "flaskx"}), ["flask"])
        self.assertEqual(readers._imports(["flask"], {"flaskx"}), [])

    def test_manifest_errors_and_extends(self):
        self.ext("bad", {"language": "gdscript", "detect": {"imports": "x"}})
        self.ext("orphan", {"extends": "nothing"})
        self.ext("child", {"extends": "game"})
        self.ext("game", {"language": "gdscript", "detect": {"files": ["project.godot"]}})
        self.ext("loop-a", {"language": "lua", "extends": "loop-b"})
        self.ext("loop-b", {"language": "lua", "extends": "loop-a"})
        found, refused, _ = readers.discover()
        self.assertIn('"detect" is', found["bad"]["error"])
        self.assertIn('extends "nothing"', found["orphan"]["error"])
        self.assertEqual(found["child"]["languages"], ["gdscript"])  # (its parent's)
        self.assertLess(list(found).index("game"), list(found).index("child"))  # (parents first)
        self.assertIn("extends itself", found["loop-a"]["error"] + found["loop-b"]["error"])
        texts = {"a.gd": "func f():\n\tpass\n"}
        self.assertEqual(readers.activate(self.root, texts, found)["child"]["state"], "inactive")
        act = readers.activate(self.root, texts, found, rels=["a.gd", "project.godot"])
        self.assertEqual((act["child"]["state"], act["child"]["files"], act["child"]["why"]),
                         ("active", ["a.gd"], "extends game"))


class UserDirTest(XdgCase):
    def test_a_user_extension_overrides_the_builtin_of_its_name(self):
        self.ext("godot", {"language": "gdscript", "description": "mine"})
        found, _, overridden = readers.discover()
        self.assertEqual((found["godot"]["source"], found["godot"]["description"], overridden),
                         ("user", "mine", ["godot"]))
        r = readers.listing(self.root)
        line = [x for x in r["readers"] if x["name"] == "godot"][0]
        self.assertTrue(line["overrides"])
        self.assertIn("overrides the built-in", readers.listing_text(r))

    def test_unsafe_user_dirs_are_refused(self):
        d = self.ext("mine", {"language": "gdscript"}, {"gdscript.scm": "(signal_statement) @fact.x\n"})
        os.chmod(d, 0o777)
        found, refused, _ = readers.discover()
        self.assertNotIn("mine", found)
        self.assertEqual(refused[0][1], "can be written by anyone (`chmod o-w %s` if you trust it)" % refused[0][0])
        os.chmod(d, 0o755)
        os.chmod(os.path.join(d, "gdscript.scm"), 0o646)
        found, refused, _ = readers.discover()
        self.assertIn("can be written by anyone", found["mine"]["error"])  # (a file in it: not loaded)
        os.chmod(readers.user_dir(), 0o777)
        self.assertEqual(readers.discover()[1][0][0], readers._short(readers.user_dir()))  # (the whole dir)
        with mock.patch.object(readers.os, "getuid", lambda: 12345):
            self.assertIn("belongs to another user", readers.unsafe(d))

    def test_scaffold(self):
        d = readers.scaffold("signals", "gdscript", "godot")
        self.assertEqual(sorted(os.listdir(d)), ["gdscript.scm", "reader.json", "samples"])
        self.assertEqual(sorted(os.listdir(os.path.join(d, "samples"))), ["expected.json", "sample.gd"])
        self.assertEqual(oct(os.stat(d).st_mode & 0o777), "0o700")
        self.assertEqual(oct(os.stat(os.path.join(d, "reader.json")).st_mode & 0o777), "0o600")
        with open(os.path.join(d, "reader.json")) as f:
            self.assertEqual(json.load(f)["extends"], "godot")
        with open(os.path.join(d, "gdscript.scm")) as f:
            self.assertIn("@fact.<name>", f.read())
        found, _, _ = readers.discover()
        self.assertNotIn("error", found["signals"])
        for bad in (("signals", "gdscript"), ("Bad Name", "gdscript"), ("x", "klingon")):
            with self.assertRaises(ValueError):
                readers.scaffold(*bad)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["readers", "new", "more", "--language", "rust", "--color", "never"]), 0)
        self.assertIn("Created", out.getvalue())


# -- the engine through aic (the answer faked) --------------------------------
PLAYER_GD = '''extends Area2D
signal hit

func start(pos):
\tposition = pos
\tshow()

func _on_body_entered(body):
\thide()
\thit.emit()
'''
DATA_GD = 'extends Resource\nvar speed = 4\n'
MAIN_TSCN = '''[gd_scene format=3]

[node name="Main" type="Node"]

[node name="HUD" type="CanvasLayer" parent="."]
layer = 2
'''


def grec(fid, pieces, **kw):
    f, _, sym = fid.partition(":")
    out = {"id": fid, "file": f, "symbol": sym, "qual": sym, "lang": "godot_scene" if f.endswith(".tscn") else
           "gdscript", "pieces": pieces, "calls": [], "error_calls": [], "deferred": [], "data": [], "refs": [],
           "errors": 0}
    out.update(kw)
    return out


GENERIC = {"format": 1, "errors": [], "functions": [
    grec("player.gd", [[1, 2]], facts=[{"kind": "signal", "value": "hit"}],
         why=[{"fact": "signal: hit", "by": "godot", "at": "gdscript.scm:4"}]),
    grec("player.gd:start", [[4, 6]]),
    grec("player.gd:_on_body_entered", [[8, 10]], calls=["player.gd:start"]),
    grec("main.tscn", [[1, 1]]), grec("main.tscn:Main", [[3, 3]]),
    grec("main.tscn:HUD", [[5, 6]], calls=["player.gd:_on_body_entered"],
         facts=[{"kind": "signal", "value": "body_entered → player.gd:_on_body_entered"}])]}  # (data.gd: none)


class ThroughAicTest(XdgCase):
    """Languages of the readers engine: the file keeps its id for what no definition holds; facts reach the graph."""

    def setUp(self):
        super().setUp()
        for rel, text in (("player.gd", PLAYER_GD), ("data.gd", DATA_GD), ("main.tscn", MAIN_TSCN),
                          ("tool.py", "def main():\n    pass\n"), ("notes.txt", "hi\n")):
            self.put(rel, text)
        self.runs = []
        p = mock.patch.object(readers, "venv_python", lambda: sys.executable)  # (its answer is faked here)
        p.start()
        self.addCleanup(p.stop)

    def fake(self, doc=GENERIC):
        def run(req):
            self.runs.append(req)
            return doc
        return mock.patch.object(readers, "run", run)

    def test_units_keep_the_files_id(self):
        with mock.patch.object(readers, "venv_python", lambda: "/nonexistent/python"):
            whole = concepts.scan(self.root)
        self.assertIn("readers engine is not set up", readers.notice)
        self.assertIn("`aic init`", readers.notice)
        with self.fake():
            u = concepts.scan(self.root)
        self.assertEqual(sorted(self.runs[0]["files"]), ["data.gd", "main.tscn", "player.gd", "tool.py"])  # (no .txt)
        self.assertEqual(sorted(i for i in u if not i.startswith(("notes", "tool"))), [
            "data.gd", "main.tscn", "main.tscn:HUD", "main.tscn:Main", "player.gd", "player.gd:_on_body_entered",
            "player.gd:start"])
        own = u["player.gd"]
        self.assertEqual((own["symbol"], own["kind"], own["src"]), (None, "file", "extends Area2D\nsignal hit"))
        self.assertEqual((u["player.gd:start"]["kind"], u["main.tscn:HUD"]["src"]),
                         ("def", '[node name="HUD" type="CanvasLayer" parent="."]\nlayer = 2'))
        self.assertEqual(u["data.gd"], whole["data.gd"])  # no definition: one unit, byte for byte as before
        self.assertEqual(concepts.unit_at(u, "player.gd", 5), "player.gd:start")
        g = graph.build(self.root, u)["units"]
        self.assertEqual(g["player.gd:start"]["called_by"], ["player.gd:_on_body_entered"])
        # the request: the engine's per-file cache in the user's cache, never the project
        self.assertTrue(self.runs[0]["cache"].startswith(os.path.join(self.cache, "aic", "readers") + os.sep))

    def test_a_whole_file_with_an_extensions_facts(self):
        doc = dict(GENERIC, functions=GENERIC["functions"] + [grec("data.gd", [], whole=True, facts=[
            {"kind": "signal", "value": "x"}])])
        with self.fake(doc):
            u = concepts.scan(self.root)
        self.assertEqual(u["data.gd"]["src"], DATA_GD)  # (its one unit, as before)
        self.assertEqual(graph.build(self.root, u)["units"]["data.gd"]["facts"], {"signal": ["x"]})

    def test_open_kinds_in_graph_touch_hover_and_the_prompt(self):
        self.put(".aic/docs/app.aic", "game\n    player\n    hud\n")
        ans = {"summary": "", "concepts": [{"line": 1, "code": [], "status": "ok"},
                                           {"line": 2, "code": ["player.gd", "player.gd:_on_body_entered"],
                                            "status": "ok"},
                                           {"line": 3, "code": ["main.tscn:HUD"], "status": "ok"}]}
        prompts = []
        with self.fake(), mock.patch.object(compiler, "run_claude", lambda *a, **k: prompts.append(a[4]) or {
                "structured_output": dict(ans, symbols=[{"id": i, "what": "x", "concepts": []}
                                                        for i in concepts.scan(self.root)])}):
            concepts.compile(self.root, "app")
            g = graph.build(self.root, concepts.scan(self.root))
            self.assertEqual(g["units"]["player.gd"]["facts"], {"signal": ["hit"]})
            self.assertIn("signal:        hit", graph.unit_text(g, "player.gd"))
            self.assertIn("signal hit", graph.facts_line(g, "player.gd"))
            self.assertIn("### player.gd (player.gd:1-2)\ngraph: signal hit", prompts[0])  # (the compile prompt)
            t = concepts.touch_text(concepts.touch(self.root, "app", "player"))
            self.assertIn("facts:\n  signal: player.gd  hit", t)
            h = concepts.hover_text(concepts.hover(self.root, "app", "hud"))
            self.assertIn("signal: main.tscn:HUD  body_entered → player.gd:_on_body_entered", h)
            r = concepts.graph_view(self.root, what="player.gd", why=True)
        self.assertEqual(list(r["units"]), ["player.gd", "player.gd:start", "player.gd:_on_body_entered"])
        self.assertEqual(r["why"]["player.gd"], [{"fact": "signal: hit", "by": "godot", "at": "gdscript.scm:4"}])
        text = graph.view_text(r)
        self.assertIn("why:", text)
        self.assertIn("signal: hit  godot gdscript.scm:4", text)
        w = [{"fact": "calls", "by": "python", "at": "reader.py:1"}]  # (Python: the engine's, as any language's)
        self.assertEqual(readers.why({"tool.py:main": {"file": "tool.py", "kind": "def",
                                                       "foreign": {"lang": "python", "why": w}}}, "tool.py:main"), w)
        self.assertEqual(readers.why({"tool.py": {"file": "tool.py", "kind": "file"}}, "tool.py"), [])  # (no engine)

    def test_a_reader_change_rebaselines_without_asking(self):
        self.ext("sig", {"language": "gdscript"}, {"gdscript.scm": "(signal_statement) @fact.s\n"})
        self.put(".aic/docs/app.aic", "game\n    player\n")
        ans = {"summary": "", "concepts": [{"line": 1, "code": [], "status": "ok"},
                                           {"line": 2, "code": ["player.gd:start"], "status": "ok"}]}
        calls = []
        with self.fake(), mock.patch.object(compiler, "run_claude", lambda *a, **k: calls.append(1) or {
                "structured_output": dict(ans, symbols=[{"id": i, "what": "x", "concepts": []}
                                                        for i in concepts.scan(self.root)])}):
            concepts.compile(self.root, "app")
            before = paths.read_json(concepts.index_path(self.root, "app"))["graph_version"]
            self.assertEqual(before, graph.signature(self.root))
            self.assertIn("sig", [r["name"] for r in self.runs[-1]["readers"]])  # (active: no detect)
            self.assertEqual(len(calls), 1)
        # the extension changes: other facts (start now calls into the scene), another signature
        self.put(os.path.join(readers.user_dir(), "sig", "gdscript.scm"), "(signal_statement) @fact.t\n", "/")
        doc = json.loads(json.dumps(GENERIC))
        doc["functions"][1]["calls"] = ["main.tscn:Main"]
        with self.fake(doc), mock.patch.object(compiler, "run_claude", lambda *a, **k: calls.append(1)):
            p = concepts._plan(self.root, "app")
            self.assertNotEqual(p["graph_version"], before)
            self.assertIsNone(p["prompt"])  # (the graph hashes of another reader become the baseline)
            concepts.compile(self.root, "app")
        self.assertEqual(len(calls), 1)
        self.assertEqual(paths.read_json(concepts.index_path(self.root, "app"))["graph_version"], p["graph_version"])

    def test_the_engine_runs_without_secrets_and_its_answer_is_checked(self):
        seen = {}

        def fake(cmd, input=None, env=None, cwd=None, **kw):
            seen.update(env=env, cmd=cmd, cwd=cwd)
            return mock.Mock(returncode=0, stdout='{"format": 1, "functions": []}', stderr="")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "sk-x", "GITHUB_TOKEN": "t", "LC_ALL": "C"}), \
                mock.patch("subprocess.run", fake):
            readers.run({"files": {}})
            with mock.patch("subprocess.run", lambda *a, **k: mock.Mock(returncode=0, stderr="",
                                                                       stdout='{"format": 9, "functions": []}')):
                with self.assertRaises(RuntimeError) as cm:
                    readers.run({"files": {}})
        self.assertIn("engine format 9", str(cm.exception))
        self.assertNotIn("ANTHROPIC_API_KEY", seen["env"])
        self.assertNotIn("GITHUB_TOKEN", seen["env"])
        self.assertEqual(seen["env"]["LC_ALL"], "C")
        self.assertEqual(seen["cmd"][1:], ["-I", readers.ENGINE])  # (isolated: no project module is imported)
        self.assertEqual(seen["cwd"], readers.TOP)

    def test_a_failure_is_remembered_and_said(self):
        def boom(req):
            self.runs.append(req)
            raise RuntimeError("no answer in 120 s")
        with mock.patch.object(readers, "run", boom):
            u = concepts.scan(self.root)
            concepts.scan(self.root)
        self.assertEqual(len(self.runs), 1)  # (remembered: FAILURE_TTL)
        self.assertNotIn("player.gd:start", u)
        self.assertIn("the readers engine failed (no answer in 120 s)", readers.notice)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            readers.say()
        self.assertIn("3 files in other languages stay one unit each", err.getvalue())


# -- the real engine with extensions ------------------------------------------
@needs_engine
class ExtensionTest(XdgCase):
    def test_capture_vocabulary_extends_and_the_python_half(self):
        self.ext("base", {"language": "gdscript"}, {"gdscript.scm": '''
(signal_statement name: (name) @fact.signal)
(call (identifier) @_f (#eq? @_f "route") arguments: (arguments . (string) @route.path . (string)? @route.method))
(call (identifier) @_f (#eq? @_f "sql") arguments: (arguments . (string) @data.table))
(call (identifier) @_f (#eq? @_f "fail") arguments: (arguments . (integer) @error.abort))
(call (identifier) @_f (#eq? @_f "render") arguments: (arguments . (string) @link.template))
(call (identifier) @_f (#eq? @_f "later") arguments: (arguments . (identifier) @ref))
(function_definition name: (name) @_n (#match? @_n "^check_") body: (body) @test)
(call (identifier) @nonsense)
'''})
        self.ext("child", {"extends": "base"}, {"reader.py": '''
def facts(files, found, ctx):
    sigs = [f for f in found if f["kind"] == "fact" and f.get("name") == "signal"]
    for f in sigs:
        ctx.add(f["file"], "fact", "seen " + f["value"], unit=ctx.unit_at(f["file"], f["line"]), name="echo")
    found[:] = [f for f in found if f.get("value") != "table:users"]  # (it may edit what came before it)
    return None
'''})
        src = ('signal hit\n\nfunc page():\n\troute("/p", "post")\n\tsql("users")\n\tsql("notes")\n\tfail(404)\n'
               '\trender("page.html")\n\tlater(helper)\n\nfunc helper():\n\tpass\n\nfunc check_it():\n\tpage()\n')
        found, _, _ = readers.discover()
        act = readers.activate(self.root, {"a.gd": src}, found)
        doc = readers.run(readers._request(found, act, ["a.gd"], {"a.gd": src}, ["a.gd"]))
        r = {x["id"]: x for x in doc["functions"]}
        page = r["a.gd:page"]
        self.assertEqual(page["entry"], {"kind": "route", "label": "POST /p", "routes": [[["POST"], "/p"]]})
        self.assertEqual(page["data"], ["table:notes"])  # (users: removed by child's Python half)
        self.assertEqual((page["codes"], page["aborts"]), ([404], [404]))
        self.assertEqual(page["links"], [{"kind": "template", "value": "page.html"}])
        self.assertEqual(page["refs"], ["a.gd:helper"])
        self.assertEqual(r["a.gd:check_it"]["entry"], {"kind": "test", "label": "test check_it"})
        self.assertEqual(r["a.gd"]["facts"], [{"kind": "signal", "value": "hit"}, {"kind": "echo", "value": "seen hit"}])
        why = {w["fact"]: (w["by"], w["at"]) for w in r["a.gd"]["why"]}
        self.assertEqual(why, {"signal: hit": ("base", "gdscript.scm:2"), "echo: seen hit": ("child", "reader.py:5")})
        self.assertEqual(doc["errors"], [{"reader": "base", "error": "gdscript.scm: unknown capture @nonsense"}])
        # through aic: the route is an entry with its routes, the template a ref, 404 an abort
        self.put("a.gd", src)
        self.put("templates/page.html", "<p>hi</p>\n")
        g = graph.build(self.root, concepts.scan(self.root))["units"]
        self.assertEqual(g["a.gd:page"]["entry"]["routes"], [[["POST"], "/p"]])
        self.assertIn("templates/page.html", g["a.gd:page"]["refs"])
        self.assertEqual(g["a.gd"]["facts"], {"echo": ["seen hit"], "signal": ["hit"]})
        self.assertIn("unknown capture @nonsense", readers.notice)

    def test_a_python_half_that_fails_is_reported_and_its_facts_dropped(self):
        self.ext("bad", {"language": "gdscript"}, {"gdscript.scm": "(signal_statement name: (name) @fact.s)\n",
                                                   "reader.py": "def facts(files, found, ctx):\n    1 / 0\n"})
        found, _, _ = readers.discover()
        src = "signal hit\nfunc f():\n\tpass\n"
        doc = readers.run(readers._request(found, readers.activate(self.root, {"a.gd": src}, found), ["a.gd"],
                                           {"a.gd": src}, ["a.gd"]))
        self.assertEqual(doc["errors"], [{"reader": "bad", "error": "reader.py:2: ZeroDivisionError: division by zero"}])
        self.assertEqual({x["id"]: x.get("facts") for x in doc["functions"]}["a.gd"], [{"kind": "s", "value": "hit"}])

    def test_readers_test_passes_and_fails_with_a_diff(self):
        d = self.ext("sig", {"language": "gdscript"}, {"gdscript.scm": "(signal_statement name: (name) @fact.signal)\n",
                                                       "samples/a.gd": "signal hit\nfunc f():\n\tpass\n",
                                                       "samples/expected.json": '["a.gd: signal: hit"]'})
        self.assertEqual([(x["name"], x["ok"], x["facts"]) for x in readers.test("sig")], [("sig", True, 1)])
        self.put(os.path.join(d, "samples", "expected.json"), '["a.gd: signal: miss"]', "/")
        res = readers.test("sig")
        self.assertFalse(res[0]["ok"])
        self.assertEqual([x for x in res[0]["diff"] if x[:1] in "+-" and x[:3] not in ("+++", "---")],
                         ["-a.gd: signal: miss", "+a.gd: signal: hit"])
        text = readers.test_text(res, style.Style(True))
        self.assertIn("\x1b[", text)
        self.assertIn("1 of 1 samples failed", style.strip(text))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["readers", "test", "sig", "--color", "never"]), 1)
            self.assertEqual(cli.main(["readers", "test", "sig", "--update", "--color", "never"]), 0)
        self.assertEqual(paths.read_json(os.path.join(d, "samples", "expected.json")), ["a.gd: signal: hit"])

    def test_the_builtin_extensions_pass_their_samples(self):
        res = readers.test()
        self.assertTrue(res and all(x["ok"] for x in res), readers.test_text(res))
        self.assertIn("godot", {x["name"] for x in res})

    def test_godot_on_a_project(self):
        sample = os.path.join(readers.BUILTIN, "godot", "samples")
        for n in os.listdir(sample):
            if n != readers.EXPECTED:
                shutil.copy(os.path.join(sample, n), os.path.join(self.root, n))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(paths, "find_root", lambda *a: self.root):
            cli.main(["readers", "--color", "never"])
        self.assertRegex(out.getvalue(), r"godot +active +gdscript/godot_scene \[built-in\]  project.godot")
        u = concepts.scan(self.root)
        g = graph.build(self.root, u)["units"]
        self.assertEqual(g["hud.tscn:StartButton"]["calls"], ["hud.gd:_on_start_button_pressed"])
        self.assertEqual(g["hud.gd:_on_start_button_pressed"]["calls"], ["main.gd:new_game"])  # (emits -> handler)
        r = concepts.graph_view(self.root, what="hud.tscn", why=True)
        self.assertIn({"fact": "calls hud.gd:_on_start_button_pressed", "by": "godot", "at": "reader.py:%d" % next(
            i + 1 for i, l in enumerate(paths.read_text(os.path.join(readers.BUILTIN, "godot", "reader.py")).split("\n"))
            if 'ctx.add(rel, "call"' in l)}, r["why"]["hud.tscn:StartButton"])


@needs_engine
class StabilityTest(XdgCase):
    """The engine moved from aiblob to aic: every unit id, hash and piece is what aiblob's engine gave (its
    graph facts too), for the same input (fixtures/readers: recorded before the move)."""

    def test_unit_ids_are_those_from_before_the_move(self):
        shutil.rmtree(self.root)
        shutil.copytree(os.path.join(FIXTURES, "sample"), self.root)
        os.makedirs(os.path.join(self.root, ".aic"))
        u = concepts.scan(self.root)
        g = graph.build(self.root, u, cache=False)["units"]
        want = paths.read_json(os.path.join(FIXTURES, "ids-before-the-move.json"))
        got = {i: {"hash": x["hash"], "pieces": [list(p[:2]) for p in x["pieces"]], "calls": g[i].get("calls", []),
                   "refs": g[i].get("refs", []), "guessed": g[i].get("guessed", []), "entry": g[i].get("entry")}
               for i, x in u.items()}
        self.assertEqual(got, want)


class InitTest(unittest.TestCase):
    """`aic init` sets up the engine's venv when it is missing, says it downloads, and is idempotent."""

    def test_ensure_venv(self):
        calls, said = [], []

        def fake(cmd, env=None, **kw):
            calls.append(cmd)
            self.assertNotIn("ANTHROPIC_API_KEY", env)
            self.assertNotIn("GH_TOKEN", env)
            return mock.Mock(returncode=0, stdout="", stderr="")
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {
                "XDG_DATA_HOME": d, "ANTHROPIC_API_KEY": "sk-x", "GH_TOKEN": "t"}), mock.patch("subprocess.run", fake):
            self.assertTrue(readers.ensure_venv(said.append))
            self.assertEqual(calls[0], [sys.executable, "-m", "venv", os.path.join(d, "aic", "readers-venv")])
            self.assertEqual(calls[1][1:4], ["-m", "pip", "install"])
            self.assertEqual(calls[1][-1], readers.REQUIREMENTS)
            self.assertIn("downloads tree-sitter 0.26.0, tree-sitter-language-pack 0.13.0", said[0])
            calls.clear()
            with mock.patch.object(readers, "status", lambda: {"python": True, "missing": [], "venv": d,
                                                               "packages": ["tree-sitter 0.26.0"]}):
                self.assertTrue(readers.ensure_venv(said.append))  # (there already: nothing run)
            self.assertEqual(calls, [])
            self.assertIn("ready", said[-1])

    def test_the_pins(self):
        self.assertEqual(dict(readers.pins())["tree-sitter"], "0.26.0")
        self.assertEqual(dict(readers.pins())["tree-sitter-language-pack"], "0.13.0")


class HintsTest(XdgCase):
    """`aic readers`'s "read generically" and "no extension yet", and the one-time note of compile, concepts, graph."""

    def setUp(self):
        super().setUp()
        self.state = os.path.join(os.path.dirname(self.root), "state")
        p = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.state})
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(readers, "venv_python", lambda: "/nonexistent/python")  # (no engine run: cheap)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(readers._hinted.clear)
        self.addCleanup(setattr, readers, "HINTS", False)
        cwd = os.getcwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, cwd)
        self.put("src/main.rs", "fn main() { helper(); }\nfn helper() {}\n")
        self.put("App.kt", "fun main() { greet() }\nfun greet() {}\n")
        self.put("web/urls.py", "from django.urls import path\nurlpatterns = []\n")
        self.put("requirements.txt", "# web\nDjango==5.0\nflask>=3\n")

    def cli(self, *argv, env=None):
        """`aic ARGV` as a new process would run it -> (code, stdout, stderr)."""
        readers._hinted.clear()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env or {}), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def notes(self, err):
        return [x for x in err.splitlines() if "see `aic readers`" in x]

    def test_readers_lists_generic_languages_and_frameworks_with_no_extension(self):
        r = readers.listing(self.root)
        self.assertEqual(r["generic"], [
            {"language": "kotlin", "files": 1, "level": "units + rough calls: no tags query"},
            {"language": "rust", "files": 1, "level": "units + calls"}])  # (not python: its extension reads it)
        self.assertEqual(r["frameworks"], [{"name": "django", "language": "python", "manifest": "requirements.txt",
                                            "command": "aic readers new django --language python --extends python"}])
        text = readers.listing_text(r)
        self.assertIn("read generically:", text)
        self.assertRegex(text, r"\n  rust +1 file +units \+ calls\n")
        self.assertRegex(text, r"\n  django +python +requirements\.txt  `aic readers new django --language python "
                               r"--extends python`")
        self.assertNotRegex(text, r"\n  (python|flask) +\d+ file")
        code, out, _ = self.cli("readers", "--json")
        self.assertEqual(json.loads(out)["frameworks"][0]["name"], "django")

    def test_a_framework_an_extension_covers_is_not_listed(self):
        self.put("go.mod", "module x\n\nrequire (\n\tgithub.com/gin-gonic/gin v1.9.1\n"
                           "\tgithub.com/labstack/echo/v4 v4.11.0\n)\n")
        self.put("package.json", '{"dependencies": {"koa": "2", "next": "14"}, "devDependencies": {"vue": "3"}}')
        self.put("Cargo.toml", '[package]\nname = "x"\n\n[dependencies]\naxum = "0.7"\ntokio = { version = "1" }\n')
        names = lambda: [x["name"] for x in readers.listing(self.root)["frameworks"]]  # noqa: E731
        # flask (built-in flask), gin and echo (go-http's detect), koa (express's): covered, though inactive here
        self.assertEqual(names(), ["django", "next", "vue", "axum"])
        self.ext("django", {"language": "python", "extends": "python", "detect": {"imports": ["nothing-here"]}})
        self.ext("vue-sfc", {"language": "javascript", "detect": {"package": ["vue"]}})
        self.assertEqual(names(), ["next", "axum"])  # (yours: by its name, or by what its detect names)

    def test_manifests_of_every_kind_and_broken_ones(self):
        cases = {
            "requirements-dev.txt": ("-r base.txt\nFast_API[all]>=0.1 ; python_version>'3'\n", {"fast-api"}),
            "pyproject.toml": ('[project]\nname = "app"\ndependencies = ["starlette>=0.3", "uvicorn"]\n'
                               '[tool.poetry.dependencies]\ntornado = "^6"\n', {"starlette", "uvicorn", "tornado"}),
            "Pipfile": ('[packages]\naiohttp = "*"\n[dev-packages]\npytest = "*"\n', {"aiohttp", "pytest"}),
            "setup.cfg": ("[options]\ninstall_requires =\n    django>=4\n    requests\n", {"django", "requests"}),
            "go.mod": ("module m\nrequire github.com/gofiber/fiber/v2 v2.1.0\n", {"github.com/gofiber/fiber/v2"}),
            "Cargo.toml": ('[dependencies]\nrocket = "0.5"\n[dependencies.actix-web]\nversion = "4"\n',
                           {"rocket", "actix-web"}),
            "Gemfile": ("source 'https://rubygems.org'\ngem 'rails', '~> 7'\ngem \"sinatra\"\n", {"rails", "sinatra"}),
            "composer.json": ('{"require": {"laravel/framework": "^10"}, "require-dev": {"phpunit/phpunit": "1"}}',
                              {"laravel/framework", "phpunit/phpunit"}),
            "pom.xml": ("<project><parent><groupId>org.springframework.boot</groupId>"
                        "<artifactId>spring-boot-starter-parent</artifactId></parent></project>",
                        {"org.springframework.boot", "spring-boot-starter-parent",
                         "org.springframework.boot:spring-boot-starter-parent"}),
            "build.gradle.kts": ('plugins { id("io.micronaut.application") }\n'
                                 'dependencies { implementation("io.ktor:ktor-server-core:2.3") }\n',
                                 {"io.micronaut.application", "io.ktor", "ktor-server-core",
                                  "io.ktor:ktor-server-core"}),
            "App.csproj": ('<Project Sdk="Microsoft.NET.Sdk.Web"><ItemGroup><PackageReference Include="Serilog" />'
                           "</ItemGroup></Project>", {"microsoft.net.sdk.web", "serilog"}),
            "pubspec.yaml": ("name: app\ndependencies:\n  flutter:\n    sdk: flutter\n  http: ^1.0\nflutter:\n"
                             "  uses-material-design: true\n", {"flutter", "http"}),
            "mix.exs": ('defp deps do\n  [{:phoenix, "~> 1.7"}, {:ecto, "~> 3"}]\nend\n', {"phoenix", "ecto"}),
        }
        for rel, (text, want) in cases.items():
            self.assertEqual(readers.manifest_deps(rel, text), want, rel)
        for rel in ("package.json", "composer.json", "pyproject.toml", "Cargo.toml", "pom.xml", "pubspec.yaml"):
            readers.manifest_deps(rel, "{[<\x00 broken")  # (no exception: whatever can be read, or nothing)
        self.assertEqual(readers.manifest_deps("package.json", "[1, 2]"), set())

    def test_code_nothing_reads_is_listed_and_never_data_or_assets(self):
        for rel, text in (("legacy/pay.cob", "IDENTIFICATION DIVISION.\n"), ("build.groovy", "def x = 1\n"),
                          ("rules.pl", "parent(tom, bob).\nok(X) :- parent(X, _).\n"), ("b.groovy", "x\n"),
                          ("notes.txt", "notes\n"), ("data.json", "{}\n"), ("README.md", "# x\n"), ("a.csv", "a,b\n"),
                          ("style.css", "a{}\n"), ("Cargo.lock", "x\n"), ("img/logo.svg", "<svg/>\n"),
                          ("conf.yaml", "a: 1\n"), ("page.html", "<p>x</p>\n"), ("game.zig", "fn a() void {}\n")):
            self.put(rel, text)
        with open(os.path.join(self.root, "logo.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n\x00\x00")
        r = readers.listing(self.root)
        self.assertEqual(r["unread"], [{"extension": "cob", "files": 1}, {"extension": "groovy", "files": 2},
                                       {"extension": "pl", "files": 1}])  # (Prolog: not Perl, so not read)
        self.assertIn({"language": "zig", "files": 1, "level": "units + calls"}, r["generic"])
        text = readers.listing_text(r)
        self.assertIn("\nnot read: (code no reader of aic reads)\n", text)
        self.assertRegex(text, r"\n  \.groovy +2 files +one unit per file")
        for ext in ("txt", "json", "md", "csv", "css", "lock", "svg", "yaml", "html", "png", "zig"):
            self.assertNotRegex(text, r"\n  \.%s " % ext)
        self.assertEqual(json.loads(self.cli("readers", "--json")[1])["unread"][0], {"extension": "cob", "files": 1})
        note = self.notes(self.cli("graph")[2])
        self.assertEqual(len(note), 1)
        self.assertIn("; .cob, .groovy, .pl not read (one unit per file) — see `aic readers`", note[0])
        self.assertEqual(self.notes(self.cli("graph")[2]), [])  # (said)
        self.put("x.cr", "puts 1\n")
        self.assertEqual(self.notes(self.cli("graph")[2]), [
            "note: .cr not read (one unit per file) — see `aic readers`"])
        self.assertNotIn("not read", self.cli("graph", "--json")[1] + self.cli("graph", "--json")[2])

    def test_the_note_is_said_once_then_only_for_a_new_name(self):
        code, out, err = self.cli("graph")
        self.assertEqual(code, 0)
        self.assertEqual(self.notes(err), ["note: kotlin (units + rough calls: no tags query), rust (units + calls) "
                                           "read generically; django has no extension yet — see `aic readers`"])
        self.assertNotIn("see `aic readers`", out)
        self.assertEqual(self.notes(self.cli("graph")[2]), [])  # (said: quiet)
        self.put("lib/x.jl", "function f()\n  1\nend\n")
        self.put("Gemfile", "gem 'rails'\n")
        self.assertEqual(self.notes(self.cli("graph")[2]), [
            "note: julia read generically (units + rough calls: no tags query); rails has no extension yet — see "
            "`aic readers`"])
        self.assertEqual(self.notes(self.cli("graph")[2]), [])
        said = os.path.join(self.state, "aic", hashlib.sha256(self.root.encode()).hexdigest(), "readers", "hints.json")
        self.assertEqual(paths.read_json(said)["said"], ["framework:django", "framework:rails", "language:julia",
                                                         "language:kotlin", "language:rust"])
        self.assertFalse(os.path.exists(os.path.join(self.root, ".aic", "readers")))  # (never in the project)

    def test_never_in_json_output(self):
        code, out, err = self.cli("graph", "--json")
        self.assertEqual(code, 0)
        self.assertNotIn("read generically", out + err)
        self.assertIn("entries", json.loads(out))
        code, out, err = self.cli("readers", "--json")
        self.assertNotIn("see `aic readers`", err)
        self.assertEqual(len(self.notes(self.cli("graph")[2])), 1)  # (--json said nothing: still to say)

    def test_plain_under_no_color_and_for_an_agent(self):
        bare = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "AIC_ROLE", "NO_COLOR")}
        with mock.patch.dict(os.environ, bare, clear=True):
            err = self.cli("graph", env={"FORCE_COLOR": "1"})[2]
            self.assertIn("\x1b[33mnote\x1b[0m: \x1b[2mkotlin", err)
            for env in ({"NO_COLOR": "1"}, {"CLAUDECODE": "1", "FORCE_COLOR": "1"}):
                shutil.rmtree(self.state)
                err = self.cli("graph", env=env)[2]
                self.assertEqual(len(self.notes(err)), 1, env)
                self.assertNotIn("\x1b", err, env)

    def test_compile_and_concepts_say_it_and_their_prompts_do_not_hold_it(self):
        os.unlink(os.path.join(self.root, "web", "urls.py"))  # (no Python: a compile without the engine runs)
        self.put(".aic/docs/app.aic", "app\n")
        code, out, err = self.cli("compile", "--doc", "app", "--print")
        self.assertEqual(code, 0)
        self.assertEqual(len(self.notes(err)), 1)
        self.assertNotIn("read generically", out)  # (the prompt)
        shutil.rmtree(self.state)
        os.unlink(os.path.join(self.root, ".aic", "docs", "app.aic"))
        sent = []

        def run(root, t, prompt, *a, **k):  # (no model call)
            sent.append(prompt)
            return {"tree": "app // a tool\n    greet"}, {}
        with mock.patch.object(concepts, "_run", run):
            code, out, err = self.cli("concepts")
        self.assertEqual(code, 0)
        self.assertEqual(len(self.notes(err)), 1)
        self.assertNotIn("read generically", sent[0])


class ClashTest(unittest.TestCase):
    """An extension two languages share (or a language and something else) is decided by the file's text; when
    nothing says which, the file is not read (a wrong grammar would make garbage units)."""

    def test_extension_clashes(self):
        cases = {
            "a.m": ("#import <Foundation/Foundation.h>\n@interface A : NSObject\n@end\n", "objc"),
            "b.m": ("function y = f(x)\n  y = x * 2;\nend\n", "matlab"),
            "c.m": ("% a MATLAB script\nx = 1;\n", "matlab"),
            "d.m": (":- module foo.\n:- interface.\n", None),  # (Mercury)
            "e.m": ("(* Mathematica *)\nf[x_] := x^2\n", None),
            "a.v": ("module adder(input a, output b);\n  assign b = a;\nendmodule\n", "verilog"),
            "b.v": ("module main\n\nfn main() {\n\tprintln(1)\n}\n", "v"),
            "c.v": ("Require Import Arith.\nTheorem t : 1 = 1.\nProof. reflexivity. Qed.\n", None),  # (Coq)
            "a.fs": ("#version 330\nout vec4 c;\nvoid main() { c = vec4(1.0); }\n", "glsl"),
            "b.fs": ("module Shop\nlet double x = x * 2\n", "fsharp"),
            "c.fs": (": square dup * ;\n", None),  # (Forth)
            "a.cl": ("; life\n(defun step (g) g)\n", "commonlisp"),
            "b.cl": ("__kernel void add(__global float *a) { a[0] = 1; }\n", None),  # (OpenCL)
            "a.pl": ("use strict;\nsub f { my $x = shift; return $x }\n", "perl"),
            "b.pl": ("parent(tom, bob).\nancestor(X, Y) :- parent(X, Y).\n", None),  # (Prolog)
            "a.pp": ("class nginx {\n  package { 'nginx': ensure => present }\n}\n", "puppet"),
            "b.pp": ("unit Shop;\ninterface\nimplementation\nbegin\nend.\n", "pascal"),
            "a.d": ("import std.stdio;\nvoid main() { writeln(1); }\n", "d"),
            "b.d": ("main.o: main.c util.h\n", None),  # (a make dependency file)
            "a.scm": ("(define (double x) (* 2 x))\n", "scheme"),
            "b.scm": ("(function_definition name: (identifier) @name) @definition.function\n", None),  # (a query)
            "a.cls": ("public class Cart {\n  public Integer n;\n}\n", "apex"),
            "b.cls": ("\\NeedsTeXFormat{LaTeX2e}\n\\ProvidesClass{x}\n", None),  # (LaTeX)
            "a.vue": ('<script setup lang="ts">\nconst a = 1\n</script>\n', "typescript"),
            "b.vue": ("<script>\nexport default {}\n</script>\n", "javascript"),
            "a.svelte": ("<script>\n  let x = 1;\n</script>\n", "javascript"),
        }
        for rel, (text, want) in cases.items():
            self.assertEqual(readers.grammar(rel, text), want, rel)
            self.assertEqual(readers.engine_reads(rel, text), want is not None, rel)
            self.assertTrue(readers.source_looking(rel), rel)  # (read by nothing: `aic readers` says so)
        self.assertIsNone(readers.grammar("a.m"))  # (no text: no guess)
        self.assertEqual((readers.grammar("x.zig"), readers.grammar("x.rpy"), readers.grammar("x.S")),
                         ("zig", "renpy", "asm"))


class SignatureTest(unittest.TestCase):
    def test_signature_follows_the_engine_and_the_active_extensions(self):
        with tempfile.TemporaryDirectory() as root:
            a = graph.signature(root)
            self.assertEqual(a, graph.signature())  # (nothing active: as with no project)
            readers._last[os.path.realpath(root)] = "godot=0123"
            try:
                self.assertNotEqual(graph.signature(root), a)
            finally:
                del readers._last[os.path.realpath(root)]
            with mock.patch.object(readers, "engine_version", lambda: "1-other"):
                self.assertNotEqual(graph.signature(root), a)


if __name__ == "__main__":
    unittest.main()
