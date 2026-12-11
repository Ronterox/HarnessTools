"""User and Note dataclasses plus their load/save functions."""
import secrets
import time
from dataclasses import asdict, dataclass
from typing import List, Optional

from db import execute, query


@dataclass
class User:
    id: int
    username: str
    password_hash: str
    salt: str
    api_token: str
    created_at: float

    @classmethod
    def from_row(cls, row):
        return cls(**{k: row[k] for k in row.keys()}) if row else None


@dataclass
class Note:
    id: int
    user_id: int
    title: str
    body: str
    share_token: Optional[str]
    created_at: float
    updated_at: float

    @classmethod
    def from_row(cls, row):
        return cls(**{k: row[k] for k in row.keys()}) if row else None

    def to_dict(self):
        data = asdict(self)
        data["shared"] = data.pop("share_token") is not None
        return data


def new_token():
    return secrets.token_urlsafe(32)


# --- users -----------------------------------------------------------------

def create_user(username, password_hash, salt) -> User:
    user_id, _ = execute(
        "INSERT INTO users (username, password_hash, salt, api_token, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (username, password_hash, salt, new_token(), time.time()),
    )
    return get_user(user_id)


def get_user(user_id) -> Optional[User]:
    return User.from_row(query("SELECT * FROM users WHERE id = ?", (user_id,), one=True))


def get_user_by_username(username) -> Optional[User]:
    return User.from_row(
        query("SELECT * FROM users WHERE username = ?", (username,), one=True)
    )


def get_user_by_token(token) -> Optional[User]:
    if not token:
        return None
    return User.from_row(
        query("SELECT * FROM users WHERE api_token = ?", (token,), one=True)
    )


def regenerate_api_token(user: User) -> str:
    token = new_token()
    execute("UPDATE users SET api_token = ? WHERE id = ?", (token, user.id))
    user.api_token = token
    return token


# --- notes -----------------------------------------------------------------

def create_note(user_id, title, body) -> Note:
    now = time.time()
    note_id, _ = execute(
        "INSERT INTO notes (user_id, title, body, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (user_id, title, body, now, now),
    )
    return get_note(note_id)


def get_note(note_id) -> Optional[Note]:
    return Note.from_row(query("SELECT * FROM notes WHERE id = ?", (note_id,), one=True))


def get_note_by_share_token(token) -> Optional[Note]:
    if not token:
        return None
    return Note.from_row(
        query("SELECT * FROM notes WHERE share_token = ?", (token,), one=True)
    )


def list_notes(user_id) -> List[Note]:
    rows = query(
        "SELECT * FROM notes WHERE user_id = ? ORDER BY updated_at DESC, id DESC",
        (user_id,),
    )
    return [Note.from_row(r) for r in rows]


def save_note(note: Note) -> Note:
    note.updated_at = time.time()
    execute(
        "UPDATE notes SET title = ?, body = ?, share_token = ?, updated_at = ?"
        " WHERE id = ?",
        (note.title, note.body, note.share_token, note.updated_at, note.id),
    )
    return note


def delete_note(note_id, user_id) -> bool:
    _, count = execute(
        "DELETE FROM notes WHERE id = ? AND user_id = ?", (note_id, user_id)
    )
    return count > 0
