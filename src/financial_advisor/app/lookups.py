"""The coach's lookups (ADR 0004): read only, every sum done here, from the same queries as /chi,
/ngansach, /hu, /muctieu and the web. The coach picks one and its arguments; the text returned is
all it learns, and is also what Son gets when the coach's wording cannot be verified.

Arguments are all required, with "" or 0 for "not given": every field that may be null makes the
schema costlier, and Claude allows 16 of them.
"""

import re
import sqlite3
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from financial_advisor.app.budgets import CategoryBudget, spending_items
from financial_advisor.app.categories import Categories, match_name
from financial_advisor.app.goals import EMERGENCY, FREE, GoalLine, Goals
from financial_advisor.app.jars import JarLine, Jars
from financial_advisor.app.webread import income_items, matching_transactions
from financial_advisor.db import Database
from financial_advisor.domain.budgets import days_left, month_label, month_of, per_day
from financial_advisor.domain.jars import JAR_LABELS, Jar
from financial_advisor.domain.ledger import VIETNAM, Kind
from financial_advisor.domain.money import format_balance, format_signed, format_vnd
from financial_advisor.domain.text import fold, mask_digits, shorten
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
JARS = Lookup(
    "hu",
    "6 Hũ hiện có bao nhiêu theo số bot tính, tỷ lệ Thu nhập, Danh mục nào chi từ hũ nào, phần "
    "Chưa chuyển của hũ tiết kiệm; nếu có planned thì cả phần còn lại của hũ sau khi chi thêm "
    "khoản đó. "
    'Không chắc món định mua thuộc hũ nào thì để jar là "" rồi chọn theo Danh mục.',
    _schema(jar={"type": "string", "description": 'tên một hũ, "" là cả sáu hũ'}, planned=_PLANNED),
)
GOALS = Lookup(
    "muc_tieu",
    "Các Mục tiêu tiết kiệm trong hũ Tiết kiệm dài hạn: đã có, cần bao nhiêu, còn thiếu, ngày cần, "
    "có kịp không và dự kiến tháng nào đủ; phần Chưa gán; Quỹ khẩn cấp được đề xuất.",
    _schema(),
)
BOT_FIGURES = "số bot tính từ giao dịch, không phải tiền thật ở ngân hàng"


# Around every name and memo while a result is written: the numbers in them are not figures.
_OPEN, _CLOSE = "\ue000", "\ue001"
_QUOTED = re.compile(f"{_OPEN}(.*?){_CLOSE}")


def _quote(text: str) -> str:
    return f"{_OPEN}{re.sub(f'[{_OPEN}{_CLOSE}]', '', text)}{_CLOSE}"


@dataclass(frozen=True)
class Figures:
    """What a lookup found."""

    text: str  # for the model, and for Son when the wording cannot be verified
    amounts: str  # the same without names and memos: only what the app computed
    quotes: tuple[str, ...]  # those names and memos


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


@dataclass(frozen=True)
class _Spent:
    by_category: dict[str, int]  # as /chi lists it, largest first
    net: int  # as the web sets it against Thu nhập: a refund above its category counts in full
    entries: int

    @property
    def total(self) -> int:
        """As /chi adds it up."""
        return sum(self.by_category.values())


