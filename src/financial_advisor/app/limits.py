"""What the LLM may cost (F1, system design 5.4): a monthly limit over all recorded use, and a
number of questions a day. Neither is reset by /xoadulieu: the counters live in ``meta`` and
``llm_usage``, which a wipe leaves alone and which hold nothing about Son's money."""

from collections.abc import Callable
from datetime import UTC, datetime
from sqlite3 import Connection

from financial_advisor.db import Database
from financial_advisor.domain.budgets import month_of
from financial_advisor.domain.ledger import VIETNAM

NOTICE_PERCENT = 80
QUESTIONS_A_DAY = 30
_NOTICED = "llm_notice_month"  # meta: the last month whose notice was sent
_ASKED = "coach_questions"  # meta: "2026-12-19 7", the day and its questions


class Limits:
    def __init__(self, db: Database, clock: Callable[[], datetime], monthly_vnd: int) -> None:
        self.db = db
        self.clock = clock
        self.monthly_vnd = monthly_vnd

    def used_up(self) -> bool:
        return self._spent() >= self.monthly_vnd

    def notice_due(self) -> int | None:
        """What was spent this month, once it reaches 80% and until ``noticed`` is called."""
        spent = self._spent()
        if spent * 100 < NOTICE_PERCENT * self.monthly_vnd:
            return None
        with self.db.connect() as conn:
            return None if _get(conn, _NOTICED) == month_of(self.clock()) else int(spent)

    def noticed(self) -> None:
        with self.db.connect() as conn:
            _set(conn, _NOTICED, month_of(self.clock()))

    def take_question(self) -> bool:
        """Count one more question today; False when today's are used up."""
        today = self.clock().astimezone(VIETNAM).date().isoformat()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            day, _, count = (_get(conn, _ASKED) or "").partition(" ")
            asked = int(count) if day == today else 0
            if asked >= QUESTIONS_A_DAY:
                return False
            _set(conn, _ASKED, f"{today} {asked + 1}")
        return True

    def _spent(self) -> float:
        """This budget month's cost of every LLM call, whatever it was for."""
        local = self.clock().astimezone(VIETNAM)
        start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(cost_vnd), 0) AS spent FROM llm_usage WHERE created_at >= ?",
                (start.isoformat(),),
            ).fetchone()
        return float(row["spent"])


def _get(conn: Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return None if row is None else str(row["value"])


def _set(conn: Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?)"
        " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
