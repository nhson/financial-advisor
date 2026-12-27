"""F4 slice 1: Ngân sách (/ngansach), Cảnh báo ngân sách and /chi.

``App`` hands this module the inbound pieces that belong to budgets (the two commands, their
buttons, the amount Son types after tapping a category) and tells it when spending went up.
Every alert is a Gợi ý, sent only through ``save_and_send`` (ADR 0001).
"""

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from financial_advisor.app.categories import BUDGET_WAIT, Categories, match_name
from financial_advisor.app.suggestions import save_and_send
from financial_advisor.db import Database
from financial_advisor.domain.budgets import (
    THRESHOLDS,
    days_left,
    month_label,
    month_of,
    per_day,
    previous_month,
    read_amount,
    short_vnd,
    status,
)
from financial_advisor.domain.ledger import VIETNAM
from financial_advisor.domain.money import format_vnd
from financial_advisor.ports import Button, Keyboard, Messenger

log = logging.getLogger(__name__)

WAIT_WINDOW = timedelta(minutes=5)
SOURCE = "budget_alert"  # suggestions.source

ASK_TEXT = "Ngân sách {category} mỗi tháng? Gõ số tiền, ví dụ 3tr. Gõ 0 để bỏ."
UNKNOWN_CATEGORY_TEXT = "Mình chưa rõ danh mục nào. Bấm một danh mục để đặt ngân sách."
PICK_TEXT = "Bấm một danh mục để đặt ngân sách mỗi tháng."


@dataclass(frozen=True)
class Outbox:
    """What the budget, summary and coach parts need from ``App`` to talk to Son."""

    messenger: Messenger
    chat_id: int
    with_prefix: Callable[[str], str]
    quiet_now: Callable[[], bool]

    def send(self, text: str, keyboard: Keyboard | None = None) -> None:
        self.messenger.send_message(self.chat_id, self.with_prefix(text), keyboard)

    def typing(self) -> None:
        """Show "đang nhập…"; only a nicety, so a failure is ignored."""
        try:
            self.messenger.send_typing(self.chat_id)
        except Exception as exc:  # noqa: BLE001
            log.info("typing indicator not shown: %s", type(exc).__name__)

    def edit(self, message_id: int, text: str, keyboard: Keyboard | None = None) -> None:
        self.messenger.edit_message(self.chat_id, message_id, self.with_prefix(text), keyboard)


def wait_for(conn: sqlite3.Connection, user_id: int, action: str, until: datetime) -> None:
    """Son's next message answers ``action``; it replaces whatever was awaited before."""
    conn.execute(
        """INSERT INTO pending_actions (user_id, action, expires_at) VALUES (?, ?, ?)
           ON CONFLICT (user_id) DO UPDATE SET action = excluded.action,
               expires_at = excluded.expires_at""",
        (user_id, action, until.isoformat()),
    )


@dataclass(frozen=True)
class CategoryBudget:
    """One Danh mục this month, as /ngansach and the web list it."""

    category: str
    spent: int
    limit: int | None  # None: chưa đặt
    percent: int | None


