"""Mục tiêu arithmetic (F6.5): pure, no I/O. How money entering Tiết kiệm dài hạn is shared
between the goals, and when each will be ready. What a goal holds is its moves added up in
order, stopping at zero."""

import calendar
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta

PACE_DAYS = 28  # one payday and the small amounts after it: the next comes no sooner
FAR = 1200  # months: later than this is no answer


@dataclass(frozen=True)
class Move:
    """Money into a goal (out of it when negative)."""

    day: date
    amount: int  # 0: money was shared, and none was left for this goal
    shared: bool  # money that came in, for its present target and date; else no sign of pace
    paid: bool = False  # for a transaction, or a Hoàn tiền: no part of what this month brought


@dataclass(frozen=True)
class Goal:
    id: int
    name: str
    target: int
    due: date | None
    moves: tuple[Move, ...] = ()  # oldest first

    @property
    def held(self) -> int:
        return sum(m.amount for m in self.moves)

    @property
    def missing(self) -> int:
        return max(0, self.target - self.held)

    def with_move(self, move: Move) -> "Goal":
        """Never below zero: what the goal does not hold, Chưa gán pays."""
        return replace(
            self, moves=(*self.moves, replace(move, amount=max(move.amount, -self.held)))
        )


def share(amount: int, goals: Sequence[Goal], today: date) -> dict[int, int]:
    """What each goal gets of ``amount``, by id: those with a date first, the nearest first, each
    up to what it needs this month; then the others equally, never above a target. What is over
    is Chưa gán."""
    parts = {g.id: 0 for g in goals}
    dated = [(g.due, g.id, g) for g in goals if g.due is not None]
    for _, _, g in sorted(dated, key=lambda d: d[:2]):
        parts[g.id] = min(amount, _needed(g, today))
        amount -= parts[g.id]
    open_goals = [g for g in goals if g.due is None and g.missing]
    while amount and open_goals:
        each, over = divmod(amount, len(open_goals))
        for n, g in enumerate(open_goals):
            part = min(each + (n < over), g.missing - parts[g.id])
            parts[g.id] += part
            amount -= part
        open_goals = [g for g in open_goals if parts[g.id] < g.missing]
    return parts


def per_month(goal: Goal, today: date) -> int:
    """What a goal with a date takes each month from this one on, to be ready in time. A date
    this month, or one that has passed, takes everything now. What it paid this month counts as
    gone before the month began, so that is spread over the months left too."""
    assert goal.due is not None
    before = sum(m.amount for m in goal.moves if m.paid or m.day < today.replace(day=1))
    months = (goal.due.year - today.year) * 12 + goal.due.month - today.month
    return _up(max(0, goal.target - before), max(1, months))


@dataclass(frozen=True)
class Outlook:
    known: bool  # False: no money has shown yet how fast it fills
    ready: date | None = None  # about when it is full; None though known: not in sight


def outlook(goal: Goal, today: date) -> Outlook:
    """When a goal with a date is full, if money keeps coming as it does now: the next about a
    month after the last."""
    assert goal.due is not None
    last = next((n for n in range(len(goal.moves), 0, -1) if goal.moves[n - 1].shared), 0)
    if not last:
        return Outlook(False)
    then = replace(goal, moves=goal.moves[:last])
    day = then.moves[-1].day
    pace = sum(m.amount for m in then.moves if m.shared and m.day > day - timedelta(days=PACE_DAYS))
    got_all = not _needed(then, day)
    if got_all:  # from whatever source
        pace = max(pace, per_month(then, day))
    ready = None
    if pace and (months := _up(goal.missing, pace)) <= FAR:
        following = _later(day, 1)
        if following < today:  # it is late itself
            following = today + timedelta(days=1)
        ready = _later(following, months - 1)
    if got_all and (ready is None or ready > goal.due):
        return Outlook(False)  # it was never short of money, so its pace could be higher
    return Outlook(True, ready)


def _needed(goal: Goal, today: date) -> int:
    """What a goal with a date still needs this month."""
    got = sum(m.amount for m in goal.moves if not m.paid and m.day >= today.replace(day=1))
    return min(goal.missing, max(0, per_month(goal, today) - got))


def _up(amount: int, parts: int) -> int:
    return -(-amount // parts)


def _later(day: date, months: int) -> date:
    years, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(years, month + 1, min(day.day, calendar.monthrange(years, month + 1)[1]))
