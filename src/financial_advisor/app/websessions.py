"""Web app login (F11, ADR 0003): one-time links from /web and the sessions they open.

Tokens are 32 random bytes and only their SHA-256 is stored. A link lasts 15 minutes and works
once; a new link voids the user's other unused ones. A session lasts a fixed 30 days.
"""

import hashlib
import hmac
import secrets
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from financial_advisor.db import Database

LINK_LIFETIME = timedelta(minutes=15)
SESSION_LIFETIME = timedelta(days=30)


@dataclass(frozen=True)
class Session:
    user_id: int
    csrf: str
    expires_at: datetime


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


class WebSessions:
    def __init__(
        self,
        db: Database,
        clock: Callable[[], datetime],
        owner_id: Callable[[sqlite3.Connection], int],
    ) -> None:
        self.db = db
        self.clock = clock
        self.owner_id = owner_id

    def new_link_token(self) -> str:
        """A fresh one-time token for the owner; any unused earlier one stops working."""
        raw = secrets.token_urlsafe(32)
        with self.db.connect() as conn:
            user_id = self.owner_id(conn)
            conn.execute("DELETE FROM web_login_tokens WHERE user_id = ?", (user_id,))
            conn.execute(
                "INSERT INTO web_login_tokens (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                (_hash(raw), user_id, (self.clock() + LINK_LIFETIME).isoformat()),
            )
        return raw

    def link_is_valid(self, raw: str) -> bool:
        """For the [Vào ứng dụng] page: looking does not use the token."""
        with self.db.connect() as conn:
            return self._live_token(conn, raw) is not None

    def use_link(self, raw: str) -> str | None:
        """Use the token up and open a session; returns the raw session id, or None."""
        now = self.clock()
        with self.db.connect() as conn:
            row = self._live_token(conn, raw)
            if row is None:
                return None
            conn.execute("UPDATE web_login_tokens SET used = 1 WHERE token_hash = ?", (_hash(raw),))
            session = secrets.token_urlsafe(32)
            conn.execute(
                """INSERT INTO web_sessions (session_hash, user_id, csrf, created_at, expires_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    _hash(session),
                    int(row["user_id"]),
                    secrets.token_urlsafe(24),
                    now.isoformat(),
                    (now + SESSION_LIFETIME).isoformat(),
                ),
            )
        return session

    def session(self, raw: str | None) -> Session | None:
        if not raw:
            return None
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT user_id, csrf, expires_at FROM web_sessions WHERE session_hash = ?",
                (_hash(raw),),
            ).fetchone()
        if row is None:
            return None
        expires = datetime.fromisoformat(row["expires_at"])
        if expires <= self.clock():
            return None
        return Session(int(row["user_id"]), str(row["csrf"]), expires)

    def csrf_ok(self, session: Session, submitted: str | None) -> bool:
        return bool(submitted) and hmac.compare_digest(session.csrf, submitted or "")

    def end(self, raw: str) -> None:
        """Đăng xuất: this device only."""
        with self.db.connect() as conn:
            conn.execute("DELETE FROM web_sessions WHERE session_hash = ?", (_hash(raw),))

    def end_all(self) -> int:
        """/dangxuat: every device; returns how many sessions were open."""
        now = self.clock().isoformat()
        with self.db.connect() as conn:
            user_id = self.owner_id(conn)
            count = conn.execute(
                "SELECT COUNT(*) FROM web_sessions WHERE user_id = ? AND expires_at > ?",
                (user_id, now),
            ).fetchone()[0]
            conn.execute("DELETE FROM web_sessions WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM web_login_tokens WHERE user_id = ?", (user_id,))
        return int(count)

    def _live_token(self, conn: sqlite3.Connection, raw: str) -> sqlite3.Row | None:
        if not raw:
            return None
        row: sqlite3.Row | None = conn.execute(
            "SELECT user_id, expires_at, used FROM web_login_tokens WHERE token_hash = ?",
            (_hash(raw),),
        ).fetchone()
        if row is None or row["used"] or datetime.fromisoformat(row["expires_at"]) <= self.clock():
            return None
        return row
