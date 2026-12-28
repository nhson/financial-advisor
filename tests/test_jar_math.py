"""Domain table tests for Hũ (F6, spec #48): splitting an income, the balances over time,
and what an answer to the payday message settles.

Expected amounts are worked out by hand.
"""

from datetime import UTC, datetime

import pytest

from financial_advisor.domain.categorise import STARTER_CATEGORIES
from financial_advisor.domain.jars import (
    STARTER_JARS,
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
    share_moved,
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


def test_an_income_is_split_by_its_own_percentages() -> None:
    percents = {E: 34, L: 33, F: 33, D: 0, P: 0, G: 0}
    assert split(101, percents) == {E: 35, L: 33, F: 33, D: 0, P: 0, G: 0}
    state = balances(Openings(), [Income(day(1), 101, percents=percents), Income(day(2), 100)])
    assert state.left == {E: 90, L: 0, F: 0, D: 10, P: 10, G: 5}
    assert state.waiting == {L: 43, F: 43}


def test_moving_money_changes_two_jars_and_nothing_else() -> None:
    events: list[Event] = [Income(day(1), 1_000), Moved(day(2), P, L, 60), Moved(day(3), L, G, 10)]
    state = balances(Openings(), events)
    assert state.left == {E: 550, L: 50, F: 0, D: 100, P: 40, G: 60}
    assert state.waiting == {L: 100, F: 100}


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


# --- answers to the payday message --------------------------------------------------------------


@pytest.mark.parametrize(
    ("moved", "long_term", "freedom", "essentials"),
    [
        (2_000_000, 1_000_000, 1_000_000, 5_500_000),  # Đã chuyển
        (0, 0, 0, 7_500_000),  # Bỏ qua lần này
        (1_000_000, 500_000, 500_000, 6_500_000),  # less: the rest to Thiết yếu
        (3_000_000, 1_500_000, 1_500_000, 4_500_000),  # more: the rest from Thiết yếu
    ],
)
def test_an_answer_settles_what_waits(
    moved: int, long_term: int, freedom: int, essentials: int
) -> None:
    answer = Answer(1, day(2), {L: 1_000_000, F: 1_000_000}, moved)
    state = balances(Openings(), [Income(day(1), 10_000_000), answer])
    assert (state.left[L], state.left[F], state.left[E]) == (long_term, freedom, essentials)
    assert state.waiting == {L: 0, F: 0}


@pytest.mark.parametrize(
    ("moved", "expected"),
    [(1_000_000, (200_000, 800_000)), (1, (0, 1)), (999, (199, 800)), (0, (0, 0))],
)
def test_what_was_moved_is_shared_in_proportion(moved: int, expected: tuple[int, int]) -> None:
    shares = share_moved({L: 500_000, F: 2_000_000}, moved)
    assert (shares[L], shares[F]) == expected


def test_an_answer_leaves_what_came_after_it_was_shown() -> None:
    answer = Answer(1, day(3), {L: 1_000_000, F: 1_000_000}, 2_000_000)
    state = balances(Openings(), [Income(day(1), 10_000_000), Income(day(2), 1_000_000), answer])
    assert state.waiting == {L: 100_000, F: 100_000}


def test_an_income_corrected_down_after_the_answer_is_covered_by_essentials() -> None:
    answer = Answer(1, day(2), {L: 1_000_000, F: 1_000_000}, 2_000_000)
    state = balances(Openings(), [Income(day(1), 6_000_000), answer])
    assert (state.left[L], state.left[F]) == (1_000_000, 1_000_000)
    assert state.left[E] == 3_300_000 - 800_000
    assert state.waiting == {L: 0, F: 0}


SALARY = Income(day(1), 10_000_000, salary=True)
CONFIRMED = Answer(1, day(5), {L: 1_000_000, F: 1_000_000}, 2_000_000)


@pytest.mark.parametrize(
    ("happened", "known_since", "held"),
    [
        (4, 1, False),  # the bot knew it when Son answered: it had already filled its part
        (4, None, True),  # it happened before the answer, but arrived after
        (6, None, True),
        (6, 2, True),  # a later answer knew it, this one did not
    ],
)
def test_an_investment_the_confirmation_did_not_know_is_held(
    happened: int, known_since: int | None, held: bool
) -> None:
    invested = PutIn(day(happened), F, 500_000, tx_id=7, known_since=known_since)
    state = balances(Openings(), [SALARY, CONFIRMED, invested])
    assert state.held == ([Held(7, 500_000, may_repeat=True)] if held else [])


def test_an_investment_after_the_next_salary_or_a_skip_counts_at_once() -> None:
    invested = PutIn(day(10), F, 500_000, tx_id=7)
    again = Income(day(9), 10_000_000, salary=True)
    state = balances(Openings(), [SALARY, CONFIRMED, again, invested])
    assert (state.left[F], state.waiting[F], state.held) == (1_500_000, 500_000, [])

    skipped = Answer(1, day(5), {L: 1_000_000, F: 1_000_000}, 0)
    state = balances(Openings(), [SALARY, skipped, invested])
    assert (state.left[F], state.left[E], state.held) == (500_000, 7_000_000, [])


def test_money_back_first_cancels_what_is_held() -> None:
    invested = PutIn(day(6), F, 500_000, tx_id=7)
    back = PutIn(day(8), F, -200_000, tx_id=8)
    state = balances(Openings(), [SALARY, CONFIRMED, invested, back])
    assert (state.left[F], state.held) == (1_000_000, [Held(7, 300_000, may_repeat=True)])

    state = balances(Openings(), [SALARY, CONFIRMED, invested, PutIn(day(8), F, -600_000)])
    assert (state.left[F], state.waiting[F], state.held) == (900_000, 100_000, [])


# --- where Son says an investment belongs ------------------------------------------------------


@pytest.mark.parametrize(
    ("place", "long_term", "freedom", "essentials"),
    [
        (Place.ALREADY, 1_000_000, 1_000_000, 5_500_000),
        (Place.LONG_TERM, 1_500_000, 1_000_000, 5_000_000),  # nothing waits: from Thiết yếu
        (Place.FREEDOM, 1_000_000, 1_500_000, 5_000_000),
    ],
)
def test_a_placed_investment(place: Place, long_term: int, freedom: int, essentials: int) -> None:
    invested = PutIn(day(6), F, 500_000, tx_id=7, place=place)
    state = balances(Openings(), [SALARY, CONFIRMED, invested])
    assert (state.left[L], state.left[F], state.left[E]) == (long_term, freedom, essentials)
    assert state.held == []


def test_a_savings_book_waits_for_its_jar_and_then_fills_it() -> None:
    book = PutIn(day(2), F, 1_200_000, tx_id=7, savings_book=True)
    state = balances(Openings(), [SALARY, book])
    assert (state.left[F], state.held) == (0, [Held(7, 1_200_000, may_repeat=False)])

    placed = PutIn(day(2), F, 1_200_000, tx_id=7, savings_book=True, place=Place.LONG_TERM)
    state = balances(Openings(), [SALARY, placed])
    assert (state.left[L], state.waiting[L], state.left[E]) == (1_200_000, 0, 5_300_000)
    assert (state.left[F], state.waiting[F], state.held) == (0, 1_000_000, [])


@pytest.mark.parametrize(
    ("memo", "expected"),
    [
        ("MO SO TIET KIEM 6 THANG", True),
        ("Gửi tiết kiệm online", True),
        ("TIEN GUI CO KY HAN", True),
        ("NAP TIEN TCBS", False),
        ("mua vang", False),
    ],
)
def test_which_memos_name_a_savings_book(memo: str, expected: bool) -> None:
    assert names_savings_book(memo) is expected


def test_an_answer_does_not_move_a_refund_between_two_of_the_same_moment() -> None:
    def state(place: Place | None) -> Balances:
        book = PutIn(
            day(2),
            F,
            1_000_000,
            tx_id=2,
            savings_book=True,
            place=place,
            placed_at=day(9) if place else None,
        )
        other = PutIn(day(2), F, 2_600_000, tx_id=4)
        return balances(Openings(), [SALARY, book, other, PutIn(day(3), F, -2_900_000, tx_id=5)])

    assert state(None).held == [Held(2, 700_000, may_repeat=False)]
    assert state(None).left[F] == 0
    placed = state(Place.LONG_TERM)
    assert (placed.left[L], placed.left[F]) == (700_000, 0)
