"""The model comparison (F1.4, #42): blind, on made-up data, within its limit. No real calls."""

import random
from pathlib import Path

import compare_models as compare
import pytest
from compare_models import HAIKU, QUESTIONS, SONNET, Run
from support import FakeCoachModel

from financial_advisor.ports import CoachModel, CoachStep, LookupRequest


def scripted(cost: float) -> compare.ModelFor:
    def build(run: Run) -> CoachModel:
        run.cost_vnd = cost
        model = FakeCoachModel()
        model.script = [CoachStep(answer=f"<b>{len(run.model)}</b>")]
        return model

    return build


def pair(number: int, *, flip: bool = False) -> tuple[Run, Run]:
    a, b = Run(number, HAIKU, "h", 2, 30, 2), Run(number, SONNET, "s", 12, 600, 2, 1)
    return (b, a) if flip else (a, b)


def test_every_question_goes_to_both_and_the_page_does_not_tell(tmp_path: Path) -> None:
    runs = compare.ask_all(scripted(cost=1))
    pairs = compare.pairs_of(runs, random.Random(1))

    assert len(pairs) == len(QUESTIONS)
    assert {a.model for a, _ in pairs} == {HAIKU, SONNET}  # sides are mixed
    assert [a.question for a, _ in pairs] != sorted(a.question for a, _ in pairs)
    compare.save(pairs, tmp_path)
    page = (tmp_path / "rate.html").read_text("utf-8")
    assert not any(word in page.lower() for word in ("haiku", "sonnet", "anthropic"))
    assert "&lt;b&gt;" in page and "tháng này tiêu bao nhiêu rồi?" in page
    assert compare.load(tmp_path) == pairs


def test_it_stops_before_the_limit() -> None:
    runs = compare.ask_all(scripted(cost=1_000))
    assert 16 <= len(runs) <= 20
    assert sum(r.cost_vnd for r in runs) <= compare.LIMIT_VND


def test_the_made_up_data_answers_the_questions(tmp_path: Path) -> None:
    h = compare.with_made_up_data(tmp_path)
    december = {"first": "2026-12-01", "last": "2026-12-31"}
    look = CoachStep(lookups=(LookupRequest("thu_nhap", december), LookupRequest("ngan_sach", {})))
    h.coach.script = [look, CoachStep(answer="Xong.")]
    h.say("thế nào rồi")
    income, budgets = (r.text for r in h.coach.requests[-1].results)
    assert "• Lương: 18.000.000đ" in income and "Chi tiêu cùng thời gian: 8.173.000đ" in income
    assert "• Cà phê: đã chi 215.000đ / 500.000đ" in budgets
    assert "Di chuyển: đã chi 303.000đ / 300.000đ" in budgets


def test_the_report_adds_up_and_haiku_wins_without_a_clear_difference() -> None:
    pairs = [pair(0), pair(1, flip=True), pair(2), pair(3), pair(4)]
    text = compare.report(pairs, "1B 2Aa 3B 4= 5B")
    assert "5 pairs, no difference in 1" in text
    assert "better in 4; understood 4 of 5" in text  # Sonnet
    assert "600đ a question" in text and "0 of 5 under 10 s" in text
    assert "amount checks failed 5" in text
    assert f"Pick: {HAIKU}" in text  # 4 more wins are not enough
    assert f"Pick: {SONNET}" in compare.report(pairs, "1B 2A 3B 4B 5B")


@pytest.mark.parametrize("ratings", ["1A", "1A 1B", "1A 3A", "1A 2C", ""])
def test_unfinished_or_unreadable_ratings_are_refused(ratings: str) -> None:
    with pytest.raises(SystemExit):
        compare.report([pair(0), pair(1)], ratings)


@pytest.mark.parametrize(("works_until", "asked"), [(0, 2), (6, 14)])
def test_it_stops_when_answers_fail(works_until: int, asked: int) -> None:
    started: list[Run] = []

    def build(run: Run) -> CoachModel:
        started.append(run)
        if len(started) > works_until:
            raise RuntimeError("refused")
        return scripted(cost=1)(run)

    runs = compare.ask_all(build)
    assert 2 <= len(runs) <= asked
    assert sum(map(compare.failed, runs)) >= 2


def test_a_pair_no_model_answered_does_not_count() -> None:
    unasked = (Run(1, HAIKU, "x"), Run(1, SONNET, "x"))
    text = compare.report([pair(0), unasked], "1B 2Bb")
    assert "1 pairs, no difference in 0" in text and "better in 1; understood 1 of 1" in text
