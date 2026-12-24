"""The coach's lookups (ADR 0004): read only, every sum done here, from the same queries as /chi,
/ngansach and the web. The coach picks one and its arguments; the text returned is all it learns,
and is also what Son gets when the coach's wording cannot be verified.

Arguments are all required, with "" or 0 for "not given": every field that may be null makes the
schema costlier, and Claude allows 16 of them.
"""

import sqlite3
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from financial_advisor.app.budgets import CategoryBudget, spending_between
from financial_advisor.app.categories import Categories, match_name
from financial_advisor.app.webread import income_items, matching
from financial_advisor.db import Database
from financial_advisor.domain.budgets import days_left, month_label, month_of, per_day
from financial_advisor.domain.ledger import VIETNAM, Kind
from financial_advisor.domain.money import format_signed, format_vnd
from financial_advisor.domain.text import mask_digits, shorten
from financial_advisor.ports import Lookup, LookupRequest

MAX_ROWS = 20
MEMO_LENGTH = 60


def _schema(**properties: dict[str, str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


_DAY = {"type": "string", "description": "YYYY-MM-DD"}
_CATEGORY = {"type": "string", "description": 'tên một danh mục, "" là tất cả'}
_PLANNED = {
    "type": "integer",
    "description": "số tiền người dùng đang định chi, tính bằng đồng (5tr là 5000000), 0 nếu không",
}

SPENDING = Lookup(
    "chi_tieu",
    "Chi tiêu từ ngày first đến ngày last (tính cả hai ngày): tổng và từng danh mục, đã trừ Hoàn "
    "tiền, không tính Chuyển nội bộ.",
    _schema(first=_DAY, last=_DAY, category=_CATEGORY),
)
COMPARE = Lookup(
    "so_sanh",
    "So sánh Chi tiêu của hai khoảng thời gian (first đến last, và other_first đến other_last): "
    "chênh lệch và phần trăm, tổng và từng danh mục.",
    _schema(first=_DAY, last=_DAY, other_first=_DAY, other_last=_DAY, category=_CATEGORY),
)
INCOME = Lookup(
    "thu_nhap",
    "Thu nhập từ ngày first đến ngày last, trong đó có Lương, không tính Hoàn tiền và Chuyển nội "
    "bộ; Chi tiêu cùng thời gian và phần còn lại; nếu có planned thì cả phần còn lại sau khi chi "
    "thêm khoản đó.",
    _schema(first=_DAY, last=_DAY, planned=_PLANNED),
)
BUDGET = Lookup(
    "ngan_sach",
    "Ngân sách tháng này của từng danh mục: đã chi, giới hạn, còn lại và mỗi ngày; nếu có planned "
    "thì cả khi chi thêm khoản đó. Có planned thì chọn category hợp nhất với món định mua.",
    _schema(category=_CATEGORY, planned=_PLANNED),
)
TRANSACTIONS = Lookup(
    "giao_dich",
    f"Tìm từng Giao dịch, mới nhất trước, tối đa {MAX_ROWS} dòng. Chỉ dùng khi người dùng hỏi về "
    "giao dịch cụ thể; hỏi tổng thì dùng chi_tieu hoặc thu_nhap.",
    _schema(
        first=_DAY,
        last=_DAY,
        category=_CATEGORY,
        words={"type": "string", "description": 'chữ có trong nội dung, "" nếu không lọc'},
        at_least={"type": "integer", "description": "số tiền từ, tính bằng đồng, 0 nếu không lọc"},
        at_most={"type": "integer", "description": "số tiền đến, tính bằng đồng, 0 nếu không lọc"},
    ),
)


class BadLookup(ValueError):
    """The request makes no sense; the message is for the model, never for Son. It must not
    repeat what the model sent."""


@dataclass(frozen=True)
class _Args:
    """What the model asked for, checked on reading."""

    given: Mapping[str, Any]
    today: date
    stated: Collection[int]

    def period(self, first_key: str = "first", last_key: str = "last") -> "_Period":
        first, last = self._day(first_key), self._day(last_key)
        if first > last:
            raise BadLookup(f"{first_key} phải trước hoặc bằng {last_key}.")
        if first > self.today:
            raise BadLookup("khoảng thời gian này chưa tới.")
        return _Period(first, min(last, self.today))

    def text(self, key: str) -> str:
        return str(self.given.get(key) or "").strip()

    def amount(self, key: str) -> int:
        value = self.given.get(key) or 0
        if not isinstance(value, int) or value < 0:
            raise BadLookup(f"{key} phải là một số nguyên từ 0 trở lên.")
        return value

    def planned(self) -> int:
        """It is repeated in the result, so it must be Son's own: the coach works nothing out."""
        amount = self.amount("planned")
        if amount and amount not in self.stated:
            raise BadLookup("planned phải đúng là số tiền người dùng đã viết, không tự tính.")
        return amount

    def _day(self, key: str) -> date:
        try:
            return date.fromisoformat(str(self.given[key]))
        except (KeyError, ValueError):
            raise BadLookup(f"{key} phải là một ngày có thật, dạng YYYY-MM-DD.") from None


@dataclass(frozen=True, order=True)
class _Period:
    first: date
    last: date

    def __str__(self) -> str:
        if self.first == self.last:
            return f"ngày {_show(self.first)}"
        return f"{_show(self.first)} đến {_show(self.last)}"

    @property
    def days(self) -> int:
        return (self.last - self.first).days + 1

    def holds(self, moment: datetime) -> bool:
        return self.first <= moment.astimezone(VIETNAM).date() <= self.last


class Lookups:
    def __init__(
        self,
        db: Database,
        clock: Callable[[], datetime],
        owner_id: Callable[[sqlite3.Connection], int],
        categories: Categories,
        budgets_this_month: Callable[[], list[CategoryBudget]],
    ) -> None:
        self.db = db
        self.clock = clock
        self.owner_id = owner_id
        self.categories = categories
        self.budgets_this_month = budgets_this_month
        self._answers: dict[Lookup, Callable[[_Args], list[str]]] = {
            SPENDING: self._spending,
            COMPARE: self._compare,
            INCOME: self._income,
            BUDGET: self._budget,
            TRANSACTIONS: self._transactions,
        }

    @property
    def offered(self) -> tuple[Lookup, ...]:
        return tuple(self._answers)

    def run(self, request: LookupRequest, stated: Collection[int]) -> str:
        """The figures as text. ``stated``: the amounts Son named himself. Raises BadLookup."""
        args = _Args(request.args, self.clock().astimezone(VIETNAM).date(), stated)
        for lookup, answer in self._answers.items():
            if lookup.name == request.name:
                with self.categories.steady:
                    return mask_digits("\n".join(answer(args)))
        raise BadLookup("không có phép tra cứu này.")

    # --- one method per lookup ----------------------------------------------------------------
    def _spending(self, args: _Args) -> list[str]:
        period = args.period()
        category = self._category(args)
        spent = self._spent(period, category)
        if category:
            lines = [f"Chi tiêu {category}, {period}: {format_vnd(sum(spent.values()))}"]
        else:
            total = sum(spent.values())
            lines = [f"Chi tiêu {period}: {format_vnd(total)}"]
            lines += [
                f"• {name}: {format_vnd(amount)} ({_percent(amount, total)}%)"
                for name, amount in spent.items()
            ]
        return lines + self._coverage(period)

    def _compare(self, args: _Args) -> list[str]:
        before, after = sorted([args.period(), args.period("other_first", "other_last")])
        category = self._category(args)
        old, new = self._spent(before, category), self._spent(after, category)
        old_total, new_total = sum(old.values()), sum(new.values())
        what = f"Chi tiêu {category}," if category else "Chi tiêu"
        lines = [
            f"{what} {before} ({before.days} ngày): {format_vnd(old_total)}",
            f"{what} {after} ({after.days} ngày): {format_vnd(new_total)}",
            f"Chênh lệch: {_change(old_total, new_total)}",
        ]
        if not category:
            names = sorted({*old, *new}, key=lambda n: -max(old.get(n, 0), new.get(n, 0)))
            lines += [
                f"• {name}: {format_vnd(was)} → {format_vnd(now)}, {_change(was, now)}"
                for name in names
                for was, now in [(old.get(name, 0), new.get(name, 0))]
            ]
        return lines + self._coverage(before)

    def _income(self, args: _Args) -> list[str]:
        period, planned = args.period(), args.planned()
        with self.db.connect() as conn:
            items = [
                i for i in income_items(conn, self.owner_id(conn)) if period.holds(i.occurred_at)
            ]
        total = sum(i.amount for i in items)
        salary = sum(i.amount for i in items if i.kind == Kind.SALARY)
        spent = sum(self._spent(period, None).values())
        lines = [f"Thu nhập {period}: {format_vnd(total)}"]
        if total:
            lines.append(f"• Lương: {format_vnd(salary)}")
            lines.append(f"• Ngoài Lương: {format_vnd(total - salary)}")
        lines.append(f"Chi tiêu cùng thời gian: {format_vnd(spent)}")
        lines.append(f"Còn lại (thu trừ chi): {_left_of_income(total - spent)}")
        if planned:
            after = _left_of_income(total - spent - planned, "còn lại ")
            lines.append(f"Nếu chi thêm {format_vnd(planned)}: {after}")
        return lines + self._coverage(period)

    def _budget(self, args: _Args) -> list[str]:
        planned = args.planned()
        category = self._category(args)
        days = days_left(args.today)
        this_month = _Period(args.today.replace(day=1), args.today)
        budgets = [b for b in self.budgets_this_month() if category in (None, b.category)]
        month = month_label(month_of(self.clock()))
        lines = [f"Ngân sách tháng {month}, còn {days} ngày kể cả hôm nay:"]
        for b in budgets:
            if b.limit is not None:
                lines.append(
                    f"• {b.category}: đã chi {format_vnd(b.spent)} / {format_vnd(b.limit)} "
                    f"({b.percent}%), {_left_of_budget(b.limit - b.spent, days)}"
                )
            elif b.spent or category:
                lines.append(f"• {b.category}: đã chi {format_vnd(b.spent)}, chưa đặt ngân sách")
        if category and not budgets:  # hidden: /ngansach does not list it either
            spent = sum(self._spent(this_month, category).values())
            lines.append(f"• {category} (đang ẩn): đã chi {format_vnd(spent)}")
        if all(b.limit is None for b in budgets) and not category:
            lines.append("Chưa đặt ngân sách nào.")
        if planned:
            if category and budgets and (limit := budgets[0].limit) is not None:
                left = _left_of_budget(limit - budgets[0].spent - planned, days, "vượt ngân sách")
                lines.append(f"Nếu chi thêm {format_vnd(planned)} cho {category}: {left}")
            total = sum(self._spent(this_month, None).values())
            lines.append(
                f"Nếu chi thêm {format_vnd(planned)}: Chi tiêu tháng này sẽ từ {format_vnd(total)} "
                f"thành {format_vnd(total + planned)}"
            )
        return lines + self._coverage(this_month)

    def _transactions(self, args: _Args) -> list[str]:
        period, category = args.period(), self._category(args)
        at_least, at_most = args.amount("at_least"), args.amount("at_most")
        if at_most and at_least > at_most:
            raise BadLookup("at_least phải nhỏ hơn hoặc bằng at_most.")
        with self.db.connect() as conn:
            rows = [
                (r, shown, memo)
                for r, shown, memo in matching(
                    conn, self.owner_id(conn), category=category, words=args.text("words")
                )
                if period.holds(datetime.fromisoformat(r["occurred_at"]))
                and at_least <= int(r["amount_vnd"])
                and (not at_most or int(r["amount_vnd"]) <= at_most)
            ]
        if not rows:
            return [f"Không có giao dịch nào như vậy, {period}.", *self._coverage(period)]
        totals = {"in": 0, "out": 0}
        for r, *_ in rows:
            if r["kind"] != Kind.INTERNAL_TRANSFER.value:
                totals[r["direction"]] += int(r["amount_vnd"])
        lines = [
            f"Giao dịch {period}: {len(rows)} khoản, tiền ra {format_vnd(totals['out'])}, "
            f"tiền vào {format_vnd(totals['in'])} (không cộng Chuyển nội bộ)"
        ]
        for r, shown, memo in rows[:MAX_ROWS]:
            day = _show(datetime.fromisoformat(r["occurred_at"]).astimezone(VIETNAM).date())
            amount = format_signed(int(r["amount_vnd"]), r["direction"])
            lines.append(f"• {day}: {amount}, {shown}, {shorten(memo, MEMO_LENGTH)}")
        if len(rows) > MAX_ROWS:
            lines.append(f"Còn {len(rows) - MAX_ROWS} khoản nữa, xem trên /web.")
        return lines + self._coverage(period)

    # --- helpers --------------------------------------------------------------------------------
    def _spent(self, period: _Period, category: str | None) -> dict[str, int]:
        """Chi tiêu per Danh mục as /chi shows it, largest first; only ``category`` if given."""
        with self.db.connect() as conn:
            totals, _ = spending_between(conn, self.owner_id(conn), period.first, period.last)
        rows = [(n, s) for n, s in totals.items() if s > 0 and category in (None, n)]
        return dict(sorted(rows, key=lambda row: -row[1]))

    def _category(self, args: _Args) -> str | None:
        """Any name counts, hidden Danh mục included."""
        if not (wanted := args.text("category")):
            return None
        names = [c.name for c in self.categories.all()]
        if found := match_name(wanted, names):
            return found
        raise BadLookup("không có danh mục này. Các danh mục: " + ", ".join(names) + ".")

    def _coverage(self, period: _Period) -> list[str]:
        """A line when the data does not reach back to the start of ``period``."""
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT MIN(occurred_at) AS first FROM transactions WHERE user_id = ?",
                (self.owner_id(conn),),
            ).fetchone()
        if row["first"] is None:
            return ["Chưa có giao dịch nào."]
        since = datetime.fromisoformat(row["first"]).astimezone(VIETNAM).date()
        return [f"Dữ liệu chỉ có từ {_show(since)}."] if since > period.first else []


def _show(day: date) -> str:
    return f"{day.day}/{day.month}/{day.year}"


def _percent(part: int, whole: int) -> int:
    return round(part * 100 / whole)


def _change(old: int, new: int) -> str:
    if old == new:
        return "không đổi"
    text = f"{'tăng' if new > old else 'giảm'} {format_vnd(abs(new - old))}"
    return f"{text} ({_percent(abs(new - old), old)}%)" if old else text


def _left_of_income(left: int, label: str = "") -> str:
    return f"{label}{format_vnd(left)}" if left >= 0 else f"chi nhiều hơn thu {format_vnd(-left)}"


def _left_of_budget(left: int, days: int, over: str = "đã vượt") -> str:
    if left < 0:
        return f"{over} {format_vnd(-left)}"
    daily = per_day(left, days)
    return f"còn {format_vnd(left)}" + (f", khoảng {format_vnd(daily)}/ngày" if daily else "")
