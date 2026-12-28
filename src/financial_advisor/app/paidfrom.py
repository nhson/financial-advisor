"""F6: Trả từ hũ khác. Son chooses, on the page of a transaction, which Hũ or Mục tiêu pays for a
Chi tiêu, or gets a Hoàn tiền back, in place of the Hũ its Danh mục uses. Nothing else changes.

Only the choice is stored: the jar on the transaction (``paid_jar``), which ``app.jars`` counts
with, and the Mục tiêu inside Tiết kiệm dài hạn with the goals (``Goals.pay``).
"""

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from financial_advisor.app.categories import Categories, Category
from financial_advisor.app.goals import FREE, Goals, Wrong
from financial_advisor.app.jars import Jars
from financial_advisor.db import Database
from financial_advisor.domain.jars import JAR_LABELS, Jar
from financial_advisor.domain.ledger import Kind
from financial_advisor.domain.money import format_vnd

BY_CATEGORY = ""  # in the place of a jar: the one of the Danh mục, so no choice of his own
GONE_TEXT = "Không chọn được hũ cho giao dịch này nữa."


@dataclass(frozen=True)
class Source:
    """A jar or a Mục tiêu that can pay."""

    key: str
    name: str
    held: int


@dataclass(frozen=True)
class Sources:
    refund: bool
    own: str  # the jar of its Danh mục
    jars: list[Source]
    goals: list[Source]
    chosen: str  # the key of one of them, or BY_CATEGORY


class PaidFrom:
    def __init__(self, db: Database, categories: Categories, jars: Jars, goals: Goals) -> None:
        self.db = db
        self.categories = categories
        self.jars = jars
        self.goals = goals

    def sources(self, tx_id: int) -> Sources | None:
        """What can pay for this transaction and what does now; None when Son has no choice: it
        is no Chi tiêu or Hoàn tiền, it is an investment, or the jars do not count it."""
        with self.db.connect() as conn:
            conn.execute("BEGIN")
            row = _row(conn, tx_id)
            category = None if row is None else self._category(conn, row)
            view = self.jars.view(conn)
            if row is None or category is None or view is None:
                return None
            free = self.goals.free(conn, row["user_id"], view)
            goals = self.goals.active(conn, row["user_id"])
            chosen = self._chosen(conn, row)
        return Sources(
            refund=row["kind"] == Kind.REFUND.value,
            own=JAR_LABELS[category.jar],
            jars=[
                Source(line.jar.value, f"{line.label} · {FREE}", free)
                if line.jar is Jar.LONG_TERM
                else Source(line.jar.value, line.label, line.left)
                for line in view.jars
                if line.jar is not category.jar or line.jar.value == chosen
            ],
            goals=[Source(_goal_key(g.id), g.name, g.held) for g in goals],
            chosen=chosen,
        )

    def choose(self, tx_id: int, key: str) -> str | Wrong | None:
        """The line that confirms it; None when it is so already."""
        with self.categories.steady, self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = _row(conn, tx_id)
            category = None if row is None else self._category(conn, row)
            if row is None or category is None:
                return Wrong(GONE_TEXT)
            goals = {_goal_key(g.id): g for g in self.goals.active(conn, row["user_id"])}
            goal = goals.get(key)
            if goal is None and key not in (BY_CATEGORY, *(jar.value for jar in Jar)):
                return Wrong("Chọn một hũ hoặc mục tiêu trong danh sách.")
            if key == self._chosen(conn, row):
                return None
            jar = Jar.LONG_TERM.value if goal else key or None
            conn.execute("UPDATE transactions SET paid_jar = ? WHERE id = ?", (jar, tx_id))
            self.goals.pay(conn, row, goal.id if goal else None)
        refund, amount = row["kind"] == Kind.REFUND.value, int(row["amount_vnd"])
        line = f"Đã hoàn {format_vnd(amount)} về" if refund else f"Đã trả {format_vnd(amount)} từ"
        if goal is not None:
            line += f" mục tiêu {goal.name}."
            if not refund and (short := amount - goal.held) > 0:
                line += (
                    f" {goal.name} chỉ có {format_vnd(goal.held)}, còn {format_vnd(short)} lấy từ "
                    f"{FREE}."
                )
            return line
        if key == BY_CATEGORY:
            return f"{line} hũ {JAR_LABELS[category.jar]}, theo danh mục {category.name}."
        return f"{line} hũ {JAR_LABELS[Jar(key)]}."

    # --- inside the transaction that changes something else -----------------------------------
    def recheck(self, conn: sqlite3.Connection, tx_id: int) -> None:
        """After its kind or Danh mục changed: the choice goes when there is none any more."""
        row = _row(conn, tx_id)
        if row is not None and row["paid_jar"] and self._category(conn, row) is None:
            conn.execute("UPDATE transactions SET paid_jar = NULL WHERE id = ?", (tx_id,))
            self.goals.pay(conn, row, None)

    def pass_on(self, conn: sqlite3.Connection, deleted: int, copy: int) -> None:
        """A Nhập tay gives way to the bank's copy of the same money, and so does its choice,
        unless Son made one for the copy itself."""
        old, new = _row(conn, deleted), _row(conn, copy)
        if old is None or new is None or not old["paid_jar"] or new["paid_jar"]:
            return
        if old["kind"] == new["kind"] and self._category(conn, new) is not None:
            conn.execute(
                "UPDATE transactions SET paid_jar = ? WHERE id = ?", (old["paid_jar"], copy)
            )
            self.goals.pass_on_payment(conn, deleted, copy)

    def _chosen(self, conn: sqlite3.Connection, row: sqlite3.Row) -> str:
        """The key of what Son chose. A goal that has ended leaves it with Tiết kiệm dài hạn."""
        goal_id = self.goals.payer(conn, int(row["id"]))
        return row["paid_jar"] or BY_CATEGORY if goal_id is None else _goal_key(goal_id)

    def _category(self, conn: sqlite3.Connection, row: sqlite3.Row) -> Category | None:
        """The Danh mục whose jar pays unless Son chooses another; None: he has no choice."""
        spending = row["kind"] == Kind.SPENDING.value and row["direction"] == "out"
        if not spending and row["kind"] != Kind.REFUND.value:
            return None
        name = row["category"] if spending else row["refund_category"]
        since = self.jars.since(conn, row["user_id"])
        if since is None or datetime.fromisoformat(row["occurred_at"]) < since:
            return None
        found = next((c for c in self.categories.all(conn) if c.name == name), None)
        return None if found is None or found.invests else found


def _goal_key(goal_id: int) -> str:
    return f"goal:{goal_id}"


def _row(conn: sqlite3.Connection, tx_id: int) -> sqlite3.Row | None:
    row: sqlite3.Row | None = conn.execute(
        "SELECT * FROM transactions WHERE id = ?", (tx_id,)
    ).fetchone()
    return row
