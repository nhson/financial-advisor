"""Seam 1: the coach answers about Hũ and Mục tiêu (F6.7, #55, specs #48 and #38, ADR 0004).

The clock starts at 10:00 on Saturday 19/12/2026 with 20 triệu of Lương, from which the jars
start. ``lookup`` is what the coach's LLM gets back; ``left`` and ``goals`` are what the page Hũ
shows, each checked against /hu and /muctieu.
"""

from typing import Any

import pytest
from support import Harness
from test_coach_lookups import ASK, lookup
from test_goals import FREE, added, goals, move
from test_jar_changes import EDUCATION, FREEDOM, LONG_TERM, PLAY, assign, spend
from test_jars import NAMES, left, salary, say, start
from test_payday import invest, web_answer

from financial_advisor.ports import CoachStep, LookupRequest, MessageKind


@pytest.fixture
def started(h: Harness) -> Harness:
    salary(h)
    h.web_login()
    assert start(h, long_term="10tr").status_code == 303
    h.clock.advance(minutes=1)
    return h


def jars(h: Harness, jar: str = "", planned: int = 0, question: str = ASK) -> list[str]:
    return lookup(h, "hu", question, jar=jar, planned=planned).splitlines()


def line(lines: list[str], name: str) -> str:
    (found,) = [text for text in lines if text.startswith(f"• {name}")]
    return found


# --- hu -------------------------------------------------------------------------------------------


def test_the_six_jars_as_the_page_shows_them(started: Harness) -> None:
    h = started
    spend(h, 700_000, "Cà phê")
    spend(h, 2_400_000, "Giáo dục")
    lines = jars(h)
    assert lines[0] == (
        "6 hũ, tính từ 19/12/2026 (số bot tính từ giao dịch, không phải tiền thật ở ngân hàng):"
    )
    assert line(lines, PLAY) == (
        "• Hưởng thụ: còn 1.300.000đ, 10% thu nhập, chi cho Cà phê, Mua sắm, Giải trí"
    )
    assert line(lines, EDUCATION) == "• Giáo dục: âm 400.000đ, 10% thu nhập, chi cho Giáo dục"
    assert line(lines, LONG_TERM) == (
        "• Tiết kiệm dài hạn: còn 10.000.000đ, 10% thu nhập, chưa chuyển 2.000.000đ"
    )
    assert line(lines, FREEDOM) == (
        "• Tự do tài chính: còn 0đ, 10% thu nhập, chưa chuyển 2.000.000đ, "
        "nhận tiền từ Đầu tư/Tiết kiệm"
    )
    assert "Chưa chuyển tổng cộng: 4.000.000đ" in lines
    page = left(h)
    assert [page[n] for n in NAMES] == [11_000_000, 10_000_000, 0, -400_000, 1_300_000, 1_000_000]


def test_one_jar_and_a_planned_amount(started: Harness) -> None:
    h = started
    spend(h, 700_000, "Cà phê")
    asked = "mua giày 1tr thì còn không?"
    lines = jars(h, "hưởng thụ", 1_000_000, asked)
    assert len(lines) == 3
    assert lines[2] == "Nếu chi thêm 1.000.000đ từ hũ Hưởng thụ: còn 300.000đ"
    assert jars(h, "Hưởng thụ", 2_000_000, "mua giày 2tr thì sao?")[2] == (
        "Nếu chi thêm 2.000.000đ từ hũ Hưởng thụ: âm 700.000đ"
    )
    every = jars(h, "", 1_000_000, asked)
    assert "Nếu chi thêm 1.000.000đ từ hũ Thiết yếu: còn 10.000.000đ" in every
    assert sum(text.startswith("Nếu chi thêm") for text in every) == 6
    assert left(h)[PLAY] == 1_300_000  # looking changes nothing


def test_a_jar_or_an_amount_that_is_wrong_is_an_error_for_the_model(started: Harness) -> None:
    h = started
    unknown = lookup(h, "hu", jar="lọ vui chơi", planned=0)
    assert unknown.startswith("Lỗi") and "Hưởng thụ" in unknown and "vui chơi" not in unknown
    invented = lookup(h, "hu", "mua giày 1tr được không?", jar="", planned=1_200_000)
    assert invented.startswith("Lỗi") and "1.200.000" not in invented


def test_changed_jars_and_an_investment_not_counted_yet(started: Harness) -> None:
    h = started
    assign(h, "Cà phê", EDUCATION)
    web_answer(h, "done")
    h.clock.advance(minutes=1)
    invest(h, 500_000)
    lines = jars(h)
    assert "chi cho Cà phê, Giáo dục" in line(lines, EDUCATION)
    assert lines[-1] == "Chưa tính vào hũ, chờ bạn trả lời trên trang Hũ: 1 khoản, 500.000đ"
    assert "chưa chuyển" not in "\n".join(lines).lower()


