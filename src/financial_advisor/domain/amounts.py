"""The check on amounts in a coach answer (ADR 0004): pure, no I/O.

Every amount written must equal a known one, or be a correct rounding of one at the precision
written ("2,3 triệu" for 2.347.500đ). Amounts written out to the đồng are exact. Amounts in words
("hai triệu") cannot be checked, so they never pass.
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

_UNITS = {
    "ty": Decimal(1_000_000_000),
    "trieu": Decimal(1_000_000),
    "tram_nghin": Decimal(100_000),
    "chuc_nghin": Decimal(10_000),
    "nghin": Decimal(1_000),
    "dong": Decimal(1),
}
_THOUSAND = r"(?:nghìn|nghin|ngàn|ngan|k)"
_BIG_UNIT = rf"(?:tỷ|tỉ|ty|triệu|trieu|{_THOUSAND})"
_GROUPED = r"\d{1,3}(?:[.,]\d{3})+"
_PART = re.compile(
    rf"(?P<num>\d{{1,3}}(?:\.\d{{3}})+,\d{{1,2}}(?!\d)|{_GROUPED}(?!\d)|\d+(?:[.,]\d+)?)"
    r"(?:\s*(?:"
    r"(?P<ty>tỷ|tỉ|ty)|(?P<trieu>triệu|trieu|tr)"
    rf"|(?P<tram_nghin>trăm\s+{_THOUSAND})|(?P<chuc_nghin>chục\s+{_THOUSAND})"
    rf"|(?P<nghin>{_THOUSAND})|(?P<dong>đồng|đ|₫|vnđ|vnd)"
    r")(?:(?P<tail>\d{1,3})(?![\d.,]*\d)|(?!\w)))?"
    r"(?P<half>\s+rưỡi)?"
)
_IN_WORDS = re.compile(
    r"(?<!\d )\b(?:một|hai|ba|bốn|tư|năm|sáu|bảy|tám|chín|mười|mươi|lăm|mốt|trăm|chục|vài|mấy|nửa)"
    rf"\s+{_BIG_UNIT}\b"
)
_BARE_DIGITS = 5  # a number without a unit is money from this length on (a year is not)


class _Reading(NamedTuple):
    value: Decimal
    precision: Decimal


@dataclass(frozen=True)
class _Amount:
    text: str
    readings: tuple[_Reading, ...]  # "2.347 triệu" can be read in two ways


def wrong_amounts(answer: str, sources: Iterable[str]) -> list[str]:
    """The amounts in ``answer``, as written, that no amount in ``sources`` accounts for."""
    known = {
        reading.value for source in sources for a in _amounts(source) for reading in a.readings
    }
    wrong = [
        a.text
        for a in _amounts(answer)
        if not any(_accounts_for(value, reading) for reading in a.readings for value in known)
    ]
    return wrong + [m.group() for m in _IN_WORDS.finditer(_tidy(answer))]


def _accounts_for(known: Decimal, written: _Reading) -> bool:
    if not written.value:
        return not known  # nothing is rounded away to 0
    steps = (known / written.precision).quantize(Decimal(1), ROUND_HALF_UP)
    return steps * written.precision == written.value


def _tidy(text: str) -> str:
    return unicodedata.normalize("NFC", text).lower()


def _amounts(text: str) -> list[_Amount]:
    text = _tidy(text)
    found: list[_Amount] = []
    position = 0
    while match := _PART.search(text, position):
        position = match.end()
        before = text[match.start() - 1 : match.start()]
        unit = _unit(match)
        if unit is None:
            if before == "/" or before.isalnum() or re.match(r"\s*%|/\d", text[position:]):
                continue  # a date, a name like covid19, a percentage
            digits = match["num"]
            if re.fullmatch(_GROUPED, digits) or (
                digits.isdecimal() and len(digits) >= _BARE_DIGITS
            ):
                whole = Decimal(re.sub(r"\D", "", digits))
                found.append(_Amount(digits, (_Reading(whole, Decimal(1)),)))
            continue
        readings = _readings(match, unit)
        # "2 triệu 348 nghìn": smaller units that follow belong to the same amount.
        while (after := _PART.match(text, _skip_spaces(text, position))) and (
            smaller := _unit(after)
        ):
            if smaller >= unit:
                break
            unit, position = smaller, after.end()
            readings = tuple(
                _Reading(big.value + small.value, small.precision)
                for big in readings
                for small in _readings(after, unit)
            )
        found.append(_Amount(text[match.start() : position], readings))
    return found


def _skip_spaces(text: str, position: int) -> int:
    while text[position : position + 1] == " ":
        position += 1
    return position


def _unit(match: re.Match[str]) -> Decimal | None:
    return next((size for name, size in _UNITS.items() if match[name]), None)


def _readings(match: re.Match[str], unit: Decimal) -> tuple[_Reading, ...]:
    num = match["num"]
    numbers: list[str] = []
    if "," in num and "." in num:
        numbers.append(num.replace(".", "").replace(",", "."))
    else:
        if re.fullmatch(_GROUPED, num) or num.isdecimal():
            numbers.append(re.sub(r"\D", "", num))
        if len(re.findall(r"[.,]", num)) == 1 and (unit > 1 or not numbers):
            numbers.append(num.replace(",", "."))
    extra, step = Decimal(0), Decimal(1)
    if tail := match["tail"]:  # 2tr3 = 2,3 triệu
        step = Decimal(1).scaleb(-len(tail))
        extra = Decimal(tail) * step
    elif match["half"]:
        extra, step = Decimal("0.5"), Decimal("0.1")
    readings = []
    for number in map(Decimal, numbers):
        exponent = number.as_tuple().exponent
        precision = min(step, Decimal(1).scaleb(int(exponent)))
        readings.append(_Reading((number + extra) * unit, precision * unit))
    return tuple(readings)
