"""Hũ arithmetic (F6, ADR 0005): pure, no I/O. What is in each jar is worked out here and nowhere
else, from what happened since the start; it is never stored."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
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
PERCENTS = {  # until Son sets others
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
    percents: Mapping[Jar, int] = field(default_factory=lambda: PERCENTS)  # in force at ``at``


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

    @property
    def jar(self) -> Jar | None:
        return None if self is Place.ALREADY else Jar(self.value)


@dataclass(frozen=True)
class PutIn:
    """An Đầu tư/Tiết kiệm transaction: into a saving jar, not spent."""

    at: datetime
    jar: Jar
    amount: int  # negative for a Hoàn tiền
    tx_id: int = 0
    known_since: int | None = None  # the first ``Answer`` given when it was already counted
    savings_book: bool = False  # its memo names one: only Son knows which jar it is for
    place: Place | None = None
    placed_at: datetime | None = None

    @property
    def counts_from(self) -> datetime:
        """An answer fills what is Chưa chuyển when it is given."""
        return self.placed_at or self.at


@dataclass(frozen=True)
class Answer:
    """Son's answer about what was Chưa chuyển: he set ``moved`` aside, 0 for Bỏ qua."""

    id: int
    at: datetime
    asked: dict[Jar, int]  # per saving jar, as he was shown it
    moved: int


@dataclass(frozen=True)
class Moved:
    """Money Son moved between two jars. What is Chưa chuyển stays so."""

    at: datetime
    source: Jar
    to: Jar
    amount: int


Event = Income | Spent | PutIn | Answer | Moved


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
    counted: set[int]  # the other investments, those already in a confirmation too


def jar_of(starter: str | None) -> Jar:
    return STARTER_JARS.get(starter or "", Jar.ESSENTIALS)


def names_savings_book(memo: str) -> bool:
    key = fold(memo)
    return any(contains_phrase(key, phrase) for phrase in ("tiet kiem", "tien gui"))


def split(amount: int, percents: Mapping[Jar, int] = PERCENTS) -> dict[Jar, int]:
    """An income's share for each jar, in whole đồng; what rounding leaves is Thiết yếu's."""
    shares = {jar: amount * percent // 100 for jar, percent in percents.items()}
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
    counted: set[int] = set()
    # What came in at the same moment counts before what went out.
    ordered = sorted(events, key=lambda e: (_counts_from(e), not isinstance(e, Income)))
    investments = [e for e in ordered if isinstance(e, PutIn)]
    returned = _match_refunds(investments)
    salaries = [e.at for e in ordered if isinstance(e, Income) and e.salary]
    unmatched = _unmatched([e for e in ordered if isinstance(e, Answer)], investments, salaries)

    def put_in(jar: Jar, amount: int) -> None:
        extra = max(0, amount - waiting[jar])
        left[jar] += amount
        waiting[jar] -= amount - extra
        covered[jar] += extra
        left[Jar.ESSENTIALS] -= extra

    def take_out(jar: Jar, amount: int) -> None:
        repaid = min(amount, covered[jar])  # Thiết yếu first gets back what it paid
        left[jar] -= amount
        waiting[jar] += amount - repaid
        covered[jar] -= repaid
        left[Jar.ESSENTIALS] += repaid

    for event in ordered:
        match event:
            case Income():
                for jar, share in split(event.amount, event.percents).items():
                    (waiting if jar in SAVING_JARS else left)[jar] += share
            case Spent():
                left[event.jar] -= event.amount
            case Moved():
                left[event.source] -= event.amount
                left[event.to] += event.amount
            case Answer():
                for jar, amount in share_moved(event.asked, event.moved).items():
                    # More than was asked first uses what came in since, then Thiết yếu.
                    settled = min(max(event.asked[jar], amount), waiting[jar])
                    waiting[jar] -= settled
                    left[jar] += amount
                    left[Jar.ESSENTIALS] += settled - amount
                    covered[jar] += max(0, amount - settled)
            case PutIn() if event.amount < 0:
                rest = -event.amount
                for back in returned:
                    if back.refund is event:
                        rest -= back.amount
                        source = back.investment
                        # Otherwise it is taken off where the investment itself is counted.
                        if source.tx_id in counted and event.at > source.counts_from:
                            take_out((source.place and source.place.jar) or source.jar, back.amount)
                take_out(event.jar, rest)
            case PutIn():
                mine = [back for back in returned if back.investment is event]
                if event.place is None:
                    repeats = any(_may_repeat(event, a, salaries) for a in unmatched)
                    if repeats or event.savings_book:
                        if amount := event.amount - sum(back.amount for back in mine):
                            held.append(Held(event.tx_id, amount, repeats))
                        continue
                counted.add(event.tx_id)
                if event.place is not Place.ALREADY:
                    before = sum(b.amount for b in mine if b.refund.at <= event.counts_from)
                    jar = (event.place and event.place.jar) or event.jar
                    put_in(jar, event.amount - before)
    return Balances(left, waiting, held, counted)


def _counts_from(event: Event) -> datetime:
    return event.counts_from if isinstance(event, PutIn) else event.at


@dataclass(frozen=True)
class _Returned:
    """The part of a Hoàn tiền that gives back one investment."""

    refund: PutIn
    investment: PutIn
    amount: int


def _match_refunds(events: list[PutIn]) -> list[_Returned]:
    """Which investments each Hoàn tiền gives back: one of exactly that amount, else the latest
    before it. Son's answers play no part, so answering never moves a refund to another one."""
    found: list[_Returned] = []
    remaining: list[tuple[PutIn, int]] = []  # oldest first
    for event in sorted(events, key=lambda e: (e.at, e.amount < 0, e.tx_id)):
        if event.amount >= 0:
            remaining.append((event, event.amount))
            continue
        back = -event.amount
        remaining.sort(key=lambda pair: (pair[1] == back, pair[0].at, pair[0].tx_id))
        while back and remaining:
            investment, amount = remaining.pop()
            part = min(back, amount)
            found.append(_Returned(event, investment, part))
            back -= part
            if amount > part:
                remaining.append((investment, amount - part))
    return found


def _unmatched(
    answers: list[Answer], investments: list[PutIn], salaries: list[datetime]
) -> list[Answer]:
    """The confirmations not yet used up by investments Son said were already in them."""
    rest = {answer.id: answer.moved for answer in answers}
    for invested in investments:
        if invested.place is Place.ALREADY:
            amount = invested.amount
            for answer in answers:
                if answer.at <= invested.counts_from and _may_repeat(invested, answer, salaries):
                    part = min(amount, rest[answer.id])
                    rest[answer.id] -= part
                    amount -= part
    return [answer for answer in answers if rest[answer.id]]


def _may_repeat(invested: PutIn, answer: Answer, salaries: list[datetime]) -> bool:
    """Whether the investment may be the money Son confirmed: the bot did not know it then, and
    no later Lương came between the two. The bank can report it after he answered, so an
    investment that happened before the answer counts as unknown too."""
    if invested.known_since is not None and invested.known_since <= answer.id:
        return False
    return answer.at > invested.at or not any(
        answer.at < salary <= invested.at for salary in salaries
    )