class Lookups:
    def __init__(
        self,
        db: Database,
        clock: Callable[[], datetime],
        owner_id: Callable[[sqlite3.Connection], int],
        categories: Categories,
        budgets_this_month: Callable[[], list[CategoryBudget]],
        jars: Jars,
        goals: Goals,
    ) -> None:
        self.db = db
        self.clock = clock
        self.owner_id = owner_id
        self.categories = categories
        self.budgets_this_month = budgets_this_month
        self.jars = jars
        self.goals = goals
        self._answers: dict[Lookup, Callable[[_Args], list[str]]] = {
            SPENDING: self._spending,
            COMPARE: self._compare,
            INCOME: self._income,
            BUDGET: self._budget,
            TRANSACTIONS: self._transactions,
            JARS: self._jars,
            GOALS: self._goals,
        }

    @property
    def offered(self) -> tuple[Lookup, ...]:
        return tuple(self._answers)

    def run(self, request: LookupRequest, stated: Collection[int]) -> Figures:
        """``stated``: the amounts Son named himself. Raises BadLookup."""
        args = _Args(request.args, self.clock().astimezone(VIETNAM).date(), stated)
        for lookup, answer in self._answers.items():
            if lookup.name == request.name:
                with self.categories.steady:
                    text = mask_digits("\n".join(answer(args)))
                return Figures(
                    text=_QUOTED.sub(r"\1", text),
                    amounts=_QUOTED.sub(" ", text),
                    quotes=tuple(_QUOTED.findall(text)),
                )
        raise BadLookup("không có phép tra cứu này.")

    # --- one method per lookup ----------------------------------------------------------------
    def _spending(self, args: _Args) -> list[str]:
        period = args.period()
        category = self._category(args)
        spent = self._spent(period, category)
        what = f"Chi tiêu {_quote(category)}," if category else "Chi tiêu"
        lines = [f"{what} {period}: {format_vnd(spent.total)} ({_entries(spent.entries)})"]
        if not category:
            lines += [
                f"• {_quote(name)}: {format_vnd(amount)} ({_percent(amount, spent.total)}%)"
                for name, amount in spent.by_category.items()
            ]
        return lines + self._coverage(period)

    def _compare(self, args: _Args) -> list[str]:
        before, after = sorted([args.period(), args.period("other_first", "other_last")])
        category = self._category(args)
        old, new = self._spent(before, category), self._spent(after, category)
        what = f"Chi tiêu {_quote(category)}," if category else "Chi tiêu"
        lines = [
            f"{what} {before} ({before.days} ngày, {_entries(old.entries)}): "
            f"{format_vnd(old.total)}",
            f"{what} {after} ({after.days} ngày, {_entries(new.entries)}): {format_vnd(new.total)}",
            f"Chênh lệch: {_change(old.total, new.total)}",
        ]
        if not category:
            was_, now_ = old.by_category, new.by_category
            names = sorted({*was_, *now_}, key=lambda n: -max(was_.get(n, 0), now_.get(n, 0)))
            lines += [
                f"• {_quote(name)}: {format_vnd(was)} → {format_vnd(now)}, {_change(was, now)}"
                for name in names
                for was, now in [(was_.get(name, 0), now_.get(name, 0))]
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
        unsure = sum(i.amount for i in items if i.asking_salary)
        spent = self._spent(period, None).net
        lines = [f"Thu nhập {period}: {format_vnd(total)} ({_entries(len(items))})"]
        if total:
            lines.append(f"• Lương: {format_vnd(salary)}")
            lines.append(f"• Ngoài Lương: {format_vnd(total - salary)}")
        if unsure:
            lines.append(f"• Chưa rõ có phải Lương không: {format_vnd(unsure)}")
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
                    f"• {_quote(b.category)}: đã chi {format_vnd(b.spent)} / {format_vnd(b.limit)} "
                    f"({b.percent}%), {_left_of_budget(b.limit - b.spent, days)}"
                )
            elif b.spent or category:
                spent = format_vnd(b.spent)
                lines.append(f"• {_quote(b.category)}: đã chi {spent}, chưa đặt ngân sách")
        if category and not budgets:  # hidden: /ngansach does not list it either
            spent = format_vnd(self._spent(this_month, category).total)
            lines.append(f"• {_quote(category)} (đang ẩn): đã chi {spent}")
        if all(b.limit is None for b in budgets) and not category:
            lines.append("Chưa đặt ngân sách nào.")
        if planned:
            if category and budgets and (limit := budgets[0].limit) is not None:
                left = _left_of_budget(limit - budgets[0].spent - planned, days, "vượt ngân sách")
                lines.append(f"Nếu chi thêm {format_vnd(planned)} cho {_quote(category)}: {left}")
            total = self._spent(this_month, None).total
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
        words = args.text("words")
        if words and not fold(words):
            raise BadLookup("words phải có chữ hoặc số.")
        with self.db.connect() as conn:
            rows = [
                (r, label, memo)
                for r, label, memo in matching_transactions(
                    conn, self.owner_id(conn), category=category, words=words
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
        for r, label, memo in rows[:MAX_ROWS]:
            day = _show(datetime.fromisoformat(r["occurred_at"]).astimezone(VIETNAM).date())
            amount = format_signed(int(r["amount_vnd"]), r["direction"])
            lines.append(
                f"• {day}: {amount}, {_quote(label)}, {_quote(shorten(memo, MEMO_LENGTH))}"
            )
        if len(rows) > MAX_ROWS:
            lines.append(f"Còn {len(rows) - MAX_ROWS} khoản nữa, xem trên /web.")
        return lines + self._coverage(period)

    def _jars(self, args: _Args) -> list[str]:
        planned, wanted = args.planned(), args.text("jar")
        name = match_name(wanted, list(JAR_LABELS.values()))
        if wanted and name is None:
            raise BadLookup("không có hũ này. Các hũ: " + ", ".join(JAR_LABELS.values()) + ".")
        view = self.jars.view()
        if view is None:
            return [self.jars.how_to_start()]
        jars = [jar for jar in view.jars if name in (None, jar.label)]
        lines = [f"6 hũ, tính từ {_show(view.since)} ({BOT_FIGURES}):"]
        lines += [f"• {_jar(jar)}" for jar in jars]
        if name is None and view.waiting:
            lines.append(f"Chưa chuyển tổng cộng: {format_vnd(view.waiting)}")
        if planned:
            lines += [
                f"Nếu chi thêm {format_vnd(planned)} từ hũ {jar.label}: "
                f"{_left_in_jar(jar.left - planned)}"
                for jar in jars
            ]
        if name is None and view.held:
            held = sum(h.amount for h in view.held)
            lines.append(
                "Chưa tính vào hũ, chờ bạn trả lời trên trang Hũ: "
                f"{_entries(len(view.held))}, {format_vnd(held)}"
            )
        return lines

    def _goals(self, args: _Args) -> list[str]:
        view = self.goals.view()
        if view is None:
            return [self.jars.how_to_start()]
        held = view.jars.left(Jar.LONG_TERM)
        lines = [
            f"Mục tiêu trong hũ {JAR_LABELS[Jar.LONG_TERM]} ({_left_in_jar(held, 'có')}; "
            f"{BOT_FIGURES}):"
        ]
        lines += [f"• {_goal(goal)}" for goal in view.goals]
        if not view.goals:
            lines.append("Chưa có mục tiêu nào. Thêm trên trang Hũ.")
        lines.append(f"{FREE}: {format_balance(view.free)}")
        if (fund := view.emergency) is not None:
            offer = (
                f"đề xuất {format_vnd(fund.target)}, bằng {fund.basis}"
                if fund.target
                else f"chưa đề xuất được số tiền vì {fund.basis}"
            )
            lines.append(f"{EMERGENCY}: {offer}")
        return lines

    # --- helpers --------------------------------------------------------------------------------
    def _spent(self, period: _Period, category: str | None) -> _Spent:
        """Chi tiêu of ``period``, only in ``category`` if given."""
        totals: dict[str, int] = {}
        entries = 0
        with self.db.connect() as conn:
            for item in spending_items(conn, self.owner_id(conn)):
                if period.holds(item.occurred_at) and category in (None, item.category):
                    totals[item.category] = totals.get(item.category, 0) + item.amount
                    entries += item.is_entry
        rows = sorted(((n, s) for n, s in totals.items() if s > 0), key=lambda row: -row[1])
        return _Spent(dict(rows), max(0, sum(totals.values())), entries)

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


def _entries(count: int) -> str:
    return f"{count} khoản" if count else "không có khoản nào"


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


def _left_in_jar(left: int, label: str = "còn") -> str:
    return f"{label} {format_vnd(left)}" if left >= 0 else f"âm {format_vnd(-left)}"


def _jar(jar: JarLine) -> str:
    parts = [f"{jar.label}: {_left_in_jar(jar.left)}", f"{jar.percent}% thu nhập"]
    if jar.waiting:
        parts.append(f"chưa chuyển {format_vnd(jar.waiting)}")
    for what, names in (("nhận tiền từ", jar.puts_in), ("chi cho", jar.spends)):
        if names:
            parts.append(f"{what} {', '.join(map(_quote, names))}")
    return ", ".join(parts)


def _goal(goal: GoalLine) -> str:
    text = (
        f"{_quote(goal.name)}: đã có {format_vnd(goal.held)} / {format_vnd(goal.target)} "
        f"({goal.percent}%)"
    )
    if (missing := goal.target - goal.held) > 0:
        text += f", còn thiếu {format_vnd(missing)}"
    if goal.due:
        text += f", cần trước {_show(goal.due)}"
    status = goal.status or "Chưa đặt ngày cần nên chưa đoán được khi nào đủ."
    return f"{text}. {status}"
