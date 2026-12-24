"""The coach's lookups (ADR 0004): read only, every sum done here, from the same queries as /chi
and the web. The coach picks one and its arguments; the text returned is all it learns, and is
also what Son gets when the coach's wording cannot be verified."""

import sqlite3
from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import Any

from financial_advisor.app.budgets import spending_between
from financial_advisor.app.categories import Categories, match_name
from financial_advisor.db import Database
from financial_advisor.domain.ledger import VIETNAM
from financial_advisor.domain.money import format_vnd
from financial_advisor.domain.text import mask_digits
from financial_advisor.ports import Lookup, LookupRequest

SPENDING = Lookup(
    name="chi_tieu",
    description=(
        "Chi tiêu từ ngày first đến ngày last (tính cả hai ngày): tổng và từng danh mục, đã trừ "
        "Hoàn tiền, không tính Chuyển nội bộ. category: tên một danh mục, hoặc null cho tất cả."
    ),
    parameters={
        "type": "object",
        "properties": {
            "first": {"type": "string", "description": "YYYY-MM-DD"},
            "last": {"type": "string", "description": "YYYY-MM-DD"},
            "category": {"type": ["string", "null"]},
        },
        "required": ["first", "last", "category"],
        "additionalProperties": False,
    },
)


class BadLookup(ValueError):
    """The request makes no sense; the message is for the model, never for Son. It must not
    repeat what the model sent."""


class Lookups:
    def __init__(
        self,
        db: Database,
        clock: Callable[[], datetime],
        owner_id: Callable[[sqlite3.Connection], int],
        categories: Categories,
    ) -> None:
        self.db = db
        self.clock = clock
        self.owner_id = owner_id
        self.categories = categories
        self._answers: dict[Lookup, Callable[[Mapping[str, Any]], str]] = {
            SPENDING: self._spending,
        }

    @property
    def offered(self) -> tuple[Lookup, ...]:
        return tuple(self._answers)

    def run(self, request: LookupRequest) -> str:
        """The figures as text. Raises BadLookup."""
        for lookup, answer in self._answers.items():
            if lookup.name == request.name:
                return mask_digits(answer(request.args))
        raise BadLookup("không có phép tra cứu này.")

    def _spending(self, args: Mapping[str, Any]) -> str:
        today = self.clock().astimezone(VIETNAM).date()
        first, last = _day(args, "first"), _day(args, "last")
        if first > last:
            raise BadLookup("first phải trước hoặc bằng last.")
        if first > today:
            raise BadLookup("khoảng thời gian này chưa tới.")
        last = min(last, today)
        with self.categories.steady, self.db.connect() as conn:
            user_id = self.owner_id(conn)
            totals, _ = spending_between(conn, user_id, first, last)
            category = self._category(args.get("category"), totals)
            since = _data_since(conn, user_id)
        period = f"ngày {_show(first)}" if first == last else f"{_show(first)} đến {_show(last)}"
        if category is not None:
            spent = max(0, totals.get(category, 0))
            lines = [f"Chi tiêu {category}, {period}: {format_vnd(spent)}"]
        else:
            rows = sorted(((n, s) for n, s in totals.items() if s > 0), key=lambda r: -r[1])
            total = sum(spent for _, spent in rows)
            lines = [f"Chi tiêu {period}: {format_vnd(total)}"]
            lines += [
                f"• {name}: {format_vnd(spent)} ({round(spent * 100 / total)}%)"
                for name, spent in rows
            ]
        if since is None:
            lines.append("Chưa có giao dịch nào.")
        elif since > first:
            lines.append(f"Dữ liệu chỉ có từ {_show(since)}.")
        return "\n".join(lines)

    def _category(self, wanted: object, totals: Mapping[str, int]) -> str | None:
        """Any name with data counts, hidden Danh mục included."""
        if wanted is None:
            return None
        names = list(dict.fromkeys([*(c.name for c in self.categories.all()), *totals]))
        if found := match_name(str(wanted), names):
            return found
        raise BadLookup("không có danh mục này. Các danh mục: " + ", ".join(names) + ".")


def _day(args: Mapping[str, Any], key: str) -> date:
    try:
        return date.fromisoformat(str(args[key]))
    except (KeyError, ValueError):
        raise BadLookup(f"{key} phải là một ngày có thật, dạng YYYY-MM-DD.") from None


def _show(day: date) -> str:
    return f"{day.day}/{day.month}/{day.year}"


def _data_since(conn: sqlite3.Connection, user_id: int) -> date | None:
    row = conn.execute(
        "SELECT MIN(occurred_at) AS first FROM transactions WHERE user_id = ?", (user_id,)
    ).fetchone()
    if row["first"] is None:
        return None
    return datetime.fromisoformat(row["first"]).astimezone(VIETNAM).date()
