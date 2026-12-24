"""Seam 1: every lookup of the coach, and follow-up questions (F1.3, #41, ADR 0004).

The clock starts at 10:00 on Saturday 19/12/2026: 13 days are left, today included.
"""

from typing import Any

import pytest
from support import COACH_ANSWER, Harness, Sent

from financial_advisor.ports import CoachStep, LookupRequest, MessageKind

ASK = "tình hình thế nào rồi nhỉ"


def say(h: Harness, text: str) -> Sent:
    before = len(h.messenger.sent)
    assert h.say(text).status_code == 200
    assert len(h.messenger.sent) == before + 1, h.messenger.texts()[before:]
    return h.messenger.last()


def spend(h: Harness, *texts: str) -> None:
    for text in texts:
        assert say(h, text).text.startswith("Đã ghi")


def lookup(h: Harness, name: str, question: str = ASK, **args: Any) -> str:
    """What the coach's LLM gets back for one lookup."""
    h.reader.answer = MessageKind.QUESTION
    h.coach.requests.clear()
    h.coach.script = [
        CoachStep(lookups=(LookupRequest(name, args),)),
        CoachStep(answer=COACH_ANSWER),
    ]
    assert say(h, question).text == COACH_ANSWER
    (result,) = h.coach.requests[-1].results
    return result.text


DECEMBER = {"first": "2026-12-01", "last": "2026-12-31"}


# --- so_sanh ------------------------------------------------------------------------------------


def compare(h: Harness, category: str = "", **dates: str) -> str:
    november = {"other_first": "2026-11-01", "other_last": "2026-11-30"}
    return lookup(h, "so_sanh", **{**DECEMBER, **november, **dates}, category=category)


def test_compare_two_months(h: Harness) -> None:
    spend(h, "10/11 cafe 100k", "11/11 phở 300k", "cafe 150k", "phở 150k", "grab 200k")

    lines = compare(h).splitlines()

    assert "1/11/2026 đến 30/11/2026 (30 ngày): 400.000đ" in lines[0]
    assert "1/12/2026 đến 19/12/2026 (19 ngày): 500.000đ" in lines[1]
    assert lines[2] == "Chênh lệch: tăng 100.000đ (25%)"
    assert "• Cà phê: 100.000đ → 150.000đ, tăng 50.000đ (50%)" in lines
    assert "• Ăn uống: 300.000đ → 150.000đ, giảm 150.000đ (50%)" in lines
    assert "• Di chuyển: 0đ → 200.000đ, tăng 200.000đ" in lines  # no percentage of nothing


def test_compare_goes_from_the_earlier_period_whatever_the_order(h: Harness) -> None:
    spend(h, "10/11 cafe 100k", "cafe 150k")
    swapped = compare(
        h,
        first="2026-11-01",
        last="2026-11-30",
        other_first="2026-12-01",
        other_last="2026-12-31",
    )
    assert swapped == compare(h)


def test_compare_one_category_and_the_same(h: Harness) -> None:
    spend(h, "10/11 cafe 100k", "cafe 100k", "phở 1tr")
    text = compare(h, category="cà phê")
    assert "Cà phê" in text and "Chênh lệch: không đổi" in text and "1.000.000" not in text


def test_compare_says_when_a_period_has_no_data(h: Harness) -> None:
    spend(h, "cafe 100k")
    assert "Dữ liệu chỉ có từ 19/12/2026." in compare(h)


# --- thu_nhap -----------------------------------------------------------------------------------


def with_income(h: Harness) -> None:
    salary = h.bank(transferType="in", transferAmount=20_000_000, content="LUONG THANG 12")
    h.tap(salary, "Đúng, là lương")
    h.bank(transferType="in", transferAmount=500_000, content="BAN DO CU")
    refund = say(h, "+50k Minh trả")
    h.tap(refund, "Hoàn tiền")
    h.tap(refund, "Ăn uống")
    moved = h.bank(transferType="in", transferAmount=3_000_000, content="RUT TIET KIEM")
    h.tap(moved, "Chuyển nội bộ")
    spend(h, "phở 550k")


def test_income_matches_the_web(h: Harness) -> None:
    with_income(h)

    text = lookup(h, "thu_nhap", **DECEMBER, planned=0)

    assert text.splitlines() == [
        "Thu nhập 1/12/2026 đến 19/12/2026: 20.500.000đ",
        "• Lương: 20.000.000đ",
        "• Ngoài Lương: 500.000đ",
        "Chi tiêu cùng thời gian: 500.000đ",
        "Còn lại (thu trừ chi): 20.000.000đ",
        "Dữ liệu chỉ có từ 19/12/2026.",
    ]
    h.web_login()
    page = h.client.get("/?period=1").text
    assert "20.500.000đ" in page and "500.000đ" in page


