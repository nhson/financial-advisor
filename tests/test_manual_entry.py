"""Seam 1: Nhập tay, Son types what he spent (F3 slice 1, spec #10)."""

from datetime import date

import pytest
from support import Harness, Sent, labels

from financial_advisor.ports import ParsedEntry

# The PRD acceptance sample: (typed, first reply line). 9 of 10 must be right; we require all 10.
SAMPLE = [
    ("cafe 45k", "Đã ghi: −45.000đ · Cà phê"),
    ("phở 2 tô 90k", "Đã ghi: −90.000đ · Ăn uống"),
    ("grab 32.000", "Đã ghi: −32.000đ · Di chuyển"),
    ("đổ xăng 80k", "Đã ghi: −80.000đ · Di chuyển"),
    ("tiền nhà 5tr", "Đã ghi: −5.000.000đ · Nhà ở & Hoá đơn"),
    ("hôm qua siêu thị 356k", "Đã ghi: −356.000đ · Đi chợ/Siêu thị · 18/12"),
    ("cafe 45", "Đã ghi: −45.000đ · Cà phê"),
    ("quà cưới 500k", "Đã ghi: −500.000đ · Gia đình & Hiếu hỉ"),
    ("12/12 thuốc 120k", "Đã ghi: −120.000đ · Sức khoẻ · 12/12"),
]


def entry(h: Harness, text: str) -> Sent:
    before = len(h.messenger.sent)
    assert h.say(text).status_code == 200
    assert len(h.messenger.sent) == before + 1, h.messenger.texts()[before:]
    return h.messenger.last()


@pytest.mark.parametrize(("text", "first_line"), SAMPLE)
def test_acceptance_sample_money_out(h: Harness, text: str, first_line: str) -> None:
    reply = entry(h, text)

    assert reply.text.splitlines()[0] == first_line
    assert labels(reply) == ["Đổi danh mục", "Xoá"]
    assert h.classifier.requests == []  # the keyword list knows all of these
    assert h.parser.requests == []  # and the pattern reads them without the LLM


def test_acceptance_sample_money_in_refund(h: Harness) -> None:
    reply = entry(h, "+150k Minh trả tiền ăn")
    assert reply.text.splitlines()[0] == "Đã ghi: +150.000đ · Thu nhập"
    assert labels(reply) == ["Thu nhập", "Lương", "Hoàn tiền", "Chuyển nội bộ", "Xoá"]

    h.tap(reply, "Hoàn tiền")
    h.tap(reply, "Ăn uống")

    assert h.messenger.last_edit().text.splitlines()[0] == (
        "Đã ghi: +150.000đ · Hoàn tiền · Ăn uống"
    )
    row = h.export_rows()[0]
    assert (row["Chiều"], row["Loại"], row["Danh mục hoàn tiền"]) == (
        "Tiền vào",
        "Hoàn tiền",
        "Ăn uống",
    )


def test_entry_is_saved_with_the_memo_and_source(h: Harness) -> None:
    reply = entry(h, "cafe 45k")
    assert reply.text.splitlines()[1] == "cafe"
    assert reply.silent is False

    row = h.export_rows()[0]
    assert (row["Số tiền (VND)"], row["Danh mục"], row["Nội dung"], row["Nguồn"]) == (
        "45000",
        "Cà phê",
        "cafe",
        "Nhập tay",
    )


def test_reply_makes_a_sound_even_in_quiet_hours(h: Harness) -> None:
    h.clock.advance(hours=13)  # 23:00 in Vietnam
    assert entry(h, "cafe 45k").silent is False


def test_text_without_an_amount_still_gets_the_help_reply(h: Harness) -> None:
    reply = entry(h, "xin chào")
    assert "Gõ 'cafe 45k' để ghi chi tiêu" in reply.text
    assert h.export_rows() == []


def test_start_mentions_typing_entries(h: Harness) -> None:
    assert "Gõ 'cafe 45k' để ghi chi tiêu" in entry(h, "/start").text


def test_several_entries_in_one_message_get_one_reply(h: Harness) -> None:
    reply = entry(h, "cafe 45k, phở 50k\n12/12 thuốc 120k")

    assert reply.text.splitlines() == [
        "Đã ghi 3 khoản:",
        "1. −45.000đ · Cà phê · cafe",
        "2. −50.000đ · Ăn uống · phở",
        "3. −120.000đ · Sức khoẻ · 12/12 · thuốc",
    ]
    assert labels(reply) == [
        "Đổi danh mục 1",
        "Xoá 1",
        "Đổi danh mục 2",
        "Xoá 2",
        "Đổi danh mục 3",
        "Xoá 3",
    ]
    assert len(h.export_rows()) == 3


def test_xoa_deletes_at_once_and_edits_the_reply(h: Harness) -> None:
    reply = entry(h, "cafe 45k")
    h.tap(reply, "Xoá")

    edit = h.messenger.last_edit()
    assert edit.message_id == reply.message_id
    assert edit.text == "Đã xoá: −45.000đ · cafe"
    assert not edit.keyboard
    assert h.export_rows() == []


