"""F1: the coach answers a Câu hỏi in words, in the background (system design 5.4, ADR 0004).

It only reads. The LLM asks for lookups or words the answer; the app runs the lookups, does all
arithmetic and checks every amount before sending. An answer is a reply, not a Gợi ý.

Questions wait in memory only: one cut off by a restart gets no answer, never a late one.
"""

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import wait as wait_for
from dataclasses import dataclass
from datetime import datetime, timedelta
from sqlite3 import Connection

from financial_advisor.app.budgets import Budgets, Outbox
from financial_advisor.app.categories import Categories
from financial_advisor.app.goals import Goals
from financial_advisor.app.inbox import Typed, wiped_since
from financial_advisor.app.jars import Jars
from financial_advisor.app.limits import QUESTIONS_A_DAY, Limits
from financial_advisor.app.lookups import TRANSACTIONS, BadLookup, Figures, Lookups
from financial_advisor.db import Database
from financial_advisor.domain.amounts import (
    group_digits,
    stated_amounts,
    without_quotes,
    wrong_amounts,
)
from financial_advisor.domain.ledger import VIETNAM
from financial_advisor.domain.money import format_vnd
from financial_advisor.domain.text import mask_digits
from financial_advisor.ports import (
    ChatLine,
    CoachModel,
    CoachModelUnavailable,
    CoachRequest,
    CoachStep,
    LookupResult,
)

log = logging.getLogger(__name__)

ANSWER_SECONDS = 30.0  # from receiving the question; nothing is answered later
TYPING_SECONDS = 4.0  # Telegram shows "đang nhập…" for 5
CALL_SHARE = 0.4  # of the time, for one model call: a hung one leaves time for another
MAX_CALLS = 4  # per question, retries and the rewrite included
MAX_LOOKUPS = 12  # per question
MAX_LENGTH = 3_500  # characters; Telegram takes 4096
HISTORY_LINES = 20  # what the model sees of the chat before, at most
HISTORY_WINDOW = timedelta(hours=24)
CHAT_KEPT = timedelta(days=30)

UNAVAILABLE_TEXT = (
    "Mình chưa trả lời được lúc này. Thử lại sau ít phút, hoặc xem /chi và /ngansach."
)
PAUSED_TEXT = (
    "Tháng này AI đã dùng hết hạn mức {limit}, nên mình tạm ngừng trả lời câu hỏi đến tháng sau. "
    "Ghi khoản và phân loại vẫn chạy; xem số liệu bằng /chi và /ngansach."
)
ENOUGH_TODAY_TEXT = (
    f"Hôm nay bạn đã hỏi đủ {QUESTIONS_A_DAY} câu. Hỏi tiếp vào ngày mai nhé, "
    "hoặc xem /chi và /ngansach."
)
FIGURES_INTRO = "Số liệu mình tra được:"
FIGURES_CUT = "(Dài quá nên mình chưa gửi hết. Hỏi từng phần giúp mình nhé.)"
FIGURES_REMEMBERED = "Mình đã gửi số liệu tra được."
CORRECTION = (
    'Câu trả lời vừa rồi: "{answer}"\nCác số tiền không khớp với kết quả tra cứu: {wrong}. Viết '
    "lại, chỉ dùng số tiền có trong kết quả tra cứu hoặc trong câu hỏi, viết bằng chữ số."
)


@dataclass(frozen=True)
class _Question:
    typed: Typed
    deadline: float  # time.monotonic()
    call_seconds: float  # for one model call


@dataclass(frozen=True)
class _Reply:
    text: str
    remembered: str | None = None  # what follow-up questions see of it; None: not an answer


_UNAVAILABLE = _Reply(UNAVAILABLE_TEXT)


class _OutOfTime(Exception):
    pass


