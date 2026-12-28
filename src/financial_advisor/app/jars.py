"""F6: Hũ. When the jars started, and what is in them now, for the web page and /hu.

Only the start, Son's answers (``app.payday``), his changes (``app.jarchanges``) and what he let
another jar pay for (``app.paidfrom``) are stored; the balances are worked out from the
transactions each time they are shown (ADR 0005, ``domain.jars``), so a corrected transaction
needs nothing done here.
"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum, auto

from financial_advisor.app.budgets import spending_items
from financial_advisor.app.categories import Categories, Category
from financial_advisor.app.webread import income_items
from financial_advisor.db import Database
from financial_advisor.domain.jars import (
    JAR_LABELS,
    PERCENTS,
    SAVING_JARS,
    Answer,
    Balances,
    Event,
    Held,
    Income,
    Jar,
    Moved,
    Openings,
    Place,
    PutIn,
    Spent,
    balances,
    names_savings_book,
)
from financial_advisor.domain.ledger import VIETNAM, Kind
from financial_advisor.domain.money import format_balance, format_vnd
from financial_advisor.domain.text import mask_digits, shorten

NO_SALARY = "Chưa có khoản nào được ghi là Lương."
BOT_FIGURES = "số bot tính từ giao dịch, không phải tiền thật ở ngân hàng"
NOT_THE_BANK = f"Đây là {BOT_FIGURES}."


class Start(Enum):
    DONE = auto()
    ALREADY = auto()  # the first start stands
    SALARY_CHANGED = auto()  # no longer the latest Lương


@dataclass(frozen=True)
class Salary:
    id: int
    amount: int
    occurred_at: datetime

    @property
    def day(self) -> date:
        return self.occurred_at.astimezone(VIETNAM).date()


@dataclass(frozen=True)
class HeldLine:
    """An investment only Son can place, so not counted yet."""

    tx_id: int
    amount: int
    may_repeat: bool
    day: date
    memo: str  # as it may be shown
    ask: bool  # in Telegram too: its own message has gone out, and it is not from the backfill


@dataclass(frozen=True)
class Reading:
    """The jars at one moment, for whoever shows or settles them."""

    since: datetime
    balances: Balances
    held: list[HeldLine]  # in the order they occurred
    percents: dict[Jar, int]  # in force now
    by_itself: set[int]  # investments in Tự do tài chính without an answer
    last_event: datetime
    version: str  # changes with every answer and every payday message that can be answered


@dataclass(frozen=True)
class JarLine:
    jar: Jar
    label: str
    percent: int
    left: int
    saving: bool
    waiting: int  # Chưa chuyển; always 0 for a jar to spend from
    puts_in: list[str]  # the visible Danh mục whose transactions put money in
    spends: list[str]  # the visible Danh mục that spend from it


@dataclass(frozen=True)
class JarView:
    since: date
    jars: list[JarLine]
    held: list[HeldLine]
    version: str

    @property
    def waiting(self) -> int:
        return sum(jar.waiting for jar in self.jars)

    def left(self, jar: Jar) -> int:
        return next(line.left for line in self.jars if line.jar is jar)


class Jars:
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

    # --- starting -----------------------------------------------------------------------------
    def latest_salary(self) -> Salary | None:
        """The Lương the jars would start from."""
        with self.db.connect() as conn:
            return _latest_salary(conn, self.owner_id(conn))

    def start(self, salary_id: int, openings: Openings) -> Start:
        """Start from the Lương Son was shown; nothing changes unless it is ``DONE``."""
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            user_id = self.owner_id(conn)
            salary = _latest_salary(conn, user_id)
            if salary is None or salary.id != salary_id:
                return Start.SALARY_CHANGED
            done = conn.execute(
                """INSERT OR IGNORE INTO jar_starts
                       (user_id, started_at, long_term_vnd, freedom_vnd, created_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (
                    user_id,
                    salary.occurred_at.isoformat(),
                    openings.long_term,
                    openings.freedom,
                    self.clock().isoformat(),
                ),
            )
            if done.rowcount != 1:
                return Start.ALREADY
            # The page shows what to move: no payday message for a Lương known by now.
            conn.execute(
                "UPDATE transactions SET payday_told = 1 WHERE user_id = ? AND kind = ?",
                (user_id, Kind.SALARY.value),
            )
            return Start.DONE

    # --- reading ------------------------------------------------------------------------------
    def since(self, conn: sqlite3.Connection, user_id: int) -> datetime | None:
        """When the jars started; None before that."""
        row = conn.execute(
            "SELECT started_at FROM jar_starts WHERE user_id = ?", (user_id,)
        ).fetchone()
        return None if row is None else datetime.fromisoformat(row["started_at"])

    def read(
        self, conn: sqlite3.Connection, user_id: int, trying: Category | None = None
    ) -> Reading | None:
        """The balances now, inside the caller's transaction; None before the start. ``trying``:
        as if that Danh mục were like this."""
        since = self.since(conn, user_id)
        if since is None:
            return None
        row = conn.execute(
            "SELECT long_term_vnd, freedom_vnd FROM jar_starts WHERE user_id = ?", (user_id,)
        ).fetchone()
        categories = {c.name: c for c in self.categories.all(conn)}
        if trying is not None:
            categories[trying.name] = trying
        rows = {
            int(r["id"]): r
            for r in conn.execute("SELECT * FROM transactions WHERE user_id = ?", (user_id,))
        }
        events = _events(conn, user_id, since, categories, rows)
        answers = _answers(conn, user_id)
        state = balances(
            Openings(row["long_term_vnd"], row["freedom_vnd"]),
            [*events, *answers, *_moves(conn, user_id)],
        )
        held = [_held_line(h, rows[h.tx_id]) for h in state.held]
        asking = conn.execute(
            "SELECT id FROM paydays WHERE user_id = ? AND open = 1", (user_id,)
        ).fetchone()
        return Reading(
            since=since,
            balances=state,
            held=held,
            percents=percents_at(conn, user_id, self.clock()),
            by_itself={tx_id for tx_id in state.counted if rows[tx_id]["place"] is None},
            last_event=max(
                (e.counts_from if isinstance(e, PutIn) else e.at for e in events), default=since
            ),
            version=f"{answers[-1].id if answers else 0}-{asking['id'] if asking else 0}",
        )

    def save_answer(
        self,
        conn: sqlite3.Connection,
        user_id: int,
        reading: Reading,
        asked: dict[Jar, int],
        moved: int,
    ) -> None:
        """Inside the write transaction that made ``reading``: the investments it counts are the
        ones known when Son answered. One that is held may be the very money he confirms, and one
        that is not an investment now may become one again: neither is known.
        An answer never comes before what it is about, whatever the bank's clock says."""
        answer_id = conn.execute(
            """INSERT INTO jar_answers (user_id, answered_at, long_term_vnd, freedom_vnd, moved_vnd)
               VALUES (?, ?, ?, ?, ?)""",
            (
                user_id,
                max(self.clock(), reading.last_event).isoformat(),
                asked[Jar.LONG_TERM],
                asked[Jar.FREEDOM],
                moved,
            ),
        ).lastrowid
        known, counted = _known(conn, user_id), reading.balances.counted
        conn.executemany(
            "UPDATE transactions SET known_since = ? WHERE id = ?",
            [(None, tx_id) for tx_id in known.keys() - counted]
            + [(answer_id, tx_id) for tx_id in counted - known.keys()],
        )

    def pass_on_known(self, conn: sqlite3.Connection, deleted: int, copy: int) -> None:
        """A Nhập tay gives way to the bank's copy of the same money: what Son answered about
        the one stands for the other, unless he gave the copy a jar of its own. "Already counted"
        about the copy gives way too: it can mean the Nhập tay itself. What it brought the Mục
        tiêu came with the copy from now on."""
        conn.execute(
            "UPDATE goal_moves SET transaction_id = ? WHERE transaction_id = ?", (copy, deleted)
        )
        conn.execute(
            """UPDATE transactions SET known_since = old.known_since, place = old.place,
                   placed_at = old.placed_at
               FROM (SELECT * FROM transactions WHERE id = ?) AS old
               WHERE transactions.id = ? AND transactions.category = old.category
                   AND (transactions.place IS NULL OR transactions.place = ?)
                   AND (old.known_since IS NOT NULL OR old.place IS NOT NULL)""",
            (deleted, copy, Place.ALREADY.value),
        )

    def view(self, conn: sqlite3.Connection | None = None) -> JarView | None:
        """The six jars now; None before the start. ``conn``: inside the caller's transaction."""
        if conn is None:
            with self.db.connect() as own:
                own.execute("BEGIN")  # one moment: a rename changes names and transactions
                return self.view(own)
        reading = self.read(conn, self.owner_id(conn))
        categories = self.categories.all(conn)
        if reading is None:
            return None
        return JarView(
            since=reading.since.astimezone(VIETNAM).date(),
            jars=_lines(reading, [c for c in categories if not c.hidden]),
            held=reading.held,
            version=reading.version,
        )

    def how_to_start(self) -> str:
        """What /hu, /muctieu and the coach say before the start."""
        salary = self.latest_salary()
        if salary is None:
            return (
                f"{NO_SALARY} Mở khoản lương gần nhất trong Giao dịch trên web, chọn Lương, "
                "rồi bắt đầu chia tiền vào 6 hũ."
            )
        return (
            "Bạn chưa bắt đầu dùng 6 hũ. Mở trang Hũ trên web và bấm Bắt đầu để chia khoản "
            f"Lương {format_vnd(salary.amount)} ngày {salary.day:%d/%m/%Y}."
        )

    def text(self) -> str:
        """/hu."""
        view = self.view()
        if view is None:
            return self.how_to_start()
        lines = [f"6 hũ của bạn, tính từ {view.since:%d/%m/%Y}:"]
        lines += [f"• {jar.label}: {format_balance(jar.left)}" for jar in view.jars]
        if view.waiting:
            parts = [f"{j.label} {format_vnd(j.waiting)}" for j in view.jars if j.waiting]
            lines.append(f"\nChưa chuyển: {format_vnd(view.waiting)} ({', '.join(parts)}).")
        return "\n".join([*lines, f"\n{NOT_THE_BANK}"])


