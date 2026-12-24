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
from datetime import datetime
from sqlite3 import Connection

from financial_advisor.app.budgets import Outbox
from financial_advisor.app.categories import Categories
from financial_advisor.app.inbox import Typed, wiped_since
from financial_advisor.app.limits import QUESTIONS_A_DAY, Limits
from financial_advisor.app.lookups import BadLookup, Lookups
from financial_advisor.db import Database
from financial_advisor.domain.amounts import wrong_amounts
from financial_advisor.domain.ledger import VIETNAM
from financial_advisor.domain.money import format_vnd
from financial_advisor.domain.text import mask_digits
from financial_advisor.ports import (
    CoachModel,
    CoachModelUnavailable,
    CoachRequest,
    CoachStep,
    LookupResult,
)

log = logging.getLogger(__name__)

ANSWER_SECONDS = 30.0  # from receiving the question; nothing is answered later
TYPING_SECONDS = 4.0  # Telegram shows "đang nhập…" for 5
MAX_CALLS = 4  # per question, retries and the rewrite included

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
CORRECTION = (
    'Câu trả lời vừa rồi: "{answer}"\nCác số tiền không khớp với kết quả tra cứu: {wrong}. Viết '
    "lại, chỉ dùng số tiền có trong kết quả tra cứu hoặc trong câu hỏi, viết bằng chữ số."
)


@dataclass(frozen=True)
class _Question:
    typed: Typed
    deadline: float  # time.monotonic()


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
        model: CoachModel,
        limits: Limits,
    ) -> None:
        self.db = db
        self.outbox = outbox
        self.clock = clock
        self.owner_id = owner_id
        self.categories = categories
        self.model = model
        self.limits = limits
        self.lookups = Lookups(db, clock, owner_id, categories)
        self.answer_seconds = ANSWER_SECONDS
        self._waiting: deque[_Question] = deque()
        self._working = False
        self._changed = threading.Condition()

    # --- the queue ----------------------------------------------------------------------------
    def ask(self, typed: Typed) -> None:
        """Take a question and return at once; one is answered at a time, in order."""
        if self.limits.used_up():
            self.outbox.send(PAUSED_TEXT.format(limit=format_vnd(self.limits.monthly_vnd)))
            return
        if not self.limits.take_question():
            self.outbox.send(ENOUGH_TODAY_TEXT)
            return
        question = _Question(typed, time.monotonic() + self.answer_seconds)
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
            text = self._compose(question)
        except _OutOfTime:
            log.warning("coach: out of time")
            text = UNAVAILABLE_TEXT
        except Exception:
            log.exception("coach failed")
            text = UNAVAILABLE_TEXT
        # /xoadulieu runs under the same lock, so no answer can follow a wipe.
        with self.categories.steady:
            if text is not None and not self._wiped(question):
                self.outbox.send(text)

    def _compose(self, question: _Question) -> str | None:
        """The text to send; None when the data was wiped meanwhile."""
        asked = question.typed.text
        results: list[LookupResult] = []
        figures: list[str] = []
        correction: str | None = None
        failed = False
        for call in range(1, MAX_CALLS + 1):
            if self._wiped(question):
                return None
            request = CoachRequest(
                question=mask_digits(asked),
                today=self.clock().astimezone(VIETNAM).date(),
                lookups=self.lookups.offered if call < MAX_CALLS else (),
                results=tuple(results),
                correction=correction,
            )
            step = self._next_step(request, question.deadline)
            if step is None:
                if failed:
                    return UNAVAILABLE_TEXT
                failed = True
                continue
            failed = False
            if step.answer is None:
                for wanted in step.lookups:
                    try:
                        figures.append(found := self.lookups.run(wanted))
                    except BadLookup as exc:
                        found = f"Lỗi: {exc}"
                    results.append(LookupResult(wanted, found))
                continue
            wrong = wrong_amounts(step.answer, [asked, *figures])
            if not wrong:
                return step.answer
            log.info("coach: %d amounts not in the figures", len(wrong))
            if correction is not None:
                break
            correction = CORRECTION.format(answer=step.answer, wrong=", ".join(wrong))
        if not figures:
            return UNAVAILABLE_TEXT
        return "\n\n".join([FIGURES_INTRO, *dict.fromkeys(figures)])

    def _next_step(self, request: CoachRequest, deadline: float) -> CoachStep | None:
        """One model call, showing "đang nhập…" meanwhile; None when it failed. Cut off at the
        deadline: the call is left to end by itself, and its answer is dropped."""
        result: Future[CoachStep | None] = Future()

        def call() -> None:
            try:
                result.set_result(self.model.next_step(request, deadline - time.monotonic()))
            except BaseException as exc:  # noqa: BLE001 - handed to the waiting thread
                result.set_exception(exc)

        if deadline <= time.monotonic():
            raise _OutOfTime
        threading.Thread(target=call, name="coach-model", daemon=True).start()
        while True:
            self._show_typing()
            left = deadline - time.monotonic()
            if left <= 0:
                raise _OutOfTime
            if wait_for([result], timeout=min(left, TYPING_SECONDS)).done:
                break
        try:
            step = result.result()
        except CoachModelUnavailable as exc:
            log.warning("coach model unavailable: %s", exc)
            return None
        return step if step and (step.lookups or step.answer) else None

    def _show_typing(self) -> None:
        try:
            self.outbox.messenger.send_typing(self.outbox.chat_id)
        except Exception as exc:  # noqa: BLE001 - only a nicety
            log.info("typing indicator not shown: %s", type(exc).__name__)

    def _wiped(self, question: _Question) -> bool:
        with self.db.connect() as conn:
            return wiped_since(conn, self.owner_id(conn), question.typed.since)
