"""The web app's read model (F11 S1): everything the pages show, from the same queries as the
bot (Chi tiêu as in /chi and the alerts, Gợi ý as saved by ``save_and_send``). Read only."""

import sqlite3
from dataclasses import dataclass, field
from datetime import date, datetime

from financial_advisor.app.budgets import SpendingItem, budget_limits, spending_items
from financial_advisor.domain.budgets import month_label, month_of, previous_month
from financial_advisor.domain.categorise import FALLBACK_CATEGORY
from financial_advisor.domain.ledger import KIND_LABELS, VIETNAM, Kind
from financial_advisor.domain.summary import FOOTER, STEP_PREFIX
from financial_advisor.domain.text import fold, mask_digits, shorten
from financial_advisor.domain.webmath import (
    PRESETS,
    Badge,
    BudgetPace,
    PaceLine,
    budget_pace,
    days_in,
    months_between,
    pace_badge,
    pace_line,
    preset_range,
    saving_text,
)

PAGE_SIZE = 50
MONEY_IN_KINDS = (Kind.SALARY, Kind.INCOME)  # Tổng vào và ra: Chuyển nội bộ is neither
SOURCE_LABELS = {
    "budget_alert": "Cảnh báo ngân sách",
    "daily_summary": "Tóm tắt hàng ngày",
    "weekly_summary": "Tóm tắt hàng tuần",
}
KIND_FILTERS = {  # Giao dịch: the kind buttons, Thu nhập covering Lương too
    "all": ("Tất cả", ()),
    "spending": ("Chi tiêu", (Kind.SPENDING,)),
    "income": ("Thu nhập", (Kind.INCOME, Kind.SALARY)),
    "internal_transfer": ("Chuyển nội bộ", (Kind.INTERNAL_TRANSFER,)),
    "refund": ("Hoàn tiền", (Kind.REFUND,)),
    "review": ("Cần xem lại", ()),  # what the Cần xem lại card counts, see needs_review
}
DUPLICATE_WINDOW_HOURS = 24  # as the bot's duplicate note
WEEKDAYS = ("Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ nhật")


def vn_month(stored: str) -> str:
    return month_of(datetime.fromisoformat(stored))


label = month_label


@dataclass(frozen=True)
class Share:
    category: str
    amount: int
    percent: int  # of the month's Chi tiêu, rounded


@dataclass(frozen=True)
class FlowMonth:
    month: str
    money_in: int
    money_out: int


@dataclass
class Overview:
    month: str
    current: bool
    total: int
    badge: Badge | None
    line: PaceLine
    budgets: list[BudgetPace]
    days_left: int
    review_count: int
    shares: list[Share]
    # Tổng vào và ra
    period: str  # "1", "3", "6", "9", "12" or "custom"
    range_months: list[str]
    flow: list[FlowMonth]
    money_in: int
    money_out: int
    saving: str
    in_by_kind: list[tuple[str, int]]
    out_top: list[tuple[str, int]]
    options: list[str] = field(default_factory=list)  # months on offer for Tùy chọn


@dataclass(frozen=True)
class TxRow:
    id: int
    memo: str
    time: str
    category: str
    source: str  # Ngân hàng / Nhập tay
    amount: int
    money_in: bool
    icon_key: str
    salary_question: bool  # "Đây có phải lương không?" still open: tagged "Lương?"


@dataclass(frozen=True)
class Duplicate:
    """The other side of a possible double count between a Nhập tay and a bank transaction."""

    id: int
    manual: bool  # the other one is the Nhập tay (shown with Xoá khoản nhập tay)
    text: str


@dataclass(frozen=True)
class TxDetail:
    id: int
    amount: int
    money_in: bool
    kind: str
    label: str  # Danh mục, or the kind ("Hoàn tiền · Ăn uống")
    icon_key: str
    category: str | None  # current Danh mục of a money out (Khác when none yet)
    refund_category: str | None
    memo: str  # masked
    when: str
    source: str  # the linked account's label, or Nhập tay
    manual: bool
    balance: int | None
    salary_question: bool
    duplicate: Duplicate | None


@dataclass(frozen=True)
class TxDay:
    label: str
    money_out: int
    rows: list[TxRow]


@dataclass(frozen=True)
class TxPage:
    days: list[TxDay]
    count: int
    money_out: int
    money_in: int
    more: bool  # there are rows past the ones shown


@dataclass(frozen=True)
class SuggestionCard:
    alert: bool  # a Cảnh báo ngân sách (else a Tóm tắt)
    label: str
    when: str
    body: str
    step: str | None  # the Bước tiếp line, shown in its own box


