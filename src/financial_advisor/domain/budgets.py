"""Ngân sách arithmetic (F4): pure, no I/O. Thresholds, days left, per-day amounts, months."""

import calendar
from dataclasses import dataclass
from datetime import date, datetime

from financial_advisor.domain.entry import bare_amount
from financial_advisor.domain.ledger import VIETNAM
from financial_advisor.domain.money import format_vnd

THRESHOLDS = (80, 100)  # percent of the budget at which a Cảnh báo ngân sách is sent


@dataclass(frozen=True)
class BudgetStatus:
    spent: int
    limit: int

    @property
    def percent(self) -> int:
        """Rounded down, so 79.99% is never shown as 80%."""
        return max(0, self.spent) * 100 // self.limit

    @property
    def reached(self) -> int:
        """The highest threshold reached (0 for none)."""
        return max((t for t in THRESHOLDS if self.spent * 100 >= t * self.limit), default=0)

    @property
    def left(self) -> int:
        return self.limit - self.spent


def status(spent: int, limit: int) -> BudgetStatus:
    return BudgetStatus(spent, limit)


def days_left(today: date) -> int:
    """Days until the end of the budget month, today included."""
    return calendar.monthrange(today.year, today.month)[1] - today.day + 1


def per_day(left: int, days: int) -> int:
    """Amount per day for the rest of the month, rounded down to a thousand."""
    return max(0, left) // days // 1_000 * 1_000


def short_vnd(amount: int) -> str:
    """3tr, 2,5tr, 500k for round amounts; the full amount otherwise."""
    if amount >= 1_000_000 and amount % 10_000 == 0:
        millions = f"{amount / 1_000_000:.2f}".rstrip("0").rstrip(".")
        return millions.replace(".", ",") + "tr"
    if amount % 1_000 == 0 and amount < 1_000_000:
        return f"{amount // 1_000}k"
    return format_vnd(amount)


def read_amount(text: str) -> int | None:
    """A budget amount: one bare amount in the Nhập tay formats ("0" removes the budget)."""
    return bare_amount(text)


def month_of(moment: datetime) -> str:
    """The budget month (Vietnam calendar month) as YYYY-MM."""
    return moment.astimezone(VIETNAM).strftime("%Y-%m")


def previous_month(month: str) -> str:
    year, number = (int(part) for part in month.split("-"))
    return f"{year - 1}-12" if number == 1 else f"{year}-{number - 1:02d}"


def month_label(month: str) -> str:
    year, number = month.split("-")
    return f"{int(number)}/{year}"
