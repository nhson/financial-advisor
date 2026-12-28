"""F6: the payday message, and Son's answers about what is Chưa chuyển.

One Gợi ý per Lương (ADR 0001) with three buttons; the page Hũ offers the same three choices.
Every answer goes through ``_settle``, so an answer in one place settles the other. Everything
here holds ``categories.steady``: no two answers, and no message half sent.
"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum, auto

from financial_advisor.app.budgets import WAIT_WINDOW, Outbox, wait_for
from financial_advisor.app.categories import Categories
from financial_advisor.app.goals import Goals, Settled
from financial_advisor.app.jars import Jars, percents_at, saving_amounts
from financial_advisor.app.suggestions import save_and_send
from financial_advisor.db import Database
from financial_advisor.domain.budgets import month_of, read_amount
from financial_advisor.domain.jars import JAR_LABELS, SAVING_JARS, Jar, share_moved, split
from financial_advisor.domain.ledger import VIETNAM, Kind
from financial_advisor.domain.money import format_vnd
from financial_advisor.domain.summary import STEP_PREFIX
from financial_advisor.ports import Button, Keyboard

SOURCE = "payday"  # suggestions.source
WAIT = "payday:"  # + id: pending_actions.action while the amount really moved is awaited
MAX_AGE = timedelta(days=7)

ASK_TEXT = "Bạn đã chuyển bao nhiêu? Gõ số tiền, ví dụ 3tr. Gõ 0 nếu chưa chuyển gì."
CHANGED_TEXT = "Số Chưa chuyển vừa thay đổi. Xem lại rồi chọn giúp mình nhé."
SETTLED_TEXT = "Lần này đã được trả lời rồi nên mình không đổi gì."
REPLACED_NOTE = "Đã gộp vào tin lương mới."
NOTHING_LEFT_NOTE = "Không còn gì cần chuyển."


class NotTaken(Enum):
    """Why an answer changed nothing."""

    SETTLED = auto()  # answered already, or replaced by a newer message
    CHANGED = auto()  # less is Chưa chuyển than Son was shown


@dataclass(frozen=True)
class Message:
    """The payday message that can still be answered."""

    id: int
    asked: dict[Jar, int]
    telegram_id: int
    text: str
    suggestion_id: int


class Payday:
    def __init__(
        self,
        db: Database,
        outbox: Outbox,
        clock: Callable[[], datetime],
        owner_id: Callable[[sqlite3.Connection], int],
        categories: Categories,
        jars: Jars,
        goals: Goals,
        edit: Callable[[int, str, Keyboard | None], None],
    ) -> None:
        self.db = db
        self.outbox = outbox
        self.clock = clock
        self.owner_id = owner_id
        self.categories = categories
        self.jars = jars
        self.goals = goals
        self.edit = edit  # quietly: an answer stands whatever Telegram says

    # --- the message --------------------------------------------------------------------------
    def tick(self) -> None:
        """About once a minute: one message for each new Lương, however it became one. A failed
        send raises and is tried again the next minute."""
        with self.categories.steady:
            for tx_id, amount, occurred_at in self._untold():
                self._tell(tx_id, amount, occurred_at)

    def _untold(self) -> list[tuple[int, int, datetime]]:
        """Lương since the start, at most 7 days old, that Son has not had the message for.
        Its own transaction message goes first."""
        with self.db.connect() as conn:
            user_id = self.owner_id(conn)
            since = self.jars.since(conn, user_id)
            if since is None:
                return []
            rows = conn.execute(
                """SELECT id, amount_vnd, occurred_at FROM transactions
                   WHERE user_id = ? AND kind = ? AND payday_told = 0 AND notified = 1
                       AND source != 'backfill'""",
                (user_id, Kind.SALARY.value),
            ).fetchall()
        first = max(since, self.clock() - MAX_AGE)
        found = [
            (int(r["id"]), int(r["amount_vnd"]), datetime.fromisoformat(r["occurred_at"]))
            for r in rows
        ]
        return sorted((f for f in found if f[2] >= first), key=lambda f: (f[2], f[0]))

    def _tell(self, tx_id: int, amount: int, occurred_at: datetime) -> None:
        now = self.clock()
        with self.db.connect() as conn:
            user_id = self.owner_id(conn)
            reading = self.jars.read(conn, user_id)
            assert reading is not None
            asked = reading.balances.waiting
            shares = split(amount, percents_at(conn, user_id, occurred_at))
            payday_id = int(
                conn.execute(
                    """INSERT INTO paydays (user_id, long_term_vnd, freedom_vnd)
                       VALUES (?, ?, ?)""",
                    (user_id, asked[Jar.LONG_TERM], asked[Jar.FREEDOM]),
                ).lastrowid
                or 0
            )
        total = sum(asked.values())
        try:
            suggestion_id = save_and_send(
                self.db,
                self.outbox.messenger,
                user_id=user_id,
                chat_id=self.outbox.chat_id,
                source=SOURCE,
                text=self.outbox.with_prefix(_message_text(amount, occurred_at, shares, asked)),
                month=month_of(now),
                now=now,
                keyboard=_keyboard(payday_id) if total else None,
                silent=self.outbox.quiet_now(),
            )
        except Exception:
            with self.db.connect() as conn:
                conn.execute("DELETE FROM paydays WHERE id = ?", (payday_id,))
            raise
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            older = _open_message(conn, user_id)
            conn.execute("UPDATE transactions SET payday_told = 1 WHERE id = ?", (tx_id,))
            conn.execute("UPDATE paydays SET open = 0 WHERE user_id = ?", (user_id,))
            conn.execute(
                "UPDATE paydays SET open = ?, suggestion_id = ? WHERE id = ?",
                (int(total > 0), suggestion_id, payday_id),
            )
        if older is not None:
            self._close(older, REPLACED_NOTE)

    # --- answers on Telegram ------------------------------------------------------------------
    def on_button(self, action: str, rest: str) -> bool:
        """Handle a button of the message; False if it is not one."""
        if action != "pay":
            return False
        choice, _, number = rest.partition(":")
        payday_id = int(number) if number.isdecimal() else 0
        with self.categories.steady:
            message = self._open()
            if message is None or message.id != payday_id:
                return True  # each set of buttons works once
            if choice == "other":
                with self.db.connect() as conn:
                    until = self.clock() + WAIT_WINDOW
                    wait_for(conn, self.owner_id(conn), f"{WAIT}{payday_id}", until)
                self.outbox.send(ASK_TEXT)
            elif choice in ("done", "skip"):
                moved = sum(message.asked.values()) if choice == "done" else 0
                self._settle(message.asked, moved)
        return True

    def answer_wait(self, waiting: str, text: str) -> bool:
        """Son typed after Số khác: a bare amount is what he moved. Else False, and the text is
        handled as usual."""
        if not waiting.startswith(WAIT):
            return False
        moved = read_amount(text)
        if moved is None:
            return False
        with self.categories.steady:
            message = self._open()
            if message is None or str(message.id) != waiting.removeprefix(WAIT):
                done: Settled | NotTaken = NotTaken.SETTLED
            else:
                done = self._settle(message.asked, moved)
        self.outbox.send(refusal(done) if isinstance(done, NotTaken) else done.text)
        return True

    # --- answers on the web -------------------------------------------------------------------
    def answer_on_web(self, version: str, asked: dict[Jar, int], moved: int) -> Settled | NotTaken:
        """The page's answer about the amounts it showed. ``version`` is ``JarView.version``
        from then: an answer or a payday message since makes the page out of date."""
        if not any(asked.values()):
            return NotTaken.CHANGED
        with self.categories.steady:
            return self._settle(asked, moved, version)

    # --- one way to settle --------------------------------------------------------------------
    def _settle(
        self, asked: dict[Jar, int], moved: int, version: str | None = None
    ) -> Settled | NotTaken:
        """Save the answer and close the message; what confirms it. When less is Chưa
        chuyển than ``asked`` (an investment arrived, an income was corrected) nothing is saved:
        the money could count twice, so Son is shown the new amounts first."""
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user_id = self.owner_id(conn)
            message = _open_message(conn, user_id)
            reading = self.jars.read(conn, user_id)
            if reading is None or (version is not None and version != reading.version):
                return NotTaken.CHANGED
            now_waiting = reading.balances.waiting
            changed = any(now_waiting[jar] < amount for jar, amount in asked.items())
            if changed and message is not None:
                shown = _with_step(message.text, now_waiting)
                conn.execute(  # the web shows the same next step as Telegram
                    "UPDATE suggestions SET text = ? WHERE id = ?", (shown, message.suggestion_id)
                )
                conn.execute(
                    """UPDATE paydays SET long_term_vnd = ?, freedom_vnd = ?, open = ?
                       WHERE id = ?""",
                    (
                        now_waiting[Jar.LONG_TERM],
                        now_waiting[Jar.FREEDOM],
                        int(any(now_waiting.values())),
                        message.id,
                    ),
                )
            elif not changed:
                self.jars.save_answer(conn, user_id, reading, asked, moved)
                entered = share_moved(asked, moved)[Jar.LONG_TERM]
                shared = self.goals.share_entered(conn, user_id, entered)
                conn.execute("UPDATE paydays SET open = 0 WHERE user_id = ?", (user_id,))
        if changed:
            if message is not None:
                keyboard = _keyboard(message.id) if any(now_waiting.values()) else None
                self.edit(message.telegram_id, shown, keyboard)
            return NotTaken.CHANGED
        settled = Settled(_answer_text(asked, moved, now_waiting), shared)
        if message is not None:
            self._close(message, settled.text)
        return settled

    def _open(self) -> Message | None:
        with self.db.connect() as conn:
            return _open_message(conn, self.owner_id(conn))

    def _close(self, message: Message, note: str) -> None:
        self.edit(message.telegram_id, f"{message.text}\n\n{note}", None)


def refusal(why: NotTaken) -> str:
    return SETTLED_TEXT if why is NotTaken.SETTLED else CHANGED_TEXT


def _open_message(conn: sqlite3.Connection, user_id: int) -> Message | None:
    row = conn.execute(
        """SELECT p.id, p.long_term_vnd, p.freedom_vnd, p.suggestion_id,
                  s.telegram_message_id, s.text
           FROM paydays p JOIN suggestions s ON s.id = p.suggestion_id
           WHERE p.user_id = ? AND p.open = 1""",
        (user_id,),
    ).fetchone()
    if row is None:
        return None
    return Message(
        id=int(row["id"]),
        asked=saving_amounts(row),
        telegram_id=int(row["telegram_message_id"]),
        text=str(row["text"]),
        suggestion_id=int(row["suggestion_id"]),
    )


def _keyboard(payday_id: int) -> Keyboard:
    return [
        [Button("Đã chuyển", f"pay:done:{payday_id}"), Button("Số khác", f"pay:other:{payday_id}")],
        [Button("Bỏ qua lần này", f"pay:skip:{payday_id}")],
    ]


def _per_jar(amounts: dict[Jar, int]) -> str:
    """'(Tiết kiệm dài hạn 2.000.000đ, Tự do tài chính 2.000.000đ)'"""
    parts = [f"{JAR_LABELS[jar]} {format_vnd(amount)}" for jar, amount in amounts.items() if amount]
    return f"({', '.join(parts)})"


def _message_text(
    amount: int, occurred_at: datetime, shares: dict[Jar, int], asked: dict[Jar, int]
) -> str:
    day = occurred_at.astimezone(VIETNAM).date()
    lines = [f"Lương {format_vnd(amount)} ngày {day:%d/%m} được chia vào 6 hũ:"]
    lines += [f"• {JAR_LABELS[jar]}: {format_vnd(share)}" for jar, share in shares.items()]
    total = sum(asked.values())
    if not total:
        return "\n".join([*lines, "Phần để dành đã đủ, không cần chuyển thêm."])
    earlier = total - sum(shares[jar] for jar in SAVING_JARS)
    more = f", gồm cả {format_vnd(earlier)} chưa chuyển từ trước" if earlier > 0 else ""
    step = f"{STEP_PREFIX} chuyển {format_vnd(total)} để dành {_per_jar(asked)}{more}."
    return "\n".join([*lines, step])


def _with_step(text: str, asked: dict[Jar, int]) -> str:
    """The message with its next step rewritten: less is Chưa chuyển than it said."""
    step = NOTHING_LEFT_NOTE
    if total := sum(asked.values()):
        step = (
            f"{STEP_PREFIX} số vừa thay đổi, giờ cần chuyển {format_vnd(total)} {_per_jar(asked)}."
        )
    return "\n".join(step if ln.startswith(STEP_PREFIX) else ln for ln in text.splitlines())


def _answer_text(asked: dict[Jar, int], moved: int, waiting: dict[Jar, int]) -> str:
    """``waiting``: what was Chưa chuyển just before the answer, at least what was asked."""
    total = sum(asked.values())
    if not moved:
        return f"Đã bỏ qua lần này: {format_vnd(total)} về hũ Thiết yếu."
    shares = share_moved(asked, moved)
    text = f"Đã ghi để dành {format_vnd(moved)} {_per_jar(shares)}."
    if moved < total:
        text += f" {format_vnd(total - moved)} còn lại về hũ Thiết yếu."
    elif extra := sum(max(0, amount - waiting[jar]) for jar, amount in shares.items()):
        text += f" {format_vnd(extra)} nhiều hơn lấy từ hũ Thiết yếu."
    return text
