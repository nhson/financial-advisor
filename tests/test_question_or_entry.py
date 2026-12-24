"""Seam 1: telling a Câu hỏi from a Nhập tay, and handling each Telegram update once (F1.1, #39)."""

from pathlib import Path
from typing import Any

import pytest
from support import OWNER_ID, TELEGRAM_SECRET, Harness, Sent, labels, make_harness
from test_web_categories import old_database

from financial_advisor import db as storage
from financial_advisor.ports import MessageKind, ParsedEntry

HELP = "Hiện mình mới làm được mấy việc này"
ENTRY, QUESTION = "Ghi khoản này", "Trả lời câu hỏi"


def say(h: Harness, text: str) -> Sent:
    before = len(h.messenger.sent)
    assert h.say(text).status_code == 200
    assert len(h.messenger.sent) == before + 1, h.messenger.texts()[before:]
    return h.messenger.last()


def deliver(h: Harness, update: dict[str, Any]) -> int:
    """One delivery of exactly this update, id included."""
    headers = {"X-Telegram-Bot-Api-Secret-Token": TELEGRAM_SECRET}
    response = h.client.post("/webhooks/telegram", json=update, headers=headers)
    return int(response.status_code)


def message(update_id: int, text: str) -> dict[str, Any]:
    sender = {"id": OWNER_ID, "is_bot": False, "first_name": "Son"}
    chat = {"id": OWNER_ID, "type": "private"}
    body = {"message_id": 1, "from": sender, "chat": chat, "date": 0, "text": text}
    return {"update_id": update_id, "message": body}


def button(update_id: int, sent: Sent, label: str) -> dict[str, Any]:
    data = next(b.data for row in sent.keyboard or [] for b in row if b.text == label)
    callback = {
        "id": f"cb{update_id}",
        "from": {"id": OWNER_ID, "is_bot": False, "first_name": "Son"},
        "message": {"message_id": sent.message_id, "chat": {"id": OWNER_ID, "type": "private"}},
        "data": data,
    }
    return {"update_id": update_id, "callback_query": callback}


# --- recognising ----------------------------------------------------------------------------------

QUESTIONS = [
    "tháng 11 tiêu bao nhiêu",
    "có nên mua điện thoại 5tr không?",
    "Ăn uống tháng này vượt 3tr chưa",
    "top 5 khoản lớn nhất",
    "còn 500k thì tiêu gì?",
    "để dành 20tr được không",
    "thang 11 tieu bao nhieu",
    "co nen mua 5tr khong",
]


@pytest.mark.parametrize("text", QUESTIONS)
def test_a_question_with_a_number_is_not_saved(h: Harness, text: str) -> None:
    h.reader.answer = MessageKind.QUESTION
    say(h, "/ngansach an uong 1tr")
    chi, budgets = say(h, "/chi").text, say(h, "/ngansach").text

    assert say(h, text).text.startswith(HELP)

    assert h.reader.requests == [text]
    assert h.export_rows() == []
    assert (say(h, "/chi").text, say(h, "/ngansach").text) == (chi, budgets)


@pytest.mark.parametrize(
    "text", ["cafe 45k", "sữa chua 30k", "đi chùa 50k", "thang máy 20k", "stop 5k", "phở 2 tô 90k"]
)
def test_an_entry_without_a_question_sign_needs_no_check(h: Harness, text: str) -> None:
    assert say(h, text).text.startswith("Đã ghi: −")
    assert h.reader.requests == []


def test_a_question_without_a_number_needs_no_check(h: Harness) -> None:
    assert say(h, "tháng này tiêu bao nhiêu?").text.startswith(HELP)
    assert h.reader.requests == []


@pytest.mark.parametrize(
    ("text", "first_line"),
    [
        ("cà phê không đường 35k", "Đã ghi: −35.000đ · Cà phê"),
        ("tiền nhà tháng 12 5tr", "Đã ghi: −5.000.000đ · Nhà ở & Hoá đơn"),
    ],
)
def test_an_entry_that_looks_like_a_question_is_saved(
    h: Harness, text: str, first_line: str
) -> None:
    h.reader.answer = MessageKind.ENTRY

    assert say(h, text).text.splitlines()[0] == first_line
    assert len(h.export_rows()) == 1


