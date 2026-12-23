"""Seam 1: Tóm tắt, the daily/weekly summary and /tomtat (F4 slice 2, spec #19).

The harness clock starts at 10:00 on Saturday 19/12/2026 in Vietnam (13 days left in December,
today counted). ``tick`` moves the clock to a Vietnam time and runs the scheduler edge.
"""

from datetime import datetime

import pytest
from support import VIETNAM_TZ, Harness, Sent

FOOTER = ["", "Đổi giờ hoặc tắt: /tomtat"]


def say(h: Harness, text: str) -> list[Sent]:
    before = len(h.messenger.sent)
    assert h.say(text).status_code == 200
    return h.messenger.sent[before:]


def tick(h: Harness, day: int, hour: int, minute: int = 0) -> list[Sent]:
    """The scheduler runs at hh:mm on that day of December 2026 (Vietnam time)."""
    h.clock.now = datetime(2026, 12, day, hour, minute, tzinfo=VIETNAM_TZ)
    before = len(h.messenger.sent)
    h.app.run_summary()
    return h.messenger.sent[before:]


def tomtat(h: Harness, *labels: str) -> Sent:
    """Open /tomtat and tap each label in turn; the message as it now reads."""
    (message,) = say(h, "/tomtat")
    for label in labels:
        assert h.tap(message, label).status_code == 200
    return h.messenger.last_edit() if labels else message


# --- daily ------------------------------------------------------------------------------------


def test_daily_summary_at_21_by_default(h: Harness) -> None:
    say(h, "cafe 45k")
    say(h, "phở 90k")

    assert tick(h, 19, 20, 59) == []
    (summary,) = tick(h, 19, 21)

    assert summary.text.splitlines() == [
        "Hôm nay 19/12: chi 135.000đ (2 khoản)",
        "Ăn uống 90.000đ, Cà phê 45.000đ",
        "Tháng này: 135.000đ",
        *FOOTER,
    ]
    assert summary.silent is False  # Son chose the time
    assert h.app.suggestion_log() == []  # no Bước tiếp, so not a Gợi ý


def test_never_twice_a_day_and_again_the_next_day(h: Harness) -> None:
    assert len(tick(h, 19, 21)) == 1
    assert tick(h, 19, 21, 1) == []
    assert tick(h, 19, 21, 30) == []
    (next_day,) = tick(h, 20, 21)
    assert next_day.text.startswith("Hôm nay 20/12:")


def test_a_time_change_after_sending_does_not_send_again(h: Harness) -> None:
    tomtat(h, "07:00")
    assert len(tick(h, 19, 7)) == 1

    tomtat(h, "21:00")
    assert tick(h, 19, 21) == []
    tomtat(h, "Hàng tuần")
    assert tick(h, 19, 21, 30) == []


def test_a_busy_day_shows_five_categories_then_the_rest(h: Harness) -> None:
    for text in ("cafe 10k", "phở 20k", "grab 30k", "siêu thị 40k", "điện 50k", "netflix 60k"):
        say(h, text)

    (summary,) = tick(h, 19, 21)

    assert summary.text.splitlines()[:2] == [
        "Hôm nay 19/12: chi 210.000đ (6 khoản)",  # the total covers all six
        "Giải trí 60.000đ, Mua sắm 50.000đ, Đi chợ/Siêu thị 40.000đ, Di chuyển 30.000đ, "
        "Ăn uống 20.000đ và 1 danh mục khác",
    ]


def test_a_day_with_no_spending_asks_about_cash(h: Harness) -> None:
    say(h, "12/12 cafe 50k")  # earlier this month

    (summary,) = tick(h, 19, 21)

    assert summary.text.splitlines() == [
        "Hôm nay 19/12: chưa ghi khoản chi nào. Có chi tiền mặt không? Gõ 'cafe 45k' để ghi.",
        "Tháng này: 50.000đ",
        *FOOTER,
    ]


