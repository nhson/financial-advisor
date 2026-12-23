"""Web app (F11 S1) arithmetic: periods, budget pace and the pace line. Pure, no I/O."""

import calendar
from dataclasses import dataclass
from enum import StrEnum

from financial_advisor.domain.budgets import per_day

PRESETS = (1, 3, 6, 9, 12)  # Tổng vào và ra: months ending at the selected month
LEVEL_BAND = 3  # within ±3% of last month's pace reads as "Ngang nhịp"


def months_between(first: str, last: str) -> list[str]:
    """Every YYYY-MM from ``first`` to ``last``, both included (swapped if reversed)."""
    if first > last:
        first, last = last, first
    year, month = int(first[:4]), int(first[5:])
    out = []
    while f"{year}-{month:02d}" <= last:
        out.append(f"{year}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def preset_range(selected: str, months: int) -> list[str]:
    """The ``months`` months ending at ``selected``."""
    year, month = int(selected[:4]), int(selected[5:])
    index = year * 12 + month - 1 - (months - 1)
    return months_between(f"{index // 12}-{index % 12 + 1:02d}", selected)


def days_in(month: str) -> int:
    return calendar.monthrange(int(month[:4]), int(month[5:]))[1]


class Pace(StrEnum):
    ON_PACE = "on_pace"  # Đúng nhịp
    MAY_GO_OVER = "may_go_over"  # Có thể vượt
    OVER = "over"  # Vượt

    @property
    def tone(self) -> str:
        """The colour a budget row takes: green, amber or red."""
        return {"on_pace": "good", "may_go_over": "warn", "over": "bad"}[self.value]


@dataclass(frozen=True)
class Badge:
    text: str
    faster: bool  # spending ahead of last month (shown amber)


@dataclass(frozen=True)
class BudgetPace:
    category: str
    spent: int
    limit: int
    pace: Pace
    status: str  # "Đúng nhịp", "Có thể vượt 300k", "Vượt 120k", "Dư 50k"
    left_text: str  # "Còn 155k · 15k/ngày", or "" once used up / in a past month
    bar_percent: int  # 0–100
    today_percent: int  # where today falls in the month, 0–100


def budget_pace(
    category: str, spent: int, limit: int, *, day: int, month_days: int, current: bool
) -> BudgetPace:
    """``day`` is today's day of the month for the ``current`` month, else ``month_days``."""
    spent = max(0, spent)
    bar = min(100, spent * 100 // limit)
    today = day * 100 // month_days
    if spent >= limit:
        status = f"Vượt {compact_vnd(spent - limit)}" if spent > limit else "Đã dùng hết"
        return BudgetPace(category, spent, limit, Pace.OVER, status, "", bar, today)
    left = limit - spent
    projected = spent * month_days // day if day else 0
    if current and projected > limit:
        pace, status = Pace.MAY_GO_OVER, f"Có thể vượt {compact_vnd(_round_k(projected - limit))}"
    else:
        pace, status = Pace.ON_PACE, "Đúng nhịp" if current else f"Dư {compact_vnd(left)}"
    if current:
        days_left = month_days - day + 1
        daily = per_day(left, days_left)
        left_text = f"Còn {compact_vnd(left)}" + (f" · {compact_vnd(daily)}/ngày" if daily else "")
    else:
        left_text = ""
    return BudgetPace(category, spent, limit, pace, status, left_text, bar, today)


def pace_badge(
    spent: int, last_month_total: int, *, day: int, month_days: int, current: bool
) -> Badge | None:
    """This month against last month's total spread evenly, at the same day; None without a
    last month. A finished month compares totals."""
    if last_month_total <= 0:
        return None
    if not current:
        change = round((spent - last_month_total) * 100 / last_month_total)
        if abs(change) <= LEVEL_BAND:
            return Badge("Ngang tháng trước", False)
        word = "Cao" if change > 0 else "Thấp"
        return Badge(f"{word} hơn tháng trước {abs(change)}%", change > 0)
    expected = last_month_total * day / month_days
    change = round((spent - expected) * 100 / expected)
    if abs(change) <= LEVEL_BAND:
        return Badge("Ngang nhịp tháng trước", False)
    word = "Nhanh" if change > 0 else "Chậm"
    return Badge(f"{word} hơn tháng trước {abs(change)}% ở cùng thời điểm", change > 0)


@dataclass(frozen=True)
class PaceLine:
    actual: str  # SVG polyline points
    area: str  # SVG polygon points under the line
    ideal: str  # dashed line: last month's total spread evenly
    dot_x: str
    dot_y: str


def pace_line(
    cumulative: list[int],
    last_month_total: int,
    *,
    month_days: int,
    width: int = 320,
    height: int = 120,
) -> PaceLine:
    """``cumulative[i]`` is the spending to the end of day i+1 (as many days as have passed)."""
    top = max([last_month_total, *cumulative, 1]) * 108 // 100

    def x(day: int) -> str:
        return f"{day * width / month_days:.1f}"

    def y(value: int) -> str:
        return f"{height - value * (height - 6) / top:.1f}"

    points = [f"0,{height}"] + [f"{x(i + 1)},{y(v)}" for i, v in enumerate(cumulative)]
    actual = " ".join(points)
    last_day = len(cumulative)
    return PaceLine(
        actual=actual,
        area=f"{actual} {x(last_day)},{height}",
        ideal=f"0,{height} {width},{y(last_month_total)}",
        dot_x=x(last_day),
        dot_y=y(cumulative[-1] if cumulative else 0),
    )


def saving_text(money_in: int, money_out: int) -> str:
    if money_in <= 0:
        return "Chưa có tiền vào"
    net = money_in - money_out
    if net < 0:
        return f"Chi nhiều hơn thu {compact_vnd(_round_k(-net))}"
    return f"Để dành {net * 100 // money_in}% thu nhập"


def _round_k(amount: int) -> int:
    return amount // 1_000 * 1_000


def compact_vnd(amount: int) -> str:
    """Money for a tight spot on the web: 7,8tr, 450k, 0đ (the full amount sits beside it)."""
    sign, amount = ("-" if amount < 0 else ""), abs(amount)
    if amount >= 999_500:  # would round to 1000k
        whole, hundredths = divmod((amount + 5_000) // 10_000, 100)  # half up, to 0,01tr
        text = f"{whole},{hundredths:02d}".rstrip("0").rstrip(",")
        return f"{sign}{text}tr"
    if amount >= 1_000:
        return f"{sign}{(amount + 500) // 1_000}k"
    return f"{sign}{amount}đ"