def test_long_numbers_are_masked_for_the_check(h: Harness) -> None:
    say(h, "chuyển 0123456789 5tr chưa?")
    assert h.reader.requests == ["chuyển ****6789 5tr chưa?"]


def test_what_the_entry_parser_finds_no_entry_in_is_a_question(h: Harness) -> None:
    h.parser.answer = None
    assert say(h, "covid19").text.startswith(HELP)
    assert h.export_rows() == []


# --- unsure ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("down", [False, True])
def test_unsure_asks_and_saves_nothing(h: Harness, down: bool) -> None:
    h.reader.fail_next = int(down)

    asked = say(h, "cafe không 45k")

    assert labels(asked) == [ENTRY, QUESTION]
    assert "cafe không 45k" in asked.text
    datas = [b.data for row in asked.keyboard or [] for b in row]
    assert not any("cafe" in d for d in datas) and all(len(d) <= 64 for d in datas)
    assert h.export_rows() == []


def test_ghi_khoan_nay_saves_it_once_as_of_when_it_was_typed(h: Harness) -> None:
    asked = say(h, "cafe không 45k")
    h.clock.advance(hours=20)  # the next day in Vietnam

    h.tap(asked, ENTRY)

    saved = h.messenger.last()
    assert saved.text.splitlines()[0] == "Đã ghi: −45.000đ · Cà phê · 19/12"
    assert labels(saved) == ["Đổi danh mục", "Xoá"]
    assert not h.messenger.last_edit().keyboard
    count = len(h.messenger.sent)
    for label in (ENTRY, QUESTION):  # an old copy of the message still shows the buttons
        deliver(h, button(900 + len(label), asked, label))
    assert len(h.messenger.sent) == count
    (row,) = h.export_rows()
    assert row["Số tiền (VND)"] == "45000"


def test_tra_loi_cau_hoi_is_a_question(h: Harness) -> None:
    asked = say(h, "cafe 45k không")

    h.tap(asked, QUESTION)

    assert h.messenger.last().text.startswith(HELP)
    assert not h.messenger.last_edit().keyboard
    assert h.export_rows() == []


def test_a_held_text_without_an_entry_asks_to_retype(h: Harness) -> None:
    asked = say(h, "covid19 chưa?")
    h.tap(asked, ENTRY)
    assert h.messenger.last().text.startswith("Mình chưa đọc được")


@pytest.mark.parametrize("cleaned", [False, True])
def test_held_messages_expire(h: Harness, cleaned: bool) -> None:
    asked = say(h, "cafe không 45k")
    h.clock.advance(hours=24, minutes=1)
    if cleaned:
        h.app.clean_up()

    h.tap(asked, ENTRY)

    assert "quá 24 giờ" in h.messenger.last().text
    count = len(h.messenger.sent)
    deliver(h, button(900, asked, ENTRY))
    assert len(h.messenger.sent) == count
    assert h.export_rows() == []


def test_a_wipe_removes_held_messages(h: Harness) -> None:
    asked = say(h, "cafe không 45k")
    say(h, "/xoadulieu")
    say(h, "XOÁ")
    say(h, "phở không 60k")  # a newer one must not answer to the old buttons
    count = len(h.messenger.sent)

    h.tap(asked, ENTRY)

    assert len(h.messenger.sent) == count
    assert h.export_rows() == []


def test_a_failed_reply_keeps_the_held_message(h: Harness) -> None:
    asked = say(h, "cafe không 45k")
    update = button(900, asked, ENTRY)
    h.messenger.fail_once_containing = "Đã ghi"
    with pytest.raises(ConnectionError):
        deliver(h, update)

    assert deliver(h, update) == 200

    assert "Đã ghi: −45.000đ" in h.messenger.last().text
    assert len(h.export_rows()) == 1