class Coach:
    def __init__(
        self,
        db: Database,
        outbox: Outbox,
        clock: Callable[[], datetime],
        owner_id: Callable[[Connection], int],
        categories: Categories,
        budgets: Budgets,
        model: CoachModel,
        limits: Limits,
        jars: Jars,
        goals: Goals,
    ) -> None:
        self.db = db
        self.outbox = outbox
        self.clock = clock
        self.owner_id = owner_id
        self.categories = categories
        self.model = model
        self.limits = limits
        self.lookups = Lookups(db, clock, owner_id, categories, budgets.this_month, jars, goals)
        self.answer_seconds = ANSWER_SECONDS
        self._waiting: deque[_Question] = deque()
        self._working = False
        self._changed = threading.Condition()

    # --- the queue ----------------------------------------------------------------------------
    def ask(self, typed: Typed) -> None:
        """Take a question and return at once; one is answered at a time, in order."""
        if typed.late:  # the bot was down or restarting: never a late answer
            self.outbox.send(UNAVAILABLE_TEXT)
            return
        if self.limits.used_up():
            self.outbox.send(PAUSED_TEXT.format(limit=format_vnd(self.limits.monthly_vnd)))
            return
        if not self.limits.take_question():
            self.outbox.send(ENOUGH_TODAY_TEXT)
            return
        seconds = self.answer_seconds
        question = _Question(typed, typed.received + seconds, CALL_SHARE * seconds)
        with self._changed:
            self._waiting.append(question)
            if not self._working:
                self._working = True
                threading.Thread(target=self._work, name="coach", daemon=True).start()

    def wait(self) -> None:
        """Until every question taken so far is dealt with."""
        with self._changed:
            self._changed.wait_for(lambda: not self._working)

    def _work(self) -> None:
        while True:
            with self._changed:
                if not self._waiting:
                    self._working = False
                    self._changed.notify_all()
                    return
                question = self._waiting.popleft()
            try:
                self._answer(question)
            except Exception:
                log.exception("question not answered")

    # --- one question -------------------------------------------------------------------------
    def _answer(self, question: _Question) -> None:
        try:
            reply = self._compose(question)
        except _OutOfTime:
            log.warning("coach: out of time")
            reply = _UNAVAILABLE
        except Exception:
            log.exception("coach failed")
            reply = _UNAVAILABLE
        # /xoadulieu runs under the same lock, so no answer can follow a wipe.
        with self.categories.steady:
            if reply is None or self._wiped(question):
                return
            if time.monotonic() > question.deadline:
                reply = _UNAVAILABLE
            try:
                self.outbox.send(reply.text)
            except Exception as exc:  # noqa: BLE001 - once more; Son is waiting for a reply
                log.warning("answer not sent (%s), trying again", type(exc).__name__)
                self.outbox.send(reply.text)
            if reply.remembered is not None:
                self._remember(question, reply.remembered)

    def _compose(self, question: _Question) -> _Reply | None:
        """What to send; None when the data was wiped meanwhile."""
        asked = question.typed.text
        history = self._history()
        # What a planned amount can be: the coach passes one on, it never works one out.
        stated = stated_amounts([asked, *(c.text for c in history if c.role == "question")])
        results: list[LookupResult] = []
        figures: list[Figures] = []
        memos: list[str] = []
        correction: str | None = None
        failed = False
        for call in range(1, MAX_CALLS + 1):
            if self._wiped(question):
                return None
            request = CoachRequest(
                question=_masked(asked),
                today=self.clock().astimezone(VIETNAM).date(),
                lookups=self.lookups.offered if call < MAX_CALLS else (),
                results=tuple(results),
                correction=correction,
                history=history,
            )
            step = self._next_step(request, question)
            if step is None:
                if failed:
                    return _UNAVAILABLE
                failed = True
                continue
            failed = False
            if step.answer is None:
                for wanted in step.lookups:
                    if len(results) >= MAX_LOOKUPS:
                        break
                    try:
                        figures.append(result := self.lookups.run(wanted, stated))
                        found = result.text
                        if wanted.name == TRANSACTIONS.name:
                            memos += result.quotes
                    except BadLookup as exc:
                        found = f"Lỗi: {exc}"
                    results.append(LookupResult(wanted, found))
                continue
            wrong = wrong_amounts(
                step.answer,
                [asked, *(f.amounts for f in figures)],
                [quote for f in figures for quote in f.quotes],
            )
            if not wrong:
                # Transactions reach the model only when it looks them up, so not as history.
                return _Reply(step.answer, without_quotes(step.answer, memos))
            log.info("coach: %d amounts not in the figures", len(wrong))
            if correction is not None:
                break
            correction = CORRECTION.format(answer=step.answer, wrong=", ".join(wrong))
        if not figures:
            return _UNAVAILABLE
        text, cut = FIGURES_INTRO, False
        for found in dict.fromkeys(f.text for f in figures):
            if len(text) + len(found) > MAX_LENGTH:
                cut = True
            else:
                text += f"\n\n{found}"
        return _Reply(f"{text}\n\n{FIGURES_CUT}" if cut else text, FIGURES_REMEMBERED)

    def _next_step(self, request: CoachRequest, question: _Question) -> CoachStep | None:
        """One model call, showing "đang nhập…" meanwhile; None when it failed or took too long.
        A call cut off is left to end by itself, and its answer is dropped."""
        deadline = question.deadline
        call_until = min(deadline, time.monotonic() + question.call_seconds)
        result: Future[CoachStep | None] = Future()

        def call() -> None:
            try:
                result.set_result(self.model.next_step(request, call_until - time.monotonic()))
            except BaseException as exc:  # noqa: BLE001 - handed to the waiting thread
                result.set_exception(exc)

        if deadline <= time.monotonic():
            raise _OutOfTime
        threading.Thread(target=call, name="coach-model", daemon=True).start()
        while True:
            self.outbox.typing()
            left = call_until - time.monotonic()
            if left <= 0:
                if call_until >= deadline:
                    raise _OutOfTime
                log.warning("coach: model call took too long")
                return None
            if wait_for([result], timeout=min(left, TYPING_SECONDS)).done:
                break
        try:
            step = result.result()
        except CoachModelUnavailable as exc:
            log.warning("coach model unavailable: %s", exc)
            return None
        if step is None or not (step.lookups or step.answer):
            return None
        return None if step.answer and len(step.answer) > MAX_LENGTH else step

    # --- the chat ------------------------------------------------------------------------------
    def _history(self) -> tuple[ChatLine, ...]:
        """The last questions and answers, for follow-ups like "còn tháng trước thì sao?"."""
        since = (self.clock() - HISTORY_WINDOW).isoformat()
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT role, text FROM messages WHERE user_id = ? AND created_at >= ?
                   ORDER BY id DESC LIMIT ?""",
                (self.owner_id(conn), since, HISTORY_LINES),
            ).fetchall()
        return tuple(ChatLine(r["role"], str(r["text"])) for r in reversed(rows))

    def _remember(self, question: _Question, answer: str) -> None:
        now = self.clock().isoformat()
        lines = (ChatLine("question", _masked(question.typed.text)), ChatLine("answer", answer))
        with self.db.connect() as conn:
            user_id = self.owner_id(conn)
            conn.executemany(
                "INSERT INTO messages (user_id, role, text, created_at) VALUES (?, ?, ?, ?)",
                [(user_id, line.role, line.text, now) for line in lines],
            )

    def clean_up(self) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "DELETE FROM messages WHERE created_at < ?",
                ((self.clock() - CHAT_KEPT).isoformat(),),
            )

    def _wiped(self, question: _Question) -> bool:
        with self.db.connect() as conn:
            return wiped_since(conn, self.owner_id(conn), question.typed.since)


def _masked(text: str) -> str:
    """As the model may see it: no account numbers, but amounts stay readable."""
    return mask_digits(group_digits(text))
