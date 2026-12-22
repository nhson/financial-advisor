"""Table test for the pure Ngân sách arithmetic (F4); the app seam covers the rest."""

from datetime import date

import pytest

from financial_advisor.domain.budgets import (
    days_left,
    month_label,
    per_day,
    previous_month,
    read_amount,
    short_vnd,
    status,
)


@pytest.mark.parametrize(
    ("spent", "limit", "percent", "reached"),
    [
        (0, 3_000_000, 0, 0),
        (2_399_999, 3_000_000, 79, 0),
        (2_400_000, 3_000_000, 80, 80),
        (2_999_999, 3_000_000, 99, 80),
        (3_000_000, 3_000_000, 100, 100),
        (3_150_000, 3_000_000, 105, 100),
        (-50_000, 3_000_000, 0, 0),  # refunds above spending
    ],
)
def test_status(spent: int, limit: int, percent: int, reached: int) -> None:
    s = status(spent, limit)
    assert (s.percent, s.reached) == (percent, reached)
    assert s.left == limit - spent


@pytest.mark.parametrize(
    ("today", "days"),
    [
        (date(2026, 12, 20), 12),  # counts today
        (date(2026, 12, 31), 1),
        (date(2026, 12, 1), 31),
        (date(2027, 2, 28), 1),
        (date(2028, 2, 1), 29),  # leap year
    ],
)
def test_days_left(today: date, days: int) -> None:
    assert days_left(today) == days


@pytest.mark.parametrize(
    ("left", "days", "amount"),
    [
        (600_000, 12, 50_000),
        (100_000, 3, 33_000),  # rounded down to a thousand: never more than is left
        (500, 2, 0),
    ],
)
def test_per_day(left: int, days: int, amount: int) -> None:
    assert per_day(left, days) == amount


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        (3_000_000, "3tr"),
        (2_500_000, "2,5tr"),
        (1_250_000, "1,25tr"),
        (500_000, "500k"),
        (45_000, "45k"),
        (1_234_567, "1.234.567đ"),
        (1_500, "1.500đ"),
    ],
)
def test_short_vnd(amount: int, text: str) -> None:
    assert short_vnd(amount) == text


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("3tr", 3_000_000),
        ("3 triệu", 3_000_000),
        ("3.000.000", 3_000_000),
        ("500k", 500_000),
        ("1tr2", 1_200_000),
        ("500", 500_000),  # a bare number under 1,000 means thousands, as for Nhập tay
        ("0", 0),
        (" 2tr ", 2_000_000),
        ("cafe 45k", None),  # not a bare amount
        ("", None),
        ("abc", None),
        ("3tr 2tr", None),
    ],
)
def test_read_amount(text: str, amount: int | None) -> None:
    assert read_amount(text) == amount


def test_months() -> None:
    assert previous_month("2026-12") == "2026-11"
    assert previous_month("2027-01") == "2026-12"
    assert month_label("2026-12") == "12/2026"
