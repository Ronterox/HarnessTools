"""The manuals can't drift silently: every `aic SUB` that `aic help` (aic/guide.py) or the Neovim manual
(nvim/doc/aic.txt) names is a real subcommand, every `:Aic SUB` in the manual is in the plugin's
dispatcher table, and every |aic-…| link there has its *tag*."""
import contextlib
import io
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from aic import cli, guide, style  # noqa: E402

MANUAL = os.path.join(HERE, "nvim", "doc", "aic.txt")
PLUGIN = os.path.join(HERE, "nvim", "plugin", "aic.lua")
CLI_NAMED = re.compile(r"`aic ([a-z][\w-]*)")


def _read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def _is_subcommand(name):
    """`aic NAME -h` exits (or, `run`, returns) 0 for a subcommand; argparse exits 2 for anything else."""
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            return cli.main([name, "-h"]) in (0, None)
        except SystemExit as e:
            return e.code in (0, None)


def _dispatcher():
    """The keys of the `local subs = { ... }` table in plugin/aic.lua."""
    body = re.search(r"^local subs = \{\n(.*?)^\}", _read(PLUGIN), re.S | re.M).group(1)
    return {a or b for a, b in re.findall(r"^  (?:\['([\w-]+)'\]|(\w+)) = \{", body, re.M)}


class ManualTest(unittest.TestCase):
    def test_guide_names_real_subcommands(self):
        named = set(CLI_NAMED.findall(guide.GUIDE))
        self.assertTrue({"init", "concepts", "compile", "submit", "run"} <= named, named)
        self.assertEqual(sorted(n for n in named if not _is_subcommand(n)), [])

    def test_guide_prints(self):
        self.assertEqual(guide.text(style.PLAIN), guide.GUIDE.rstrip("\n"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["help"]), 0)
        self.assertIn("aic concepts", out.getvalue())

    def test_manual_names_real_commands(self):
        text = _read(MANUAL)
        subs = _dispatcher()
        self.assertTrue({"build", "concepts", "help", "run", "touch"} <= subs, subs)
        named = set(re.findall(r"(?::|'>)Aic!? ([a-z][\w-]*)", text))
        self.assertTrue({"concepts", "build", "help", "expand"} <= named, named)
        self.assertEqual(sorted(named - subs), [])
        self.assertEqual(sorted(n for n in set(CLI_NAMED.findall(text)) if not _is_subcommand(n)), [])

    def test_manual_links_have_tags(self):
        text = _read(MANUAL)
        tags = set(re.findall(r"\*([^*\s]+)\*", text))
        self.assertIn("aic.txt", tags)
        links = set(re.findall(r"\|(aic[^|\s]*)\|", text))
        self.assertTrue(links)
        self.assertEqual(sorted(links - tags), [])
        self.assertTrue(text.rstrip().endswith("vim:tw=78:ts=8:ft=help:norl:"))


if __name__ == "__main__":
    unittest.main()
