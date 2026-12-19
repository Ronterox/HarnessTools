"""JS/TS, C, Go and shell read by the readers engine (aiblob's analyzer moved into it, aic/readers/analyzer/;
built-in extensions javascript, c, go, shell, express, go-http, go-cli) against what aiblob's own export gave aic
(foreign.py): golden units and facts frozen from aiblob (tests/fixtures/golden/foreign/*.json) for aic's foreign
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
from aic import concepts, foreign, graph, paths, readers  # noqa: E402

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
                                               "XDG_CONFIG_HOME": os.path.join(self.tmp, "cfg"),
                                               "AIC_FOREIGN_READER": "engine"}),
                  mock.patch.object(readers, "venv_python", lambda: VENV),
                  mock.patch.object(foreign, "locate", lambda: (None, "aiblob not found")),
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
        self.assertEqual(foreign.READER, "engine")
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


class SwitchTest(unittest.TestCase):
    """Who reads JS/TS/C/Go/shell: aiblob (foreign.py) until the user accepts the engine's parity."""

    def setUp(self):
        self.addCleanup(setattr, foreign, "READER", foreign.READER)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, ".aic"))

    def settings(self, doc):
        paths.write_json(os.path.join(self.tmp, ".aic", "settings.json"), doc)

    def test_choose(self):
        with mock.patch.dict(os.environ, {"AIC_FOREIGN_READER": ""}):
            self.assertEqual(foreign.choose(self.tmp), "aiblob")  # (the default, during parity)
            self.settings({"foreign_reader": "engine"})
            self.assertEqual(foreign.choose(self.tmp), "engine")
            self.settings({"foreign_reader": "tree-sitter"})  # (not a reader: the default)
            self.assertEqual(foreign.choose(self.tmp), "aiblob")
            self.assertEqual(foreign.choose(None), "aiblob")
        self.settings({"foreign_reader": "engine"})
        with mock.patch.dict(os.environ, {"AIC_FOREIGN_READER": "aiblob"}):  # (the env var wins)
            self.assertEqual(foreign.choose(self.tmp), "aiblob")

    def test_who_reads_which_file(self):
        foreign.READER = "aiblob"
        self.assertIsNone(readers.grammar("web/app.js"))
        self.assertFalse(readers.engine_reads("web/app.js", ""))
        self.assertFalse(readers.engine_reads("bin/deploy", "#!/bin/bash\n"))
        self.assertEqual(readers.language("src/a.c", ""), "c")
        self.assertEqual(foreign.export(self.tmp, {}), {})
        foreign.READER = "engine"
        self.assertEqual(readers.grammar("web/app.js"), "javascript")
        self.assertEqual(readers.grammar("src/a.h"), "c")
        self.assertTrue(readers.engine_reads("bin/deploy", "#!/bin/bash\n"))
        self.assertEqual(readers.language("bin/deploy", "#!/bin/bash\n"), "bash")
        self.assertEqual(readers.grammar("game/player.gd"), "gdscript")  # (the others as before)
        with mock.patch.object(foreign, "run", lambda *a, **k: self.fail("aiblob ran")):
            self.assertEqual(foreign.export(self.tmp, {"a.c": "int main(void) { return 0; }\n"}), {})
        self.assertIsNone(foreign.notice)

    def test_go_import_blocks_detect(self):
        text = 'package main\n\nimport (\n\t"fmt"\n\tchi "github.com/go-chi/chi/v5"\n)\n'
        self.assertEqual(readers._imports(["github.com/go-chi/chi", "net/http"], readers.imports(text)),
                         ["github.com/go-chi/chi"])


if __name__ == "__main__":
    unittest.main()
