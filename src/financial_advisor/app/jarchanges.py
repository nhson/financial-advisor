"""F6: what Son changes about the six Hũ on the web: the percentages, which jar a Danh mục
spends from, and money he moves between jars. The bot never does any of these by itself.

Only his acts are stored; the balances follow from them (``app.jars``, ADR 0005).
"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime

from financial_advisor.app.categories import Categories, Category
from financial_advisor.app.goals import FREE, Goals, Settled, Wrong
from financial_advisor.app.jars import Jars, JarView, percents_at
from financial_advisor.db import Database
from financial_advisor.domain.jars import JAR_LABELS, Jar
from financial_advisor.domain.money import format_balance, format_vnd


@dataclass(frozen=True)
class Shift:
    """One jar whose balance changes."""

    label: str
    before: int
    after: int


@dataclass(frozen=True)
class Preview:
    """What moving a Danh mục to another jar would do."""

    category: Category  # as it is now
    jar: Jar  # where it would go
    shifts: list[Shift]

    @property
    def seen(self) -> str:
        """What Son confirms: other amounts since then are shown to him again first."""
        return " ".join(f"{s.before}:{s.after}" for s in self.shifts)


class JarChanges:
    def __init__(
        self,
        db: Database,
        clock: Callable[[], datetime],
        owner_id: Callable[[sqlite3.Connection], int],
        categories: Categories,
        jars: Jars,
        goals: Goals,
    ) -> None:
        self.db = db
        self.clock = clock
        self.owner_id = owner_id
        self.categories = categories
        self.jars = jars
        self.goals = goals

    # --- percentages --------------------------------------------------------------------------
    def set_percents(self, percents: dict[Jar, int]) -> str | Wrong | None:
        """Each from 0 to 100, for income that occurs from now on; None when they are the ones in
        force."""
        if (total := sum(percents.values())) != 100:
            return Wrong(f"Tổng đang là {total}%, cần đúng 100%.")
        now = self.clock()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user_id = self.owner_id(conn)
            if percents == percents_at(conn, user_id, now):
                return None
            columns = [jar.value for jar in Jar]
            conn.execute(
                f"""INSERT INTO jar_percents (user_id, since, {", ".join(columns)})
                    VALUES (?, ?{", ?" * len(columns)})""",
                (user_id, now.isoformat(), *(percents[jar] for jar in Jar)),
            )
        return "Đã đổi tỷ lệ. Áp dụng cho Thu nhập từ bây giờ."

    # --- which jar a Danh mục uses ------------------------------------------------------------
    def movable(self, category_id: int) -> Category | None:
        """Any Danh mục, hidden ones too, but the one whose money goes into a saving jar."""
        category = self.categories.get(category_id)
        return None if category is None or category.invests else category

    def preview(self, category_id: int, jar: Jar) -> Preview | None:
        """The balances before and after; nothing changes. None: no such Danh mục to move."""
        with self.db.connect() as conn:
            conn.execute("BEGIN")
            return self._preview(conn, category_id, jar)

    def assign(self, category_id: int, jar: Jar, seen: str) -> str | None:
        """Move the Danh mục, for all its transactions since the start; None when that would no
        longer do what Son saw (``Preview.seen``)."""
        with self.categories.steady, self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            preview = self._preview(conn, category_id, jar)
            if preview is None or preview.seen != seen:
                return None
            conn.execute("UPDATE categories SET jar = ? WHERE id = ?", (jar.value, category_id))
        return f"{preview.category.name} giờ chi từ hũ {JAR_LABELS[jar]}."

    def _preview(self, conn: sqlite3.Connection, category_id: int, jar: Jar) -> Preview | None:
        found = {c.id: c for c in self.categories.all(conn)}.get(category_id)
        user_id = self.owner_id(conn)
        now = self.jars.read(conn, user_id)
        if found is None or found.invests or now is None:
            return None
        then = self.jars.read(conn, user_id, trying=replace(found, jar=jar))
        assert then is not None
        before, after = now.balances.left, then.balances.left
        return Preview(
            found,
            jar,
            [Shift(JAR_LABELS[j], before[j], after[j]) for j in Jar if before[j] != after[j]],
        )

    # --- moving money -------------------------------------------------------------------------
    def places(self) -> tuple[JarView, str] | None:
        """The jars to move money between, and the version ``move`` needs; None before the
        start."""
        with self.db.connect() as conn:
            conn.execute("BEGIN")
            view = self.jars.view(conn)
            return None if view is None else (view, _version(conn, self.owner_id(conn)))

    def move(self, version: str, source: str, to: str, amount: int) -> Settled | Wrong | None:
        """Move money from one jar to another. None when he moved some since ``version``: sent
        twice, it moves once. What is Chưa chuyển stays so: this is money already in the jars."""
        jars = {jar.value: jar for jar in Jar}
        if source not in jars:
            return Wrong("Chọn hũ lấy tiền.", "from")
        if to not in jars or to == source:
            return Wrong("Chọn nơi nhận khác nơi lấy tiền.", "to")
        if amount <= 0:
            return Wrong("Số tiền phải lớn hơn 0.", "amount")
        from_jar, to_jar = jars[source], jars[to]
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user_id = self.owner_id(conn)
            view = self.jars.view(conn)
            if view is None or version != _version(conn, user_id):
                return None
            if amount > (left := view.left(from_jar)):
                return Wrong(f"{JAR_LABELS[from_jar]} chỉ có {format_balance(left)}.", "amount")
            if from_jar is Jar.LONG_TERM and amount > (
                free := self.goals.free(conn, user_id, left)
            ):
                return Wrong(
                    f"{FREE} chỉ có {format_balance(free)}. Chuyển tiền từ mục tiêu về {FREE} "
                    "trước nhé.",
                    "amount",
                )
            conn.execute(
                """INSERT INTO jar_moves (user_id, moved_at, from_jar, to_jar, amount_vnd)
                   VALUES (?, ?, ?, ?, ?)""",
                (user_id, self.clock().isoformat(), from_jar.value, to_jar.value, amount),
            )
            entered = amount if to_jar is Jar.LONG_TERM else 0
            shared = self.goals.share_entered(conn, user_id, entered)
        return Settled(
            f"Đã chuyển {format_vnd(amount)} từ hũ {JAR_LABELS[from_jar]} sang hũ "
            f"{JAR_LABELS[to_jar]}.",
            shared,
        )


def _version(conn: sqlite3.Connection, user_id: int) -> str:
    row = conn.execute("SELECT MAX(id) FROM jar_moves WHERE user_id = ?", (user_id,)).fetchone()
    return str(row[0] or 0)
