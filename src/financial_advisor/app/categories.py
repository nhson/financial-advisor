"""F11 S4: the Danh mục list, its one owner (ADR 0003, update of 2026-12-24).

Son adds, renames, hides and shows categories on the web; Telegram and the categoriser only read
the list. Transactions, rules, budgets and thresholds store the *name*, so a rename updates them
all in one database transaction. Only visible categories can be chosen (by Son or the bot);
reports show whatever name is stored.
"""

import sqlite3
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from financial_advisor.db import Database
from financial_advisor.domain.categorise import FALLBACK_CATEGORY, STARTER_CATEGORIES, Choices
from financial_advisor.domain.jars import INVESTING, Jar, jar_of
from financial_advisor.domain.ledger import KIND_LABELS, Kind
from financial_advisor.domain.text import name_key
from financial_advisor.ports import Button, Keyboard

BUDGET_WAIT = "budget:"  # + name: pending_actions.action while a budget amount is awaited
NAME_LIMIT = 30
VISIBLE_LIMIT = 30  # Telegram pickers stay usable
RESERVED = frozenset(
    name_key(label) for kind, label in KIND_LABELS.items() if kind != Kind.SPENDING
)

BAD_LENGTH = f"Tên cần từ 1 đến {NAME_LIMIT} ký tự."
IS_RESERVED = "Tên này đã dùng cho loại giao dịch. Chọn tên khác nhé."
TOO_MANY = f"Tối đa {VISIBLE_LIMIT} danh mục đang hiện. Ẩn bớt một danh mục trước nhé."

# Every place that stores a category's name.
NAME_COLUMNS = (
    ("transactions", "category"),
    ("transactions", "refund_category"),
    ("categorisation_rules", "category"),
    ("budgets", "category"),
    ("budget_alerts", "category"),
    ("suggestions", "category"),  # the field only: a sent Gợi ý keeps its text
)


@dataclass(frozen=True)
class Category:
    id: int
    name: str
    starter: str | None  # the starter it came from; None: added by Son
    hidden: bool
    icon: str | None  # a chosen icon; None: its starter's, or the neutral tag
    chosen_jar: Jar | None = None  # the Hũ Son chose; None: its starter's, or Thiết yếu

    @property
    def jar(self) -> Jar:
        """The Hũ its transactions belong to."""
        return self.chosen_jar or jar_of(self.starter)

    @property
    def invests(self) -> bool:
        """Its transactions put money into a saving jar; that never changes."""
        return self.starter == INVESTING

    @property
    def fixed(self) -> bool:
        """Khác takes whatever cannot be sorted: never renamed or hidden."""
        return self.starter == FALLBACK_CATEGORY


@dataclass(frozen=True)
class Refused:
    """Nothing changed, and why; ``hidden`` is the hidden category already using the name."""

    text: str
    field: Literal["name", "icon"] | None = None  # the field to fix; None: neither
    hidden: Category | None = None


