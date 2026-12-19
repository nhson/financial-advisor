"""Seam 1: /xoadulieu wipes Son's data only after he types XOÁ (F5)."""

from datetime import timedelta

from support import Harness

from financial_advisor.domain.ledger import BankTransaction


def test_delete_first_explains_what_is_lost_and_that_sepay_is_untouched(h: Harness) -> None:
    h.say("/xoadulieu")
    text = h.messenger.last().text
    assert "XOÁ" in text
    assert "không thể hoàn tác" in text
    assert "SePay" in text
    for lost in ("giao dịch", "quy tắc phân loại", "ngân sách", "mục tiêu", "lịch sử trò chuyện"):
        assert lost in text


def test_typing_xoa_wipes_transactions_and_rules_but_the_bot_keeps_working(h: Harness) -> None:
    msg = h.bank(content="QUAN COM TAM BA GHIEN")
    h.tap(msg, "Đổi danh mục")
    h.tap(msg, "Giải trí")  # teaches a rule

    h.say("/xoadulieu")
    h.say("XOÁ")

    assert "Đã xoá" in h.messenger.last().text
    assert h.export_rows() == []
    assert h.app.interaction_log() == [("command", "2026-12-19")]  # only the /export after
    # Linked account and Telegram ID kept: a new transaction still arrives, the rule is gone.
    h.clock.advance(minutes=5)
    again = h.bank(content="QUAN COM TAM BA GHIEN")
    assert again.text.splitlines()[0] == "−45.000đ · Ăn uống"


def test_anything_but_xoa_cancels_the_delete(h: Harness) -> None:
    h.bank()
    h.say("/xoadulieu")
    h.say("xoá")  # not the exact word
    assert "huỷ" in h.messenger.last().text
    h.say("XOÁ")  # too late: the confirm step is gone
    assert len(h.export_rows()) == 1


def test_the_confirm_step_expires(h: Harness) -> None:
    h.bank()
    h.say("/xoadulieu")
    h.clock.advance(minutes=10)
    h.say("XOÁ")
    assert len(h.export_rows()) == 1


def test_reconciliation_does_not_bring_back_deleted_transactions(h: Harness) -> None:
    h.app.run_backfill()  # nothing to backfill yet; marks first run done
    h.bank(content="HIGHLANDS COFFEE")
    h.api.transactions = [
        BankTransaction(
            account_number="0123456789",
            direction="out",
            amount_vnd=45_000,
            occurred_at=h.clock.now - timedelta(hours=1),
            content="HIGHLANDS COFFEE",
            reference_code="FTOLD",
            balance_vnd=None,
            api_id="uuid-old",
        )
    ]
    h.say("/xoadulieu")
    h.say("XOÁ")
    h.clock.advance(hours=1)

    h.app.reconcile()
    h.app.run_jobs()

    assert h.export_rows() == []


def test_a_button_tap_also_cancels_the_delete(h: Harness) -> None:
    msg = h.bank()
    h.say("/xoadulieu")
    h.tap(msg, "Đổi danh mục")
    assert "huỷ" in h.messenger.last().text
    h.say("XOÁ")
    assert len(h.export_rows()) == 1