# --- what must stay as it was -----------------------------------------------------------------


def test_waits_come_before_the_question_check(h: Harness) -> None:
    h.tap(say(h, "/ngansach"), "Cà phê")
    assert "Ngân sách Cà phê: 500.000đ" in say(h, "500k").text
    say(h, "/xoadulieu")
    assert "Đã huỷ" in say(h, "xoá 1 phần được không?").text
    assert h.reader.requests == []


# --- each update once ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["cafe 45k", "/chi", "tháng 11 tiêu bao nhiêu"])
def test_a_message_delivered_twice_is_handled_once(h: Harness, text: str) -> None:
    for _ in range(2):
        assert deliver(h, message(900, text)) == 200
    assert len(h.messenger.sent) == 1

    deliver(h, message(901, text))
    assert len(h.messenger.sent) == 2


def test_a_button_delivered_twice_is_handled_once(h: Harness) -> None:
    listed = say(h, "/ngansach")
    update = button(900, listed, "Cà phê")
    count = len(h.messenger.sent)
    for _ in range(2):
        assert deliver(h, update) == 200
    assert len(h.messenger.sent) == count + 1


def test_old_update_ids_are_forgotten(h: Harness) -> None:
    deliver(h, message(900, "/chi"))
    h.clock.advance(days=1)
    h.app.clean_up()
    deliver(h, message(900, "/chi"))
    assert len(h.messenger.sent) == 1  # Telegram may still repeat it

    h.clock.advance(days=7)
    h.app.clean_up()
    deliver(h, message(900, "/chi"))
    assert len(h.messenger.sent) == 2


def test_a_failed_update_is_handled_when_it_comes_again_without_saving_twice(h: Harness) -> None:
    h.messenger.fail_next = 1
    with pytest.raises(ConnectionError):
        deliver(h, message(900, "cafe 45k"))

    assert deliver(h, message(900, "cafe 45k")) == 200

    assert "Đã ghi: −45.000đ" in h.messenger.last().text
    assert len(h.export_rows()) == 1


def test_a_budget_amount_whose_reply_failed_is_not_spending(h: Harness) -> None:
    h.tap(say(h, "/ngansach"), "Cà phê")
    h.messenger.fail_next = 1
    with pytest.raises(ConnectionError):
        deliver(h, message(900, "500k"))

    assert deliver(h, message(900, "500k")) == 200

    assert "Ngân sách Cà phê: 500.000đ" in h.messenger.last().text
    assert h.export_rows() == []


def test_an_alert_that_fails_does_not_save_the_entry_twice(h: Harness) -> None:
    say(h, "/ngansach ca phe 50k")
    h.messenger.fail_once_containing = "đã chi"
    for _ in range(2):
        assert deliver(h, message(900, "cafe 45k")) == 200

    assert len(h.export_rows()) == 1
    deliver(h, message(901, "cafe 1k"))
    assert "đã chi 46.000đ" in h.messenger.last().text  # the alert comes with the next entry


# --- the release itself -------------------------------------------------------------------------


def test_the_upgrade_keeps_everything(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    old_database(tmp_path / "app.db")
    with monkeypatch.context() as patch:  # what production runs today
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:6])
        storage.Database(tmp_path / "app.db").migrate()

    h = make_harness(tmp_path)

    assert "• Cà phê: 25.000đ / 500.000đ (5%)" in say(h, "/ngansach").text
    assert len(h.export_rows()) == 2
    h.tap(say(h, "cafe không 45k"), ENTRY)
    assert len(h.export_rows()) == 3


def test_several_entries_in_one_held_message(h: Harness) -> None:
    h.parser.answer = [ParsedEntry("out", 45_000, "cafe"), ParsedEntry("out", 30_000, "phở")]
    asked = say(h, "cafe 45k phở 30k không")
    h.tap(asked, ENTRY)
    assert "Đã ghi 2 khoản" in h.messenger.last().text
