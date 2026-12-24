"""F4 slice 2: Tóm tắt, the daily or weekly summary, and its setting (/tomtat).

The scheduler calls ``tick`` about once a minute; it sends at most one summary a day. A summary
with a Bước tiếp line is a Gợi ý, sent only through ``save_and_send`` (ADR 0001).
"""

import sqlite3
from collections.abc import Callable
from datetime import date, datetime, time, timedelta

from financial_advisor.app.budgets import (
    Outbox,
    budget_limits,
    spending_between,
    spending_by_category,
)
from financial_advisor.app.suggestions import save_and_send
from financial_advisor.db import Database
from financial_advisor.domain import summary
from financial_advisor.domain.budgets import days_left, month_of
from financial_advisor.domain.ledger import VIETNAM
from financial_advisor.ports import Button, Keyboard

KINDS = ("daily", "weekly", "off")
HOURS = (7, 12, 18, 20, 21)  # the times on offer, less any inside quiet hours
DEFAULT = ("daily", 21)
LATE_LIMIT = timedelta(hours=2)  # a summary missed by more than this is skipped
SUNDAY = 6


class Summaries:
    def __init__(
        self,
        db: Database,
        outbox: Outbox,
        clock: Callable[[], datetime],
        owner_id: Callable[[sqlite3.Connection], int],
        *,
        enabled: bool,
        quiet_hours: tuple[int, int],
    ) -> None:
        self.db = db
        self.outbox = outbox
        self.clock = clock
        self.owner_id = owner_id
        self.enabled = enabled  # False on the SePay test-mode instance
        start, end = quiet_hours
        self.hours = tuple(h for h in HOURS if not (h >= start or h < end))

    # --- /tomtat ----------------------------------------------------------------------------
    def command_tomtat(self) -> None:
        self.outbox.send(*self._setting_message())

    def on_button(self, action: str, rest: str, message_id: int) -> bool:
        """``sum:daily|weekly|off`` or ``sum:h:<hour>``; False if it is not a summary button."""
        if action != "sum":
            return False
        kind, hour = self.setting()
        if rest in KINDS:
            self._save(rest, hour)  # keeps the stored hour, on offer today or not
        elif rest.startswith("h:") and rest[2:].isdigit():
            # picking a time turns summaries back on
            if not self.change("daily" if kind == "off" else kind, int(rest[2:])):
                return True
        else:
            return True
        self.outbox.edit(message_id, *self._setting_message())
        return True

    def change(self, kind: str, hour: int | None) -> bool:
        """Set kind and time together (the web form, or a time tapped in Telegram); False if
        either is not on offer, and nothing changes. Tắt ignores the hour and keeps the stored
        one for when summaries come back."""
        if kind == "off":
            self._save(kind, self.setting()[1])
        elif kind in KINDS and hour is not None and hour in self.hours:
            self._save(kind, hour)
        else:
            return False
        return True

    def _save(self, kind: str, hour: int) -> None:
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO summary_settings (user_id, kind, hour) VALUES (?, ?, ?)
                   ON CONFLICT (user_id) DO UPDATE SET kind = excluded.kind,
                       hour = excluded.hour""",
                (self.owner_id(conn), kind, hour),
            )

    def setting(self) -> tuple[str, int]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT kind, hour FROM summary_settings WHERE user_id = ?",
                (self.owner_id(conn),),
            ).fetchone()
        return (str(row["kind"]), int(row["hour"])) if row else DEFAULT

    def state(self) -> str:
        """The current setting without its label: "hàng ngày lúc 21:00"."""
        kind, hour = self.setting()
        if kind == "daily":
            return f"hàng ngày lúc {hour:02d}:00"
        if kind == "weekly":
            return f"hàng tuần, Chủ nhật lúc {hour:02d}:00"
        return "đang tắt"

    def state_line(self) -> str:
        return f"Tóm tắt: {self.state()}."

    def _setting_message(self) -> tuple[str, Keyboard]:
        keyboard: Keyboard = [
            [
                Button("Hàng ngày", "sum:daily"),
                Button("Hàng tuần", "sum:weekly"),
                Button("Tắt", "sum:off"),
            ],
            [Button(f"{h:02d}:00", f"sum:h:{h}") for h in self.hours],
        ]
        return f"{self.state_line()}\nBấm để đổi kiểu hoặc giờ gửi.", keyboard

    # --- scheduler edge ---------------------------------------------------------------------
    def tick(self) -> None:
        """Send today's summary if it is due: at the chosen hour (Sunday for weekly), up to 2 h
        late, outside quiet hours, and only once for the day. A failed send raises; the day
        stays unsent, so the next tick retries inside the window."""
        if not self.enabled:
            return
        kind, hour = self.setting()
        now = self.clock()
        local = now.astimezone(VIETNAM)
        today = local.date()
        if kind == "off" or (kind == "weekly" and today.weekday() != SUNDAY):
            return
        due = datetime.combine(today, time(hour), VIETNAM)
        if not due <= local < due + LATE_LIMIT or self.outbox.quiet_now():
            return
        with self.db.connect() as conn:
            user_id = self.owner_id(conn)
            if _sent(conn, user_id, today):
                return
            built = self._build(conn, user_id, kind, today)
        text = self.outbox.with_prefix(built.text)
        if built.has_next_step:
            save_and_send(
                self.db,
                self.outbox.messenger,
                user_id=user_id,
                chat_id=self.outbox.chat_id,
                source=f"{kind}_summary",
                text=text,
                month=month_of(now),
                now=now,
            )
        else:
            self.outbox.messenger.send_message(self.outbox.chat_id, text, None, False)
        with self.db.connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO summary_sends (user_id, day, kind) VALUES (?, ?, ?)",
                (user_id, today.isoformat(), kind),
            )

    def _build(
        self, conn: sqlite3.Connection, user_id: int, kind: str, today: date
    ) -> summary.Summary:
        month = month_of(datetime.combine(today, time(12), VIETNAM))
        month_spending = spending_by_category(conn, user_id, month)
        limits = budget_limits(conn, user_id, month)
        picture = summary.MonthPicture(
            total=sum(month_spending.values()),
            budgets=[
                summary.BudgetLine(name, month_spending.get(name, 0), limit)
                for name, limit in limits.items()
            ],
            days_left=days_left(today),
        )
        if kind == "daily":
            spending, count = spending_between(conn, user_id, today, today)
            return summary.daily(today, spending, count, picture)
        monday = today - timedelta(days=today.weekday())
        week, _ = spending_between(conn, user_id, monday, today)
        last_week, _ = spending_between(
            conn, user_id, monday - timedelta(days=7), monday - timedelta(days=1)
        )
        return summary.weekly(monday, week, sum(last_week.values()), picture)


def _sent(conn: sqlite3.Connection, user_id: int, day: date) -> bool:
    row = conn.execute(
        "SELECT 1 FROM summary_sends WHERE user_id = ? AND day = ?", (user_id, day.isoformat())
    ).fetchone()
    return row is not None
