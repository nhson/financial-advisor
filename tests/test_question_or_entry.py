"""Seam 1: telling a Câu hỏi from a Nhập tay, and handling each Telegram update once (F1.1, #39)."""

import threading
import unicodedata
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from support import (
    COACH_ANSWER,
    OWNER_ID,
    TELEGRAM_SECRET,
    Clock,
    Harness,
    Sent,
    labels,
    make_harness,
    old_database,
)

from financial_advisor import db as storage
from financial_advisor.ports import MessageKind, ParsedEntry

ENTRY, QUESTION = "Ghi khoản này", "Trả lời câu hỏi"


START = Clock().now


def say(h: Harness, text: str) -> Sent:
    before = len(h.messenger.sent)
    assert h.say(text).status_code == 200
    assert len(h.messenger.sent) == before + 1, h.messenger.texts()[before:]
    return h.messenger.last()


def deliver(h: Harness, update: dict[str, Any]) -> int:
    """One delivery of exactly this update, id included."""
    headers = {"X-Telegram-Bot-Api-Secret-Token": TELEGRAM_SECRET}
    response = h.client.post("/webhooks/telegram", json=update, headers=headers)
    h.app.coach.wait()
    return int(response.status_code)


def message(update_id: int, text: str, sent: datetime = START) -> dict[str, Any]:
    sender = {"id": OWNER_ID, "is_bot": False, "first_name": "Son"}
    chat = {"id": OWNER_ID, "type": "private"}
    body = {"message_id": 1, "from": sender, "chat": chat, "date": int(sent.timestamp())}
    return {"update_id": update_id, "message": {**body, "text": text}}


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
    "co nen mua ao 500.000đ khong",
    "mua điện thoại 5tr khong",
    "THÁNG 11 TIÊU BAO NHIÊU",
    unicodedata.normalize("NFD", "có nên mua 5tr không"),
    # requests: the coach says where to do it
    "đặt ngân sách cà phê thành 300k giúp mình",
    "ngan sach an uong 2tr",
    "xoá khoản cafe 45k",
    "đổi danh mục khoản 45k sang ăn uống",
    "đặt hạn mức cà phê 300k",
    "đặt giới hạn ăn uống 1tr2",
    "tăng cà phê lên 500k",
    "xoá cafe 45k",
    "xoá giúp khoản cafe 45k",
    "huỷ khoản 45k",
    "bỏ khoản 45k hôm qua",
    "đổi cafe 45k sang ăn uống",
    "tìm các khoản trên 500k",
    "liệt kê các khoản trên 500k",
    "5 khoản lớn nhất",
    "nhắc mình trả tiền nhà 5tr",
    "mua điện thoại 5tr được ko",
    "muốn mua điện thoại 5tr",
]


JAR_REQUESTS = [
    "thêm mục tiêu laptop 24tr",
    "kết thúc mục tiêu laptop 24tr",
    "sua muc tieu laptop thanh 30tr",
    "bỏ 1tr vào hũ giáo dục",
    "hũ Hưởng thụ đủ mua giày 1tr",
    "đổi tỷ lệ hũ Hưởng thụ thành 15%",
    "bo 1tr vao hu giao duc",
    "chuyen 500k vao quy khan cap",
]


@pytest.mark.parametrize("text", [*QUESTIONS, *JAR_REQUESTS])
def test_a_question_with_a_number_is_not_saved(h: Harness, text: str) -> None:
    h.reader.answer = MessageKind.QUESTION
    say(h, "/ngansach an uong 1tr")
    chi, budgets = say(h, "/chi").text, say(h, "/ngansach").text

    assert say(h, text).text == COACH_ANSWER

    assert h.reader.requests == [text]
    assert h.export_rows() == []
    assert (say(h, "/chi").text, say(h, "/ngansach").text) == (chi, budgets)


@pytest.mark.parametrize(
    "text",
    [
        "cafe 45k",
        "sữa chua 30k",
        "đi chùa 50k",
        "thang máy 20k",
        "stop 5k",
        "phở 2 tô 90k",
        "sửa xe 200k",
        "giúp việc 500k",
        "hủ tiếu 45k",
        "hu tieu 45k",
    ],
)
def test_an_entry_without_a_question_sign_needs_no_check(h: Harness, text: str) -> None:
    assert say(h, text).text.startswith("Đã ghi: −")
    assert h.reader.requests == []


def test_a_question_without_a_number_needs_no_check(h: Harness) -> None:
    assert say(h, "tháng này tiêu bao nhiêu?").text == COACH_ANSWER
    assert h.reader.requests == []