def test_xoa_one_of_several_keeps_the_others(h: Harness) -> None:
    reply = entry(h, "cafe 45k, phở 50k")
    h.tap(reply, "Xoá 1")

    edit = h.messenger.last_edit()
    assert edit.text.splitlines() == [
        "Đã ghi 1 khoản:",
        "1. −50.000đ · Ăn uống · phở",
        "Đã xoá: −45.000đ · cafe",
    ]
    assert labels(edit) == ["Đổi danh mục 1", "Xoá 1"]
    assert [r["Nội dung"] for r in h.export_rows()] == ["phở"]


def test_bank_transactions_have_no_xoa(h: Harness) -> None:
    msg = h.bank()
    assert "Xoá" not in labels(msg)


def test_a_category_fix_on_an_entry_is_learned(h: Harness) -> None:
    reply = entry(h, "bánh tráng trộn 25k")  # no keyword: the classifier says Mua sắm
    assert reply.text.splitlines()[0] == "Đã ghi: −25.000đ · Mua sắm"

    h.tap(reply, "Đổi danh mục")
    h.tap(reply, "Ăn uống")
    assert h.messenger.last_edit().text.splitlines()[0] == "Đã ghi: −25.000đ · Ăn uống"
    assert labels(h.messenger.last_edit()) == ["Đổi danh mục", "Xoá"]
    h.classifier.requests.clear()

    again = entry(h, "bánh tráng trộn 30k")
    assert again.text.splitlines()[0] == "Đã ghi: −30.000đ · Ăn uống"
    assert h.classifier.requests == []


def test_fixing_one_of_several_entries_keeps_the_list(h: Harness) -> None:
    reply = entry(h, "cafe 45k, bánh tráng 25k")
    h.tap(reply, "Đổi danh mục 2")
    h.tap(reply, "Ăn uống")

    assert h.messenger.last_edit().text.splitlines() == [
        "Đã ghi 2 khoản:",
        "1. −45.000đ · Cà phê · cafe",
        "2. −25.000đ · Ăn uống · bánh tráng",
    ]


def test_entry_after_a_matching_bank_transaction_is_flagged_but_saved(h: Harness) -> None:
    h.bank(content="HIGHLANDS COFFEE LE LOI", transferAmount=45_000)  # 10:00
    h.clock.advance(minutes=30)

    reply = entry(h, "cafe 45k")

    assert "Có thể trùng với giao dịch TPBank lúc 10:00" in reply.text
    assert len(h.export_rows()) == 2


def test_bank_transaction_after_a_matching_entry_is_flagged_with_xoa_for_the_entry(
    h: Harness,
) -> None:
    reply = entry(h, "cafe 45k")  # 10:00
    h.clock.advance(minutes=2)

    msg = h.bank(content="HIGHLANDS COFFEE LE LOI", transferAmount=45_000)

    assert "Có thể trùng với khoản nhập tay 'cafe' lúc 10:00" in msg.text
    assert labels(msg) == ["Đổi danh mục", "Chuyển nội bộ", "Xoá khoản nhập tay"]

    h.tap(msg, "Xoá khoản nhập tay")
    edits = {e.message_id: e for e in h.messenger.edits}
    assert edits[reply.message_id].text == "Đã xoá: −45.000đ · cafe"
    assert "Có thể trùng" not in edits[msg.message_id].text
    assert "Xoá khoản nhập tay" not in labels(edits[msg.message_id])
    assert [r["Nguồn"] for r in h.export_rows()] == ["TPBank cá nhân"]


def test_no_duplicate_note_for_a_different_amount_or_after_24_hours(h: Harness) -> None:
    h.bank(transferAmount=45_000)
    assert "Có thể trùng" not in entry(h, "cafe 50k").text
    h.clock.advance(hours=25)
    assert "Có thể trùng" not in entry(h, "cafe 45k").text


def test_classifier_down_saves_under_khac_without_retry(h: Harness) -> None:
    h.classifier.fail_next = 1
    reply = entry(h, "bánh tráng trộn 25k")

    assert reply.text.splitlines()[0] == "Đã ghi: −25.000đ · Khác"
    assert "chưa phân loại được, bấm Đổi danh mục" in reply.text
    sent = len(h.messenger.sent)
    h.clock.advance(hours=1)
    h.app.run_jobs()
    assert len(h.messenger.sent) == sent


def test_pattern_miss_goes_to_the_llm_parser_with_digits_masked(h: Harness) -> None:
    h.parser.answer = [
        ParsedEntry("out", 45_000, "cafe"),
        ParsedEntry("out", 20_000, "bánh mì"),
    ]
    reply = entry(h, "cafe 45k bánh mì 20k gửi 0123456789")

    assert reply.text.splitlines()[0] == "Đã ghi 2 khoản:"
    (text, today), *_ = h.parser.requests
    assert "0123456789" not in text and "****6789" in text
    assert today == date(2026, 12, 19)


