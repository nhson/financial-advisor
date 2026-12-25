"""Domain table tests for Hũ (F6.1, spec #48): splitting an income, and the balances over time.

Expected amounts are worked out by hand.
"""

from datetime import UTC, datetime

import pytest

from financial_advisor.domain.categorise import STARTER_CATEGORIES
from financial_advisor.domain.jars import (
    STARTER_JARS,
    Event,
    Income,
    Jar,
    Openings,
    PutIn,
    Spent,
    balances,
    split,
)

E, L, F, D, P, G = (
    Jar.ESSENTIALS,
    Jar.LONG_TERM,
    Jar.FREEDOM,
    Jar.EDUCATION,
    Jar.PLAY,
    Jar.GIVING,
)


def day(n: int) -> datetime:
    return datetime(2026, 12, n, 3, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("income", "expected"),
    [
        (20_000_000, (11_000_000, 2_000_000, 2_000_000, 2_000_000, 2_000_000, 1_000_000)),
        # 10% of 999 is 99,9 → 99; 5% is 49,95 → 49; the rest, 554, goes to Thiết yếu
        (999, (554, 99, 99, 99, 99, 49)),
        (7, (7, 0, 0, 0, 0, 0)),
    ],
)
def test_an_income_is_split_to_the_last_dong(income: int, expected: tuple[int, ...]) -> None:
    shares = split(income)
    assert tuple(shares[jar] for jar in (E, L, F, D, P, G)) == expected
    assert sum(shares.values()) == income


def test_the_saving_part_waits_and_the_rest_is_there_to_spend() -> None:
    state = balances(Openings(5_000_000, 1_000_000), [Income(day(1), 10_000_000)])

    assert state.left == {
        E: 5_500_000,
        L: 5_000_000,
        F: 1_000_000,
        D: 1_000_000,
        P: 1_000_000,
        G: 500_000,
    }
    assert state.waiting == {L: 1_000_000, F: 1_000_000}


def test_spending_empties_a_jar_and_the_next_income_fills_the_gap() -> None:
    first: list[Event] = [Income(day(1), 10_000_000), Spent(day(2), P, 1_300_000)]
    assert balances(Openings(), first).left[P] == -300_000

    assert balances(Openings(), [*first, Income(day(3), 10_000_000)]).left[P] == 700_000
    refunded: list[Event] = [*first, Spent(day(4), P, -200_000)]
    assert balances(Openings(), refunded).left[P] == -100_000


@pytest.mark.parametrize(
    ("put_in", "freedom", "waiting", "essentials"),
    [
        (400_000, 400_000, 600_000, 5_500_000),
        (1_000_000, 1_000_000, 0, 5_500_000),
        (1_500_000, 1_500_000, 0, 5_000_000),  # 500.000đ more than its share: from Thiết yếu
    ],
)
def test_money_put_in_fills_what_is_waiting_first(
    put_in: int, freedom: int, waiting: int, essentials: int
) -> None:
    state = balances(Openings(), [Income(day(1), 10_000_000), PutIn(day(2), F, put_in)])
    assert (state.left[F], state.waiting[F], state.left[E]) == (freedom, waiting, essentials)


def test_the_next_income_does_not_pay_back_what_went_in_beyond_the_share() -> None:
    state = balances(
        Openings(),
        # Given out of order: what happened first counts first.
        [Income(day(9), 10_000_000), PutIn(day(2), F, 1_500_000), Income(day(1), 10_000_000)],
    )
    assert (state.left[F], state.waiting[F], state.left[E]) == (1_500_000, 1_000_000, 10_500_000)


def test_money_taken_back_out_of_an_investment_waits_again() -> None:
    state = balances(
        Openings(),
        [Income(day(1), 10_000_000), PutIn(day(2), F, 1_000_000), PutIn(day(3), F, -300_000)],
    )
    assert (state.left[F], state.waiting[F]) == (700_000, 300_000)


@pytest.mark.parametrize(
    ("back", "freedom", "waiting", "essentials"),
    [
        # 1,5 triệu went in: 1 triệu was its share, 500.000đ came from Thiết yếu.
        (200_000, 1_300_000, 0, 5_200_000),  # Thiết yếu gets its money back first
        (1_500_000, 0, 1_000_000, 5_500_000),  # as if nothing had been invested
        (1_600_000, -100_000, 1_100_000, 5_500_000),
    ],
)
def test_a_refund_first_repays_what_essentials_covered(
    back: int, freedom: int, waiting: int, essentials: int
) -> None:
    events: list[Event] = [
        Income(day(1), 10_000_000),
        PutIn(day(2), F, 1_500_000),
        PutIn(day(3), F, -back),
    ]
    state = balances(Openings(), events)
    assert (state.left[F], state.waiting[F], state.left[E]) == (freedom, waiting, essentials)


def test_every_starter_named_in_the_jars_exists() -> None:
    assert set(STARTER_JARS) <= set(STARTER_CATEGORIES)
