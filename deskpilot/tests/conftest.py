import pytest


@pytest.fixture(autouse=True)
def _no_keylock(monkeypatch):
    """Tool calls in tests must never switch off the real keyboard (test_keylock.py opts back in
    with a fake xinput and a fake display)."""
    monkeypatch.setenv("DESKPILOT_NO_KEYLOCK", "1")


@pytest.fixture(autouse=True)
def _no_primer(monkeypatch):
    """Tool results get the windows() overview once per process; tests assert exact results without it."""
    from deskpilot import server
    monkeypatch.setattr(server, "_PRIMED", [True])
