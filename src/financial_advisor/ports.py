"""Ports: what the core needs from the outside world. Adapters implement these."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal, NamedTuple, Protocol

from financial_advisor.domain.ledger import BankTransaction, Direction


class Button(NamedTuple):
    text: str
    data: str  # Telegram callback_data, at most 64 bytes
    url: str | None = None  # a link button instead (data is then unused)


Keyboard = list[list[Button]]


class Messenger(Protocol):
    """The chat channel (Telegram today)."""

    def send_message(
        self, chat_id: int, text: str, keyboard: Keyboard | None = None, silent: bool = False
    ) -> int:
        """Send a message and return its message id."""
        ...

    def edit_message(
        self, chat_id: int, message_id: int, text: str, keyboard: Keyboard | None = None
    ) -> None: ...

    def send_document(self, chat_id: int, filename: str, content: bytes, caption: str) -> None: ...

    def answer_callback(self, callback_id: str, text: str | None = None) -> None: ...

    def send_typing(self, chat_id: int) -> None:
        """Show "đang nhập…" for a few seconds, or until the next message."""
        ...


class BackupStoreError(RuntimeError):
    """The store could not be reached or refused; the message holds no secret."""


@dataclass(frozen=True)
class StoredBackup:
    name: str
    size: int
    md5: str  # lower-case hex


class BackupStore(Protocol):
    """Where Sao lưu are kept, away from the server. Every call raises BackupStoreError."""

    def put(self, name: str, content: bytes) -> None: ...

    def stored(self) -> list[StoredBackup]: ...

    def delete(self, name: str) -> None: ...


class TransactionApi(Protocol):
    """Pull access to a linked-account source, for backfill and reconciliation."""

    def list_transactions(self, since: datetime, until: datetime) -> list[BankTransaction]: ...


class BankSource(TransactionApi, Protocol):
    """Where linked-account transactions come from (SePay today, Bank Hub later)."""

    def verify_webhook(self, body: bytes, headers: Mapping[str, str], now: datetime) -> bool:
        """True only for an authentic, fresh webhook request (headers keyed in lower case)."""
        ...

    def parse_webhook(self, body: bytes) -> BankTransaction:
        """Raise ValueError for a payload that is not a transaction."""
        ...


@dataclass(frozen=True)
class ClassificationRequest:
    """Everything the LLM may see about a transaction: no account numbers, no raw amounts."""

    memo: str  # masked: no run of 6+ digits
    amount_text: str  # formatted, e.g. "45.000đ"
    direction: Direction
    categories: tuple[str, ...]


class ClassifierUnavailable(RuntimeError):
    """The LLM could not be reached; the caller retries rather than guessing a category."""


class Classifier(Protocol):
    def classify(self, request: ClassificationRequest) -> str | None:
        """One of ``request.categories``, or None when unsure. Raises ClassifierUnavailable."""
        ...


@dataclass(frozen=True)
class ParsedEntry:
    """One Nhập tay entry read by the LLM parser; the app applies the same checks as the pattern."""

    direction: Direction
    amount_vnd: int
    memo: str
    day: date | None = None  # None: today


class EntryParserUnavailable(RuntimeError):
    """The LLM could not be reached; Son is asked to retype (nothing is saved)."""


class EntryParser(Protocol):
    def parse(self, text: str, today: date) -> list[ParsedEntry] | None:
        """Entries in ``text`` (already masked), or None when it holds none. Raises Unavailable."""
        ...


class MessageKind(StrEnum):
    """What a typed text with a number is."""

    ENTRY = "entry"  # a Nhập tay
    QUESTION = "question"  # a Câu hỏi
    UNSURE = "unsure"  # Son is asked


class MessageReaderUnavailable(RuntimeError):
    """The LLM could not be reached; the text counts as unsure."""


class MessageReader(Protocol):
    def read(self, text: str) -> MessageKind:
        """What ``text`` (already masked) is. Raises MessageReaderUnavailable."""
        ...


@dataclass(frozen=True, eq=False)
class Lookup:
    """Something the coach can look up in Son's data; read only."""

    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema of the arguments


@dataclass(frozen=True)
class LookupRequest:
    name: str
    args: dict[str, Any]  # as the model wrote them: not checked yet


@dataclass(frozen=True)
class LookupResult:
    request: LookupRequest
    text: str  # the figures, or "Lỗi: …" when the request made no sense


@dataclass(frozen=True)
class ChatLine:
    """One earlier Câu hỏi or the coach's answer to it."""

    role: Literal["question", "answer"]
    text: str  # masked


@dataclass(frozen=True)
class CoachRequest:
    """Everything the coach's LLM sees for its next step on one Câu hỏi."""

    question: str  # masked: no run of 6+ digits
    today: date  # in Vietnam
    lookups: tuple[Lookup, ...]  # empty: it has to answer now
    results: tuple[LookupResult, ...] = ()
    correction: str | None = None  # why its last answer was not sent
    history: tuple[ChatLine, ...] = ()  # oldest first


@dataclass(frozen=True)
class CoachStep:
    """What the LLM wants next: an answer, or else lookups."""

    answer: str | None = None
    lookups: tuple[LookupRequest, ...] = ()


class CoachModelUnavailable(RuntimeError):
    """The LLM could not be reached."""


class CoachModel(Protocol):
    def next_step(self, request: CoachRequest, timeout: float) -> CoachStep | None:
        """Within about ``timeout`` seconds; None when the reply was unusable. Raises
        CoachModelUnavailable."""
        ...
