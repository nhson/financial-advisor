"""The check on amounts in a coach answer (ADR 0004): pure, no I/O.

Every amount written must equal a known one, or be a correct rounding of one at the precision
written ("2,3 triệu" for 2.347.500đ). Amounts written out to the đồng are exact. A number passes
unchecked only when it is clearly something else (a date, a percentage, a small count); an amount
that cannot be read, in words for instance ("hai triệu"), never passes.
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

_THOUSAND, _MILLION, _BILLION = Decimal(1_000), Decimal(1_000_000), Decimal(1_000_000_000)
# "tỷ lệ" and "đồng thời" are words, not units.
_TY = r"(?:tỷ|tỉ|ty)(?!\s+(?:lệ|giá|trọng|số|suất|phú))"
_TRIEU = r"(?:triệu|trieu|tr|củ|m)"
_NGHIN = r"(?:nghìn|nghin|ngàn|ngan|k)"
_DONG = r"(?:đồng(?!\s+(?:thời|nghiệp|hồ|ý|bộ|hành|nghĩa|đều|phục|loạt|tình))|đ|₫|vnđ|vnd)"
_GROUPED = r"\d{1,3}(?:[.,]\d{3})+"
_PART = re.compile(
    rf"(?P<num>\d{{1,3}}(?:\.\d{{3}})+,\d{{1,2}}(?!\d)|{_GROUPED}(?!\d)|\d+(?:[.,]\d+)?)"
    rf"(?:\s*(?:(?P<times>trăm|chục)\s+)?(?:(?P<ty>{_TY})|(?P<trieu>{_TRIEU})|(?P<nghin>{_NGHIN})"
    rf"|(?P<dong>{_DONG}))(?:(?P<tail>\d{{1,3}})(?!\d))?(?:\s*{_DONG})?(?!\w))?"
    r"(?P<half>\s+rưỡi)?"
)
_NEXT_PART = re.compile(rf"[ \u00a0]+(?={_PART.pattern})")  # on the same line
_IN_WORDS = re.compile(
    r"\b(?:một|hai|ba|bốn|tư|năm|sáu|bảy|tám|chín|mười|mươi|lăm|mốt|trăm|chục|vài|mấy|nửa)"
    rf"\s+(?:{_TY}|{_TRIEU}|{_NGHIN}|{_DONG})(?!\w)"
)
_DIGITS = {
    **{w: n for n, w in enumerate("một hai ba bốn năm sáu bảy tám chín".split(), start=1)},
    **{"mốt": 1, "tư": 4, "lăm": 5},
}
_NUMBER_WORD = rf"(?:{'|'.join([*_DIGITS, 'mười', 'mươi', 'trăm', 'chục', 'linh', 'lẻ', 'nửa'])})"
_BIG_UNIT = rf"(?:{_TY}|{_TRIEU}|{_NGHIN})(?!\w)"
_NUMBER_IN_WORDS = re.compile(
    rf"(?<!\d )(?<!\w){_NUMBER_WORD}(?:\s+{_NUMBER_WORD})*(?=\s+{_BIG_UNIT})"
)
_COUNTED = re.compile(r"\s+(?:khoản|giao dịch|lần|ngày|tuần|tháng|năm|danh mục)\b")
# "5 triệu 5", "một tỷ hai": the last number is tenths of the unit.
_TENTHS = re.compile(
    rf"(?<=\d)(\s*(?:{_TY}|{_TRIEU}))\s+(\d|{'|'.join(_DIGITS)})"
    rf"(?![\w.,%/]*\d)(?!\w)(?!{_COUNTED.pattern}|\s+{_BIG_UNIT}|\s+{_NUMBER_WORD}(?!\w))"
)
_RANGE = re.compile(rf"(?<![\w.,/])(\d+(?:[.,]\d+)?)\s*-\s*(?=\d+(?:[.,]\d+)?\s*({_BIG_UNIT}))")
# Numbers that are no money: a masked account, a date, a month, a percentage.
_NOT_MONEY = re.compile(
    r"\*{4}\d{4}(?!\d)"
    r"|(?<![\d.,/])(?:(?:0?[1-9]|[12]\d|3[01])/(?:0?[1-9]|1[0-2])(?:/(?:20)?\d{2})?"
    r"|(?:0?[1-9]|1[0-2])/20\d{2})(?![\d/]|[.,]\d|\s*[^\W\d_]{1,2}\b(?<=[kđm]))"
    r"|(?<![\d.,])\d+(?:[.,]\d+)?\s*(?:%|phần trăm)"
)
_YEAR = re.compile(r"(?:19|20)\d{2}")


class _Reading(NamedTuple):
    value: Decimal
    precision: Decimal


@dataclass(frozen=True)
class _Amount:
    text: str
    readings: tuple[_Reading, ...]  # "2.347 triệu" has two; none: cannot be read, so never right


def wrong_amounts(answer: str, sources: Iterable[str], quotes: Iterable[str] = ()) -> list[str]:
    """The amounts in ``answer``, as written, that no amount in ``sources`` accounts for.
    ``quotes`` are names and memos it may repeat word for word, numbers included."""
    known = {
        reading.value
        for source in sources
        for a in _amounts(_as_digits(source))
        for reading in a.readings
    }
    return [
        a.text
        for a in _amounts(without_quotes(answer, quotes))
        if not any(_accounts_for(value, reading) for reading in a.readings for value in known)
    ]


def without_quotes(text: str, quotes: Iterable[str]) -> str:
    """``text`` without the ``quotes`` in it. One that is nothing but an amount ("5TR") stays:
    it cannot be told from a figure."""
    for quote in sorted(set(quotes), key=len, reverse=True):
        if re.search(r"[^\W\d_]{2}", _PART.sub(" ", unicodedata.normalize("NFC", quote).lower())):
            text = re.sub(rf"(?<!\w){re.escape(quote)}(?!\w)", "(…)", text, flags=re.IGNORECASE)
    return text


def stated_amounts(texts: Iterable[str]) -> set[int]:
    """Every whole amount Son wrote, in digits or in words ("hai mươi triệu")."""
    values = {r.value for t in texts for a in _amounts(_as_digits(t)) for r in a.readings}
    return {int(v) for v in values if v == int(v)}


def _as_digits(text: str) -> str:
    """Amounts the way Son says them, rewritten the way ``_amounts`` reads them."""
    text = unicodedata.normalize("NFC", text).lower()
    text = _NUMBER_IN_WORDS.sub(lambda m: _number(m.group().split()) or m.group(), text)
    text = _TENTHS.sub(lambda m: f"{m[1]}{_DIGITS.get(m[2], m[2])}", text)
    return _RANGE.sub(r"\1 \2 - ", text)  # "3-5tr"


def _number(words: list[str]) -> str | None:
    """ "hai mươi lăm" → "25"; None when the words are no number ("trong năm hai triệu")."""
    if words == ["nửa"]:
        return "0,5"
    total, digit = 0, None
    for word in words:
        if word in _DIGITS:
            if digit is not None:
                return None
            digit = _DIGITS[word]
        elif word == "mười":
            total += 10
        elif word in ("mươi", "chục", "trăm"):
            total += (1 if digit is None else digit) * (100 if word == "trăm" else 10)
            digit = None
        elif word == "nửa":
            return None
    return str(total + (digit or 0))


def group_digits(text: str) -> str:
    """ "500000000đ" → "500.000.000đ": clearly money, so not to be masked as an account. Without
    a unit only a round number too short for an account counts ("5000000")."""
    return re.sub(
        r"(?<![\d.,])(?:\d{5,13}(?=\s*(?:đồng|đ|vnđ|vnd)\b)|[1-9]\d{1,4}000(?![\d.,]*\d))",
        lambda m: f"{int(m.group()):,}".replace(",", "."),
        text,
        flags=re.IGNORECASE,
    )


def _accounts_for(known: Decimal, written: _Reading) -> bool:
    if not written.value:
        return not known  # nothing is rounded away to 0
    steps = (known / written.precision).quantize(Decimal(1), ROUND_HALF_UP)
    return steps * written.precision == written.value


def _amounts(text: str) -> list[_Amount]:
    text = _NOT_MONEY.sub(" · ", unicodedata.normalize("NFC", text).lower())
    text = re.sub(r"[*_`]", "", text)  # "**9** triệu"
    found: list[_Amount] = []
    rest: list[str] = []  # what is not part of an amount, searched for amounts in words
    position = 0
    while match := _PART.search(text, position):
        rest.append(text[position : match.start()])
        position = match.end()
        unit = _unit(match)
        if unit is None:
            if (amount := _without_unit(match["num"], text[position : position + 1])) is not None:
                found.append(amount)
            continue
        readings = _readings(match, unit)
        # "2 triệu 348 nghìn": smaller units that follow belong to the same amount.
        while after := _NEXT_PART.match(text, position):
            part = _PART.match(text, after.end())
            assert part is not None
            smaller = _unit(part)
            if smaller is None:
                if not _COUNTED.match(text, part.end()):  # "2 triệu 9": how much is that?
                    readings, position = (), part.end()
                break
            if smaller >= unit:
                break
            unit, position = smaller, part.end()
            readings = tuple(
                _Reading(big.value + small.value, small.precision)
                for big in readings
                for small in _readings(part, unit)
            )
        found.append(_Amount(text[match.start() : position], readings))
    rest.append(text[position:])
    found += [_Amount(m.group(), ()) for m in _IN_WORDS.finditer(" · ".join(rest))]
    return found


def _without_unit(num: str, following: str) -> _Amount | None:
    """A number on its own: money when it is long or grouped, not when it is a year or a small
    count. One with decimals or stuck to letters ("9x") is neither, so it cannot be read."""
    if re.fullmatch(_GROUPED, num) or (
        num.isdecimal() and len(num) >= 4 and not _YEAR.fullmatch(num)
    ):
        return _Amount(num, (_Reading(Decimal(re.sub(r"\D", "", num)), Decimal(1)),))
    if not num.isdecimal() or (following.isalpha() and following != "h"):
        return _Amount(num + following, ())
    return None


def _unit(match: re.Match[str]) -> Decimal | None:
    units = {"ty": _BILLION, "trieu": _MILLION, "nghin": _THOUSAND, "dong": Decimal(1)}
    unit = next((size for name, size in units.items() if match[name]), None)
    if unit is None or not match["times"]:
        return unit
    return unit * (100 if match["times"] == "trăm" else 10)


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
