"""SePay adapter: webhook signature check, payload parsing and the v2 transaction API client."""

import hashlib
import hmac
import json
import time
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

import httpx

from financial_advisor.domain.ledger import VIETNAM, BankTransaction, Direction
from financial_advisor.ports import TransactionApi

MAX_CLOCK_SKEW_SECONDS = 300


def verify_signature(
    body: bytes, signature: str | None, timestamp: str | None, secret: str, *, now: float
) -> bool:
    """Check SePay's HMAC-SHA256 header: ``sha256=hex(hmac(secret, "{timestamp}.{raw body}"))``."""
    if not signature or not timestamp:
        return False
    try:
        signed_at = int(timestamp)
    except ValueError:
        return False
    if abs(now - signed_at) > MAX_CLOCK_SKEW_SECONDS:
        return False
    digest = hmac.new(secret.encode(), f"{signed_at}.".encode() + body, hashlib.sha256)
    return hmac.compare_digest("sha256=" + digest.hexdigest(), signature)


# --- payload parsing ---------------------------------------------------------------------------

SEPAY_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def _parse_time(value: str) -> datetime:
    """SePay sends ``YYYY-MM-DD HH:MM:SS`` in Vietnam time; store UTC."""
    return datetime.strptime(value, SEPAY_TIME_FORMAT).replace(tzinfo=VIETNAM).astimezone(UTC)


def _direction(value: object) -> Direction:
    if value == "in":
        return "in"
    if value == "out":
        return "out"
    raise ValueError(f"unknown transfer type: {value!r}")


def _optional_text(value: object) -> str | None:
    return str(value) if value else None


def _optional_balance(value: object) -> int | None:
    balance = int(str(value or 0))
    return balance or None  # 0 means the bank did not report a balance


def parse_webhook(body: bytes) -> BankTransaction:
    """Raises ValueError for anything that is not a SePay transaction payload."""
    try:
        return _parse_webhook(json.loads(body))
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"not a SePay transaction payload: {exc!r}") from exc


def _parse_webhook(data: dict[str, Any]) -> BankTransaction:
    return BankTransaction(
        account_number=str(data["accountNumber"]),
        direction=_direction(data["transferType"]),
        amount_vnd=int(data["transferAmount"]),
        occurred_at=_parse_time(str(data["transactionDate"])),
        content=str(data.get("content") or ""),
        reference_code=_optional_text(data.get("referenceCode")),
        balance_vnd=_optional_balance(data.get("accumulated")),
        webhook_id=int(data["id"]),
    )


def _parse_api_transaction(item: dict[str, Any]) -> BankTransaction:
    direction = _direction(item["transfer_type"])
    amount = item["amount_in"] if direction == "in" else item["amount_out"]
    return BankTransaction(
        account_number=str(item["account_number"]),
        direction=direction,
        amount_vnd=int(amount),
        occurred_at=_parse_time(str(item["transaction_date"])),
        content=str(item.get("transaction_content") or ""),
        reference_code=_optional_text(item.get("reference_number")),
        balance_vnd=_optional_balance(item.get("accumulated")),
        api_id=str(item["id"]),
    )


def parse_api_page(page: dict[str, Any]) -> tuple[list[BankTransaction], bool]:
    """One page of ``GET /v2/transactions``: the transactions and whether more pages follow."""
    txs = [_parse_api_transaction(item) for item in page.get("data") or []]
    has_more = bool(page.get("meta", {}).get("pagination", {}).get("has_more"))
    return txs, has_more


# --- v2 transaction API ------------------------------------------------------------------------

API_BASE_URL = "https://userapi.sepay.vn/v2"
PER_PAGE = 100
SECONDS_BETWEEN_REQUESTS = 0.4  # SePay allows 3 requests a second


class SepayApi:
    """Reads transactions from ``GET /v2/transactions`` for reconciliation and backfill."""

    def __init__(
        self,
        token: str,
        *,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._token = token
        self._http = http or httpx.Client(timeout=30)
        self._sleep = sleep

    def list_transactions(self, since: datetime, until: datetime) -> list[BankTransaction]:
        result: list[BankTransaction] = []
        page = 1
        while True:
            if page > 1:
                self._sleep(SECONDS_BETWEEN_REQUESTS)
            response = self._http.get(
                f"{API_BASE_URL}/transactions",
                params={
                    "transaction_date_from": _format_time(since),
                    "transaction_date_to": _format_time(until),
                    "transaction_date_sort": "asc",
                    "per_page": PER_PAGE,
                    "page": page,
                },
                headers={"Authorization": f"Bearer {self._token}"},
            )
            response.raise_for_status()
            txs, has_more = parse_api_page(response.json())
            result.extend(txs)
            if not has_more:
                return result
            page += 1


def _format_time(value: datetime) -> str:
    return value.astimezone(VIETNAM).strftime(SEPAY_TIME_FORMAT)


class SepaySource:
    """The BankSource port for SePay: signed webhooks in, the v2 API for reconciliation."""

    def __init__(self, webhook_secret: str, api: TransactionApi) -> None:
        self._secret = webhook_secret
        self._api = api

    def verify_webhook(self, body: bytes, headers: Mapping[str, str], now: datetime) -> bool:
        return verify_signature(
            body,
            headers.get("x-sepay-signature"),
            headers.get("x-sepay-timestamp"),
            self._secret,
            now=now.timestamp(),
        )

    def parse_webhook(self, body: bytes) -> BankTransaction:
        return parse_webhook(body)

    def list_transactions(self, since: datetime, until: datetime) -> list[BankTransaction]:
        return self._api.list_transactions(since, until)