class Budgets:
    def __init__(
        self,
        db: Database,
        outbox: Outbox,
        clock: Callable[[], datetime],
        owner_id: Callable[[sqlite3.Connection], int],
        categories: Categories,
    ) -> None:
        self.categories = categories
        self.db = db
        self.outbox = outbox
        self.clock = clock
        self.owner_id = owner_id

    # --- inbound ----------------------------------------------------------------------------
    def command_ngansach(self, args: str) -> None:
        """/ngansach shows budgets; /ngansach <danh mục> [số tiền] sets one."""
        if not args.strip():
            self._send(self._view_text(), self._category_keyboard())
            return
        with self.categories.steady:
            names = self.categories.names()
            if category := match_name(args, names):  # first: a name may end in a number
                self._ask(category)
                return
            tokens = args.split()
            for n in (2, 1):  # "3tr 5" and "3 triệu" are one amount
                amount = read_amount(" ".join(tokens[-n:])) if len(tokens) > n else None
                category = match_name(" ".join(tokens[:-n]), names)
                if amount is not None and category is not None:
                    self._set(category, amount)
                    return
            self._send(UNKNOWN_CATEGORY_TEXT, self._category_keyboard())

    def command_chi(self) -> None:
        month = self._month()
        self._send(self._chi_text(month), self._chi_keyboard(month))

    def on_button(self, action: str, rest: str, message_id: int) -> bool:
        """Handle a budget button; False if it is not one."""
        if action == "bud":
            with self.categories.steady:
                category = self.categories.by_ref(rest)
                if category is None:  # hidden since: offer what can be chosen now
                    self._send(UNKNOWN_CATEGORY_TEXT, self._category_keyboard())
                else:
                    self._ask(category)
            return True
        if action == "chi":
            if len(rest) == 7 and rest[4] == "-":
                self.outbox.edit(message_id, self._chi_text(rest), self._chi_keyboard(rest))
            return True
        return False

    def answer_wait(self, waiting: str, text: str) -> bool:
        """Son typed after tapping a category: a bare amount sets the budget. Else False, and
        the text is handled as usual (the wait was already cleared)."""
        if not waiting.startswith(BUDGET_WAIT):
            return False
        amount = read_amount(text)
        if amount is None:
            return False
        self._set(waiting.removeprefix(BUDGET_WAIT), amount)
        return True

    def spending_went_up(self, category: str, occurred_at: datetime) -> None:
        """A change added spending to ``category``: alert if it crossed 80% or 100% this month.
        ``category`` must be its name now: the caller holds ``categories.steady``."""
        month = self._month()
        if month_of(occurred_at) != month:
            return  # past months never alert
        with self.db.connect() as conn:
            user_id = self.owner_id(conn)
            limit = budget_limits(conn, user_id, month).get(category)
            if limit is None:
                return
            spent = spending_by_category(conn, user_id, month).get(category, 0)
            reached = status(spent, limit).reached
            if not reached or _alerted(conn, user_id, category, month, reached):
                return
        text, keyboard = self._alert(category, spent, limit)
        save_and_send(
            self.db,
            self.outbox.messenger,
            user_id=user_id,
            chat_id=self.outbox.chat_id,
            source=SOURCE,
            text=self.outbox.with_prefix(text),
            month=month,
            now=self.clock(),
            keyboard=keyboard,
            silent=self.outbox.quiet_now(),
            category=category,
            threshold=reached,
        )
        with self.db.connect() as conn:  # only once sent: a failed send is retried by the job
            _mark(conn, user_id, category, month, up_to=reached)

    # --- setting ----------------------------------------------------------------------------
    def _ask(self, category: str) -> None:
        with self.db.connect() as conn:
            until = self.clock() + WAIT_WINDOW
            wait_for(conn, self.owner_id(conn), BUDGET_WAIT + category, until)
        self._send(ASK_TEXT.format(category=category))

    def _set(self, category: str, amount: int) -> None:
        text = self.set_limit(category, amount)
        if text is None:
            self._send(UNKNOWN_CATEGORY_TEXT, self._category_keyboard())
        else:
            self._send(text)

    def set_limit(self, category: str, amount: int) -> str | None:
        """Set (or with 0 remove) a Ngân sách, from Telegram or the web; returns the line that
        confirms it, or None for an unknown Danh mục (nothing changes). It applies from this
        month on; past months keep their limit. Thresholds already passed under the new limit
        count as alerted, those still ahead re-arm."""
        with self.categories.steady:
            if category not in self.categories.names():
                return None
            month = self._month()
            with self.db.connect() as conn:
                user_id = self.owner_id(conn)
                conn.execute(
                    """INSERT INTO budgets (user_id, category, month, limit_vnd) VALUES (?, ?, ?, ?)
                       ON CONFLICT (user_id, category, month) DO UPDATE SET
                           limit_vnd = excluded.limit_vnd""",
                    (user_id, category, month, amount),
                )
                conn.execute(
                    "DELETE FROM budget_alerts WHERE user_id = ? AND category = ? AND month = ?",
                    (user_id, category, month),
                )
                if amount == 0:
                    text = f"Đã bỏ ngân sách {category}."
                else:
                    spent = spending_by_category(conn, user_id, month).get(category, 0)
                    state = status(spent, amount)
                    _mark(conn, user_id, category, month, up_to=state.reached)
                    text = (
                        f"Ngân sách {category}: {format_vnd(amount)}/tháng. "
                        f"Tháng này đã chi {format_vnd(max(0, spent))} ({state.percent}%)."
                    )
            return text

    # --- texts ------------------------------------------------------------------------------
    def this_month(self) -> list[CategoryBudget]:
        """Every visible Danh mục with this month's Chi tiêu and its Ngân sách."""
        month = self._month()
        with self.db.connect() as conn:
            user_id = self.owner_id(conn)
            spending = spending_by_category(conn, user_id, month)
            limits = budget_limits(conn, user_id, month)
        lines = []
        for name in self.categories.names():
            spent, limit = max(0, spending.get(name, 0)), limits.get(name)
            percent = None if limit is None else status(spent, limit).percent
            lines.append(CategoryBudget(name, spent, limit, percent))
        return lines

    def _view_text(self) -> str:
        budgets = self.this_month()
        lines = []
        for b in budgets:
            if b.limit is not None:
                amounts = f"{format_vnd(b.spent)} / {format_vnd(b.limit)}"
                lines.append(f"• {b.category}: {amounts} ({b.percent}%)")
            elif b.spent > 0:
                lines.append(f"• {b.category}: {format_vnd(b.spent)} (chưa đặt)")
        if all(b.limit is None for b in budgets):
            lines.append("Chưa có ngân sách nào.")
        month = month_label(self._month())
        return "\n".join([f"Ngân sách tháng {month}:", *lines, "", PICK_TEXT])

    def _chi_text(self, month: str) -> str:
        with self.db.connect() as conn:
            user_id = self.owner_id(conn)
            spending = spending_by_category(conn, user_id, month)
            limits = budget_limits(conn, user_id, month)
        rows = sorted(((n, s) for n, s in spending.items() if s > 0), key=lambda r: -r[1])
        if not rows:
            return f"Tháng {month_label(month)} chưa có chi tiêu nào."
        total = sum(spent for _, spent in rows)
        lines = [f"Chi tiêu tháng {month_label(month)}: {format_vnd(total)}"]
        for name, spent in rows:
            line = f"• {name}: {format_vnd(spent)}"
            if name in limits:
                limit = limits[name]
                line += f" / {short_vnd(limit)} ({status(spent, limit).percent}%)"
            lines.append(line)
        return "\n".join(lines)

    def _chi_keyboard(self, month: str) -> Keyboard:
        current = self._month()
        if month == current:
            return [[Button("Tháng trước", f"chi:{previous_month(current)}")]]
        return [[Button("Tháng này", f"chi:{current}")]]

    def _alert(self, category: str, spent: int, limit: int) -> tuple[str, Keyboard | None]:
        state = status(spent, limit)
        days = days_left(self.clock().astimezone(VIETNAM).date())
        amounts = f"{format_vnd(spent)} / {format_vnd(limit)}"
        if state.reached < 100:
            text = f"{category}: đã chi {amounts} ({state.percent}%). "
            text += f"Còn {format_vnd(state.left)} cho {days} ngày"
            daily = per_day(state.left, days)
            text += f", khoảng {format_vnd(daily)}/ngày." if daily else "."
            return text, None
        if state.left == 0:
            text = f"{category}: đã dùng hết ngân sách ({amounts}), còn {days} ngày."
        else:
            text = f"{category}: đã vượt {format_vnd(-state.left)} ({amounts}), còn {days} ngày."
        ref = self.categories.ref(category)
        keyboard = None if ref is None else [[Button("Tăng ngân sách", f"bud:{ref}")]]
        return text, keyboard

    # --- helpers ----------------------------------------------------------------------------
    def _send(self, text: str, keyboard: Keyboard | None = None) -> None:
        self.outbox.send(text, keyboard)

    def _month(self) -> str:
        return month_of(self.clock())

    def _category_keyboard(self) -> Keyboard:
        return self.categories.keyboard("bud:")


