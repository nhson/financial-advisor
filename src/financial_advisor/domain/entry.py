"""Nhập tay: reading what Son types ("cafe 45k") into entries, without any I/O.

Rules (grilled 2026-12-22, see docs/system-design.md §5.5):
- a message without any digit is not an entry;
- pieces are split on new lines and on commas that are not inside a number;
- a leading "+" means money in, otherwise money out;
- "hôm qua" / "hôm kia" / "dd/mm[/yyyy]" move the entry back, keeping the time of day;
- the amount is the number with a money unit, else the last number; a bare number under 1,000
  means thousands; the rest of the piece is the memo;
- an amount of 0 or above MAX_AMOUNT, an impossible date or a future date asks Son to retype the
  whole message;
- anything the pattern cannot read with confidence is a PatternMiss, left to the LLM parser.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from financial_advisor.domain.ledger import VIETNAM, Direction

RetypeReason = Literal["zero", "huge", "future", "date"]


@dataclass(frozen=True)
class Entry:
    direction: Direction
    amount_vnd: int
    memo: str
    occurred_at: datetime  # timezone-aware, UTC


@dataclass(frozen=True)
class NotAnEntry:
    """No number at all: the text is something else (help reply now, coach later)."""


@dataclass(frozen=True)
class PatternMiss:
    """There is a number, but the pattern cannot read it with confidence."""


@dataclass(frozen=True)
class Retype:
    reason: RetypeReason


ParseResult = list[Entry] | NotAnEntry | PatternMiss | Retype

_SPLIT = re.compile(r"\n|,(?!\d)")
_DAY_WORD = re.compile(r"\bh[ôo]m\s+(qua|kia)\b", re.IGNORECASE)
_DATE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{2}|\d{4}))?(?![\d/])")
# Millions may carry a tail: "1tr2" = 1.200.000đ, and "1tr 2" too when it ends the entry.
# A letter may touch the amount only when a unit follows ("cafe45k", but not "covid19").
_AMOUNT = re.compile(
    r"(?<![\d.,])(?P<num>\d{1,3}(?:[.,]\d{3})+(?![.,]?\d)|\d+(?:[.,]\d+)?)"
    r"(?:\s*(?P<mil>triệu|trieu|tr)(?P<tail>\d{1,3}(?!\w)|\s+\d{1,3}\s*$)?"
    r"|\s*(?P<kilo>nghìn|nghin|ngàn|ngan|k))?(?!\w)",
    re.IGNORECASE,
)
# "+" means money in and "-" money out, at the start of the entry or right before the amount.
_SIGNS: dict[str, Direction] = {"+": "in", "-": "out", "−": "out"}
_SIGN_BEFORE = re.compile(r"([+\-−])\s*$")
_THOUSANDS = re.compile(r"\d{1,3}(?:[.,]\d{3})+")
_MEMO_TRIM = " \t,.;:-"
MAX_AMOUNT = 1_000_000_000_000  # 1.000 tỷ: more is a typo, and could overflow the database


def parse_entries(text: str, now: datetime) -> ParseResult:
    if not any(ch.isdigit() for ch in text):
        return NotAnEntry()
    pieces = [p.strip() for p in _SPLIT.split(text) if p.strip()]
    results = [_parse_piece(piece, now) for piece in pieces]
    retype = next((r for r in results if isinstance(r, Retype)), None)
    if retype is not None:
        return retype
    if any(not isinstance(r, Entry) for r in results):
        return PatternMiss()
    return [r for r in results if isinstance(r, Entry)]


def bare_amount(text: str) -> int | None:
    """The amount when the whole text is one amount ("3tr", "500k", "0") up to MAX_AMOUNT,
    else None."""
    match = _AMOUNT.fullmatch(text.strip())
    amount = _amount(match) if match else None
    return None if amount is None or amount > MAX_AMOUNT else amount


def check_entries(entries: Sequence[Entry], now: datetime) -> list[Entry] | Retype:
    """The same validity rules for entries the LLM parser read."""
    today = now.astimezone(VIETNAM).date()
    for entry in entries:
        if entry.amount_vnd <= 0:
            return Retype("zero")
        if entry.amount_vnd > MAX_AMOUNT:
            return Retype("huge")
        if entry.occurred_at.astimezone(VIETNAM).date() > today:
            return Retype("future")
    return list(entries)


def at_day(day: date, now: datetime) -> datetime:
    """That Vietnam day, at the current Vietnam time of day, in UTC."""
    local_time: time = now.astimezone(VIETNAM).time()
    return datetime.combine(day, local_time, tzinfo=VIETNAM).astimezone(UTC)


def _parse_piece(piece: str, now: datetime) -> Entry | PatternMiss | Retype:
    direction: Direction = "out"
    if piece[:1] in _SIGNS:
        direction, piece = _SIGNS[piece[0]], piece[1:].strip()

    today = now.astimezone(VIETNAM).date()
    day = today
    if match := _DAY_WORD.search(piece):
        day = today - timedelta(days=1 if match.group(1).lower() == "qua" else 2)
        piece = _cut(piece, match.span())
    elif match := _DATE.search(piece):
        parsed = _date(match, today)
        if parsed is None:
            return Retype("date")
        day = parsed
        piece = _cut(piece, match.span())

    amounts = [m for m in _AMOUNT.finditer(piece) if _has_unit(m) or not _after_letter(m)]
    with_unit = [m for m in amounts if _has_unit(m)]
    if len(with_unit) > 1 or not amounts:
        return PatternMiss()
    chosen = with_unit[0] if with_unit else amounts[-1]
    amount = _amount(chosen)

    if amount <= 0:
        return Retype("zero")
    if amount > MAX_AMOUNT:
        return Retype("huge")
    if day > today:
        return Retype("future")
    span = chosen.span()
    if sign := _SIGN_BEFORE.search(piece, 0, chosen.start()):
        direction, span = _SIGNS[sign.group(1)], (sign.start(), chosen.end())
    memo = _cut(piece, span).strip(_MEMO_TRIM)
    return Entry(direction, amount, memo, now if day == today else at_day(day, now))


def _has_unit(match: re.Match[str]) -> bool:
    return bool(match.group("mil") or match.group("kilo"))


def _after_letter(match: re.Match[str]) -> bool:
    start = match.start()
    return start > 0 and match.string[start - 1].isalpha()


def _amount(match: re.Match[str]) -> int:
    num = match.group("num")
    if _THOUSANDS.fullmatch(num):
        value = float(num.replace(".", "").replace(",", ""))
    else:
        value = float(num.replace(",", "."))
    value = min(value, 2.0 * MAX_AMOUNT)  # hundreds of digits read as infinity: still "huge"
    if match.group("mil"):
        tail = (match.group("tail") or "").strip()
        millions = value + (int(tail) / 10 ** len(tail) if tail else 0)
        return round(millions * 1_000_000)
    if match.group("kilo"):
        return round(value * 1_000)
    return round(value * 1_000) if value < 1_000 else round(value)


def _date(match: re.Match[str], today: date) -> date | None:
    day, month, year = int(match.group(1)), int(match.group(2)), match.group(3)
    full_year = today.year if year is None else int(year) + (2000 if len(year) == 2 else 0)
    try:
        return date(full_year, month, day)
    except ValueError:
        return None


def _cut(text: str, span: tuple[int, int]) -> str:
    return " ".join((text[: span[0]] + " " + text[span[1] :]).split())