def month_pills(now: datetime, selected: str) -> list[str]:
    """The last 6 months up to now, whether or not they have data; an older pick is added."""
    pills = preset_range(month_of(now), 6)
    return pills if selected in pills else [selected, *pills[1:]]


def months_on_offer(conn: sqlite3.Connection, user_id: int, now: datetime) -> list[str]:
    """From the first month with a transaction to this month."""
    row = conn.execute(
        "SELECT MIN(occurred_at) FROM transactions WHERE user_id = ?", (user_id,)
    ).fetchone()
    current = month_of(now)
    first = vn_month(row[0]) if row and row[0] else current
    return months_between(min(first, current), current)


def overview(
    conn: sqlite3.Connection,
    user_id: int,
    now: datetime,
    month: str,
    period: str,
    first: str | None,
    last: str | None,
) -> Overview:
    items = spending_items(conn, user_id)
    local = now.astimezone(VIETNAM)
    current = month == month_of(now)
    month_days = days_in(month)
    day = local.day if current else month_days

    by_category: dict[str, int] = {}
    per_day = [0] * month_days
    for item in items:
        if month_of(item.occurred_at) != month:
            continue
        by_category[item.category] = by_category.get(item.category, 0) + item.amount
        per_day[item.occurred_at.astimezone(VIETNAM).day - 1] += item.amount
    total = max(0, sum(by_category.values()))
    prev_month = previous_month(month)
    last_total = max(0, sum(i.amount for i in items if month_of(i.occurred_at) == prev_month))

    running, cumulative = 0, []
    for amount in per_day[:day]:
        running += amount
        cumulative.append(max(0, running))

    limits = budget_limits(conn, user_id, month)
    budgets = sorted(
        (
            budget_pace(
                name,
                by_category.get(name, 0),
                limit,
                day=day,
                month_days=month_days,
                current=current,
            )
            for name, limit in limits.items()
        ),
        key=lambda b: -b.spent * 100 // b.limit,
    )
    shares = [
        Share(name, amount, round(amount * 100 / total) if total else 0)
        for name, amount in sorted(by_category.items(), key=lambda kv: -kv[1])
        if amount > 0
    ]
    review = sum(
        1
        for r in conn.execute(
            "SELECT occurred_at, kind, category, asking_salary FROM transactions WHERE user_id = ?",
            (user_id,),
        )
        if needs_review(r) and vn_month(r["occurred_at"]) == month
    )

    options = months_on_offer(conn, user_id, now)
    if period == "custom" and first in options and last in options:
        range_months = months_between(first or month, last or month)
    else:
        period = period if period in {str(p) for p in PRESETS} else "3"
        range_months = preset_range(month, int(period))
    flow, in_by_kind, out_by_category = _flow(conn, user_id, items, range_months)
    money_in = sum(f.money_in for f in flow)
    money_out = sum(f.money_out for f in flow)
    return Overview(
        month=month,
        current=current,
        total=total,
        badge=pace_badge(total, last_total, day=day, month_days=month_days, current=current),
        line=pace_line(cumulative, last_total, month_days=month_days),
        budgets=budgets,
        days_left=month_days - day + 1 if current else 0,
        review_count=review,
        shares=shares,
        period=period,
        range_months=range_months,
        flow=flow,
        money_in=money_in,
        money_out=money_out,
        saving=saving_text(money_in, money_out),
        in_by_kind=in_by_kind,
        out_top=sorted(out_by_category.items(), key=lambda kv: -kv[1])[:3],
        options=options,
    )


def _flow(
    conn: sqlite3.Connection, user_id: int, items: list[SpendingItem], months: list[str]
) -> tuple[list[FlowMonth], list[tuple[str, int]], dict[str, int]]:
    wanted = set(months)
    money_in = dict.fromkeys(months, 0)
    by_kind: dict[str, int] = {}
    kinds = tuple(k.value for k in MONEY_IN_KINDS)
    for r in conn.execute(
        f"""SELECT kind, amount_vnd, occurred_at FROM transactions
            WHERE user_id = ? AND direction = 'in' AND kind IN ({",".join("?" * len(kinds))})""",
        (user_id, *kinds),
    ):
        m = vn_month(r["occurred_at"])
        if m in wanted:
            money_in[m] += int(r["amount_vnd"])
            name = KIND_LABELS[Kind(r["kind"])]
            by_kind[name] = by_kind.get(name, 0) + int(r["amount_vnd"])
    money_out = dict.fromkeys(months, 0)
    by_category: dict[str, int] = {}
    for item in items:
        m = month_of(item.occurred_at)
        if m in wanted:
            money_out[m] += item.amount
            by_category[item.category] = by_category.get(item.category, 0) + item.amount
    flow = [FlowMonth(m, money_in[m], max(0, money_out[m])) for m in months]
    in_rows = [
        (KIND_LABELS[k], by_kind[KIND_LABELS[k]])
        for k in MONEY_IN_KINDS
        if by_kind.get(KIND_LABELS[k])
    ]
    return flow, in_rows, {k: v for k, v in by_category.items() if v > 0}