def test_income_after_a_planned_amount(h: Harness) -> None:
    with_income(h)
    ask = "có nên mua máy 5tr không?"
    assert "Nếu chi thêm 5.000.000đ: còn lại 15.000.000đ" in lookup(
        h, "thu_nhap", ask, **DECEMBER, planned=5_000_000
    )
    ask = "có nên mua xe 50tr không?"
    assert "Nếu chi thêm 50.000.000đ: chi nhiều hơn thu 30.000.000đ" in lookup(
        h, "thu_nhap", ask, **DECEMBER, planned=50_000_000
    )


# --- ngan_sach ----------------------------------------------------------------------------------


def test_budgets_match_ngansach_and_the_alert(h: Harness) -> None:
    h.say("/ngansach cà phê 500k")
    h.say("/ngansach ăn uống 100k")
    spend(h, "cafe 45k", "grab 20k")
    h.say("phở 120k")  # its reply and an alert

    text = lookup(h, "ngan_sach", category="", planned=0)

    assert text.splitlines()[0] == "Ngân sách tháng 12/2026, còn 13 ngày kể cả hôm nay:"
    assert "• Cà phê: đã chi 45.000đ / 500.000đ (9%), còn 455.000đ, khoảng 35.000đ/ngày" in text
    assert "• Ăn uống: đã chi 120.000đ / 100.000đ (120%), đã vượt 20.000đ" in text
    assert "• Di chuyển: đã chi 20.000đ, chưa đặt ngân sách" in text
    assert "Cà phê: 45.000đ / 500.000đ (9%)" in say(h, "/ngansach").text


def test_a_planned_amount_in_a_budget(h: Harness) -> None:
    h.say("/ngansach cà phê 500k")
    spend(h, "cafe 45k", "grab 20k")

    text = lookup(
        h, "ngan_sach", "mua máy pha cafe 200k được không?", category="Cà phê", planned=200_000
    )

    assert "Di chuyển" not in text
    assert "Nếu chi thêm 200.000đ cho Cà phê: còn 255.000đ, khoảng 19.000đ/ngày" in text
    assert "Chi tiêu tháng này sẽ từ 65.000đ thành 265.000đ" in text

    over = lookup(
        h, "ngan_sach", "mua máy pha cafe 600k được không?", category="Cà phê", planned=600_000
    )
    assert "Nếu chi thêm 600.000đ cho Cà phê: vượt ngân sách 145.000đ" in over


def test_no_budget_yet(h: Harness) -> None:
    spend(h, "cafe 45k")
    assert "Chưa đặt ngân sách nào." in lookup(h, "ngan_sach", category="", planned=0)


@pytest.mark.parametrize(
    "question", ["mua máy 5tr được không?", "có nên mua máy năm triệu không?", "mua xe 5.000.000đ?"]
)
def test_a_planned_amount_must_be_one_son_named(h: Harness, question: str) -> None:
    assert "5.000.000đ" in lookup(h, "ngan_sach", question, category="", planned=5_000_000)
    wrong = lookup(h, "ngan_sach", question, category="", planned=6_000_000)
    assert wrong.startswith("Lỗi") and "6.000.000" not in wrong


# --- giao_dich ----------------------------------------------------------------------------------


def find(h: Harness, **args: Any) -> str:
    everything = {**DECEMBER, "category": "", "words": "", "at_least": 0, "at_most": 0}
    return lookup(h, "giao_dich", **{**everything, **args})


def test_find_transactions(h: Harness) -> None:
    h.bank(content="GRAB 0123456789 HCM", transferAmount=60_000)
    spend(h, "hôm qua cafe 45k", "phở 120k")
    moved = h.bank(content="VI MOMO", transferAmount=900_000)
    h.tap(moved, "Chuyển nội bộ")

    text = find(h)
    lines = text.splitlines()
    assert lines[0] == (
        "Giao dịch 1/12/2026 đến 19/12/2026: 4 khoản, tiền ra 225.000đ, tiền vào 0đ "
        "(không cộng Chuyển nội bộ)"
    )
    assert "• 18/12/2026: −45.000đ, Cà phê, cafe" in lines
    assert "• 19/12/2026: −900.000đ, Chuyển nội bộ, VI MOMO" in lines
    assert "0123456789" not in text and "****6789" in text

    def memos(**args: Any) -> list[str]:
        return [line.rsplit(", ", 1)[1] for line in find(h, **args).splitlines() if "•" in line]

    assert memos(category="ca phe") == ["cafe"]
    assert memos(words="pho") == ["phở"]
    assert memos(at_least=100_000, at_most=200_000) == ["phở"]
    assert memos(first="2026-12-18", last="2026-12-18") == ["cafe"]
    assert "Không có giao dịch nào" in find(h, words="xyz")


