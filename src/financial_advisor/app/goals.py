"""F6: Mục tiêu, inside the Hũ Tiết kiệm dài hạn, for the web page Hũ and /muctieu.

``goal_moves`` is the only record of what a goal holds: the parts it got when money entered the
jar (``share``), what Son moved himself, and the transactions it pays for (``pay``). Chưa
gán is never stored: it is what the jar holds beyond the goals, so a correction of the jar lands
there by itself.
"""

import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

from financial_advisor.app.budgets import spending_by_category
from financial_advisor.app.categories import Categories
from financial_advisor.app.jars import NOT_THE_BANK, Jars, JarView
from financial_advisor.db import Database
from financial_advisor.domain.budgets import month_label, month_of, previous_month
from financial_advisor.domain.goals import Goal, Move, outlook, per_month, share
from financial_advisor.domain.jars import JAR_LABELS, Jar
from financial_advisor.domain.ledger import VIETNAM, Kind
from financial_advisor.domain.money import format_balance, format_vnd
from financial_advisor.domain.text import name_key

MAX_GOALS = 5
NAME_LIMIT = 40
EMERGENCY = "Quỹ khẩn cấp"
EMERGENCY_MONTHS = 3  # of Thiết yếu spending, averaged over up to as many complete months
FREE = "Chưa gán"
FREE_ID = 0  # in the place of a goal's id: Chưa gán

FULL_TEXT = f"Tối đa {MAX_GOALS} mục tiêu cùng lúc. Kết thúc bớt một mục tiêu trước nhé."
MOVED_SINCE_TEXT = "Số tiền vừa thay đổi. Xem lại rồi chuyển giúp mình nhé."
NO_DATA_TEXT = "chưa có tháng nào đủ dữ liệu từ ngân hàng để tính chi tiêu Thiết yếu"


@dataclass(frozen=True)
class Wrong:
    """Nothing changed: why, and the field of the form to fix."""

    text: str
    field: Literal["name", "due", "from", "to", "amount", ""] = ""


@dataclass(frozen=True)
class Settled:
    """An answer that took effect, and what it brought the Mục tiêu."""

    line: str
    goals: str  # "": nothing

    @property
    def text(self) -> str:
        return f"{self.line}\n{self.goals}" if self.goals else self.line


@dataclass(frozen=True)
class GoalLine:
    id: int
    name: str
    target: int
    due: date | None
    held: int
    percent: int  # 0 to 100, rounded down
    status: str  # whether it will be ready in time; "" for a goal without a date
    tone: Literal["good", "warn", "muted"]

    @property
    def missing(self) -> int:
        return max(0, self.target - self.held)


@dataclass(frozen=True)
class Emergency:
    """The Quỹ khẩn cấp on offer."""

    spent: int  # Chi tiêu in the Danh mục of Thiết yếu in those months; 0: nothing to propose
    months: list[str]  # the complete months it rests on, the oldest first

    @property
    def average(self) -> int:
        return self.spent // max(1, len(self.months))

    @property
    def target(self) -> int:
        return self.spent * EMERGENCY_MONTHS // max(1, len(self.months))

    @property
    def basis(self) -> str:
        """What the target rests on, or why there is none."""
        if not self.months:
            return NO_DATA_TEXT
        named = ", ".join(month_label(m) for m in self.months)
        if not self.spent:
            return f"không thấy chi tiêu Thiết yếu trong tháng {named}"
        return (
            f"{EMERGENCY_MONTHS} tháng chi tiêu Thiết yếu, trung bình "
            f"{format_vnd(self.average)} mỗi tháng, tính từ {len(self.months)} tháng đủ dữ liệu: "
            f"{named}"
        )


@dataclass(frozen=True)
class GoalView:
    jars: JarView
    goals: list[GoalLine]
    free: int  # Chưa gán; below zero after a correction
    emergency: Emergency | None  # None: he has one, or already five goals
    version: str  # changes whenever money is moved or shared: a form sent twice moves once

    @property
    def full(self) -> bool:
        return len(self.goals) >= MAX_GOALS


