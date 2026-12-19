"""`sandbox.xdg()`, called by every test module before it imports aic: XDG_CACHE_HOME, XDG_STATE_HOME and
XDG_CONFIG_HOME point at one temporary directory per run, so no test writes the user's real ~/.cache/aic,
~/.local/state/aic or ~/.config/aic, however the suite is launched (`python3 -m unittest discover -s tests` does
not import tests/__init__.py, so this is a plain module each test imports). XDG_DATA_HOME is left alone: the
readers engine's venv lives there (needs_engine.py). Tests that need their own directories still patch these."""
import atexit
import os
import shutil
import tempfile

NAMES = ("XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME")
ROOT = None


def xdg():
    """Point the XDG directories at this run's temporary directory (once per process). -> that directory."""
    global ROOT
    if ROOT is None:
        ROOT = tempfile.mkdtemp(prefix="aic-test-xdg-")
        atexit.register(shutil.rmtree, ROOT, True)
        for name in NAMES:
            os.environ[name] = os.path.join(ROOT, name[4:-5].lower())
    return ROOT