@pytest.mark.parametrize(
    ("text", "first_line"),
    [
        ("cà phê không đường 35k", "Đã ghi: −35.000đ · Cà phê"),
        ("tiền nhà tháng 12 5tr", "Đã ghi: −5.000.000đ · Nhà ở & Hoá đơn"),
        ("cà phê hũ 50k", "Đã ghi: −50.000đ · Cà phê"),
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
    assert say(h, "covid19").text == COACH_ANSWER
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

    assert h.messenger.last().text == COACH_ANSWER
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


@pytest.mark.parametrize("wait_minutes", [0, 6])
def test_a_budget_amount_whose_reply_failed_is_not_spending(h: Harness, wait_minutes: int) -> None:
    h.tap(say(h, "/ngansach"), "Cà phê")
    h.messenger.fail_next = 1
    update = message(900, "500k")
    deliver(h, update)
    h.clock.advance(minutes=wait_minutes)

    deliver(h, update)

    assert "• Cà phê: 0đ / 500.000đ (0%)" in say(h, "/ngansach").text
    assert h.export_rows() == []


def test_a_wipe_whose_reply_failed_is_not_repeated(h: Harness) -> None:
    say(h, "/xoadulieu")
    h.messenger.fail_next = 1
    update = message(900, "XOÁ")
    deliver(h, update)
    h.clock.advance(minutes=1)
    h.bank(content="HIGHLANDS")

    deliver(h, update)

    assert "Đã huỷ" not in say(h, "/chi").text
    assert len(h.export_rows()) == 1


def test_an_alert_that_failed_comes_with_the_retry(h: Harness) -> None:
    say(h, "/ngansach ca phe 50k")
    h.messenger.fail_once_containing = "đã chi"
    with pytest.raises(ConnectionError):
        deliver(h, message(900, "cafe 45k"))
    count = len(h.messenger.sent)

    assert deliver(h, message(900, "cafe 45k")) == 200

    (alert,) = h.messenger.sent[count:]  # "Đã ghi" went out the first time
    assert "đã chi 45.000đ" in alert.text
    assert len(h.export_rows()) == 1


class Killed(BaseException):
    """The process dies: no handler of ours sees it."""


def die_once(fake: Any, method: str) -> None:
    works = getattr(fake, method)

    def dying(*_: Any, **__: Any) -> Any:
        setattr(fake, method, works)
        raise Killed

    setattr(fake, method, dying)


@pytest.mark.parametrize("where", ["while categorising", "while replying"])
@pytest.mark.parametrize("tapped", [False, True])
def test_a_crash_half_way_neither_loses_nor_repeats_an_entry(
    h: Harness, tmp_path: Path, where: str, tapped: bool
) -> None:
    update = message(900, "zzz 45k")
    if tapped:
        update = button(900, say(h, "zzz 45k chưa"), ENTRY)
    if where == "while categorising":
        die_once(h.classifier, "classify")
    else:
        die_once(h.messenger, "send_message")
    with pytest.raises((Killed, BaseExceptionGroup)):
        deliver(h, update)
    again = make_harness(tmp_path)  # the process starts again on the same database
    again._update_id = h._update_id  # Telegram goes on counting

    assert deliver(again, update) == 200

    assert "Đã ghi: −45.000đ" in again.messenger.last().text
    assert len(again.export_rows()) == 1
    count = len(again.messenger.sent)
    deliver(again, {**update, "update_id": 901}) if tapped else deliver(again, update)
    assert len(again.messenger.sent) == count


def during(fake: Any, method: str, act: Callable[[], None]) -> None:
    """Run ``act`` in the middle of the next call to this fake."""
    works = getattr(fake, method)

    def slow(*args: Any, **kwargs: Any) -> Any:
        setattr(fake, method, works)
        act()
        return works(*args, **kwargs)

    setattr(fake, method, slow)


def elsewhere(act: Callable[[], Any]) -> None:
    thread = threading.Thread(target=act)
    thread.start()
    thread.join(timeout=5)
    assert not thread.is_alive()


def test_a_repeat_while_the_first_is_handled_is_told_to_come_back(h: Harness) -> None:
    seen: list[int] = []
    update = message(900, "zzz 45k")
    during(
        h.classifier,
        "classify",
        lambda: elsewhere(lambda: seen.append(deliver(h, update))),
    )

    assert deliver(h, update) == 200

    assert seen == [503]  # so that Telegram keeps the message until the first has succeeded
    assert deliver(h, update) == 200
    assert len(h.messenger.sent) == 1 and len(h.export_rows()) == 1


def test_a_second_tap_while_the_first_is_handled_does_nothing(h: Harness) -> None:
    asked = say(h, "zzz 45k chưa")
    during(
        h.classifier,
        "classify",
        lambda: elsewhere(lambda: deliver(h, button(901, asked, ENTRY))),
    )
    deliver(h, button(900, asked, ENTRY))
    assert len(h.export_rows()) == 1


@pytest.mark.parametrize("tapped", [False, True])
def test_a_wipe_meanwhile_leaves_nothing_behind(h: Harness, tapped: bool) -> None:
    def wipe() -> None:
        h.clock.advance(seconds=1)
        deliver(h, message(910, "/xoadulieu"))
        deliver(h, message(911, "XOÁ"))

    asked = say(h, "zzz 45k chưa") if tapped else None
    fake, method = (h.classifier, "classify") if tapped else (h.reader, "read")
    during(fake, method, lambda: elsewhere(wipe))

    deliver(h, button(900, asked, ENTRY) if asked else message(900, "zzz 45k chưa"))

    assert "Đã xoá toàn bộ dữ liệu" in h.messenger.last().text
    assert h.export_rows() == []


@pytest.mark.parametrize("held", [False, True])
def test_an_entry_is_dated_when_it_was_sent(h: Harness, held: bool) -> None:
    sent = h.clock.now  # 19/12 in Vietnam
    h.clock.advance(hours=15)  # it arrives after midnight, once the server is back
    deliver(h, message(900, "hôm qua cafe 45k" + (" chưa" if held else ""), sent))
    if held:
        h.tap(h.messenger.last(), ENTRY)
    assert "· 18/12" in h.messenger.last().text.splitlines()[0]
    assert sent + timedelta(hours=15) == h.clock.now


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
