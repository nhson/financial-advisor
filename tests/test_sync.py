"""Seam 1: 90-day backfill on first run and hourly reconciliation against the SePay API (F2)."""

from datetime import timedelta
from typing import Any

from support import ACCOUNT, Harness

from financial_advisor.domain.ledger import BankTransaction


def _api_tx(h: Harness, ago: timedelta, **overrides: Any) -> BankTransaction:
    fields: dict[str, Any] = {
        "account_number": ACCOUNT,
        "direction": "out",
        "amount_vnd": 45_000,
        "occurred_at": h.clock.now - ago,
        "content": "HIGHLANDS COFFEE",
        "reference_code": f"FT{ago.total_seconds():.0f}",
        "balance_vnd": None,
        "api_id": f"uuid-{ago.total_seconds():.0f}",
    }
    fields.update(overrides)
    return BankTransaction(**fields)


def test_first_run_backfills_90_days_with_one_summary_message(h: Harness) -> None:
    h.api.transactions = [
        _api_tx(h, timedelta(days=80), content="GRAB HCM", amount_vnd=60_000),
        _api_tx(
            h,
            timedelta(days=30),
            direction="in",
            amount_vnd=20_000_000,
            content="CONG TY ABC TRA LUONG",
        ),
        _api_tx(h, timedelta(days=2)),
        _api_tx(h, timedelta(days=95)),  # older than 90 days
        _api_tx(h, timedelta(days=3), account_number="5555666677"),  # another SePay account
    ]

    h.app.run_backfill()
    h.app.run_jobs()

    assert len(h.messenger.sent) == 1
    summary = h.messenger.last().text
    assert "90 ngày" in summary
    assert "3 giao dịch" in summary
    assert "Tiền vào: 20.000.000đ" in summary
    assert "Tiền ra: 105.000đ" in summary
    since, until = h.api.calls[0]
    assert until - since == timedelta(days=90)
    rows = h.export_rows()
    assert [r["Danh mục"] for r in rows] == ["Di chuyển", "", "Cà phê"]


def test_backfill_runs_only_once(h: Harness) -> None:
    h.api.transactions = [_api_tx(h, timedelta(days=2))]
    h.app.run_backfill()
    h.app.run_backfill()
    h.app.run_jobs()
    assert len(h.messenger.sent) == 1
    assert len(h.export_rows()) == 1


def test_reconcile_before_the_first_backfill_does_the_backfill(h: Harness) -> None:
    h.api.transactions = [_api_tx(h, timedelta(days=10))]
    h.app.reconcile()
    h.app.run_jobs()
    assert "90 ngày" in h.messenger.last().text


def test_reconcile_catches_a_missed_webhook_and_tells_son(h: Harness) -> None:
    h.app.run_backfill()
    h.clock.advance(hours=1)
    h.api.transactions = [_api_tx(h, timedelta(minutes=30), content="CGV VINCOM")]

    h.app.reconcile()
    h.app.run_jobs()

    texts = h.messenger.texts()[1:]  # after the backfill summary
    assert any(t.startswith("⚠️") and "1 giao dịch" in t for t in texts)
    assert any(t.splitlines()[0] == "−45.000đ · Giải trí" for t in texts)
    since, until = h.api.calls[-1]
    assert until - since == timedelta(hours=49)  # 48 h before the last time it worked


def test_reconcile_recognises_a_webhook_transaction_despite_the_different_api_id(
    h: Harness,
) -> None:
    h.app.run_backfill()
    h.bank(content="HIGHLANDS COFFEE", referenceCode="FT26353ABC01", transferAmount=45_000)
    h.api.transactions = [
        _api_tx(h, timedelta(seconds=40), reference_code="FT26353ABC01", api_id="a1b2-uuid"),
    ]
    before = len(h.messenger.sent)

    h.app.reconcile()
    h.app.run_jobs()

    assert len(h.messenger.sent) == before  # no duplicate message, no alert
    assert len(h.export_rows()) == 1


def test_reconcile_ignores_other_accounts_in_the_sepay_company(h: Harness) -> None:
    h.app.run_backfill()
    h.api.transactions = [_api_tx(h, timedelta(minutes=5), account_number="5555666677")]
    before = len(h.messenger.sent)
    h.app.reconcile()
    h.app.run_jobs()
    assert len(h.messenger.sent) == before
