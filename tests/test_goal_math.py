"""Domain table tests for Mục tiêu (F6.5, spec #48): sharing money between goals, and when a
goal will be ready. Expected amounts are worked out by hand.
"""

from datetime import date

import pytest

from financial_advisor.domain.goals import Goal, Move, Outlook, outlook, per_month, share

NOW = date(2026, 12, 24)
M = 1_000_000


def goal(number: int, target: int, due: date | None = None, *moves: tuple[date, int, bool]) -> Goal:
    return Goal(number, f"G{number}", target, due, tuple(Move(*m) for m in moves))


JUNE = date(2027, 6, 15)  # six months from NOW
MARCH = date(2027, 3, 1)  # three


@pytest.mark.parametrize(
    ("amount", "goals", "parts"),
    [
        # nearest date first: 3tr / 3 months, then 12tr / 6 months
        (2 * M, [goal(1, 12 * M, JUNE), goal(2, 3 * M, MARCH)], {2: M, 1: M}),
        # each up to what it needs this month; what is over is Chưa gán
        (5 * M, [goal(1, 12 * M, JUNE), goal(2, 3 * M, MARCH)], {2: M, 1: 2 * M}),
        # the rest equally between goals without a date, never above a target
        (5 * M, [goal(1, 12 * M, JUNE), goal(2, 9 * M), goal(3, M)], {1: 2 * M, 2: 2 * M, 3: M}),
        # to the last đồng
        (1_000, [goal(1, M), goal(2, M), goal(3, M)], {1: 334, 2: 333, 3: 333}),
        # it already got 1,5tr of this month's 2tr
        (M, [goal(1, 12 * M, JUNE, (date(2026, 12, 2), 1_500_000, True))], {1: 500_000}),
        # 2tr last month: 10tr left for the six months
        (9 * M, [goal(1, 14 * M, JUNE, (date(2026, 11, 24), 2 * M, True))], {1: 2 * M}),
        # a date this month, or passed, needs everything now
        (9 * M, [goal(1, 4 * M, date(2026, 12, 30)), goal(2, 3 * M, date(2026, 12, 1))],
         {2: 3 * M, 1: 4 * M}),
        # reached: no more
        (M, [goal(1, M, None, (NOW, M, False)), goal(2, M, JUNE, (NOW, M, True))], {1: 0, 2: 0}),
        # the month's need is rounded up, so the date is met: 10tr / 6
        (9 * M, [goal(1, 10 * M, JUNE)], {1: 1_666_667}),
        (M, [], {}),
    ],
)  # fmt: skip
def test_sharing(amount: int, goals: list[Goal], parts: dict[int, int]) -> None:
    assert share(amount, goals, NOW) == parts


def test_a_goal_given_what_it_needs_each_month_is_ready_in_time() -> None:
    g = goal(1, 10 * M, JUNE)
    for month in (date(2026, 12, 24), *(date(2027, n, 24) for n in range(1, 6))):
        g = g.with_move(Move(month, share(50 * M, [g], month)[1], True))
        ready = outlook(g, month).ready
        assert g.missing == 0 or (ready is not None and ready <= JUNE)
    assert g.missing == 0


LATE_JANUARY = date(2027, 1, 19)


@pytest.mark.parametrize(
    ("g", "today", "ready"),
    [
        # 1tr a month, 11tr missing: 11 more, the first on 24/1
        (goal(1, 12 * M, JUNE, (NOW, M, True)), NOW, date(2027, 11, 24)),
        # nothing came in January: what is missing starts tomorrow at the earliest
        (goal(1, 12 * M, JUNE, (NOW, M, True)), date(2027, 2, 10), date(2027, 12, 11)),
        # so not in time on the day itself: 2tr of 4tr, due 25/1, the last money on 19/12
        (
            goal(1, 4 * M, date(2027, 1, 25), (date(2026, 12, 19), 2 * M, True)),
            date(2027, 1, 25),
            date(2027, 1, 26),
        ),
        # a small amount before the next payday does not lower the pace: 2,1tr, 9,9tr missing
        (
            goal(1, 12 * M, JUNE, (NOW, 2 * M, True), (LATE_JANUARY, 100_000, True)),
            LATE_JANUARY,
            date(2027, 6, 19),
        ),
        # the next payday does: 2tr then 1tr, 9tr missing
        (
            goal(1, 12 * M, JUNE, (NOW, 2 * M, True), (date(2027, 1, 24), M, True)),
            date(2027, 1, 24),
            date(2027, 10, 24),
        ),
        # money Son moved in himself is not a pace, but less is missing
        (goal(1, 12 * M, JUNE, (NOW, M, True), (NOW, 5 * M, False)), NOW, date(2027, 6, 24)),
        # he had moved in more than this month's 2tr: nothing more was needed, so it is on time
        (goal(1, 12 * M, JUNE, (NOW, 4 * M, False), (NOW, 0, True)), NOW, date(2027, 4, 24)),
        # nearer goals took everything
        (goal(1, 12 * M, JUNE, (NOW, 0, True)), NOW, None),
        (goal(1, 1_000_000 * M, JUNE, (NOW, 1, True)), NOW, None),  # not in a lifetime
    ],
)
def test_when_it_will_be_ready(g: Goal, today: date, ready: date | None) -> None:
    assert outlook(g, today) == Outlook(True, ready)


@pytest.mark.parametrize(
    "g",
    [
        goal(1, 12 * M, JUNE),  # no money has come in since it was added
        # it got all it needed, then Son took some out: more could have come, so nobody knows
        goal(1, 12 * M, JUNE, (NOW, 2 * M, True), (NOW, -2 * M, False)),
    ],
)
def test_when_nothing_is_known_yet(g: Goal) -> None:
    assert not outlook(g, NOW).known


def test_what_it_takes_each_month() -> None:
    assert per_month(goal(1, 12 * M, JUNE), NOW) == 2 * M
    assert per_month(goal(1, 12 * M, date(2026, 12, 25)), NOW) == 12 * M