class Categories:
    def __init__(self, db: Database, owner_id: Callable[[sqlite3.Connection], int]) -> None:
        self.db = db
        self.owner_id = owner_id
        # The list changes only under this lock. Hold it from reading a name to the last use of
        # it (a message being sent included), so a rename waits instead of leaving the old name
        # behind. Never hold it during an LLM call (``settle`` covers those), and never take it
        # inside a database transaction. One process serves everything (main.py).
        self.steady = threading.RLock()

    # --- reading ----------------------------------------------------------------------------
    def all(self, conn: sqlite3.Connection | None = None) -> list[Category]:
        """In display order, hidden ones included; Khác always last. Pass ``conn`` to read them
        in the same database transaction as something else."""
        if conn is not None:
            return self._all(conn)
        with self.db.connect() as own:
            return self._all(own)

    def get(self, category_id: int) -> Category | None:
        return next((c for c in self.all() if c.id == category_id), None)

    def names(self) -> list[str]:
        """The names on offer now."""
        return [c.name for c in self.all() if not c.hidden]

    def choices(self) -> Choices:
        visible = [c for c in self.all() if not c.hidden]
        return Choices(
            ids={c.name: c.id for c in visible},
            by_starter={c.starter: c.name for c in visible if c.starter},
        )

    def settle(self, conn: sqlite3.Connection, choices: Choices, name: str | None) -> str | None:
        """The name to store for one picked from ``choices`` a while ago (the LLM takes seconds):
        its new name if it was renamed meanwhile, Khác if it was hidden or wiped."""
        if name is None:
            return None
        now = {c.id: c for c in self._all(conn)}.get(choices.ids.get(name, 0))
        return FALLBACK_CATEGORY if now is None or now.hidden else now.name

    # --- Telegram buttons ---------------------------------------------------------------------
    def keyboard(self, prefix: str) -> Keyboard:
        """One button per visible category; its data is ``prefix`` plus the category's ref."""
        buttons = [Button(c.name, prefix + _ref(c)) for c in self.all() if not c.hidden]
        return [buttons[i : i + 2] for i in range(0, len(buttons), 2)]

    def ref(self, name: str) -> str | None:
        return next((_ref(c) for c in self.all() if c.name == name and not c.hidden), None)

    def by_ref(self, ref: str) -> str | None:
        """The visible category a button stands for. Before S4 a button carried a place in the
        list, which then always was the starters in their order."""
        if ref.startswith("c") and ref[1:].isdecimal():
            found = [c for c in self.all() if c.id == int(ref[1:])]
        elif ref.isdecimal() and int(ref) < len(STARTER_CATEGORIES):
            found = [c for c in self.all() if c.starter == STARTER_CATEGORIES[int(ref)]]
        else:
            found = []
        return found[0].name if found and not found[0].hidden else None

    # --- changing (each returns the line that confirms it) ------------------------------------
    def add(self, name: str, icon: str | None) -> str | Refused:
        with self.steady, self.db.connect() as conn:
            existing = self._all(conn)
            name = _tidy(name)
            if problem := _problem(name, existing):
                return problem
            if _full(existing):
                return Refused(TOO_MANY)
            conn.execute(
                """INSERT INTO categories (user_id, name_vi, position, icon)
                   SELECT ?, ?, MAX(position) + 1, ? FROM categories WHERE user_id = ?""",
                (user_id := self.owner_id(conn), name, icon, user_id),
            )
        return f"Đã thêm danh mục {name}."

    def save(self, category: Category, name: str, icon: str | None) -> str | Refused | None:
        """Rename and set the icon; None when both are as they were."""
        with self.steady, self.db.connect() as conn:
            existing = {c.id: c for c in self._all(conn)}
            if category.id not in existing:
                return None  # wiped meanwhile
            category = existing.pop(category.id)  # as it is now: another tab may have renamed it
            name = _tidy(name)
            if problem := _problem(name, list(existing.values())):
                return problem
            if name == category.name and icon == category.icon:
                return None
            conn.execute(
                "UPDATE categories SET name_vi = ?, icon = ? WHERE id = ?",
                (name, icon, category.id),
            )
            if name == category.name:
                return f"Đã lưu danh mục {name}."
            user_id = self.owner_id(conn)
            for table, column in NAME_COLUMNS:
                conn.execute(
                    f"UPDATE {table} SET {column} = ? WHERE user_id = ? AND {column} = ?",
                    (name, user_id, category.name),
                )
            conn.execute(
                "UPDATE pending_actions SET action = ? WHERE user_id = ? AND action = ?",
                (BUDGET_WAIT + name, user_id, BUDGET_WAIT + category.name),
            )
        return f"Đã đổi tên {category.name} thành {name}."

    def hide(self, category: Category) -> str | None:
        """None when it is hidden already. The caller drops its Ngân sách first."""
        with self.steady:
            now = self.get(category.id)
            if now is None or now.hidden:
                return None
            self._set_hidden(category, True)
        return f"Đã ẩn danh mục {now.name}."

    def show(self, category: Category) -> str | Refused | None:
        """None when it is visible already."""
        with self.steady:
            now = self.get(category.id)
            if now is None or not now.hidden:
                return None
            if _full(self.all()):
                return Refused(TOO_MANY)
            self._set_hidden(category, False)
        return f"Danh mục {now.name} đã hiện lại."

    def _set_hidden(self, category: Category, hidden: bool) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE categories SET hidden = ? WHERE id = ?", (int(hidden), category.id)
            )

    # --- the starters -------------------------------------------------------------------------
    def seed(self, conn: sqlite3.Connection) -> None:
        """The 12 starters, once: a later start must not undo a rename."""
        if not self._all(conn):
            conn.executemany(
                "INSERT INTO categories (user_id, name_vi, starter, position) VALUES (?, ?, ?, ?)",
                [(self.owner_id(conn), n, n, i) for i, n in enumerate(STARTER_CATEGORIES)],
            )

    def reset(self, conn: sqlite3.Connection) -> None:
        """/xoadulieu: names Son made up are his data too. Starters keep their id."""
        user = (self.owner_id(conn),)
        conn.execute("DELETE FROM categories WHERE user_id = ? AND starter IS NULL", user)
        # Two steps: a starter may carry another one's name, and names are unique. The names in
        # between are longer than any Son can give.
        between = "~" * NAME_LIMIT
        conn.execute(f"UPDATE categories SET name_vi = '{between}' || id WHERE user_id = ?", user)
        conn.execute(
            "UPDATE categories SET name_vi = starter, hidden = 0, icon = NULL, jar = NULL"
            " WHERE user_id = ?",
            user,
        )

    def set_jar(self, conn: sqlite3.Connection, category_id: int, jar: Jar) -> None:
        """The Hũ it spends from, inside the caller's transaction (``app.jarchanges``)."""
        conn.execute("UPDATE categories SET jar = ? WHERE id = ?", (jar.value, category_id))

    def _all(self, conn: sqlite3.Connection) -> list[Category]:
        rows = conn.execute(
            """SELECT id, name_vi, starter, hidden, icon, jar FROM categories
               WHERE user_id = ? ORDER BY starter IS ?, position, id""",
            (self.owner_id(conn), FALLBACK_CATEGORY),
        )
        return [
            Category(
                r["id"],
                r["name_vi"],
                r["starter"],
                bool(r["hidden"]),
                r["icon"],
                Jar(r["jar"]) if r["jar"] else None,
            )
            for r in rows
        ]


