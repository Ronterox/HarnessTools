"""Python read by the readers engine against what aic's old ast reader (graph.py, deleted after parity) produced:
golden units and facts, frozen from that reader before it went (tests/fixtures/golden/*.json), for the Flask demo
(a copy of docs/aic-concepts/flask/app's Python and templates), the projects tests/test_graph.py builds, and
flaskr (pallets/flask examples/tutorial, BSD-3: only the derived facts are stored; set AIC_GOLDEN_FLASKR to a
checkout of examples/tutorial to check it). Per unit: its id, pieces, hash, kind and test flag; its entry,
edges, data, codes, aborts, handlers, open facts and the derived reverse edges and reach. They need the readers
venv (`aic init`)."""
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

GOLDEN = os.path.join(HERE, "tests", "fixtures", "golden")
VENV = readers.venv_python()
HAVE_ENGINE = os.access(VENV, os.X_OK) and not readers.status()["missing"]
KEEP = ("entry", "calls", "error_calls", "refs", "uses", "guessed", "data", "codes", "aborts", "handled_by", "facts",
        "called_by", "used_by", "refd_by", "reached_from")


def read_golden(name):
    with open(os.path.join(GOLDEN, name + ".json"), encoding="utf-8") as f:
        return json.load(f)


@unittest.skipUnless(HAVE_ENGINE, "needs the readers venv (`aic init` makes it)")
class GoldenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for p in (mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(self.tmp, "cache"),
                                               "XDG_CONFIG_HOME": os.path.join(self.tmp, "cfg")}),
                  mock.patch.object(readers, "venv_python", lambda: VENV),
                  mock.patch.object(foreign, "locate", lambda: (None, "aiblob not found")),
                  mock.patch.object(paths, "attached", lambda r: None)):
            p.start()
            self.addCleanup(p.stop)

    def check(self, src, want):
        root = os.path.join(self.tmp, "p")  # (a copy: no .aic/ written next to the fixture, no git repo above it)
        shutil.copytree(src, root)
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

    def test_the_flask_demo(self):
        self.check(os.path.join(GOLDEN, "demo"), read_golden("demo"))

    def test_the_projects_of_test_graph(self):
        top = os.path.join(GOLDEN, "test_graph")
        names = sorted(n for n in os.listdir(top) if os.path.isdir(os.path.join(top, n)))
        self.assertEqual(len(names), 12)
        for n in names:
            with self.subTest(project=n):
                self.check(os.path.join(top, n), read_golden("test_graph/" + n))
                shutil.rmtree(os.path.join(self.tmp, "p"))

    @unittest.skipUnless(os.environ.get("AIC_GOLDEN_FLASKR"), "AIC_GOLDEN_FLASKR: a checkout of flask's "
                                                               "examples/tutorial")
    def test_flaskr(self):
        want, src = read_golden("flaskr"), os.environ["AIC_GOLDEN_FLASKR"]
        files = {}
        for rel in concepts._files(src):
            with open(os.path.join(src, rel), "rb") as f:
                files[rel] = hashlib.sha1(f.read()).hexdigest()
        self.assertEqual(files, want["files"], "not the flaskr the golden facts were taken from")
        self.check(src, want)


if __name__ == "__main__":
    unittest.main()