def transactions(
    conn: sqlite3.Connection,
    user_id: int,
    now: datetime,
    month: str,
    *,
    category: str | None,
    kind: str,
    query: str,
    shown: int,
) -> TxPage:
    kinds = {k.value for k in KIND_FILTERS.get(kind, KIND_FILTERS["all"])[1]}
    wanted = fold(query)
    rows = []
    for r in conn.execute(
        """SELECT id, source, direction, amount_vnd, content, occurred_at, category, kind,
                  refund_category, asking_salary
           FROM transactions WHERE user_id = ? ORDER BY occurred_at DESC, id DESC""",
        (user_id,),
    ):
        if vn_month(r["occurred_at"]) != month:
            continue
        if kinds and r["kind"] not in kinds:
            continue
        if kind == "review" and not needs_review(r):
            continue
        shown_category = _category(r)
        if category and not _in_category(r, category):
            continue
        memo = mask_digits(str(r["content"]))
        if wanted and wanted not in fold(memo):
            continue
        rows.append((r, shown_category, memo))
    counts_transfers = kind == "internal_transfer"

    def counted(r: sqlite3.Row) -> bool:
        """Chuyển nội bộ is neither in nor out, unless it is what the filter shows."""
        return counts_transfers or r["kind"] != Kind.INTERNAL_TRANSFER.value

    out_total = sum(
        int(r["amount_vnd"]) for r, *_ in rows if r["direction"] == "out" and counted(r)
    )
    in_total = sum(int(r["amount_vnd"]) for r, *_ in rows if r["direction"] == "in" and counted(r))
    today = now.astimezone(VIETNAM).date()
    days: list[TxDay] = []
    for r, shown_category, memo in rows[:shown]:
        at = datetime.fromisoformat(r["occurred_at"]).astimezone(VIETNAM)
        day_label = _day_label(at.date(), today)
        row = TxRow(
            id=int(r["id"]),
            memo=memo,
            time=at.strftime("%H:%M"),
            category=shown_category,
            source="Nhập tay" if r["source"] == "manual" else "Ngân hàng",
            amount=int(r["amount_vnd"]),
            money_in=r["direction"] == "in",
            icon_key=_icon_key(r),
            salary_question=bool(r["asking_salary"]),
        )
        spent = row.amount if r["direction"] == "out" and counted(r) else 0
        if days and days[-1].label == day_label:
            last = days[-1]
            days[-1] = TxDay(last.label, last.money_out + spent, [*last.rows, row])
        else:
            days.append(TxDay(day_label, spent, [row]))
    return TxPage(days, len(rows), out_total, in_total, len(rows) > shown)


def needs_review(r: sqlite3.Row) -> bool:
    """Cần xem lại: spending left in Khác (or not sorted yet), or a money in still waiting for
    the answer to "Đây có phải lương không?"."""
    if r["asking_salary"]:
        return True
    return bool(
        r["kind"] == Kind.SPENDING.value
        and (r["category"] or FALLBACK_CATEGORY) == FALLBACK_CATEGORY
    )


def detail(conn: sqlite3.Connection, user_id: int, tx_id: int) -> TxDetail | None:
    r = conn.execute(
        """SELECT t.*, a.label AS account_label, a.bank AS bank FROM transactions t
               LEFT JOIN linked_accounts a ON a.id = t.linked_account_id
           WHERE t.id = ? AND t.user_id = ?""",
        (tx_id, user_id),
    ).fetchone()
    if r is None:
        return None
    manual = r["source"] == "manual"
    at = datetime.fromisoformat(r["occurred_at"]).astimezone(VIETNAM)
    money_out_spending = r["direction"] == "out" and r["kind"] == Kind.SPENDING.value
    return TxDetail(
        id=int(r["id"]),
        amount=int(r["amount_vnd"]),
        money_in=r["direction"] == "in",
        kind=str(r["kind"]),
        label=_category(r),
        icon_key=_icon_key(r),
        category=str(r["category"] or FALLBACK_CATEGORY) if money_out_spending else None,
        refund_category=r["refund_category"],
        memo=mask_digits(str(r["content"])),
        when=f"{WEEKDAYS[at.weekday()]}, {at:%d/%m/%Y %H:%M}",
        source="Nhập tay" if manual else str(r["account_label"] or r["bank"] or "Ngân hàng"),
        manual=manual,
        balance=int(r["balance_vnd"]) if r["balance_vnd"] else None,  # 0 = the bank sent none
        salary_question=bool(r["asking_salary"]),
        duplicate=_duplicate(conn, r, at),
    )