def _lines(reading: Reading, visible: list[Category]) -> list[JarLine]:
    state = reading.balances
    return [
        JarLine(
            jar=jar,
            label=JAR_LABELS[jar],
            percent=reading.percents[jar],
            left=state.left[jar],
            saving=jar in SAVING_JARS,
            waiting=state.waiting.get(jar, 0),
            puts_in=[c.name for c in visible if c.jar is jar and c.invests],
            spends=[c.name for c in visible if c.jar is jar and not c.invests],
        )
        for jar in Jar
    ]


def _events(
    conn: sqlite3.Connection,
    user_id: int,
    since: datetime,
    categories: dict[str, Category],
    rows: dict[int, sqlite3.Row],
) -> list[Event]:
    """What moved money in or out of the jars since the start, from the one Thu nhập and the one
    Chi tiêu query; ``rows`` are the transactions themselves."""
    history = _percents(conn, user_id)
    events: list[Event] = [
        Income(i.occurred_at, i.amount, i.kind is Kind.SALARY, _in_force(history, i.occurred_at))
        for i in income_items(conn, user_id)
        if i.occurred_at >= since
    ]
    for item in spending_items(conn, user_id):
        if item.occurred_at >= since:
            category = categories.get(item.category)
            at, jar = item.occurred_at, category.jar if category else Jar.ESSENTIALS
            if category and category.invests:
                row = rows[item.id]
                place = Place(row["place"]) if row["place"] else None
                events.append(
                    PutIn(
                        at,
                        jar,
                        item.amount,
                        tx_id=item.id,
                        known_since=row["known_since"],
                        savings_book=names_savings_book(str(row["content"])),
                        place=place,
                        placed_at=datetime.fromisoformat(row["placed_at"]) if place else None,
                    )
                )
            else:
                paid = rows[item.id]["paid_jar"]  # Trả từ hũ khác
                events.append(Spent(at, Jar(paid) if paid else jar, item.amount))
    return events


