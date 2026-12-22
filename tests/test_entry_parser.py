"""Table test for the Nhập tay pattern parser (pure domain; the app seam covers the rest)."""

from datetime import UTC, date, datetime

import pytest

from financial_advisor.domain.entry import Entry, NotAnEntry, PatternMiss, Retype, parse_entries
from financial_advisor.domain.ledger import VIETNAM

NOW = datetime(2026, 12, 22, 3, 0, tzinfo=UTC)  # 10:00 on 22/12 in Vietnam
TODAY = date(2026, 12, 22)


def one(text: str) -> Entry:
    result = parse_entries(text, NOW)
    assert isinstance(result, list) and len(result) == 1, result
    return result[0]


@pytest.mark.parametrize(
    ("text", "amount", "memo"),
    [
        ("cafe 45k", 45_000, "cafe"),
        ("cafe 45K", 45_000, "cafe"),
        ("cafe 45.000", 45_000, "cafe"),
        ("cafe 45,000", 45_000, "cafe"),
        ("cafe 45000", 45_000, "cafe"),
        ("45k cafe", 45_000, "cafe"),
        ("cafe 45", 45_000, "cafe"),  # a bare number under 1,000 means thousands
        ("đổ xăng 1tr", 1_000_000, "đổ xăng"),
        ("tiền nhà 1 triệu", 1_000_000, "tiền nhà"),
        ("tiền nhà 1tr2", 1_200_000, "tiền nhà"),
        ("tiền nhà 1tr25", 1_250_000, "tiền nhà"),
        ("tiền nhà 1,2tr", 1_200_000, "tiền nhà"),
        ("tiền nhà 1.5tr", 1_500_000, "tiền nhà"),
        ("tiền nhà 5tr", 5_000_000, "tiền nhà"),
        ("điện 1.234.567", 1_234_567, "điện"),
        ("bánh mì 20 nghìn", 20_000, "bánh mì"),
        ("phở 2 tô 90k", 90_000, "phở 2 tô"),  # the number with a unit is the amount
        ("2 ly trà sữa 70", 70_000, "2 ly trà sữa"),  # no unit: the last number
        ("45k", 45_000, ""),
        ("cafe45k", 45_000, "cafe"),  # no space before the amount
        ("xe 1tr 2", 1_200_000, "xe"),  # "1tr 2" at the end reads as 1tr2
        ("tiền nhà 1 tr 2", 1_200_000, "tiền nhà"),
        ("điện 1tr 2 tháng", 1_000_000, "điện 2 tháng"),  # but not mid-sentence
    ],
)
def test_amounts_and_memo(text: str, amount: int, memo: str) -> None:
    entry = one(text)
    assert (entry.amount_vnd, entry.memo, entry.direction) == (amount, memo, "out")
    assert entry.occurred_at == NOW


@pytest.mark.parametrize(
    ("text", "direction", "memo"),
    [
        ("+150k Minh trả tiền ăn", "in", "Minh trả tiền ăn"),
        ("Minh trả +150k", "in", "Minh trả"),  # "+" right before the amount
        ("Minh trả + 150k", "in", "Minh trả"),
        ("+ Minh trả 150k", "in", "Minh trả"),
        ("cafe -150k", "out", "cafe"),
        ("-150k cafe", "out", "cafe"),
        ("cafe −150k", "out", "cafe"),  # the typographic minus too
        ("cafe - 150k", "out", "cafe"),
        ("+lương -150k", "out", "lương"),  # the sign at the amount wins
        ("phở 2-3 người 150k", "out", "phở 2-3 người"),  # a dash elsewhere is text
    ],
)
def test_plus_is_money_in_and_minus_money_out(text: str, direction: str, memo: str) -> None:
    entry = one(text)
    assert (entry.direction, entry.amount_vnd, entry.memo) == (direction, 150_000, memo)


@pytest.mark.parametrize(
    ("text", "day", "memo"),
    [
        ("hôm qua siêu thị 356k", date(2026, 12, 21), "siêu thị"),
        ("siêu thị 356k hôm qua", date(2026, 12, 21), "siêu thị"),
        ("Hôm kia gửi xe 5k", date(2026, 12, 20), "gửi xe"),
        ("12/12 thuốc 120k", date(2026, 12, 12), "thuốc"),
        ("thuốc 120k 1/12", date(2026, 12, 1), "thuốc"),
    ],
)
def test_date_words(text: str, day: date, memo: str) -> None:
    entry = one(text)
    local = entry.occurred_at.astimezone(VIETNAM)
    assert (local.date(), entry.memo) == (day, memo)
    assert local.time() == NOW.astimezone(VIETNAM).time()  # same time of day


def test_several_entries_split_on_new_lines_and_commas() -> None:
    result = parse_entries("cafe 45k, phở 50k\n+20k hoàn tiền gửi xe", NOW)
    assert isinstance(result, list)
    assert [(e.direction, e.amount_vnd, e.memo) for e in result] == [
        ("out", 45_000, "cafe"),
        ("out", 50_000, "phở"),
        ("in", 20_000, "hoàn tiền gửi xe"),
    ]


def test_a_comma_inside_an_amount_does_not_split() -> None:
    result = parse_entries("cafe 45,000, bánh 1,5tr", NOW)
    assert isinstance(result, list)
    assert [e.amount_vnd for e in result] == [45_000, 1_500_000]


@pytest.mark.parametrize("text", ["xin chào", "tháng này tiêu bao nhiêu?", "", "cafe"])
def test_text_without_a_number_is_not_an_entry(text: str) -> None:
    assert isinstance(parse_entries(text, NOW), NotAnEntry)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("cafe 0k", "zero"),
        ("cafe 0", "zero"),
        ("25/12 cafe 45k", "future"),
        ("31/02 cafe 45k", "date"),
        ("cafe 45k, phở 0k", "zero"),  # one bad entry rejects the whole message
    ],
)
def test_bad_entries_ask_to_retype(text: str, reason: str) -> None:
    result = parse_entries(text, NOW)
    assert isinstance(result, Retype) and result.reason == reason


@pytest.mark.parametrize(
    "text",
    [
        "cafe 45k bánh mì 20k",  # two amounts with units in one entry
        "cafe 45k, ngon",  # a piece without any number
    ],
)
def test_pattern_gives_up_so_the_llm_can_try(text: str) -> None:
    assert isinstance(parse_entries(text, NOW), PatternMiss)
