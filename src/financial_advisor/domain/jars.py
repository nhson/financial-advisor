"""Hũ arithmetic (F6, ADR 0005): pure, no I/O. What is in each jar is worked out here and nowhere
else, from what happened since the start; it is never stored."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class Jar(StrEnum):
    ESSENTIALS = "essentials"
    LONG_TERM = "long_term"
    FREEDOM = "freedom"
    EDUCATION = "education"
    PLAY = "play"
    GIVING = "giving"


JAR_LABELS = {
    Jar.ESSENTIALS: "Thiết yếu",
    Jar.LONG_TERM: "Tiết kiệm dài hạn",
    Jar.FREEDOM: "Tự do tài chính",
    Jar.EDUCATION: "Giáo dục",
    Jar.PLAY: "Hưởng thụ",
    Jar.GIVING: "Cho đi",
}
# Hũ tiết kiệm: their share of an income is Chưa chuyển until money is really set aside.
SAVING_JARS = (Jar.LONG_TERM, Jar.FREEDOM)
PERCENTS = {
    Jar.ESSENTIALS: 55,
    Jar.LONG_TERM: 10,
    Jar.FREEDOM: 10,
    Jar.EDUCATION: 10,
    Jar.PLAY: 10,
    Jar.GIVING: 5,
}
INVESTING = "Đầu tư/Tiết kiệm"  # the starter whose transactions put money into a saving jar
# By starter, whatever it is called now; any other Danh mục spends from Thiết yếu.
STARTER_JARS = {
    "Giáo dục": Jar.EDUCATION,
    "Cà phê": Jar.PLAY,
    "Mua sắm": Jar.PLAY,
    "Giải trí": Jar.PLAY,
    "Gia đình & Hiếu hỉ": Jar.GIVING,
    INVESTING: Jar.FREEDOM,
}


@dataclass(frozen=True)
class Openings:
    """What the two saving jars held before the start, as Son typed it."""

    long_term: int = 0
    freedom: int = 0


@dataclass(frozen=True)
class Income:
    at: datetime
    amount: int


@dataclass(frozen=True)
class Spent:
    at: datetime
    jar: Jar
    amount: int  # negative for a Hoàn tiền


@dataclass(frozen=True)
class PutIn:
    """An Đầu tư/Tiết kiệm transaction: into a saving jar, not spent."""

    at: datetime
    jar: Jar
    amount: int  # negative for a Hoàn tiền


Event = Income | Spent | PutIn


@dataclass(frozen=True)
class Balances:
    left: dict[Jar, int]
    waiting: dict[Jar, int]  # Chưa chuyển, per saving jar


def jar_of(starter: str | None) -> Jar:
    return STARTER_JARS.get(starter or "", Jar.ESSENTIALS)


def split(amount: int) -> dict[Jar, int]:
    """An income's share for each jar, in whole đồng; what rounding leaves is Thiết yếu's."""
    shares = {jar: amount * percent // 100 for jar, percent in PERCENTS.items()}
    shares[Jar.ESSENTIALS] += amount - sum(shares.values())
    return shares


def balances(openings: Openings, events: Iterable[Event]) -> Balances:
    """The six jars and what is Chưa chuyển, after everything in ``events``. Always: jars plus
    Chưa chuyển = openings + income - spending."""
    left = dict.fromkeys(Jar, 0)
    left[Jar.LONG_TERM], left[Jar.FREEDOM] = openings.long_term, openings.freedom
    waiting = dict.fromkeys(SAVING_JARS, 0)
    covered = dict.fromkeys(SAVING_JARS, 0)  # put in beyond Chưa chuyển, paid by Thiết yếu
    # What came in at the same moment counts before what went out.
    for event in sorted(events, key=lambda e: (e.at, not isinstance(e, Income))):
        match event:
            case Income():
                for jar, share in split(event.amount).items():
                    (waiting if jar in SAVING_JARS else left)[jar] += share
            case Spent():
                left[event.jar] -= event.amount
            case PutIn():
                jar = event.jar
                if event.amount >= 0:
                    extra = max(0, event.amount - waiting[jar])
                else:  # money back: Thiết yếu first gets what it paid, the rest waits again
                    extra = -min(-event.amount, covered[jar])
                left[jar] += event.amount
                waiting[jar] -= event.amount - extra
                covered[jar] += extra
                left[Jar.ESSENTIALS] -= extra
    return Balances(left, waiting)