def spending_by_category(conn: sqlite3.Connection, user_id: int, month: str) -> dict[str, int]:
    """The one Chi tiêu query (for /chi, /ngansach, alerts, the summary and the web page): per
    category in a budget month: money out of kind spending, minus Hoàn tiền
    into that category; Chuyển nội bộ never counts. Every source, Nhập tay included."""
    totals, _ = _spending(conn, user_id, lambda moment: month_of(moment) == month)
    return totals


def spending_between(
    conn: sqlite3.Connection, user_id: int, first: date, last: date
) -> tuple[dict[str, int], int]:
    """The same Chi tiêu per category for Vietnam days ``first`` to ``last`` (both included),
    with the number of spending entries (refunds not counted)."""
    return _spending(
        conn, user_id, lambda moment: first <= moment.astimezone(VIETNAM).date() <= last
    )


@dataclass(frozen=True)
class SpendingItem:
    """One transaction's effect on Chi tiêu: a spending entry adds, a Hoàn tiền subtracts."""

    id: int
    occurred_at: datetime
    category: str
    amount: int  # negative for a refund
    is_entry: bool  # a spending entry (counts in "N khoản"); False for a refund


def spending_items(conn: sqlite3.Connection, user_id: int) -> list[SpendingItem]:
    """Every row that counts towards Chi tiêu: money out of kind spending, minus Hoàn tiền into
    its category; Chuyển nội bộ never counts; rows with no category yet are left out."""
    rows = conn.execute(
        """SELECT id, kind, category, refund_category, amount_vnd, occurred_at FROM transactions
           WHERE user_id = ? AND ((kind = 'spending' AND direction = 'out') OR kind = 'refund')""",
        (user_id,),
    ).fetchall()
    items = []
    for r in rows:
        refund = r["kind"] == "refund"
        name = r["refund_category"] if refund else r["category"]
        if not name:
            continue
        amount = int(r["amount_vnd"])
        items.append(
            SpendingItem(
                int(r["id"]),
                datetime.fromisoformat(r["occurred_at"]),
                str(name),
                -amount if refund else amount,
                not refund,
            )
        )
    return items


