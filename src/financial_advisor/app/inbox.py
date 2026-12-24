"""What arrives from Telegram: each update once, and typed texts held until Son says what they are.

Telegram sends an update again when the answer is slow or not a success. So an update counts as
handled only once its handling succeeded: after a failure or a crash the next delivery gets its
turn. What is being handled right now is known in memory only (one process serves everything), so
nothing stays blocked after a restart.
"""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum, auto
from sqlite3 import Connection

from financial_advisor.db import Database

HOLD_WINDOW = timedelta(hours=24)
UPDATES_KEPT = timedelta(days=7)  # far longer than Telegram repeats one (24 hours)
HELD_ROWS_KEPT = timedelta(days=30)  # without their text, so an old button can say it is gone


@dataclass(frozen=True)
class Typed:
    """A text Son typed, as it is being handled now."""

    text: str
    sent_at: datetime  # when Son sent it: the moment its entries are dated
    update_id: int | None  # the update being handled (for a held text: the tap)
    since: datetime  # when this handling began
    late: bool = False  # it reached the bot long after Son sent it
    received: float = field(default_factory=time.monotonic)  # ``since``, for measuring a wait


class Turn(Enum):
    OURS = auto()
    BUSY = auto()  # being handled right now
    DONE = auto()


class Inbox:
    def __init__(
        self, db: Database, clock: Callable[[], datetime], owner_id: Callable[[Connection], int]
    ) -> None:
        self.db = db
        self.clock = clock
        self.owner_id = owner_id
        self._lock = threading.Lock()
        self._in_hand: set[tuple[str, int]] = set()

    # --- each update once ---------------------------------------------------------------------
    @contextmanager
    def update(self, update_id: int) -> Iterator[Turn]:
        """Handle the update inside when the turn is OURS; leaving without an error marks it."""
        with self._hold_of("update", update_id) as ours:
            if not ours:
                yield Turn.BUSY
                return
            with self.db.connect() as conn:
                done = conn.execute(
                    "SELECT 1 FROM telegram_updates WHERE update_id = ?", (update_id,)
                ).fetchone()
            if done:
                yield Turn.DONE
                return
            yield Turn.OURS
            with self.db.connect() as conn:
                conn.execute(
                    "INSERT INTO telegram_updates (update_id, user_id, handled_at)"
                    " VALUES (?, ?, ?)",
                    (update_id, self.owner_id(conn), self.clock().isoformat()),
                )

    # --- texts held until Son taps what they are ----------------------------------------------
    def hold(self, typed: Typed) -> int | None:
        """Keep the text; the id is all its buttons carry (Telegram allows them 64 bytes). None
        when Son wiped the data while the text was being looked at."""
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if wiped_since(conn, self.owner_id(conn), typed.since):
                return None
            cur = conn.execute(
                "INSERT INTO held_messages (user_id, text, typed_at) VALUES (?, ?, ?)",
                (self.owner_id(conn), typed.text, typed.sent_at.isoformat()),
            )
        return int(cur.lastrowid or 0)

    @contextmanager
    def held(self, held_id: int, update_id: int | None) -> Iterator[Typed | None]:
        """The held text for one use: leaving without an error uses it up. None when it is used,
        wiped or being used right now; an empty text when it expired."""
        with self._hold_of("held", held_id) as ours:
            with self.db.connect() as conn:
                row = conn.execute(
                    "SELECT text, typed_at FROM held_messages"
                    " WHERE id = ? AND user_id = ? AND NOT used",
                    (held_id, self.owner_id(conn)),
                ).fetchone()
            if not ours or row is None:
                yield None
                return
            now, sent_at = self.clock(), datetime.fromisoformat(row["typed_at"])
            text = "" if now > sent_at + HOLD_WINDOW else str(row["text"] or "")
            yield Typed(text, sent_at, update_id, now)
            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE held_messages SET used = 1, text = NULL WHERE id = ?", (held_id,)
                )

    @contextmanager
    def _hold_of(self, what: str, item_id: int) -> Iterator[bool]:
        """False when another thread has it in hand."""
        key = (what, item_id)
        with self._lock:
            ours = key not in self._in_hand
            self._in_hand.add(key)
        try:
            yield ours
        finally:
            if ours:
                with self._lock:
                    self._in_hand.discard(key)

    def clean_up(self) -> None:
        now = self.clock()
        with self.db.connect() as conn:
            conn.execute(
                "DELETE FROM telegram_updates WHERE handled_at < ?",
                ((now - UPDATES_KEPT).isoformat(),),
            )
            conn.execute(
                "UPDATE held_messages SET text = NULL WHERE typed_at < ?",
                ((now - HOLD_WINDOW).isoformat(),),
            )
            conn.execute(
                "DELETE FROM held_messages WHERE typed_at < ?",
                ((now - HELD_ROWS_KEPT).isoformat(),),
            )


def wiped_since(conn: Connection, user_id: int, moment: datetime) -> bool:
    """/xoadulieu ran after ``moment``: what was read before it must not be saved."""
    row = conn.execute("SELECT data_cleared_at FROM users WHERE id = ?", (user_id,)).fetchone()
    cleared = row["data_cleared_at"]
    return cleared is not None and datetime.fromisoformat(cleared) > moment