def test_at_most_20_transactions(h: Harness) -> None:
    for first in range(1, 23, 11):
        spend(h, "\n".join(f"cafe {n}k" for n in range(first, first + 11)))
    text = find(h)
    assert text.count("•") == 20
    assert "22 khoản" in text and "Còn 2 khoản nữa" in text
    assert "tiền ra 253.000đ" in text  # all of them


def test_only_that_lookup_shows_transactions(h: Harness) -> None:
    h.bank(content="QUAN BI MAT", transferAmount=60_000)
    h.tap(h.bank(transferType="in", content="LUONG BI MAT", transferAmount=9_000_000), "Không")
    for name, args in (
        ("chi_tieu", {**DECEMBER, "category": ""}),
        ("thu_nhap", {**DECEMBER, "planned": 0}),
        ("ngan_sach", {"category": "", "planned": 0}),
        ("so_sanh", {**DECEMBER, "other_first": "2026-11-01", "other_last": "2026-11-30"}),
    ):
        assert "BI MAT" not in lookup(h, name, **args)
    assert "BI MAT" in find(h)


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("giao_dich", {**DECEMBER, "at_least": 200, "at_most": 100}),
        ("giao_dich", {**DECEMBER, "at_least": "nhiều"}),
        ("giao_dich", {**DECEMBER, "category": "Du thuyền"}),
        ("thu_nhap", {"first": "2027-01-01", "last": "2027-01-31"}),
        ("thu_nhap", {**DECEMBER, "planned": -5}),
        ("so_sanh", DECEMBER),
        ("ngan_sach", {"category": "Du thuyền"}),
    ],
)
def test_bad_requests_are_errors_for_the_model(h: Harness, name: str, args: dict[str, Any]) -> None:
    assert lookup(h, name, **args).startswith("Lỗi")


# --- follow-up questions ------------------------------------------------------------------------


def history(h: Harness) -> list[tuple[str, str]]:
    return [(line.role, line.text) for line in h.coach.requests[-1].history]


def test_a_follow_up_sees_what_was_said(h: Harness) -> None:
    say(h, "tài khoản 0123456789 thế nào?")  # a number: the reader is unsure
    h.tap(h.messenger.last(), "Trả lời câu hỏi")
    spend(h, "cafe 45k")
    say(h, "/chi")
    say(h, "còn tháng trước thì sao?")
    assert history(h) == [
        ("question", "tài khoản ****6789 thế nào?"),
        ("answer", COACH_ANSWER),
    ]


def test_history_is_the_last_20_messages_of_24_hours(h: Harness) -> None:
    say(h, "câu cũ")
    h.clock.advance(hours=24, seconds=1)
    for word in "abcdefghijkl":
        say(h, f"câu {word}")
    seen = history(h)
    assert len(seen) == 20
    assert seen[0] == ("question", "câu b") and seen[-2] == ("question", "câu k")
    h.clock.advance(hours=25)
    say(h, "câu mới")
    assert history(h) == []


def test_a_question_without_an_answer_is_not_history(h: Harness) -> None:
    h.coach.fail_next = 2
    say(h, "câu hỏng")
    say(h, "câu sau")
    assert history(h) == []


def test_an_amount_only_in_the_history_is_not_accepted(h: Harness) -> None:
    spend(h, "cafe 45k")
    look = CoachStep(lookups=(LookupRequest("chi_tieu", {**DECEMBER, "category": ""}),))
    h.coach.script = [look, CoachStep(answer="Bạn tiêu 45k.")]
    say(h, ASK)
    h.coach.script = [CoachStep(answer="Vẫn là 45k."), look, CoachStep(answer="Vẫn là 45k nhé.")]
    assert say(h, "chắc không").text == "Vẫn là 45k nhé."


def test_a_planned_amount_may_come_from_the_question_before(h: Harness) -> None:
    lookup(h, "ngan_sach", "có nên mua máy 5tr không?", category="", planned=5_000_000)
    text = lookup(h, "ngan_sach", "vậy còn cuối tháng?", category="", planned=5_000_000)
    assert "5.000.000đ" in text


def test_a_wipe_deletes_the_chat_at_once(h: Harness) -> None:
    say(h, "câu bí mật")
    say(h, "/xoadulieu")
    say(h, "XOÁ")
    say(h, "câu mới")
    assert history(h) == []
    assert b"b\xc3\xad m\xe1\xba\xadt" not in stored(h)


def stored(h: Harness) -> bytes:
    with h.app.db.connect() as conn:
        rows = conn.execute("SELECT text FROM messages").fetchall()
    return "\n".join(str(r["text"]) for r in rows).encode()


def test_the_chat_is_deleted_after_30_days(h: Harness) -> None:
    say(h, "câu cũ")
    h.clock.advance(days=29)
    say(h, "câu mới")
    h.app.clean_up()
    assert "câu cũ" in stored(h).decode()
    h.clock.advance(days=1, seconds=1)
    h.app.clean_up()
    assert "câu cũ" not in stored(h).decode() and "câu mới" in stored(h).decode()
