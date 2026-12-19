"""Seam 2: the SePay adapter against payloads in SePay's documented format.

Fixtures follow developer.sepay.vn (webhook integration + v2 List Transactions). Replace them with
recorded live payloads once the real webhook is connected.
"""

import hashlib
import hmac
import json
from datetime import UTC, datetime
from pathlib import Path

import httpx

from financial_advisor.adapters.sepay import (
    SepayApi,
    parse_api_page,
    parse_webhook,
    verify_signature,
)

SECRET = "test-secret"
BODY = b'{"id": 92704, "transferAmount": 45000}'
NOW = 1_766_132_133


def _sign(body: bytes, timestamp: int, secret: str = SECRET) -> str:
    digest = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256)
    return "sha256=" + digest.hexdigest()


def test_accepts_a_correctly_signed_request() -> None:
    assert verify_signature(BODY, _sign(BODY, NOW), str(NOW), SECRET, now=NOW + 10)


def test_rejects_a_wrong_signature() -> None:
    assert not verify_signature(BODY, _sign(BODY, NOW, "other"), str(NOW), SECRET, now=NOW)


def test_rejects_a_tampered_body() -> None:
    signature = _sign(BODY, NOW)
    assert not verify_signature(BODY + b" ", signature, str(NOW), SECRET, now=NOW)


def test_rejects_a_timestamp_more_than_five_minutes_old() -> None:
    old = NOW - 301
    assert not verify_signature(BODY, _sign(BODY, old), str(old), SECRET, now=NOW)


def test_rejects_missing_headers() -> None:
    assert not verify_signature(BODY, None, None, SECRET, now=NOW)
    assert not verify_signature(BODY, _sign(BODY, NOW), "not-a-number", SECRET, now=NOW)


# --- payload -> transaction -------------------------------------------------------------------


FIXTURES = Path(__file__).parent / "fixtures" / "sepay"


def test_money_out_webhook_becomes_a_transaction_in_utc() -> None:
    tx = parse_webhook((FIXTURES / "webhook_out_tpbank.json").read_bytes())
    assert tx.direction == "out"
    assert tx.amount_vnd == 45_000
    assert tx.account_number == "0123456789"
    assert tx.content == "HIGHLANDS COFFEE LE LOI"
    assert tx.reference_code == "FT26353ABC01"
    assert tx.balance_vnd == 12_455_000
    # 08:15:33 Vietnam time is 01:15:33 UTC
    assert tx.occurred_at == datetime(2026, 12, 19, 1, 15, 33, tzinfo=UTC)
    assert tx.webhook_id == 92704
    assert tx.api_id is None


def test_money_in_without_balance_or_reference() -> None:
    tx = parse_webhook((FIXTURES / "webhook_in_no_balance.json").read_bytes())
    assert tx.direction == "in"
    assert tx.amount_vnd == 150_000
    assert tx.balance_vnd is None  # accumulated 0 means the bank sent no balance
    assert tx.reference_code is None


def test_api_page_becomes_transactions_with_paging_flag() -> None:
    page = json.loads((FIXTURES / "api_transactions_page.json").read_text())
    txs, has_more = parse_api_page(page)
    assert has_more is False
    out, salary = txs
    assert (out.direction, out.amount_vnd, out.reference_code) == ("out", 45_000, "FT26353ABC01")
    assert out.api_id == "a1b2c3d4-e5f6-7890-abcd-ef1234567890"
    assert out.webhook_id is None
    assert out.occurred_at == datetime(2026, 12, 19, 1, 15, 33, tzinfo=UTC)
    assert (salary.direction, salary.amount_vnd) == ("in", 20_000_000)
    assert salary.reference_code is None
    assert salary.balance_vnd is None


# --- v2 transaction API client ----------------------------------------------------------------


def test_api_client_reads_every_page_of_the_window_with_the_bearer_token() -> None:
    page = json.loads((FIXTURES / "api_transactions_page.json").read_text())
    first = {**page, "meta": {"pagination": {"has_more": True}}}
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = first if request.url.params["page"] == "1" else page
        return httpx.Response(200, json=body)

    sleeps: list[float] = []
    api = SepayApi(
        "api-token",
        http=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=sleeps.append,
    )
    since = datetime(2026, 12, 17, 1, 0, tzinfo=UTC)
    until = datetime(2026, 12, 19, 1, 0, tzinfo=UTC)

    txs = api.list_transactions(since, until)

    assert len(txs) == 4  # two pages of two
    assert [r.url.params["page"] for r in seen] == ["1", "2"]
    request = seen[0]
    assert request.url.host == "userapi.sepay.vn"
    assert request.url.path == "/v2/transactions"
    assert request.headers["Authorization"] == "Bearer api-token"
    assert request.url.params["per_page"] == "100"
    # Window is sent in Vietnam time, SePay's format
    assert request.url.params["transaction_date_from"] == "2026-12-17 08:00:00"
    assert request.url.params["transaction_date_to"] == "2026-12-19 08:00:00"
    assert sleeps and all(s >= 1 / 3 for s in sleeps)  # 3 requests a second at most
