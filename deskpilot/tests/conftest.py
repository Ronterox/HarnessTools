import pytest


@pytest.fixture(autouse=True)
def _no_primer(monkeypatch):
    """Tool results get the windows() overview once per process; tests assert exact results without it."""
    from deskpilot import server
    monkeypatch.setattr(server, "_PRIMED", [True])