def _percents(conn: sqlite3.Connection, user_id: int) -> list[tuple[datetime, dict[Jar, int]]]:
    """Each set of percentages Son chose with the time it took effect, the oldest first."""
    return [
        (datetime.fromisoformat(r["since"]), {jar: int(r[jar.value]) for jar in Jar})
        for r in conn.execute(
            "SELECT * FROM jar_percents WHERE user_id = ? ORDER BY id", (user_id,)
        )
    ]


def _in_force(history: list[tuple[datetime, dict[Jar, int]]], at: datetime) -> dict[Jar, int]:
    return next((percents for since, percents in reversed(history) if since <= at), PERCENTS)


def percents_at(conn: sqlite3.Connection, user_id: int, at: datetime) -> dict[Jar, int]:
    """The percentages an income of that moment is split by."""
    return _in_force(_percents(conn, user_id), at)


def _moves(conn: sqlite3.Connection, user_id: int) -> list[Moved]:
    """What Son moved between jars."""
    return [
        Moved(
            datetime.fromisoformat(r["moved_at"]),
            Jar(r["from_jar"]),
            Jar(r["to_jar"]),
            int(r["amount_vnd"]),
        )
        for r in conn.execute("SELECT * FROM jar_moves WHERE user_id = ? ORDER BY id", (user_id,))
    ]


