"""Table tests for the web app's pure rules (F11 S1): periods, budget pace, the pace badge."""

import pytest

from financial_advisor.domain.webmath import (
    Pace,
    budget_pace,
    compact_vnd,
    months_between,
    pace_badge,
    pace_line,
    preset_range,
    saving_text,
)


@pytest.mark.parametrize(
    ("selected", "months", "first", "count"),
    [
        ("2026-12", 1, "2026-12", 1),
        ("2026-12", 3, "2026-10", 3),
        ("2026-02", 3, "2025-12", 3),
        ("2026-12", 12, "2026-01", 12),
    ],
)
def test_preset_ranges_end_at_the_selected_month(
    selected: str, months: int, first: str, count: int
) -> None:
    span = preset_range(selected, months)
    assert (span[0], span[-1], len(span)) == (first, selected, count)


def test_a_reversed_range_is_swapped() -> None:
    assert months_between("2026-12", "2026-10") == ["2026-10", "2026-11", "2026-12"]


@pytest.mark.parametrize(
    ("spent", "limit", "day", "current", "pace", "status"),
    [
        (90_000, 1_000_000, 19, True, Pace.ON_PACE, "Đúng nhịp"),
        (150_000, 200_000, 19, True, Pace.MAY_GO_OVER, "Có thể vượt 44k"),
        (120_000, 100_000, 19, True, Pace.OVER, "Vượt 20k"),
        (100_000, 100_000, 19, True, Pace.OVER, "Đã dùng hết"),
        (300_000, 1_000_000, 31, False, Pace.ON_PACE, "Dư 700k"),
        (190_000, 200_000, 31, False, Pace.ON_PACE, "Dư 10k"),  # a past month never projects
    ],
)
def test_budget_pace(
    spent: int, limit: int, day: int, current: bool, pace: Pace, status: str
) -> None:
    result = budget_pace("Cà phê", spent, limit, day=day, month_days=31, current=current)
    assert (result.pace, result.status) == (pace, status)
    assert 0 <= result.bar_percent <= 100


def test_left_text_only_in_the_current_month() -> None:
    now = budget_pace("Ăn uống", 90_000, 1_000_000, day=19, month_days=31, current=True)
    past = budget_pace("Ăn uống", 90_000, 1_000_000, day=31, month_days=31, current=False)
    assert now.left_text == "Còn 910k · 70k/ngày"
    assert past.left_text == ""


@pytest.mark.parametrize(
    ("spent", "last", "day", "current", "badge"),
    [
        (1_000_000, 0, 19, True, None),
        (1_000_000, 1_000_000, 10, True, "Nhanh hơn tháng trước 210% ở cùng thời điểm"),
        (320_000, 1_000_000, 10, True, "Ngang nhịp tháng trước"),
        (200_000, 1_000_000, 10, True, "Chậm hơn tháng trước 38% ở cùng thời điểm"),
        (1_200_000, 1_000_000, 31, False, "Cao hơn tháng trước 20%"),
        (980_000, 1_000_000, 31, False, "Ngang tháng trước"),
        (500_000, 1_000_000, 31, False, "Thấp hơn tháng trước 50%"),
    ],
)
def test_pace_badge(spent: int, last: int, day: int, current: bool, badge: str | None) -> None:
    result = pace_badge(spent, last, day=day, month_days=31, current=current)
    assert (result.text if result else None) == badge
    if result:
        assert result.faster == (badge is not None and badge.startswith(("Nhanh", "Cao")))


@pytest.mark.parametrize(
    ("money_in", "money_out", "text"),
    [
        (0, 50_000, "Chưa có tiền vào"),
        (100_000, 300_500, "Chi nhiều hơn thu 200k"),
        (2_000_000, 30_000, "Để dành 98% thu nhập"),
    ],
)
def test_saving_text(money_in: int, money_out: int, text: str) -> None:
    assert saving_text(money_in, money_out) == text


def test_pace_line_ends_at_today() -> None:
    line = pace_line([10, 20, 30], 310, month_days=31)
    assert line.actual.startswith("0,120 ")
    assert line.dot_x == f"{3 * 320 / 31:.1f}"
    assert line.ideal.startswith("0,120 320,")


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        (0, "0đ"),
        (500, "500đ"),
        (45_000, "45k"),
        (43_333, "43k"),
        (999_600, "1tr"),
        (1_000_000, "1tr"),
        (1_970_000, "1,97tr"),
        (7_755_000, "7,76tr"),
        (28_000_000, "28tr"),
        (-120_000, "-120k"),
    ],
)
def test_compact_money(amount: int, text: str) -> None:
    assert compact_vnd(amount) == text
