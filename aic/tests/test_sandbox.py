"""The suite never writes the user's XDG cache/state/config (tests/sandbox.py): every test module points them at
the run's temporary directory before it imports aic."""
import glob
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)

HERE = os.path.dirname(os.path.abspath(__file__))


class SandboxTest(unittest.TestCase):
    def test_every_module_calls_it_before_aic(self):
        for f in sorted(glob.glob(os.path.join(HERE, "test_*.py"))):
            with open(f, encoding="utf-8") as fh:
                s = fh.read()
            first = re.search(r"^(from|import) (aic|test_|needs_engine)", s, re.M)
            call = s.find("\nsandbox.xdg()")
            self.assertNotEqual(call, -1, os.path.basename(f))
            if first:
                self.assertLess(call, first.start(), os.path.basename(f))

    def test_the_directories(self):
        root = sandbox.xdg()
        home = os.path.realpath(os.path.expanduser("~"))
        real = [os.path.join(home, d) for d in (".cache", ".local/state", ".config")]
        for name in sandbox.NAMES:  # (a module may point one at a temp dir of its own: never the user's)
            got = os.path.realpath(os.environ[name])
            self.assertTrue(os.path.isabs(os.environ[name]), name)
            self.assertFalse(any(got == r or got.startswith(r + os.sep) for r in real), (name, got))
        self.assertFalse((os.environ.get("XDG_DATA_HOME") or "").startswith(root))  # (the engine's venv is there)


if __name__ == "__main__":
    unittest.main()