def test_budget_lines_and_the_next_step_make_it_a_goi_y(h: Harness) -> None:
    say(h, "/ngansach cà phê 200k")
    say(h, "/ngansach ăn uống 1tr")
    say(h, "cafe 150k")
    say(h, "phở 90k")

    (summary,) = tick(h, 19, 21)

    assert summary.text.splitlines() == [
        "Hôm nay 19/12: chi 240.000đ (2 khoản)",
        "Cà phê 150.000đ, Ăn uống 90.000đ",
        "Tháng này: 240.000đ",
        "• Cà phê: 150.000đ / 200k (75%)",
        "• Ăn uống: 90.000đ / 1tr (9%)",
        "Bước tiếp: Cà phê còn 50.000đ cho 13 ngày, khoảng 3.000đ/ngày.",
        *FOOTER,
    ]
    assert h.app.suggestion_log() == [("daily_summary", summary.text)]


def test_next_step_skips_budgets_already_over(h: Harness) -> None:
    say(h, "/ngansach cà phê 100k")
    say(h, "/ngansach ăn uống 1tr")
    say(h, "cafe 150k")  # over: an alert, not the next step
    say(h, "phở 90k")

    (summary,) = tick(h, 19, 21)

    assert "Bước tiếp: Ăn uống còn 910.000đ cho 13 ngày, khoảng 70.000đ/ngày." in (
        summary.text.splitlines()
    )


def test_when_every_budget_is_over_the_next_step_names_the_biggest_overrun(h: Harness) -> None:
    say(h, "/ngansach cà phê 100k")
    say(h, "/ngansach ăn uống 50k")
    say(h, "cafe 150k")
    say(h, "phở 300k")

    (summary,) = tick(h, 19, 21)

    assert summary.text.splitlines()[-3] == (
        "Bước tiếp: Ăn uống đã vượt 250.000đ; tạm dừng chi đến hết tháng "
        "hoặc tăng ngân sách bằng /ngansach."
    )


def test_a_refund_counts_against_its_category_but_not_as_an_entry(h: Harness) -> None:
    say(h, "phở 100k")
    (refund,) = say(h, "+30k Minh trả")
    h.tap(refund, "Hoàn tiền")
    h.tap(refund, "Ăn uống")

    (summary,) = tick(h, 19, 21)

    assert summary.text.splitlines()[:3] == [
        "Hôm nay 19/12: chi 70.000đ (1 khoản)",
        "Ăn uống 70.000đ",
        "Tháng này: 70.000đ",
    ]


def test_a_payment_the_llm_cannot_classify_counts_under_khac(h: Harness) -> None:
    say(h, "phở 90k")
    h.classifier.answer = None
    h.bank(content="CK 8812 XYZ", transferAmount=500_000)

    (summary,) = tick(h, 19, 21)

    assert summary.text.splitlines()[:2] == [
        "Hôm nay 19/12: chi 590.000đ (2 khoản)",
        "Khác 500.000đ, Ăn uống 90.000đ",
    ]


# --- delivery ---------------------------------------------------------------------------------


def test_catch_up_when_less_than_two_hours_late(h: Harness) -> None:
    tomtat(h, "18:00")

    (late,) = tick(h, 19, 19, 59)  # the server was down at 18:00

    assert late.text.startswith("Hôm nay 19/12:")


def test_skip_the_day_when_two_hours_late(h: Harness) -> None:
    tomtat(h, "18:00")

    assert tick(h, 19, 20) == []
    assert tick(h, 19, 21) == []


def test_never_in_quiet_hours(h: Harness) -> None:
    assert tick(h, 19, 22, 5) == []  # 21:00 was missed; 22:05 is less than 2 h late but quiet


