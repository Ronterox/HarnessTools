"""JS/TS, C, Go and shell read by the readers engine (aic/readers/analyzer/, moved from aiblob; built-in extensions
javascript, c, go, shell, express, go-http, go-cli) against what aiblob's own export gave aic before it moved:
golden units and facts frozen from aiblob (tests/fixtures/golden/foreign/*.json) for aic's former aiblob test
fixture (golden/foreign/aicfix), the built-in extensions' samples, and four clones, of which only the derived
facts are stored (their licences: MIT; set AIC_GOLDEN_EXPRESS, AIC_GOLDEN_KY, AIC_GOLDEN_CHI to a checkout of
expressjs/express, sindresorhus/ky, go-chi/chi, and AIC_GOLDEN_CREATE_VITE to vitejs/vite's
packages/create-vite, at the commits the files name). Per unit: id, pieces, hash, kind and test flag; its entry,
edges, data and the derived reverse edges and reach. They need the readers venv (`aic init`)."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from aic import compiler, concepts, graph, paths, readers  # noqa: E402

GOLDEN = os.path.join(HERE, "tests", "fixtures", "golden", "foreign")
BUILTIN = os.path.join(HERE, "readers", "builtin")
VENV = readers.venv_python()
HAVE_ENGINE = os.access(VENV, os.X_OK) and not readers.status()["missing"]
KEEP = ("entry", "calls", "error_calls", "refs", "uses", "guessed", "data", "codes", "aborts", "handled_by", "facts",
        "called_by", "used_by", "refd_by", "reached_from")
SKIP = {"expected.json"}  # (a sample's expected facts: not part of the project frozen)
LOCAL = {"aicfix": os.path.join(GOLDEN, "aicfix"), "javascript-server": "javascript/samples/server",
         "javascript-web": "javascript/samples/web", "express": "express/samples", "shell": "shell/samples",
         "c": "c/samples", "go": "go/samples", "go-http": "go-http/samples", "go-cli": "go-cli/samples"}
CLONES = {"clone-express": "AIC_GOLDEN_EXPRESS", "clone-ky": "AIC_GOLDEN_KY", "clone-chi": "AIC_GOLDEN_CHI",
          "clone-vite-react": "AIC_GOLDEN_CREATE_VITE"}


def read_golden(name):
    with open(os.path.join(GOLDEN, name + ".json"), encoding="utf-8") as f:
        return json.load(f)


def files_of(src):
    out = {}
    for rel in concepts._files(src):
        if rel.rsplit("/", 1)[-1] not in SKIP:
            with open(os.path.join(src, rel), "rb") as f:
                out[rel] = hashlib.sha1(f.read()).hexdigest()
    return out


@unittest.skipUnless(HAVE_ENGINE, "needs the readers venv (`aic init` makes it)")
class GoldenForeignTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for p in (mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
                                               "XDG_CONFIG_HOME": os.path.join(self.tmp, "cfg")}),
                  mock.patch.object(readers, "venv_python", lambda: VENV),
                  mock.patch.object(paths, "attached", lambda r: None)):
            p.start()
            self.addCleanup(p.stop)

    def check(self, src, want):
        self.assertEqual(files_of(src), want["files"], "not the files the golden facts were taken from")
        root = os.path.join(self.tmp, "p")  # (a copy: no .aic/ written next to the fixture)
        shutil.copytree(src, root, ignore=shutil.ignore_patterns(*SKIP))
        units = concepts.scan(root)
        g = graph.build(root, units, cache=False)
        self.assertFalse(readers.notice, readers.notice)
        got = json.loads(json.dumps({
            "units": {i: {"pieces": [list(p[:2]) for p in u["pieces"]], "hash": u["hash"], "kind": u["kind"],
                          "test": bool(u.get("test"))} for i, u in units.items()},
            "graph": {i: {k: x[k] for k in KEEP if k in x} for i, x in g["units"].items()},
            "entries": g["entries"]}))
        self.assertEqual(sorted(got["units"]), sorted(want["units"]))
        for i in sorted(want["units"]):
            self.assertEqual(got["units"][i], want["units"][i], i)
            self.assertEqual(got["graph"].get(i), want["graph"].get(i), i)
        self.assertEqual(got["entries"], want["entries"])
        shutil.rmtree(root)

    def test_aics_fixture_and_the_samples(self):
        for name, src in sorted(LOCAL.items()):
            with self.subTest(project=name):
                self.check(src if os.path.isabs(src) else os.path.join(BUILTIN, src), read_golden(name))

    def test_the_clones(self):
        ran = 0
        for name, var in sorted(CLONES.items()):
            if os.environ.get(var):
                with self.subTest(project=name):
                    self.check(os.environ[var], read_golden(name))
                ran += 1
        if not ran:
            self.skipTest("set %s to checkouts (the golden files name the commits)" % ", ".join(sorted(
                CLONES.values())))


class LanguagesTest(unittest.TestCase):
    """Which files the engine reads as JS/TS, C, Go or shell."""

    def test_who_reads_which_file(self):
        self.assertEqual(readers.grammar("web/app.js"), "javascript")
        self.assertEqual(readers.grammar("web/x.mjs"), "javascript")
        self.assertEqual(readers.grammar("src/a.h"), "c")
        self.assertEqual(readers.grammar("src/a.tsx"), "tsx")
        self.assertTrue(readers.engine_reads("bin/deploy", "#!/bin/bash\n"))
        self.assertTrue(readers.engine_reads("bin/d", "#!/usr/bin/env -S dash -e\n"))
        self.assertEqual(readers.language("bin/deploy", "#!/bin/bash\n"), "bash")
        self.assertTrue(readers.analyzed("bin/deploy", "#!/bin/bash\n"))
        self.assertEqual(readers.language("bin/aic", "#!/usr/bin/env python3\n"), "python")
        self.assertFalse(readers.analyzed("bin/aic", "#!/usr/bin/env python3\n"))
        self.assertFalse(readers.engine_reads("bin/x", "#!/usr/bin/fish\n"))  # (fish: no 'sh' substring match)
        self.assertFalse(readers.engine_reads("bin/y", "#!/opt/shiny/run\n"))
        self.assertFalse(readers.engine_reads("README.md", ""))
        self.assertEqual(readers.grammar("game/player.gd"), "gdscript")  # (the others as before)

    def test_aic_readers_lists_them_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            for rel, text in (("app.js", "const express = require('express');\n"), ("main.c", "int main(void);\n"),
                              ("main.go", "package main\n"), ("bin/deploy", "#!/bin/bash\necho hi\n"),
                              (".aic/settings.json", "{}")):
                os.makedirs(os.path.dirname(os.path.join(tmp, rel)) or tmp, exist_ok=True)
                with open(os.path.join(tmp, rel), "w") as f:
                    f.write(text)
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": os.path.join(tmp, "cfg")}):
                got = {r["name"]: (r["state"], r["files"]) for r in readers.listing(tmp)["readers"]}
        for name, files in (("javascript", 1), ("c", 1), ("go", 1), ("shell", 1), ("express", 1)):
            self.assertEqual(got[name], ("active", files), name)
        self.assertEqual(got["go-http"][0], "inactive")
        self.assertNotIn("waiting", readers.STATE)

    def test_go_import_blocks_detect(self):
        text = 'package main\n\nimport (\n\t"fmt"\n\tchi "github.com/go-chi/chi/v5"\n)\n'
        self.assertEqual(readers._imports(["github.com/go-chi/chi", "net/http"], readers.imports(text)),
                         ["github.com/go-chi/chi"])

    def test_ids_with_colons(self):
        files = {"a:b.js", "r.js"}
        self.assertEqual(graph.split_id("a:b.js:f", files), ("a:b.js", "f"))
        self.assertEqual(graph.split_id("r.js:<GET /u/:id>", files), ("r.js", "<GET /u/:id>"))


@unittest.skipUnless(HAVE_ENGINE, "needs the readers venv (`aic init` makes it)")
class CTest(unittest.TestCase):
    """C through touch and a compile: its units, callers, tests and entries (a fake model)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "p")
        shutil.copytree(LOCAL["aicfix"], self.root)
        os.makedirs(os.path.join(self.root, ".aic", "docs"))
        for p in (mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
                                               "XDG_CONFIG_HOME": os.path.join(self.tmp, "cfg")}),
                  mock.patch.object(readers, "venv_python", lambda: VENV),
                  mock.patch.object(paths, "attached", lambda r: None)):
            p.start()
            self.addCleanup(p.stop)

    def test_touch_and_compile_on_c(self):
        with open(os.path.join(self.root, ".aic", "docs", "app.aic"), "w") as f:
            f.write("app\n    start\n    add_one\n")
        ans = {"summary": "", "concepts": [{"line": 1, "code": [], "status": "ok"},
                                           {"line": 2, "code": ["main.c:main"], "status": "ok"},
                                           {"line": 3, "code": ["util.c:helper"], "status": "ok"}],
               "symbols": []}
        prompts = []
        with mock.patch.object(compiler, "run_claude",
                               lambda *a, **k: prompts.append(a[4]) or {"structured_output": ans}):
            concepts.compile(self.root, "app")
            r = concepts.touch(self.root, "app", "add_one")
        # (main.c's file-level code is a run of its own, as aiblob had it: tests/fixtures/golden/foreign/aicfix.json)
        self.assertIn("### util.c:helper (util.c:1-3)\ngraph: reached from main main.c, run main.c\n", prompts[0])
        self.assertEqual([c["id"] for c in r["callers"]], ["main.c:main"])
        self.assertEqual([c["concepts"] for c in r["callers"]], [[{"line": 2, "key": "app/start"}]])
        self.assertEqual([(t["id"], t["hops"]) for t in r["tests"]],
                         [("tests/test_util.c:test_helper", 1), ("tests/test_util.c:main", 2)])
        self.assertEqual([e["label"] for e in r["entries"]], ["main main.c", "run main.c"])


if __name__ == "__main__":
    unittest.main()
