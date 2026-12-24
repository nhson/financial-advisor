"""What arrives from Telegram: each update once, and typed texts held until Son says what they are.

Telegram sends an update again when an answer is slow or fails. A handled one is ignored; one whose
handling failed is let through again, so its reply is not lost.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from sqlite3 import Connection

from financial_advisor.db import Database

HOLD_WINDOW = timedelta(hours=24)
UPDATES_KEPT = timedelta(days=7)  # far longer than Telegram repeats one (24 hours)
STUBS_KEPT = timedelta(days=30)  # so that an old button can say that its text is gone


@dataclass(frozen=True)
class Held:
    id: int
    text: str | None  # None: expired
    typed_at: datetime


class Inbox:
    def __init__(
        self, db: Database, clock: Callable[[], datetime], owner_id: Callable[[Connection], int]
    ) -> None:
        self.db = db
        self.clock = clock
        self.owner_id = owner_id

    # --- each update once ---------------------------------------------------------------------
    def claim(self, update_id: int) -> bool:
        """False when this update was handled already, or is being handled right now."""
        with self.db.connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO telegram_updates (update_id, user_id, received_at)"
                " VALUES (?, ?, ?)",
                (update_id, self.owner_id(conn), self.clock().isoformat()),
            )
        return cur.rowcount == 1

    def release(self, update_id: int) -> None:
        """Its handling failed: Telegram's next delivery may try again."""
        with self.db.connect() as conn:
            conn.execute("DELETE FROM telegram_updates WHERE update_id = ?", (update_id,))

    # --- texts held until Son taps what they are ----------------------------------------------
    def hold(self, text: str) -> int:
        """Keep the text; the id is all its buttons carry (Telegram allows them 64 bytes)."""
        with self.db.connect() as conn:
            cur = conn.execute(
                "INSERT INTO held_messages (user_id, text, typed_at) VALUES (?, ?, ?)",
                (self.owner_id(conn), text, self.clock().isoformat()),
            )
        return int(cur.lastrowid or 0)

    def take(self, held_id: int) -> Held | None:
        """The held text, once; None when it was taken before or wiped."""
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")  # two quick taps must not both get it
            row = conn.execute(
                "SELECT text, typed_at FROM held_messages"
                " WHERE id = ? AND user_id = ? AND NOT used",
                (held_id, self.owner_id(conn)),
            ).fetchone()
            if row is None:
                return None
            conn.execute("UPDATE held_messages SET used = 1, text = NULL WHERE id = ?", (held_id,))
        typed_at = datetime.fromisoformat(row["typed_at"])
        expired = self.clock() > typed_at + HOLD_WINDOW
        return Held(held_id, None if expired else row["text"], typed_at)

    def put_back(self, held: Held) -> None:
        """Acting on it failed: the button may be tapped again."""
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE held_messages SET used = 0, text = ? WHERE id = ?", (held.text, held.id)
            )

    def clean_up(self) -> None:
        now = self.clock()
        with self.db.connect() as conn:
            conn.execute(
                "DELETE FROM telegram_updates WHERE received_at < ?",
                ((now - UPDATES_KEPT).isoformat(),),
            )
            conn.execute(
                "UPDATE held_messages SET text = NULL WHERE typed_at < ?",
                ((now - HOLD_WINDOW).isoformat(),),
            )
            conn.execute(
                "DELETE FROM held_messages WHERE typed_at < ?", ((now - STUBS_KEPT).isoformat(),)
            )