def test_llm_parser_dates_and_checks(h: Harness) -> None:
    h.parser.answer = [ParsedEntry("out", 45_000, "cafe", day=date(2026, 12, 18))]
    assert entry(h, "cafe 45k bánh 0k").text.splitlines()[0] == "Đã ghi: −45.000đ · Cà phê · 18/12"

    h.parser.answer = [ParsedEntry("out", 45_000, "cafe", day=date(2026, 12, 25))]
    assert "chưa tới" in entry(h, "cafe 45k bánh 10k").text


def test_llm_parser_down_asks_to_retype(h: Harness) -> None:
    h.parser.fail_next = 1
    reply = entry(h, "cafe 45k bánh mì 20k")

    assert reply.text == "Mình chưa đọc được. Gõ lại giúp mình, ví dụ 'cafe 45k'."
    assert h.export_rows() == []


def test_llm_parser_finding_no_entry_gets_the_help_reply(h: Harness) -> None:
    h.parser.answer = None
    reply = entry(h, "hẹn Minh 3 giờ, nhớ nha")

    assert "Gõ 'cafe 45k' để ghi chi tiêu" in reply.text
    assert h.export_rows() == []


@pytest.mark.parametrize(
    ("text", "words"),
    [("cafe 0k", "lớn hơn 0"), ("25/12 cafe 45k", "chưa tới"), ("31/02 cafe 45k", "không hợp lệ")],
)
def test_bad_entries_are_not_saved(h: Harness, text: str, words: str) -> None:
    assert words in entry(h, text).text
    assert h.export_rows() == []


def test_each_message_with_entries_logs_one_manual_entry(h: Harness) -> None:
    h.say("cafe 45k, phở 50k")
    h.say("xin chào")
    assert [kind for kind, _ in h.app.interaction_log()] == ["manual_entry", "message"]


def test_xoadulieu_removes_entries(h: Harness) -> None:
    entry(h, "cafe 45k")
    h.say("/xoadulieu")
    h.say("XOÁ")
    assert h.export_rows() == []


def test_an_expired_delete_confirmation_does_not_swallow_the_next_message(h: Harness) -> None:
    h.say("/xoadulieu")
    h.clock.advance(minutes=6)  # the 5-minute window has passed

    reply = entry(h, "cafe 45k")

    assert reply.text.splitlines()[0] == "Đã ghi: −45.000đ · Cà phê"
    assert len(h.export_rows()) == 1


def test_duplicate_note_stays_on_the_later_message_only(h: Harness) -> None:
    reply = entry(h, "cafe 45k")  # the entry comes first
    h.clock.advance(minutes=2)
    msg = h.bank(content="HIGHLANDS COFFEE LE LOI", transferAmount=45_000)
    assert "Có thể trùng" in msg.text

    h.tap(reply, "Đổi danh mục")  # redraw the entry's reply
    h.tap(reply, "Ăn uống")

    assert "Có thể trùng" not in h.messenger.last_edit().text


def test_duplicate_note_not_added_to_an_earlier_bank_message_on_redraw(h: Harness) -> None:
    msg = h.bank(content="HIGHLANDS COFFEE LE LOI", transferAmount=45_000)  # bank first
    h.clock.advance(minutes=30)
    assert "Có thể trùng" in entry(h, "cafe 45k").text

    h.tap(msg, "Đổi danh mục")
    h.tap(msg, "Ăn uống")

    redrawn = h.messenger.last_edit()
    assert "Có thể trùng" not in redrawn.text
    assert "Xoá khoản nhập tay" not in labels(redrawn)


def test_plus_before_the_amount_is_money_in(h: Harness) -> None:
    reply = entry(h, "Minh trả +100k")

    assert reply.text.splitlines()[0] == "Đã ghi: +100.000đ · Thu nhập"
    assert labels(reply) == ["Thu nhập", "Lương", "Hoàn tiền", "Chuyển nội bộ", "Xoá"]


HUGE = "Số tiền lớn quá (tối đa 1.000 tỷ). Gõ lại giúp mình, ví dụ 'cafe 45k'."


@pytest.mark.parametrize(
    "text",
    ["cafe 9999999999999tr", "cafe 45k, phở 1000000000001", "cafe " + "9" * 400],
    ids=["million-unit", "one-of-two", "400-digits"],
)
def test_a_huge_amount_asks_to_retype_and_saves_nothing(h: Harness, text: str) -> None:
    assert entry(h, text).text == HUGE
    assert h.export_rows() == []


def test_a_huge_amount_from_the_llm_asks_to_retype(h: Harness) -> None:
    h.parser.answer = [ParsedEntry("out", 10**20, "xe")]

    assert entry(h, "xe 5k 7k").text == HUGE
    assert h.export_rows() == []


def test_the_largest_amount_is_saved(h: Harness) -> None:
    assert "−1.000.000.000.000đ" in entry(h, "nhà 1000000tr").text
