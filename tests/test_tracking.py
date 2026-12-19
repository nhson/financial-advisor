"""Seam 1: bank transactions arrive by webhook and reach Son in Telegram (F2)."""

import re
from datetime import UTC, datetime

from support import OWNER_ID, TEST_MODE_SECRET, Harness, labels


def test_money_out_arrives_categorised_with_fix_buttons(h: Harness) -> None:
    msg = h.bank(transferType="out", transferAmount=45_000, content="HIGHLANDS COFFEE LE LOI")

    assert msg.chat_id == OWNER_ID
    assert msg.text.splitlines()[0] == "−45.000đ · Cà phê"
    assert "HIGHLANDS COFFEE LE LOI" in msg.text
    assert "Số dư: 12.455.000đ" in msg.text
    assert labels(msg) == ["Đổi danh mục", "Chuyển nội bộ"]


def test_wrong_or_stale_signature_is_rejected_and_nothing_is_stored(h: Harness) -> None:
    payload = h.sepay_payload()
    assert h.post_sepay(payload, secret="forged").status_code == 401
    stale = int(h.clock.now.timestamp()) - 301
    assert h.post_sepay(payload, timestamp=stale).status_code == 401
    h.app.run_jobs()

    assert h.messenger.sent == []
    assert h.export_rows() == []


def test_sepay_gets_exactly_success_true(h: Harness) -> None:
    response = h.post_sepay(h.sepay_payload())
    assert response.status_code == 200
    assert response.json() == {"success": True}


def test_duplicate_delivery_gives_one_message_and_one_record(h: Harness) -> None:
    payload = h.sepay_payload()
    for _ in range(3):
        assert h.post_sepay(payload).json() == {"success": True}
    h.app.run_jobs()

    assert len(h.messenger.sent) == 1
    assert len(h.export_rows()) == 1


def test_money_in_shows_income_and_in_buttons_without_balance_when_bank_sends_none(
    h: Harness,
) -> None:
    msg = h.bank(
        transferType="in",
        transferAmount=150_000,
        accumulated=0,
        content="NGUYEN VAN B tra tien an toi",
    )

    assert msg.text.splitlines()[0] == "+150.000đ · Thu nhập"
    assert "Số dư" not in msg.text
    assert labels(msg) == ["Đổi danh mục", "Chuyển nội bộ", "Hoàn tiền"]


def test_account_numbers_are_masked_in_messages(h: Harness) -> None:
    msg = h.bank(content="CK den 19036123456789 MOMO")
    assert "19036123456789" not in msg.text
    assert "****6789" in msg.text


def test_unknown_account_is_stored_not_processed_and_son_is_alerted(h: Harness) -> None:
    assert h.post_sepay(h.sepay_payload(accountNumber="9988776655")).status_code == 200
    h.app.run_jobs()

    assert len(h.messenger.sent) == 1
    alert = h.messenger.last()
    assert alert.text.startswith("⚠️")
    assert "****6655" in alert.text and "9988776655" not in alert.text
    assert alert.silent is False
    assert h.export_rows() == []


def test_unmatched_memo_goes_to_the_ai_with_masked_memo_and_formatted_amount(h: Harness) -> None:
    h.classifier.answer = "Mua sắm"
    msg = h.bank(content="TT DON HANG 123456789 TK 0987654321 XYZ STORE", transferAmount=2_350_000)

    assert msg.text.splitlines()[0] == "−2.350.000đ · Mua sắm"
    (request,) = h.classifier.requests
    sent_to_llm = f"{request.memo} {request.amount_text}"
    assert re.search(r"\d{6,}", sent_to_llm) is None
    assert request.amount_text == "2.350.000đ"
    assert "Khác" in request.categories


def test_keyword_match_does_not_call_the_ai(h: Harness) -> None:
    h.bank(content="GRAB HCM 25/12")
    assert h.classifier.requests == []


def test_ai_unsure_or_unavailable_files_under_khac(h: Harness) -> None:
    h.classifier.answer = None
    msg = h.bank(content="CHUYEN KHOAN ABC")
    assert msg.text.splitlines()[0] == "−45.000đ · Khác"
    assert labels(msg) == ["Đổi danh mục", "Chuyển nội bộ"]


def test_messages_are_silent_during_quiet_hours(h: Harness) -> None:
    h.clock.now = datetime(2026, 12, 19, 16, 30, tzinfo=UTC)  # 23:30 in Vietnam
    assert h.bank().silent is True
    h.clock.now = datetime(2026, 12, 19, 1, 30, tzinfo=UTC)  # 08:30 in Vietnam
    assert h.bank().silent is False


def test_failed_send_is_retried_and_five_failures_alert_son(h: Harness) -> None:
    h.messenger.fail_next = 1
    assert h.post_sepay(h.sepay_payload()).status_code == 200
    h.app.run_jobs()
    assert h.messenger.sent == []

    h.clock.advance(minutes=3)
    h.app.run_jobs()
    assert len(h.messenger.sent) == 1  # retried, sent once

    h.messenger.fail_next = 5
    assert h.post_sepay(h.sepay_payload()).status_code == 200
    for _ in range(5):
        h.app.run_jobs()
        h.clock.advance(hours=1)
    h.app.run_jobs()
    assert h.messenger.last().text.startswith("⚠️")
    assert "5 lần" in h.messenger.last().text


def test_sepay_test_mode_uses_its_own_path_and_secret_and_keeps_real_data_clean(
    h: Harness,
) -> None:
    payload = h.sepay_payload(content="GIAO DICH THU")
    assert h.post_sepay(payload, path="/webhooks/sepay-test").status_code == 401  # live secret
    response = h.post_sepay(payload, path="/webhooks/sepay-test", secret=TEST_MODE_SECRET)
    assert response.json() == {"success": True}
    h.test_app.run_jobs()
    h.app.run_jobs()

    assert h.messenger.last().text.startswith("🧪 THỬ NGHIỆM\n−45.000đ")
    assert h.export_rows() == []  # the real data has no test transaction


def test_ai_outage_is_retried_instead_of_filing_under_khac(h: Harness) -> None:
    h.classifier.fail_next = 1
    h.classifier.answer = "Mua sắm"
    assert h.post_sepay(h.sepay_payload(content="XYZ STORE")).status_code == 200
    h.app.run_jobs()
    assert h.messenger.sent == []

    h.clock.advance(minutes=3)
    h.app.run_jobs()
    assert h.messenger.last().text.splitlines()[0] == "−45.000đ · Mua sắm"
