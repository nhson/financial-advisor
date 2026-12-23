"""Tóm tắt (F4 slice 2): the daily and weekly summary texts. Pure, numbers only, no LLM."""

from dataclasses import dataclass
from datetime import date, timedelta

from financial_advisor.domain.budgets import per_day, short_vnd, status
from financial_advisor.domain.money import format_vnd

MAX_DAY_CATEGORIES = 5
TOP_WEEK_CATEGORIES = 3
FOOTER = "Đổi giờ hoặc tắt: /tomtat"
STEP_PREFIX = "Bước tiếp:"
EMPTY_DAY = "Hôm nay {day}: chưa ghi khoản chi nào. Có chi tiền mặt không? Gõ 'cafe 45k' để ghi."


@dataclass(frozen=True)
class BudgetLine:
    """One budgeted category this month."""

    category: str
    spent: int
    limit: int


@dataclass(frozen=True)
class MonthPicture:
    """What every summary says about the month: its total, the budgets, the days left."""

    total: int
    budgets: list[BudgetLine]
    days_left: int  # today included, as in Cảnh báo ngân sách


@dataclass(frozen=True)
class Summary:
    text: str
    has_next_step: bool  # a summary with a Bước tiếp line is a Gợi ý


def daily(day: date, spending: dict[str, int], count: int, month: MonthPicture) -> Summary:
    """``spending`` is today's Chi tiêu per category, ``count`` today's spending entries."""
    label = day.strftime("%d/%m")
    if count == 0:
        head = [EMPTY_DAY.format(day=label)]
    else:
        total = max(0, sum(spending.values()))
        head = [f"Hôm nay {label}: chi {format_vnd(total)} ({count} khoản)"]
        if line := category_line(spending, MAX_DAY_CATEGORIES):
            head.append(line)
    return _with_month(head, month)


def weekly(
    monday: date, spending: dict[str, int], last_week_total: int, month: MonthPicture
) -> Summary:
    """``spending`` is this week's (Monday to Sunday) Chi tiêu per category."""
    sunday = monday + timedelta(days=6)
    span = f"Tuần {monday.strftime('%d/%m')}–{sunday.strftime('%d/%m')}"
    total = max(0, sum(spending.values()))
    if not any(amount > 0 for amount in spending.values()):
        head = [f"{span}: chưa ghi khoản chi nào."]
    else:
        first = f"{span}: chi {format_vnd(total)}"
        if change := change_text(total, last_week_total):
            first += f", {change} so với tuần trước"
        head = [first + "."]
        if line := category_line(spending, TOP_WEEK_CATEGORIES, rest=False):
            head.append(f"Nhiều nhất: {line}")
    return _with_month(head, month)


def category_line(spending: dict[str, int], limit: int, *, rest: bool = True) -> str | None:
    """Largest first, at most ``limit``; with ``rest``, "và N danh mục khác" for the others."""
    rows = sorted(((n, a) for n, a in spending.items() if a > 0), key=lambda r: -r[1])
    if not rows:
        return None
    line = ", ".join(f"{name} {format_vnd(amount)}" for name, amount in rows[:limit])
    if rest and len(rows) > limit:
        line += f" và {len(rows) - limit} danh mục khác"
    return line


def change_text(this_week: int, last_week: int) -> str | None:
    """ "tăng 12%" / "giảm 8%" / "bằng" against last week; None when last week had nothing."""
    if last_week <= 0:
        return None
    change = (this_week - last_week) * 100 / last_week
    percent = round(abs(change))
    if percent == 0:
        return "bằng"
    return f"{'tăng' if change > 0 else 'giảm'} {percent}%"


def next_step(budgets: list[BudgetLine], days: int) -> str | None:
    """The Bước tiếp: the budget closest to its limit while still under it, with its amount per
    day; if every budget is used up, the biggest overrun; None without budgets."""
    under = [b for b in budgets if b.spent < b.limit]
    if under:
        pick = max(under, key=lambda b: status(b.spent, b.limit).percent)
        left = pick.limit - max(0, pick.spent)
        text = f"{STEP_PREFIX} {pick.category} còn {format_vnd(left)} cho {days} ngày"
        daily_amount = per_day(left, days)
        return text + (f", khoảng {format_vnd(daily_amount)}/ngày." if daily_amount else ".")
    if not budgets:
        return None
    worst = max(budgets, key=lambda b: b.spent - b.limit)
    over = worst.spent - worst.limit
    if over == 0:
        return f"{STEP_PREFIX} {worst.category} đã dùng hết ngân sách; tạm dừng chi đến hết tháng."
    return (
        f"{STEP_PREFIX} {worst.category} đã vượt {format_vnd(over)}; tạm dừng chi đến hết tháng "
        "hoặc tăng ngân sách bằng /ngansach."
    )


def _with_month(head: list[str], month: MonthPicture) -> Summary:
    lines = [*head, f"Tháng này: {format_vnd(max(0, month.total))}"]
    ordered = sorted(month.budgets, key=lambda b: -status(b.spent, b.limit).percent)
    for b in ordered:
        spent = max(0, b.spent)
        percent = status(spent, b.limit).percent
        lines.append(f"• {b.category}: {format_vnd(spent)} / {short_vnd(b.limit)} ({percent}%)")
    step = next_step(month.budgets, month.days_left)
    if step:
        lines.append(step)
    return Summary("\n".join([*lines, "", FOOTER]), step is not None)
