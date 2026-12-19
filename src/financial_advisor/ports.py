"""Ports: what the core needs from the outside world. Adapters implement these."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import NamedTuple, Protocol

from financial_advisor.domain.ledger import BankTransaction, Direction


class Button(NamedTuple):
    text: str
    data: str  # Telegram callback_data, at most 64 bytes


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
