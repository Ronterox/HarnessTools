"""`@needs_engine`: a test that reads Python needs the readers engine's venv (`aic init` makes it; aic's own ast
reader is gone): without it the test is skipped, never failed."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import sandbox  # noqa: E402
sandbox.xdg()  # (XDG cache/state/config in a temp dir, never the user's)
from aic import readers  # noqa: E402

VENV = readers.venv_python()
HAVE_ENGINE = os.access(VENV, os.X_OK) and not readers.status()["missing"]
needs_engine = unittest.skipUnless(HAVE_ENGINE, "needs the readers venv (`aic init` makes it): it reads Python")