def _held_line(held: Held, row: sqlite3.Row) -> HeldLine:
    return HeldLine(
        held.tx_id,
        held.amount,
        held.may_repeat,
        datetime.fromisoformat(row["occurred_at"]).astimezone(VIETNAM).date(),
        shorten(mask_digits(str(row["content"]))),
        bool(row["notified"]) and row["source"] != "backfill",
    )


def _known(conn: sqlite3.Connection, user_id: int) -> dict[int, int]:
    """Investments that were counted when Son answered: the first answer that knew each."""
    rows = conn.execute(
        "SELECT id, known_since FROM transactions WHERE user_id = ? AND known_since IS NOT NULL",
        (user_id,),
    )
    return {int(r["id"]): int(r["known_since"]) for r in rows}


def saving_amounts(row: sqlite3.Row) -> dict[Jar, int]:
    """The long_term_vnd and freedom_vnd columns of a row."""
    return {Jar.LONG_TERM: int(row["long_term_vnd"]), Jar.FREEDOM: int(row["freedom_vnd"])}


def _answers(conn: sqlite3.Connection, user_id: int) -> list[Answer]:
    """Son's answers, oldest first."""
    rows = conn.execute(
        """SELECT id, answered_at, long_term_vnd, freedom_vnd, moved_vnd FROM jar_answers
           WHERE user_id = ? ORDER BY id""",
        (user_id,),
    )
    return [
        Answer(
            int(r["id"]),
            datetime.fromisoformat(r["answered_at"]),
            saving_amounts(r),
            int(r["moved_vnd"]),
        )
        for r in rows
    ]


def _latest_salary(conn: sqlite3.Connection, user_id: int) -> Salary | None:
    found = [i for i in income_items(conn, user_id) if i.kind is Kind.SALARY]
    if not found:
        return None
    last = max(found, key=lambda i: (i.occurred_at, i.id))
    return Salary(last.id, last.amount, last.occurred_at)
