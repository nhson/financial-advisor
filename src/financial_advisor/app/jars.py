"""F6: Hũ. When the jars started, and what is in them now, for the web page and /hu.

Only the start is stored; the balances are worked out from the transactions each time they are
shown (ADR 0005, ``domain.jars``), so a corrected transaction needs nothing done here.
"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum, auto

from financial_advisor.app.budgets import spending_items
from financial_advisor.app.categories import Categories
from financial_advisor.app.webread import income_items
from financial_advisor.db import Database
from financial_advisor.domain.jars import (
    INVESTING,
    JAR_LABELS,
    PERCENTS,
    SAVING_JARS,
    Balances,
    Event,
    Income,
    Jar,
    Openings,
    PutIn,
    Spent,
    balances,
    jar_of,
)
from financial_advisor.domain.ledger import VIETNAM, Kind
from financial_advisor.domain.money import format_balance, format_vnd

NO_SALARY = "Chưa có khoản nào được ghi là Lương."
NOT_THE_BANK = "Đây là số bot tính từ giao dịch, không phải tiền thật ở ngân hàng."


class Start(Enum):
    DONE = auto()
    ALREADY = auto()  # the first start stands
    SALARY_CHANGED = auto()  # no longer the latest Lương


@dataclass(frozen=True)
class Salary:
    id: int
    amount: int
    occurred_at: datetime

    @property
    def day(self) -> date:
        return self.occurred_at.astimezone(VIETNAM).date()


@dataclass(frozen=True)
class JarLine:
    label: str
    percent: int
    left: int
    saving: bool
    waiting: int  # Chưa chuyển; always 0 for a jar to spend from
    categories: list[str]  # the visible Danh mục that use it


@dataclass(frozen=True)
class JarView:
    since: date
    jars: list[JarLine]

    @property
    def waiting(self) -> int:
        return sum(jar.waiting for jar in self.jars)


class Jars:
    def __init__(
        self,
        db: Database,
        clock: Callable[[], datetime],
        owner_id: Callable[[sqlite3.Connection], int],
        categories: Categories,
    ) -> None:
        self.db = db
        self.clock = clock
        self.owner_id = owner_id
        self.categories = categories

    # --- starting -----------------------------------------------------------------------------
    def latest_salary(self) -> Salary | None:
        """The Lương the jars would start from."""
        with self.db.connect() as conn:
            return _latest_salary(conn, self.owner_id(conn))

    def start(self, salary_id: int, openings: Openings) -> Start:
        """Start from the Lương Son was shown; nothing changes unless it is ``DONE``."""
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user_id = self.owner_id(conn)
            salary = _latest_salary(conn, user_id)
            if salary is None or salary.id != salary_id:
                return Start.SALARY_CHANGED
            done = conn.execute(
                """INSERT OR IGNORE INTO jar_starts
                       (user_id, started_at, long_term_vnd, freedom_vnd, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    user_id,
                    salary.occurred_at.isoformat(),
                    openings.long_term,
                    openings.freedom,
                    self.clock().isoformat(),
                ),
            )
            return Start.DONE if done.rowcount == 1 else Start.ALREADY

    # --- reading ------------------------------------------------------------------------------
    def view(self) -> JarView | None:
        """The six jars now; None before the start."""
        with self.db.connect() as conn:
            conn.execute("BEGIN")  # one moment: names and transactions change together in a rename
            user_id = self.owner_id(conn)
            row = conn.execute(
                "SELECT started_at, long_term_vnd, freedom_vnd FROM jar_starts WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if row is None:
                return None
            since = datetime.fromisoformat(row["started_at"])
            categories = self.categories.all(conn)
            starters = {c.name: c.starter for c in categories}
            events = _events(conn, user_id, since, starters)
        state = balances(Openings(row["long_term_vnd"], row["freedom_vnd"]), events)
        names: dict[Jar, list[str]] = {jar: [] for jar in Jar}
        for c in categories:
            if not c.hidden:
                names[jar_of(c.starter)].append(c.name)
        return JarView(since.astimezone(VIETNAM).date(), _lines(state, names))

    def text(self) -> str:
        """/hu."""
        view = self.view()
        if view is None:
            salary = self.latest_salary()
            if salary is None:
                return (
                    f"{NO_SALARY} Mở khoản lương gần nhất trong Giao dịch trên web, chọn Lương, "
                    "rồi bắt đầu chia tiền vào 6 hũ."
                )
            return (
                "Bạn chưa bắt đầu dùng 6 hũ. Mở trang Hũ trên web và bấm Bắt đầu để chia khoản "
                f"Lương {format_vnd(salary.amount)} ngày {salary.day:%d/%m/%Y}."
            )
        lines = [f"6 hũ của bạn, tính từ {view.since:%d/%m/%Y}:"]
        lines += [f"• {jar.label}: {format_balance(jar.left)}" for jar in view.jars]
        if view.waiting:
            parts = [f"{j.label} {format_vnd(j.waiting)}" for j in view.jars if j.waiting]
            lines.append(f"\nChưa chuyển: {format_vnd(view.waiting)} ({', '.join(parts)}).")
        return "\n".join([*lines, f"\n{NOT_THE_BANK}"])


def _lines(state: Balances, names: dict[Jar, list[str]]) -> list[JarLine]:
    return [
        JarLine(
            label=JAR_LABELS[jar],
            percent=PERCENTS[jar],
            left=state.left[jar],
            saving=jar in SAVING_JARS,
            waiting=state.waiting.get(jar, 0),
            categories=names[jar],
        )
        for jar in Jar
    ]


def _events(
    conn: sqlite3.Connection, user_id: int, since: datetime, starters: dict[str, str | None]
) -> list[Event]:
    """What moved money in or out of the jars since the start, from the one Thu nhập and the one
    Chi tiêu query."""
    events: list[Event] = [
        Income(i.occurred_at, i.amount)
        for i in income_items(conn, user_id)
        if i.occurred_at >= since
    ]
    for item in spending_items(conn, user_id):
        if item.occurred_at >= since:
            starter = starters.get(item.category)
            kind = PutIn if starter == INVESTING else Spent
            events.append(kind(item.occurred_at, jar_of(starter), item.amount))
    return events


def _latest_salary(conn: sqlite3.Connection, user_id: int) -> Salary | None:
    found = [i for i in income_items(conn, user_id) if i.kind is Kind.SALARY]
    if not found:
        return None
    last = max(found, key=lambda i: (i.occurred_at, i.id))
    return Salary(last.id, last.amount, last.occurred_at)