def _duplicate(conn: sqlite3.Connection, r: sqlite3.Row, at: datetime) -> Duplicate | None:
    """The nearest money out of the same amount from the other side (Nhập tay vs bank) within
    ±24 h, whichever arrived first: the web shows the pair on both pages."""
    if r["direction"] != "out":
        return None
    manual = r["source"] == "manual"
    others = conn.execute(
        f"""SELECT t.id, t.content, t.occurred_at, a.bank FROM transactions t
                LEFT JOIN linked_accounts a ON a.id = t.linked_account_id
            WHERE t.user_id = ? AND t.direction = 'out' AND t.amount_vnd = ?
              AND t.source {"!=" if manual else "="} 'manual'""",
        (r["user_id"], r["amount_vnd"]),
    ).fetchall()
    window = DUPLICATE_WINDOW_HOURS * 3600

    def gap(o: sqlite3.Row) -> float:
        return abs((datetime.fromisoformat(o["occurred_at"]) - at).total_seconds())

    best = min(others, key=gap, default=None)
    if best is None or gap(best) > window:
        return None
    theirs = datetime.fromisoformat(best["occurred_at"]).astimezone(VIETNAM)
    when = f"{theirs:%H:%M}" if theirs.date() == at.date() else f"{theirs:%d/%m %H:%M}"
    if manual:
        return Duplicate(
            int(best["id"]), False, f"Có thể trùng với giao dịch {best['bank']} lúc {when}"
        )
    memo = shorten(mask_digits(str(best["content"])), 40)
    return Duplicate(int(best["id"]), True, f"Có thể trùng với khoản nhập tay '{memo}' lúc {when}")


def _icon_key(r: sqlite3.Row) -> str:
    return str(r["category"] or r["refund_category"] or KIND_LABELS[Kind(r["kind"])])


def _in_category(r: sqlite3.Row, category: str) -> bool:
    """A spending row with no category yet shows (and filters) as Khác."""
    if r["kind"] == Kind.SPENDING.value:
        return bool((r["category"] or FALLBACK_CATEGORY) == category)
    return bool(r["kind"] == Kind.REFUND.value and r["refund_category"] == category)


def _category(r: sqlite3.Row) -> str:
    kind = Kind(r["kind"])
    if kind == Kind.SPENDING:
        return str(r["category"] or FALLBACK_CATEGORY)
    if kind == Kind.REFUND and r["refund_category"]:
        return f"{KIND_LABELS[kind]} · {r['refund_category']}"
    return KIND_LABELS[kind]


def _day_label(day: date, today: date) -> str:
    name = "Hôm nay" if day == today else WEEKDAYS[day.weekday()]
    return f"{name}, {day.strftime('%d/%m')}"


def suggestions(conn: sqlite3.Connection, user_id: int, month: str) -> list[SuggestionCard]:
    cards = []
    for r in conn.execute(
        """SELECT source, text, created_at FROM suggestions
           WHERE user_id = ? AND month = ? ORDER BY id DESC""",
        (user_id, month),
    ):
        lines = str(r["text"]).splitlines()
        step = next((ln for ln in lines if ln.startswith(STEP_PREFIX)), None)
        # The bot's footer is a Telegram instruction, not part of the Gợi ý.
        body = [ln for ln in lines if ln not in (step, FOOTER) and ln.strip()]
        at = datetime.fromisoformat(r["created_at"]).astimezone(VIETNAM)
        cards.append(
            SuggestionCard(
                alert=r["source"] == "budget_alert",
                label=SOURCE_LABELS.get(str(r["source"]), "Gợi ý"),
                when=at.strftime("%d/%m %H:%M"),
                body="\n".join(body),
                step=step.removeprefix(STEP_PREFIX).strip() if step else None,
            )
        )
    return cards
