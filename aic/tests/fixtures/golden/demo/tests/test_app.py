import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import auth  # noqa: E402
from app import create_app  # noqa: E402

PASSWORD = "correct horse"


@pytest.fixture
def app(tmp_path):
    return create_app(
        {"TESTING": True, "SECRET_KEY": "test", "DATABASE": str(tmp_path / "test.sqlite")}
    )


@pytest.fixture
def client(app):
    return app.test_client()


def register(client, username="alice", password=PASSWORD):
    return client.post(
        "/auth/register", data={"username": username, "password": password}
    )


def login(client, username="alice", password=PASSWORD):
    return client.post("/auth/login", data={"username": username, "password": password})


def logout(client):
    return client.post("/auth/logout")


def create_note(client, title="First", body="hello"):
    resp = client.post("/notes/new", data={"title": title, "body": body})
    assert resp.status_code == 302
    return int(resp.headers["Location"].rstrip("/").split("/")[-1])


def api_token(client):
    html = client.get("/auth/token").get_data(as_text=True)
    return re.search(r'<pre id="token">([^<]+)</pre>', html).group(1)


# --- password hashing --------------------------------------------------------

def test_hash_password_is_salted_and_verifiable():
    h1, s1 = auth.hash_password("secret123")
    h2, s2 = auth.hash_password("secret123")
    assert s1 != s2 and h1 != h2
    assert auth.verify_password("secret123", h1, s1)
    assert not auth.verify_password("wrong", h1, s1)


# --- register / login --------------------------------------------------------

def test_register_logs_in_and_redirects(client):
    resp = register(client)
    assert resp.status_code == 302
    assert client.get("/").status_code == 200


def test_register_rejects_duplicates_and_short_passwords(client):
    register(client)
    logout(client)
    assert register(client).status_code == 400
    assert register(client, "bob", "short").status_code == 400


def test_login_logout(client):
    register(client)
    logout(client)
    assert client.get("/").status_code == 302  # login required
    assert login(client, password="nope nope").status_code == 401
    resp = login(client)
    assert resp.status_code == 302
    assert client.get("/").status_code == 200
    logout(client)
    resp = client.get("/")
    assert resp.status_code == 302 and "/auth/login" in resp.headers["Location"]


def test_login_next_does_not_open_redirect(client):
    register(client)
    logout(client)
    resp = client.post(
        "/auth/login?next=//evil.example",
        data={"username": "alice", "password": PASSWORD},
    )
    assert resp.headers["Location"] == "/"


def test_session_cookie_is_httponly(client):
    resp = register(client)
    cookie = resp.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie


# --- rate limiting -----------------------------------------------------------

def test_login_rate_limited_after_five_failures(client):
    register(client)
    logout(client)
    for _ in range(5):
        assert login(client, password="wrong pass").status_code == 401
    # Even the correct password is refused once the limit is hit.
    assert login(client).status_code == 429
    # Limit is per username.
    register(client, "bob")
    logout(client)
    assert login(client, "bob").status_code == 302


def test_rate_limit_expires_after_window(client, monkeypatch):
    register(client)
    logout(client)
    start = 1_000_000.0
    monkeypatch.setattr(auth, "now", lambda: start)
    for _ in range(5):
        login(client, password="wrong pass")
    assert login(client).status_code == 429
    monkeypatch.setattr(auth, "now", lambda: start + auth.LOGIN_WINDOW_SECONDS + 1)
    assert login(client).status_code == 302


def test_rate_limit_429_is_json_when_requested(client):
    for _ in range(5):
        login(client, "ghost", "whatever1")
    resp = client.post(
        "/auth/login",
        data={"username": "ghost", "password": "whatever1"},
        headers={"Accept": "application/json"},
    )
    assert resp.status_code == 429
    assert resp.get_json()["status"] == 429


# --- notes CRUD --------------------------------------------------------------

def test_notes_crud(client):
    register(client)
    note_id = create_note(client, "Groceries", "milk")
    assert "Groceries" in client.get("/").get_data(as_text=True)
    assert "milk" in client.get(f"/notes/{note_id}").get_data(as_text=True)

    resp = client.post(
        f"/notes/{note_id}/edit", data={"title": "Groceries v2", "body": "eggs"}
    )
    assert resp.status_code == 302
    page = client.get(f"/notes/{note_id}").get_data(as_text=True)
    assert "Groceries v2" in page and "eggs" in page

    assert client.post(f"/notes/{note_id}/delete").status_code == 302
    assert client.get(f"/notes/{note_id}").status_code == 404


def test_note_requires_title(client):
    register(client)
    assert client.post("/notes/new", data={"title": " ", "body": "x"}).status_code == 400


def test_note_body_is_escaped(client):
    register(client)
    note_id = create_note(client, "xss", "<script>alert(1)</script>")
    page = client.get(f"/notes/{note_id}").get_data(as_text=True)
    assert "<script>alert(1)</script>" not in page