def test_a_failed_send_is_retried_and_leaves_no_goi_y(h: Harness) -> None:
    say(h, "/ngansach cà phê 200k")
    say(h, "cafe 150k")
    h.messenger.fail_next = 1

    with pytest.raises(ConnectionError):
        tick(h, 19, 21)
    assert h.app.suggestion_log() == []

    (summary,) = tick(h, 19, 21, 1)
    assert h.app.suggestion_log() == [("daily_summary", summary.text)]


def test_the_test_mode_instance_never_sends_summaries(h: Harness) -> None:
    h.clock.now = datetime(2026, 12, 19, 21, 0, tzinfo=VIETNAM_TZ)
    before = len(h.messenger.sent)
    h.test_app.run_summary()
    assert len(h.messenger.sent) == before


# --- weekly -----------------------------------------------------------------------------------


def test_weekly_summary_on_sunday_against_last_week(h: Harness) -> None:
    tomtat(h, "Hàng tuần")
    say(h, "12/12 cafe 100k")  # last week, Mon 7/12 to Sun 13/12
    say(h, "cafe 45k")  # Saturday 19/12, this week
    say(h, "phở 90k")

    assert tick(h, 19, 21) == []  # not Sunday
    (summary,) = tick(h, 20, 21)

    assert summary.text.splitlines() == [
        "Tuần 14/12–20/12: chi 135.000đ, tăng 35% so với tuần trước.",
        "Nhiều nhất: Ăn uống 90.000đ, Cà phê 45.000đ",
        "Tháng này: 235.000đ",
        *FOOTER,
    ]


def test_weekly_without_last_week_has_no_comparison(h: Harness) -> None:
    tomtat(h, "Hàng tuần")
    say(h, "cafe 45k")

    (summary,) = tick(h, 20, 21)

    assert summary.text.splitlines()[0] == "Tuần 14/12–20/12: chi 45.000đ."


def test_weekly_goi_y_source(h: Harness) -> None:
    tomtat(h, "Hàng tuần")
    say(h, "/ngansach cà phê 200k")
    say(h, "cafe 45k")

    (summary,) = tick(h, 20, 21)

    assert h.app.suggestion_log() == [("weekly_summary", summary.text)]


# --- /tomtat ----------------------------------------------------------------------------------


def test_tomtat_shows_the_setting_and_buttons(h: Harness) -> None:
    message = tomtat(h)

    assert message.text.splitlines()[0] == "Tóm tắt: hàng ngày lúc 21:00."
    assert message.keyboard is not None
    assert [[b.text for b in row] for row in message.keyboard] == [
        ["Hàng ngày", "Hàng tuần", "Tắt"],
        ["07:00", "12:00", "18:00", "20:00", "21:00"],
    ]


def test_a_tap_edits_the_message(h: Harness) -> None:
    edited = tomtat(h, "Hàng tuần", "07:00")

    assert edited.text.splitlines()[0] == "Tóm tắt: hàng tuần, Chủ nhật lúc 07:00."
    assert len([s for s in h.messenger.sent if s.text.startswith("Tóm tắt")]) == 1


def test_off_stops_summaries_and_a_time_turns_them_back_on(h: Harness) -> None:
    edited = tomtat(h, "Tắt")
    assert edited.text.splitlines()[0] == "Tóm tắt: đang tắt."
    assert tick(h, 19, 21) == []

    edited = tomtat(h, "20:00")
    assert edited.text.splitlines()[0] == "Tóm tắt: hàng ngày lúc 20:00."
    assert len(tick(h, 20, 20)) == 1


def test_xoadulieu_keeps_the_summary_setting(h: Harness) -> None:
    tomtat(h, "Hàng tuần")

    say(h, "/xoadulieu")
    say(h, "XOÁ")

    assert tomtat(h).text.splitlines()[0] == "Tóm tắt: hàng tuần, Chủ nhật lúc 21:00."


def test_tomtat_is_in_the_help(h: Harness) -> None:
    (help_reply,) = say(h, "xin chào")
    assert "/tomtat" in help_reply.text
    (start,) = say(h, "/start")
    assert "/tomtat" in start.text