def _ref(category: Category) -> str:
    return f"c{category.id}"


def _tidy(name: str) -> str:
    """Single spaces and no control characters."""
    words = " ".join(unicodedata.normalize("NFC", name).split())
    return "".join(ch for ch in words if unicodedata.category(ch) != "Cc")


def match_name(words: str, names: list[str]) -> str | None:
    """The name Son typed in a command: the whole name, else the part before "/"."""
    if not (wanted := name_key(words)):
        return None
    whole = [n for n in names if name_key(n) == wanted]
    found = whole or [n for n in names if name_key(n.split("/")[0]) == wanted]
    return found[0] if len(found) == 1 else None


def _problem(name: str, others: list[Category]) -> Refused | None:
    key = name_key(name)
    if len(name) > NAME_LIMIT or not key:
        return Refused(BAD_LENGTH, "name")
    if key in RESERVED:
        return Refused(IS_RESERVED, "name")
    twin = next((c for c in others if name_key(c.name) == key), None)
    if twin is None:
        return None
    if twin.hidden:
        return Refused(f"Danh mục {twin.name} đang ẩn.", "name", twin)
    return Refused(f"Đã có danh mục {twin.name}.", "name")


def _full(categories: list[Category]) -> bool:
    return sum(not c.hidden for c in categories) >= VISIBLE_LIMIT