class Goals:
    def __init__(
        self,
        db: Database,
        clock: Callable[[], datetime],
        owner_id: Callable[[sqlite3.Connection], int],
        categories: Categories,
        jars: Jars,
    ) -> None:
        self.db = db
        self.clock = clock
        self.owner_id = owner_id
        self.categories = categories
        self.jars = jars

    # --- reading ------------------------------------------------------------------------------
    def view(self) -> GoalView | None:
        """The jars and the goals at one moment; None before the jars start."""
        with self.db.connect() as conn:
            conn.execute("BEGIN")
            jars = self.jars.view(conn)
            if jars is None:
                return None
            user_id = self.owner_id(conn)
            goals = _active(conn, user_id)
            emergency = None
            if len(goals) < MAX_GOALS and not _named(goals, EMERGENCY):
                emergency = self._emergency(conn, user_id)
            version = str(_last_move(conn, user_id))
        today = self._today()
        return GoalView(
            jars=jars,
            goals=[_line(g, today) for g in goals],
            free=_free(jars, goals),
            emergency=emergency,
            version=version,
        )

    def text(self) -> str:
        """/muctieu."""
        view = self.view()
        if view is None:
            return self.jars.how_to_start()
        jar = f"hũ {JAR_LABELS[Jar.LONG_TERM]}"
        held = format_balance(view.jars.left(Jar.LONG_TERM))
        if view.goals:
            lines = [f"Mục tiêu trong {jar} ({held}):"]
        else:
            lines = [f"Bạn chưa có mục tiêu nào. Thêm trên trang Hũ. Trong {jar} có {held}:"]
        for g in view.goals:
            due = f", cần trước {g.due:%d/%m/%Y}" if g.due else ""
            lines.append(
                f"• {g.name}: {format_vnd(g.held)} / {format_vnd(g.target)} ({g.percent}%){due}"
            )
            if g.status:
                lines.append(f"  {g.status}")
        lines.append(f"{FREE}: {format_balance(view.free)}")
        return "\n".join([*lines, f"\n{NOT_THE_BANK}"])

    def _emergency(self, conn: sqlite3.Connection, user_id: int) -> Emergency:
        """From up to three complete months just before this one. A month is complete when the
        bank's transactions reach back to before it; a Nhập tay says nothing about that."""
        first = conn.execute(
            """SELECT MIN(occurred_at) AS at FROM transactions
               WHERE user_id = ? AND source != 'manual'""",
            (user_id,),
        ).fetchone()["at"]
        if first is None:
            return Emergency(0, [])
        started = datetime.fromisoformat(first).astimezone(VIETNAM).date()
        months: list[str] = []
        month = month_of(self.clock())
        for _ in range(EMERGENCY_MONTHS):
            month = previous_month(month)
            if started < date.fromisoformat(f"{month}-01"):
                months.insert(0, month)
        essentials = {c.name for c in self.categories.all(conn) if c.jar is Jar.ESSENTIALS}
        spent = sum(
            amount
            for m in months
            for name, amount in spending_by_category(conn, user_id, m).items()
            if name in essentials
        )
        return Emergency(max(0, spent), months)

    def free(self, conn: sqlite3.Connection, user_id: int, jars: JarView) -> int:
        """Chưa gán, inside the caller's transaction."""
        return _free(jars, _active(conn, user_id))

    def active(self, conn: sqlite3.Connection, user_id: int) -> list[Goal]:
        """The goals not ended, in the order they were added."""
        return _active(conn, user_id)

    # --- paying for a transaction (Trả từ hũ khác) --------------------------------------------
    def payer(self, conn: sqlite3.Connection, tx_id: int) -> int | None:
        """The active goal that pays for this transaction."""
        row = conn.execute(
            """SELECT g.id FROM goal_moves m JOIN goals g ON g.id = m.goal_id
               WHERE m.pays_id = ? AND g.ended = 0""",
            (tx_id,),
        ).fetchone()
        return None if row is None else int(row["id"])

    def pay(self, conn: sqlite3.Connection, row: sqlite3.Row, goal_id: int | None) -> None:
        """Let this goal pay for the transaction (or get its Hoàn tiền), and no other; None: no
        goal does any more. The whole amount is stored: what a goal can pay depends on what it
        held then, which a correction can still change (``Goal.with_move``)."""
        conn.execute("DELETE FROM goal_moves WHERE pays_id = ?", (row["id"],))
        if goal_id is not None:
            amount = int(row["amount_vnd"])
            moves = {goal_id: amount if row["kind"] == Kind.REFUND.value else -amount}
            self._save_moves(conn, row["user_id"], moves, shared=False, pays_id=int(row["id"]))

    def pass_on_payment(self, conn: sqlite3.Connection, deleted: int, copy: int) -> None:
        """The same money under another transaction, which is now the one paid for."""
        conn.execute("UPDATE goal_moves SET pays_id = ? WHERE pays_id = ?", (copy, deleted))

    # --- money entering the jar ---------------------------------------------------------------
    def share_entered(
        self,
        conn: sqlite3.Connection,
        user_id: int,
        amount: int,
        tx_id: int | None = None,
        *,
        by_hand: bool = False,
    ) -> str:
        """Share what just entered Tiết kiệm dài hạn, inside the write transaction that put it
        there; the lines that tell Son, "" when he has no goal or nothing entered. ``tx_id``: the
        investment it is. One that was shared before, then corrected, only undoes the correction,
        which was taken from Chưa gán. ``by_hand``: moved from another jar, which says nothing of
        how fast money comes in."""
        goals = _active(conn, user_id)
        if not goals or amount <= 0:
            return ""
        before = conn.execute("SELECT 1 FROM goal_moves WHERE transaction_id = ?", (tx_id,))
        if before.fetchone() is not None:
            return ""
        today = self._today()
        parts = share(amount, goals, today)
        # A goal that got nothing has a row too: money came in, and none was left for it.
        self._save_moves(conn, user_id, parts, shared=not by_hand, tx_id=tx_id)
        named = [f"{g.name} {format_vnd(parts[g.id])}" for g in goals if parts[g.id]]
        if over := amount - sum(parts.values()):
            named.append(f"{FREE} {format_vnd(over)}")
        lines = [f"Vào mục tiêu: {', '.join(named)}."]
        for g in goals:
            line = _line(g.with_move(Move(today, parts[g.id], shared=not by_hand)), today)
            if line.tone == "warn" or (parts[g.id] and line.held >= line.target):
                lines.append(f"{g.name}: {line.status}")
        return "\n".join(lines)

    # --- Son's changes ------------------------------------------------------------------------
    def goal(self, goal_id: int) -> GoalLine | None:
        """An active goal."""
        with self.db.connect() as conn:
            goals = _active(conn, self.owner_id(conn))
        return next((_line(g, self._today()) for g in goals if g.id == goal_id), None)

    def save(self, goal_id: int | None, name: str, target: int, due: date | None) -> str | Wrong:
        """Add a goal (``goal_id`` None) or change an active one; the line that confirms it."""
        name = " ".join(name.split())
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user_id = self.owner_id(conn)
            goals = _active(conn, user_id)
            old = next((g for g in goals if g.id == goal_id), None)
            if goal_id is None and self.jars.since(conn, user_id) is None:
                return Wrong("Bắt đầu 6 hũ trước rồi thêm mục tiêu nhé.")
            if goal_id is not None and old is None:
                return Wrong("Mục tiêu này đã kết thúc.")
            if not name_key(name) or len(name) > NAME_LIMIT:
                return Wrong(f"Tên cần từ 1 đến {NAME_LIMIT} ký tự.", "name")
            if name_key(name) == name_key(FREE):
                return Wrong(f"{FREE} là phần chưa thuộc mục tiêu nào. Chọn tên khác nhé.", "name")
            if twin := _named([g for g in goals if g is not old], name):
                return Wrong(f"Đã có mục tiêu {twin.name}.", "name")
            if due is not None and due < self._today() and (old is None or due != old.due):
                return Wrong("Chọn một ngày từ hôm nay trở đi.", "due")
            values = (name, target, None if due is None else due.isoformat())
            if old is not None:
                if (target, due) != (old.target, old.due):  # its pace was for the old ones
                    conn.execute(
                        "UPDATE goals SET changed_after = ? WHERE id = ?",
                        (_last_move(conn, user_id), old.id),
                    )
                conn.execute(
                    "UPDATE goals SET name = ?, target_vnd = ?, due_date = ? WHERE id = ?",
                    (*values, old.id),
                )
                return f"Đã lưu mục tiêu {name}."
            if len(goals) >= MAX_GOALS:
                return Wrong(FULL_TEXT)
            conn.execute(
                "INSERT INTO goals (user_id, name, target_vnd, due_date) VALUES (?, ?, ?, ?)",
                (user_id, *values),
            )
            return f"Đã thêm mục tiêu {name}."

    def end(self, goal_id: int) -> str | None:
        """Its money is Chưa gán again; None when it has ended already."""
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user_id = self.owner_id(conn)
            goal = next((g for g in _active(conn, user_id) if g.id == goal_id), None)
            if goal is None:
                return None
            self._save_moves(conn, user_id, {goal.id: -goal.held}, shared=False)
            conn.execute("UPDATE goals SET ended = 1 WHERE id = ?", (goal.id,))
        text = f"Đã kết thúc mục tiêu {goal.name}."
        return text + (f" {format_vnd(goal.held)} về {FREE}." if goal.held else "")

    def move(self, version: str, source: int, to: int, amount: int) -> str | Wrong | None:
        """Move money between two goals, or a goal and Chưa gán (``FREE_ID``). None when money
        moved since ``version``, the ``GoalView.version`` he saw: sent twice, it moves once."""
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user_id = self.owner_id(conn)
            jars = self.jars.view(conn)
            if jars is None or version != str(_last_move(conn, user_id)):
                return None
            goals = {g.id: g for g in _active(conn, user_id)}
            held = {FREE_ID: _free(jars, goals.values()), **{g.id: g.held for g in goals.values()}}
            names = {FREE_ID: FREE, **{g.id: g.name for g in goals.values()}}
            if source not in held:
                return Wrong("Chọn nơi lấy tiền.", "from")
            if to not in held or to == source:
                return Wrong("Chọn nơi nhận khác nơi lấy tiền.", "to")
            if amount <= 0:
                return Wrong("Số tiền phải lớn hơn 0.", "amount")
            if amount > held[source]:
                left = format_balance(held[source])
                return Wrong(f"{names[source]} chỉ có {left}.", "amount")
            moves = {source: -amount, to: amount}
            moves.pop(FREE_ID, None)
            self._save_moves(conn, user_id, moves, shared=False)
        return f"Đã chuyển {format_vnd(amount)} từ {names[source]} sang {names[to]}."

    def _save_moves(
        self,
        conn: sqlite3.Connection,
        user_id: int,
        moves: dict[int, int],
        *,
        shared: bool,
        tx_id: int | None = None,
        pays_id: int | None = None,
    ) -> None:
        conn.executemany(
            """INSERT INTO goal_moves (user_id, goal_id, moved_at, amount_vnd, shared,
                   transaction_id, pays_id)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [
                (user_id, goal_id, self.clock().isoformat(), amount, int(shared), tx_id, pays_id)
                for goal_id, amount in moves.items()
            ],
        )

    def _today(self) -> date:
        return self.clock().astimezone(VIETNAM).date()


def _active(conn: sqlite3.Connection, user_id: int) -> list[Goal]:
    """The goals not ended, in the order they were added."""
    goals = {
        int(r["id"]): Goal(
            int(r["id"]),
            str(r["name"]),
            int(r["target_vnd"]),
            date.fromisoformat(r["due_date"]) if r["due_date"] else None,
        )
        for r in conn.execute(
            "SELECT * FROM goals WHERE user_id = ? AND ended = 0 ORDER BY id", (user_id,)
        )
    }
    for r in conn.execute(
        """SELECT m.*, m.shared AND m.id > g.changed_after AS shows_pace
           FROM goal_moves m JOIN goals g ON g.id = m.goal_id
           WHERE g.user_id = ? AND g.ended = 0 ORDER BY m.id""",
        (user_id,),
    ):
        day = datetime.fromisoformat(r["moved_at"]).astimezone(VIETNAM).date()
        paid = r["pays_id"] is not None
        move = Move(day, int(r["amount_vnd"]), bool(r["shows_pace"]), paid)
        goals[int(r["goal_id"])] = goals[int(r["goal_id"])].with_move(move)
    return list(goals.values())


def _free(jars: JarView, goals: Iterable[Goal]) -> int:
    """Chưa gán."""
    return jars.left(Jar.LONG_TERM) - sum(g.held for g in goals)


def _last_move(conn: sqlite3.Connection, user_id: int) -> int:
    row = conn.execute("SELECT MAX(id) FROM goal_moves WHERE user_id = ?", (user_id,)).fetchone()
    return int(row[0] or 0)


def _named(goals: list[Goal], name: str) -> Goal | None:
    return next((g for g in goals if name_key(g.name) == name_key(name)), None)


def _line(goal: Goal, today: date) -> GoalLine:
    status, tone = _status(goal, today)
    percent = min(100, goal.held * 100 // goal.target)
    return GoalLine(goal.id, goal.name, goal.target, goal.due, goal.held, percent, status, tone)


def _status(goal: Goal, today: date) -> tuple[str, Literal["good", "warn", "muted"]]:
    """Whether it will be ready in time, in one line for every screen and message."""
    if not goal.missing:
        return "Đã đủ tiền.", "good"
    if goal.due is None:
        return "", "muted"
    passed = goal.due < today
    seen = outlook(goal, today)
    if not seen.known:
        if passed:
            return "Đã quá ngày cần.", "warn"
        return f"Cần {format_vnd(per_month(goal, today))} mỗi tháng để kịp ngày.", "muted"
    if seen.ready is not None and seen.ready <= goal.due:
        return "Đang kịp ngày cần.", "good"
    late = "Đã quá ngày cần" if passed else "Sẽ không kịp ngày cần"
    if seen.ready is None:
        return f"{late}: tiền vào mục tiêu này chưa đủ để đoán tháng nào xong.", "warn"
    month = month_label(f"{seen.ready:%Y-%m}")
    return f"{late}: với mức hiện tại, dự kiến đủ vào tháng {month}.", "warn"
