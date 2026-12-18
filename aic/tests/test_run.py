"""The project's `start` file: the `start` worker template, which needs no doc."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from aic import cli, paths, prompts  # noqa: E402


class StartTemplateTest(unittest.TestCase):
    """The `start` worker template: no doc, selection or concept needed; the rules are in it."""

    def test_renders_without_docs(self):
        root = os.path.realpath(tempfile.mkdtemp(prefix="aicrun-"))
        self.addCleanup(shutil.rmtree, root, True)
        os.makedirs(os.path.join(root, ".aic"))  # (an aic project without any doc)
        r = prompts.render(root, None, "start")
        self.assertTrue(r["header"].startswith("[aic] Please write the start file for this app"))
        self.assertIn(prompts.START_RULES, r["body"])
        for rule in ("# @cmd <what it does>", "`# @meta require-tools x,y`", 'eval "$(start-tool extend)"',
                     'eval "$(argc --argc-eval "$0" "$@")"', "untagged `main()`", "`send NAME`", "never daemonise",
                     "stays plain", "build, install, create, run", "Never rename an existing command",
                     "Never put secrets", "argc --argc-export start", "clearly safe and end by themselves",
                     "Never run one that deploys, publishes, deletes or\n  changes data, or reaches another machine",
                     "Tell me which ones you didn't try"):
            self.assertIn(rule, r["body"])
        self.assertNotIn("try each command", r["header"])  # (it could deploy, delete or hang on a server)
        self.assertEqual(r["body"].count("argc --argc-export start"), 1)
        self.assertFalse(prompts.needs_doc(root, "start"))
        self.assertTrue(prompts.needs_doc(root, "build"))
        out = io.StringIO()
        with mock.patch.object(paths, "find_root", lambda *a: root), mock.patch("sys.stdout", out):
            self.assertEqual(cli.main(["render", "--prompt", "start", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue())["receipt"]["prompt"], "start")
        self.assertIn({"name": "start", "requires": []}, [{"name": t["name"], "requires": t.get("requires")}
                                                         for t in prompts.listing(root)])


if __name__ == "__main__":
    unittest.main()
