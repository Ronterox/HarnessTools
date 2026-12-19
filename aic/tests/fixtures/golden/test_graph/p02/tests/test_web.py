import pytest

import web


@pytest.fixture
def client():
    return None


def test_login(client):
    client.post("/auth/login", data={})


def test_note(client):
    nid = 3
    client.get(f"/auth/n/{nid}?x=1")


def test_unit():
    web.log_failure()