def _spending(
    conn: sqlite3.Connection, user_id: int, keep: Callable[[datetime], bool]
) -> tuple[dict[str, int], int]:
    totals: dict[str, int] = {}
    count = 0
    for item in spending_items(conn, user_id):
        if keep(item.occurred_at):
            totals[item.category] = totals.get(item.category, 0) + item.amount
            count += item.is_entry
    return totals, count


def budget_limits(conn: sqlite3.Connection, user_id: int, month: str) -> dict[str, int]:
    """Each category's budget for ``month``: its latest row at or before it (0 = none)."""
    rows = conn.execute(
        """SELECT category, limit_vnd FROM budgets b
           WHERE user_id = ? AND month = (
               SELECT MAX(month) FROM budgets
               WHERE user_id = b.user_id AND category = b.category AND month <= ?)""",
        (user_id, month),
    ).fetchall()
    return {str(r["category"]): int(r["limit_vnd"]) for r in rows if r["limit_vnd"] > 0}


def _alerted(
    conn: sqlite3.Connection, user_id: int, category: str, month: str, threshold: int
) -> bool:
    row = conn.execute(
        """SELECT 1 FROM budget_alerts
           WHERE user_id = ? AND category = ? AND month = ? AND threshold = ?""",
        (user_id, category, month, threshold),
    ).fetchone()
    return row is not None


def _mark(conn: sqlite3.Connection, user_id: int, category: str, month: str, *, up_to: int) -> None:
    """Thresholds up to ``up_to`` count as alerted for the month (a jump to 100% skips 80%)."""
    for threshold in THRESHOLDS:
        if threshold <= up_to:
            conn.execute(
                "INSERT OR IGNORE INTO budget_alerts VALUES (?, ?, ?, ?)",
                (user_id, category, month, threshold),
            )
