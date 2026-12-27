"""Hũ arithmetic (F6, ADR 0005): pure, no I/O. What is in each jar is worked out here and nowhere
else, from what happened since the start; it is never stored."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from financial_advisor.domain.text import contains_phrase, fold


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
    salary: bool = False


@dataclass(frozen=True)
class Spent:
    at: datetime
    jar: Jar
    amount: int  # negative for a Hoàn tiền


class Place(StrEnum):
    """Son's answer about one investment. The jars have the values of ``Jar``."""

    ALREADY = "already"  # Đã tính khi xác nhận
    LONG_TERM = Jar.LONG_TERM.value
    FREEDOM = Jar.FREEDOM.value


@dataclass(frozen=True)
class PutIn:
    """An Đầu tư/Tiết kiệm transaction: into a saving jar, not spent."""

    at: datetime  # when Son said its place, if he did: it fills what is Chưa chuyển then
    jar: Jar
    amount: int  # negative for a Hoàn tiền
    tx_id: int = 0
    known_since: int | None = None  # the first ``Answer`` given when it was already counted
    savings_book: bool = False  # its memo names one: only Son knows which jar it is for
    place: Place | None = None


@dataclass(frozen=True)
class Answer:
    """Son's answer about what was Chưa chuyển: he set ``moved`` aside, 0 for Bỏ qua."""

    id: int
    at: datetime
    asked: dict[Jar, int]  # per saving jar, as he was shown it
    moved: int


Event = Income | Spent | PutIn | Answer


@dataclass(frozen=True)
class Held:
    """An investment only Son can place: it counts nowhere until he answers."""

    tx_id: int
    amount: int
    may_repeat: bool  # it may be money he already confirmed; else only its jar is unknown


@dataclass(frozen=True)
class Balances:
    left: dict[Jar, int]
    waiting: dict[Jar, int]  # Chưa chuyển, per saving jar
    held: list[Held]


def jar_of(starter: str | None) -> Jar:
    return STARTER_JARS.get(starter or "", Jar.ESSENTIALS)


def names_savings_book(memo: str) -> bool:
    key = fold(memo)
    return any(contains_phrase(key, phrase) for phrase in ("tiet kiem", "tien gui"))


def split(amount: int) -> dict[Jar, int]:
    """An income's share for each jar, in whole đồng; what rounding leaves is Thiết yếu's."""
    shares = {jar: amount * percent // 100 for jar, percent in PERCENTS.items()}
    shares[Jar.ESSENTIALS] += amount - sum(shares.values())
    return shares


def share_moved(asked: dict[Jar, int], moved: int) -> dict[Jar, int]:
    """What Son moved, for each saving jar in proportion to what it asked for, in whole đồng."""
    long_term = moved * asked[Jar.LONG_TERM] // (sum(asked.values()) or 1)
    return {Jar.LONG_TERM: long_term, Jar.FREEDOM: moved - long_term}


def balances(openings: Openings, events: Iterable[Event]) -> Balances:
    """The six jars and what is Chưa chuyển, after everything in ``events``. Always: jars plus
    Chưa chuyển = openings + income - spending."""
    left = dict.fromkeys(Jar, 0)
    left[Jar.LONG_TERM], left[Jar.FREEDOM] = openings.long_term, openings.freedom
    waiting = dict.fromkeys(SAVING_JARS, 0)
    covered = dict.fromkeys(SAVING_JARS, 0)  # put in beyond Chưa chuyển, paid by Thiết yếu
    held: list[Held] = []
    # What came in at the same moment counts before what went out.
    ordered = sorted(events, key=lambda e: (e.at, not isinstance(e, Income)))
    salaries = [e.at for e in ordered if isinstance(e, Income) and e.salary]
    confirmed = [e for e in ordered if isinstance(e, Answer) and e.moved]
    for event in ordered:
        match event:
            case Income():
                for jar, share in split(event.amount).items():
                    (waiting if jar in SAVING_JARS else left)[jar] += share
            case Spent():
                left[event.jar] -= event.amount
            case Answer():
                for jar, amount in share_moved(event.asked, event.moved).items():
                    # More than was asked first uses what came in since, then Thiết yếu.
                    settled = min(max(event.asked[jar], amount), waiting[jar])
                    waiting[jar] -= settled
                    left[jar] += amount
                    left[Jar.ESSENTIALS] += settled - amount
                    covered[jar] += max(0, amount - settled)
            case PutIn():
                jar, amount = event.jar, event.amount
                if amount >= 0:
                    if event.place is Place.ALREADY:
                        continue
                    if event.place is not None:
                        jar = Jar(event.place.value)
                    else:
                        repeats = any(_may_repeat(event, a, salaries) for a in confirmed)
                        if repeats or event.savings_book:
                            held.append(Held(event.tx_id, amount, repeats))
                            continue
                    extra = max(0, amount - waiting[jar])
                else:  # money back: first out of what is held, then Thiết yếu gets what it paid
                    while held and amount < 0:
                        last = held.pop()
                        amount += last.amount
                        if amount > 0:
                            held.append(Held(last.tx_id, amount, last.may_repeat))
                            amount = 0
                    extra = -min(-amount, covered[jar])
                left[jar] += amount
                waiting[jar] -= amount - extra
                covered[jar] += extra
                left[Jar.ESSENTIALS] -= extra
    return Balances(left, waiting, held)


def _may_repeat(invested: PutIn, answer: Answer, salaries: list[datetime]) -> bool:
    """Whether the investment may be the money Son confirmed: the bot did not know it then, and
    no later Lương came between the two. The bank can report it after he answered, so an
    investment that happened before the answer counts as unknown too."""
    if invested.known_since is not None and invested.known_since <= answer.id:
        return False
    return answer.at > invested.at or not any(
        answer.at < salary <= invested.at for salary in salaries
    )
