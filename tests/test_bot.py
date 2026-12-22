"""Seam 1: the Telegram edge (lock, /start, free text, /export, interaction log)."""

import re

from support import OWNER_ID, STRANGER_ID, Harness


def test_bot_ignores_everyone_but_son_without_any_reply(h: Harness) -> None:
    for text in ("/start", "/export", "xin chào"):
        assert h.say(text, from_id=STRANGER_ID).status_code == 200
    assert h.messenger.sent == []
    assert h.messenger.documents == []
    assert h.app.interaction_log() == []


def test_telegram_requests_without_the_secret_token_are_refused(h: Harness) -> None:
    assert h.say("/start", secret="wrong").status_code == 403
    assert h.messenger.sent == []


def test_start_welcomes_discloses_ai_and_recommends_two_step_verification(h: Harness) -> None:
    h.say("/start")
    text = h.messenger.last().text
    assert h.messenger.last().chat_id == OWNER_ID
    assert "AI" in text
    assert "xác minh hai bước" in text


def test_free_text_gets_a_what_i_can_do_reply(h: Harness) -> None:
    h.say("tháng này tiêu bao nhiêu?")
    text = h.messenger.last().text
    assert "/export" in text and "/xoadulieu" in text


def test_export_sends_an_excel_friendly_csv_of_all_transactions(h: Harness) -> None:
    h.bank(content="HIGHLANDS COFFEE 19036123456789", transferAmount=45_000)
    h.bank(transferType="in", transferAmount=150_000, content="NGUYEN VAN B tra tien")

    rows = h.export_rows()

    doc = h.messenger.documents[-1]
    assert doc.chat_id == OWNER_ID
    assert doc.filename.endswith(".csv")
    assert list(rows[0]) == [
        "Ngày giờ",
        "Chiều",
        "Số tiền (VND)",
        "Danh mục",
        "Loại",
        "Danh mục hoàn tiền",
        "Nội dung",
        "Nguồn",
    ]
    coffee, repayment = rows
    assert coffee["Nguồn"] == "TPBank cá nhân"
    assert coffee["Ngày giờ"] == "2026-12-19 10:00"  # Vietnam time
    assert (coffee["Chiều"], coffee["Số tiền (VND)"]) == ("Tiền ra", "45000")
    assert (coffee["Danh mục"], coffee["Loại"]) == ("Cà phê", "Chi tiêu")
    assert "****6789" in coffee["Nội dung"]
    assert re.search(r"\d{6,}", coffee["Nội dung"]) is None
    assert (repayment["Chiều"], repayment["Loại"]) == ("Tiền vào", "Thu nhập")


def test_every_interaction_son_starts_is_logged_with_its_date(h: Harness) -> None:
    msg = h.bank()
    h.say("/start")
    h.say("xin chào")
    h.tap(msg, "Đổi danh mục")

    assert h.app.interaction_log() == [
        ("command", "2026-12-19"),
        ("message", "2026-12-19"),
        ("button", "2026-12-19"),
    ]
