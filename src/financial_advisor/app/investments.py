"""F6: asking Son where an Đầu tư/Tiết kiệm transaction belongs, when only he knows.

That is when it may be money he already confirmed, or its memo names a savings book. Which ones
those are is worked out with the balances (``domain.jars``); here the question goes out, follows
what changes, and is answered, on Telegram or the page Hũ. It is not a Gợi ý. Everything holds
``categories.steady``, as the payday answers do.
"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from financial_advisor.app.budgets import Outbox
from financial_advisor.app.categories import Categories
from financial_advisor.app.goals import Goals
from financial_advisor.app.jars import HeldLine, Jars
from financial_advisor.db import Database
from financial_advisor.domain.jars import JAR_LABELS, Jar, Place
from financial_advisor.domain.money import format_vnd
from financial_advisor.ports import Button, Keyboard

PLACE_LABELS = {
    Place.ALREADY: "Đã tính khi xác nhận",
    Place.LONG_TERM: JAR_LABELS[Jar.LONG_TERM],
    Place.FREEDOM: JAR_LABELS[Jar.FREEDOM],
}
GONE_TEXT = "Khoản này không còn chờ trả lời."
BY_ITSELF_TEXT = f"Không cần trả lời nữa: đã tính vào hũ {JAR_LABELS[Jar.FREEDOM]}."


@dataclass(frozen=True)
class Question:
    """A question in Telegram that can still be answered."""

    id: int
    tx_id: int | None  # None: deleted since
    telegram_id: int
    text: str


class Investments:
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

    # --- the questions ------------------------------------------------------------------------
    def tick(self) -> None:
        """About once a minute: ask about each new held investment, bring the open questions up
        to date, and close those that need no answer any more. A failed send raises and is tried
        again the next minute."""
        with self.categories.steady:
            with self.db.connect() as conn:
                conn.execute("BEGIN")
                user_id = self.owner_id(conn)
                reading = self.jars.read(conn, user_id)
                questions = _open_questions(conn, user_id)
            held = {line.tx_id: line for line in reading.held} if reading else {}
            for question in questions:
                line = held.pop(question.tx_id, None) if question.tx_id is not None else None
                if line is None:
                    by_itself = reading is not None and question.tx_id in reading.by_itself
                    self._close(question, BY_ITSELF_TEXT if by_itself else GONE_TEXT)
                elif (text := self._text(line)) != question.text:
                    self._rewrite(question, text, line)
            for line in held.values():
                if line.ask:
                    self._ask(user_id, line)

    def _ask(self, user_id: int, line: HeldLine) -> None:
        text = self._text(line)
        with self.db.connect() as conn:
            question_id = int(
                conn.execute(
                    """INSERT INTO investment_questions (user_id, transaction_id, text)
                       VALUES (?, ?, ?)""",
                    (user_id, line.tx_id, text),
                ).lastrowid
                or 0
            )
        try:
            message_id = self.outbox.messenger.send_message(
                self.outbox.chat_id,
                text,
                _keyboard(question_id, line),
                silent=self.outbox.quiet_now(),
            )
        except Exception:
            with self.db.connect() as conn:
                conn.execute("DELETE FROM investment_questions WHERE id = ?", (question_id,))
            raise
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE investment_questions SET open = 1, telegram_message_id = ? WHERE id = ?",
                (message_id, question_id),
            )

    def _rewrite(self, question: Question, text: str, line: HeldLine) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE investment_questions SET text = ? WHERE id = ?", (text, question.id)
            )
        self.edit(question.telegram_id, text, _keyboard(question.id, line))

    def _close(self, question: Question, note: str) -> None:
        with self.db.connect() as conn:
            conn.execute("UPDATE investment_questions SET open = 0 WHERE id = ?", (question.id,))
        self.edit(question.telegram_id, f"{question.text}\n\n{note}", None)

    def _text(self, line: HeldLine) -> str:
        what = f"Đầu tư/Tiết kiệm {format_vnd(line.amount)} ngày {line.day:%d/%m}"
        if line.memo:
            what += f": {line.memo}"
        ask = "Khoản này để dành cho hũ nào?"
        if line.may_repeat:
            ask = "Đây có phải tiền bạn đã xác nhận không? Nếu không, khoản này vào hũ nào?"
        return self.outbox.with_prefix(f"{what}\n{ask}")

    # --- the answers --------------------------------------------------------------------------
    def on_button(self, action: str, rest: str) -> bool:
        """Handle a button of a question; False if it is not one."""
        if action != "inv":
            return False
        choice, _, number = rest.partition(":")
        with self.categories.steady:
            with self.db.connect() as conn:
                questions = _open_questions(conn, self.owner_id(conn))
            question = next((q for q in questions if str(q.id) == number), None)
            if question is not None and question.tx_id is not None:
                self.answer(question.tx_id, choice)
        return True

    def answer(self, tx_id: int, choice: str, amount: int | None = None) -> str | None:
        """Put the investment where Son says; the text that confirms it, then what the Mục
        tiêu got. None, and nothing
        changes, when it waits for no answer, this one was not offered, or ``amount`` (what the
        page showed) is not what is held."""
        with self.categories.steady:
            with self.db.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                user_id = self.owner_id(conn)
                reading = self.jars.read(conn, user_id)
                held = reading.held if reading else []
                line = next((x for x in held if x.tx_id == tx_id), None)
                if reading is None or line is None or choice not in offered(line):
                    return None
                if amount is not None and amount != line.amount:
                    return None
                place = Place(choice)
                conn.execute(
                    "UPDATE transactions SET place = ?, placed_at = ? WHERE id = ?",
                    (place.value, max(self.clock(), reading.last_event).isoformat(), tx_id),
                )
                entered = line.amount if place is Place.LONG_TERM else 0
                shared = self.goals.share(conn, user_id, entered)
                asked = [q for q in _open_questions(conn, user_id) if q.tx_id == tx_id]
            text = _answer_text(line, place, reading.balances.waiting)
            if shared:
                text += f"\n{shared}"
            for question in asked:
                self._close(question, text)
            return text


def offered(line: HeldLine) -> dict[str, str]:
    """The answers Son can give, with their labels."""
    places = [p for p in Place if line.may_repeat or p is not Place.ALREADY]
    return {place.value: PLACE_LABELS[place] for place in places}


def _keyboard(question_id: int, line: HeldLine) -> Keyboard:
    return [[Button(label, f"inv:{key}:{question_id}")] for key, label in offered(line).items()]


def _answer_text(line: HeldLine, place: Place, waiting: dict[Jar, int]) -> str:
    if (jar := place.jar) is None:
        return f"{format_vnd(line.amount)} đã tính khi xác nhận, mình không cộng thêm."
    text = f"Đã tính {format_vnd(line.amount)} vào hũ {JAR_LABELS[jar]}."
    if (extra := line.amount - waiting[jar]) > 0:
        text += f" {format_vnd(extra)} lấy từ hũ Thiết yếu vì nhiều hơn phần Chưa chuyển."
    return text


def _open_questions(conn: sqlite3.Connection, user_id: int) -> list[Question]:
    return [
        Question(
            int(r["id"]),
            None if r["transaction_id"] is None else int(r["transaction_id"]),
            int(r["telegram_message_id"]),
            str(r["text"]),
        )
        for r in conn.execute(
            "SELECT * FROM investment_questions WHERE user_id = ? AND open = 1 ORDER BY id",
            (user_id,),
        )
    ]