# --- muc_tieu -------------------------------------------------------------------------------------


def test_the_goals_as_the_page_shows_them(started: Harness) -> None:
    h = started
    added(h, "Laptop", "24tr", "2027-06-19")
    added(h, "Xe", "50tr")
    move(h, FREE, "Laptop", "3tr")
    move(h, FREE, "Xe", "1tr")
    text = lookup(h, "muc_tieu")
    assert text.splitlines() == [
        "Mục tiêu trong hũ Tiết kiệm dài hạn (có 10.000.000đ; số bot tính từ giao dịch, không "
        "phải tiền thật ở ngân hàng):",
        "• Laptop: đã có 3.000.000đ / 24.000.000đ (12%), còn thiếu 21.000.000đ, cần trước "
        "19/6/2027. Cần 4.000.000đ mỗi tháng để kịp ngày.",
        "• Xe: đã có 1.000.000đ / 50.000.000đ (2%), còn thiếu 49.000.000đ. Chưa đặt ngày cần nên "
        "chưa đoán được khi nào đủ.",
        "Chưa gán: 6.000.000đ",
        "Quỹ khẩn cấp: chưa đề xuất được số tiền vì chưa có tháng nào đủ dữ liệu từ ngân hàng để "
        "tính chi tiêu Thiết yếu",
    ]
    assert goals(h) == {"Laptop": 3_000_000, "Xe": 1_000_000, FREE: 6_000_000}


def test_when_a_goal_is_reached(started: Harness) -> None:
    h = started
    added(h, "Laptop", "24tr", "2027-06-19")
    web_answer(h, "done")  # 2tr of the 4tr it takes a month
    late = "Sẽ không kịp ngày cần: với mức hiện tại, dự kiến đủ vào tháng 11/2027."
    assert late in lookup(h, "muc_tieu") and late in say(h, "/muctieu").text
    added(h, "Xe", "1tr")
    move(h, FREE, "Xe", "1tr")
    full = "• Xe: đã có 1.000.000đ / 1.000.000đ (100%). Đã đủ tiền."
    assert full in lookup(h, "muc_tieu")


def test_chua_gan_below_zero(started: Harness) -> None:
    h = started
    added(h, "Laptop", "24tr")
    move(h, FREE, "Laptop", "9tr")
    assign(h, "Mua sắm", LONG_TERM)
    spend(h, 3_000_000, "Mua sắm")
    assert "Chưa gán: âm 2.000.000đ" in lookup(h, "muc_tieu").splitlines()
    assert goals(h) == {"Laptop": 9_000_000, FREE: -2_000_000}


def test_without_a_goal(started: Harness) -> None:
    text = lookup(started, "muc_tieu")
    assert "Chưa có mục tiêu nào. Thêm trên trang Hũ." in text
    assert "Chưa gán: 10.000.000đ" in text


# --- the answer -----------------------------------------------------------------------------------


def answered(h: Harness, name: str, text: str, **args: object) -> str:
    """What Son gets when the coach looks this up and then says ``text``, whatever is wrong."""
    h.reader.answer = MessageKind.QUESTION
    h.coach.script = [CoachStep(lookups=(LookupRequest(name, args),)), CoachStep(answer=text)]
    return say(h, ASK).text


def test_every_amount_is_checked(started: Harness) -> None:
    h = started
    added(h, "Laptop 15tr", "24tr")
    right = "Hũ Hưởng thụ còn 2 triệu."
    assert answered(h, "hu", right, jar="", planned=0) == right
    wrong = answered(h, "hu", "Hũ Hưởng thụ còn 2,5 triệu.", jar=PLAY, planned=0)
    assert "2,5 triệu" not in wrong and "• Hưởng thụ: còn 2.000.000đ" in wrong
    named = "Laptop 15tr còn thiếu 24 triệu."
    assert answered(h, "muc_tieu", named) == named
    taken = answered(h, "muc_tieu", "Bạn cần 15 triệu.")  # a number in a name is no figure
    assert "Bạn cần" not in taken and "còn thiếu 24.000.000đ" in taken


@pytest.mark.parametrize("name", ["hu", "muc_tieu"])
def test_before_the_jars_start_it_says_how(h: Harness, name: str) -> None:
    args: dict[str, Any] = {"jar": "", "planned": 0} if name == "hu" else {}
    assert "chọn Lương, rồi bắt đầu chia tiền vào 6 hũ" in lookup(h, name, **args)
    salary(h)
    begin = lookup(h, name, **args)
    assert "Mở trang Hũ trên web và bấm Bắt đầu" in begin and "20.000.000đ" in begin
    assert begin == say(h, "/hu").text.split("\nNút bên dưới")[0]


def test_the_help_shows_such_a_question(h: Harness) -> None:
    assert "hũ Hưởng thụ còn bao nhiêu?" in say(h, "/khongco").text