def test_cannot_access_other_users_notes(client):
    register(client)
    note_id = create_note(client)
    logout(client)
    register(client, "bob")
    assert client.get(f"/notes/{note_id}").status_code == 403
    assert client.post(f"/notes/{note_id}/edit", data={"title": "x"}).status_code == 403
    assert client.post(f"/notes/{note_id}/delete").status_code == 403
    assert client.post(f"/notes/{note_id}/share").status_code == 403
    logout(client)
    login(client)
    assert client.get(f"/notes/{note_id}").status_code == 200


# --- sharing -----------------------------------------------------------------

def test_share_link_is_read_only_and_revocable(client):
    register(client)
    note_id = create_note(client, "Shared", "public body")
    client.post(f"/notes/{note_id}/share")
    page = client.get(f"/notes/{note_id}").get_data(as_text=True)
    link = re.search(r'id="share-link" href="[^"]*(/share/[^"]+)"', page).group(1)

    logout(client)
    resp = client.get(link)
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "public body" in body
    assert "/edit" not in body and "/delete" not in body
    # Anonymous visitors still cannot touch the note itself.
    assert client.post(f"/notes/{note_id}/delete").status_code == 302
    assert client.post(link).status_code == 405

    login(client)
    client.post(f"/notes/{note_id}/unshare")
    logout(client)
    assert client.get(link).status_code == 404


def test_unknown_share_token_404(client):
    assert client.get("/share/nope").status_code == 404


# --- JSON API ----------------------------------------------------------------

def test_api_requires_token(client):
    resp = client.get("/api/notes")
    assert resp.status_code == 401
    assert resp.is_json
    resp = client.get("/api/notes", headers={"Authorization": "Bearer bogus"})
    assert resp.status_code == 401


def test_api_crud_with_token(client):
    register(client)
    token = api_token(client)
    logout(client)  # API must work without the session cookie
    client.delete_cookie("session")
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/notes", headers=headers).get_json() == []

    resp = client.post("/api/notes", json={"title": "API note", "body": "b"}, headers=headers)
    assert resp.status_code == 201
    note = resp.get_json()
    assert note["title"] == "API note" and note["shared"] is False
    assert "share_token" not in note

    listed = client.get("/api/notes", headers={"X-API-Token": token}).get_json()
    assert [n["id"] for n in listed] == [note["id"]]

    assert client.delete(f"/api/notes/{note['id']}", headers=headers).status_code == 204
    assert client.delete(f"/api/notes/{note['id']}", headers=headers).status_code == 404
    assert client.get("/api/notes", headers=headers).get_json() == []


def test_api_validates_input(client):
    register(client)
    headers = {"Authorization": f"Bearer {api_token(client)}"}
    assert client.post("/api/notes", json={"body": "x"}, headers=headers).status_code == 400
    assert client.post("/api/notes", data="nope", headers=headers).status_code == 400
    resp = client.post("/api/notes", json=["x"], headers=headers)
    assert resp.status_code == 400 and resp.is_json


def test_api_cannot_delete_other_users_note(client):
    register(client)
    alice_headers = {"Authorization": f"Bearer {api_token(client)}"}
    note_id = client.post(
        "/api/notes", json={"title": "mine"}, headers=alice_headers
    ).get_json()["id"]
    logout(client)
    register(client, "bob")
    bob_headers = {"Authorization": f"Bearer {api_token(client)}"}
    assert client.delete(f"/api/notes/{note_id}", headers=bob_headers).status_code == 403
    assert len(client.get("/api/notes", headers=alice_headers).get_json()) == 1
    assert client.get("/api/notes", headers=bob_headers).get_json() == []


def test_regenerating_token_revokes_old_one(client):
    register(client)
    old = api_token(client)
    client.post("/auth/token")
    new = api_token(client)
    assert new != old
    assert client.get("/api/notes", headers={"Authorization": f"Bearer {old}"}).status_code == 401
    assert client.get("/api/notes", headers={"Authorization": f"Bearer {new}"}).status_code == 200


# --- error handlers ----------------------------------------------------------

def test_404_html_and_json(client):
    resp = client.get("/missing", headers={"Accept": "text/html"})
    assert resp.status_code == 404 and resp.mimetype == "text/html"
    resp = client.get("/missing", headers={"Accept": "application/json"})
    assert resp.status_code == 404 and resp.get_json()["status"] == 404


def test_500_handler_hides_details(app):
    @app.route("/boom")
    def boom():
        raise RuntimeError("secret internals")

    app.config["PROPAGATE_EXCEPTIONS"] = False
    client = app.test_client()
    resp = client.get("/boom", headers={"Accept": "application/json"})
    assert resp.status_code == 500
    assert "secret internals" not in resp.get_data(as_text=True)
    resp = client.get("/boom")
    assert resp.status_code == 500 and resp.mimetype == "text/html"
