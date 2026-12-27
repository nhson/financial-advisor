"""Seam 1: where an Đầu tư/Tiết kiệm transaction belongs (F6.4, ticket #52, spec #48).

The clock starts at 10:00 on Saturday 19/12/2026 with 20 triệu of Lương, from which the jars
start: 2 triệu is Chưa chuyển in each saving jar. ``adds_up`` is checked after each step.
"""

import re
from pathlib import Path

import pytest
from support import Harness, Sent, labels, make_harness, old_database
from test_jars import JARS, adds_up, left, read, salary, say, start, text_of, waiting
from test_payday import FREEDOM, LONG_TERM, invest, payday, shown, started, web_answer

from financial_advisor import db as storage

__all__ = ["started"]  # the fixture
ALREADY = "Đã tính khi xác nhận"
NOTHING = {LONG_TERM: 0, FREEDOM: 0}


def tick(h: Harness) -> list[Sent]:
    before = len(h.messenger.sent)
    h.app.run_investments()
    return h.messenger.sent[before:]


def book(h: Harness, amount: int = 1_000_000) -> Sent:
    h.classifier.answer = "Đầu tư/Tiết kiệm"
    return h.bank(content="MO SO TIET KIEM 0123456789", transferAmount=amount)


def confirmed(h: Harness) -> None:
    web_answer(h, "done")
    h.clock.advance(minutes=5)


def held(h: Harness) -> str:
    """What the page Hũ says is not counted yet; empty when nothing is."""
    _, _, rest = read(h).partition("Chưa tính vào hũ")
    return rest


def web_place(h: Harness, answer: str, **changed: str) -> str:
    """Answer the first question on the page Hũ; the page Son lands on."""
    page = h.page(JARS).text
    fields = {n: re.search(f'name="{n}" value="([^"]*)"', page) for n in ("tx", "amount")}
    data = {n: m.group(1) for n, m in fields.items() if m} | {"place": answer} | changed
    response = h.web_post(JARS, data)
    assert response.status_code == 303 and response.headers["location"] == JARS
    return read(h)


# --- when it asks -------------------------------------------------------------------------------


def test_no_question_without_a_confirmation_or_a_savings_book(started: Harness) -> None:
    h = started
    invest(h, 500_000)
    assert tick(h) == []
    assert left(h)[FREEDOM] == 500_000

    web_answer(h, "skip")  # Bỏ qua confirms nothing
    h.clock.advance(minutes=5)
    invest(h, 300_000)
    assert tick(h) == []
    assert left(h)[FREEDOM] == 800_000
    adds_up(h)


def test_an_investment_after_a_confirmation_is_asked_about_once(started: Harness) -> None:
    h = started
    confirmed(h)
    invest(h, 2_000_000)

    (question,) = tick(h)

    assert "2.000.000đ" in question.text and "NAP TIEN TCBS" in question.text
    assert "đã xác nhận" in question.text
    assert labels(question) == [ALREADY, LONG_TERM, FREEDOM]
    assert tick(h) == []
    assert "2.000.000đ" in held(h)
    assert not [s for s, _ in h.app.suggestion_log() if s == "investment"]
    assert question.text not in [text for _, text in h.app.suggestion_log()]
    adds_up(h)


def test_a_savings_book_asks_only_for_the_jar(started: Harness) -> None:
    h = started
    book(h)
    (question,) = tick(h)
    assert labels(question) == [LONG_TERM, FREEDOM]
    assert "0123456789" not in question.text and "****6789" in question.text
    assert left(h)[FREEDOM] == 0 and waiting(h)[FREEDOM] == 2_000_000
    assert ALREADY not in held(h)
    assert "không còn" in web_place(h, "already")  # not offered, so not taken
    assert "1.000.000đ" in held(h)
    adds_up(h)


def test_a_confirmation_after_the_question_adds_the_third_button(started: Harness) -> None:
    h = started
    book(h)
    (question,) = tick(h)
    h.clock.advance(minutes=5)
    web_answer(h, "done")  # perhaps with this very transfer
    assert tick(h) == []
    assert labels(shown(h, question)) == [ALREADY, LONG_TERM, FREEDOM]
    jars = left(h)
    h.tap(question, ALREADY)
    assert left(h) == jars and held(h) == ""
    adds_up(h)


def test_silent_at_night(started: Harness) -> None:
    h = started
    confirmed(h)
    h.clock.advance(hours=13)
    invest(h, 500_000)
    (question,) = tick(h)
    assert question.silent


def test_a_failed_question_is_sent_the_next_minute(started: Harness) -> None:
    h = started
    confirmed(h)
    invest(h, 500_000)
    h.messenger.fail_next = 1
    with pytest.raises(ConnectionError):
        h.app.run_investments()
    (question,) = tick(h)
    h.tap(question, FREEDOM)
    assert left(h)[FREEDOM] == 2_500_000


def test_a_typed_one_and_one_moved_in_later_are_asked_about(started: Harness) -> None:
    h = started
    confirmed(h)
    h.classifier.answer = "Đầu tư/Tiết kiệm"
    say(h, "mua vang 300k")
    (question,) = tick(h)
    assert "mua vang" in question.text
    h.tap(question, ALREADY)

    h.classifier.answer = "Mua sắm"
    other = h.bank(content="CTY ABC", transferAmount=400_000)
    assert tick(h) == []
    h.tap(other, "Đổi danh mục")
    h.tap(other, "Đầu tư/Tiết kiệm")
    (question,) = tick(h)
    assert "400.000đ" in question.text
    adds_up(h)


# --- the answers --------------------------------------------------------------------------------


@pytest.mark.parametrize("on_web", [False, True])
@pytest.mark.parametrize(
    ("label", "place", "long_term", "freedom", "essentials"),
    [
        (ALREADY, "already", 2_000_000, 2_000_000, 11_000_000),
        (LONG_TERM, "long_term", 2_500_000, 2_000_000, 10_500_000),
        (FREEDOM, "freedom", 2_000_000, 2_500_000, 10_500_000),
    ],
)
def test_each_answer_after_a_confirmation(
    started: Harness,
    on_web: bool,
    label: str,
    place: str,
    long_term: int,
    freedom: int,
    essentials: int,
) -> None:
    h = started
    confirmed(h)
    invest(h, 500_000)
    (question,) = tick(h)
    if on_web:
        web_place(h, place)
    else:
        h.tap(question, label)

    jars = left(h)
    assert (jars[LONG_TERM], jars[FREEDOM]) == (long_term, freedom)
    assert jars["Thiết yếu"] == essentials
    now = shown(h, question)
    assert not now.keyboard and now.text.startswith(question.text) and now.text != question.text
    assert held(h) == ""
    assert tick(h) == []
    adds_up(h)


def test_a_jar_fills_what_is_chua_chuyen_first(started: Harness) -> None:
    h = started
    book(h, 2_300_000)
    (question,) = tick(h)
    h.clock.advance(minutes=5)
    h.tap(question, LONG_TERM)
    assert "300.000đ lấy từ hũ Thiết yếu" in shown(h, question).text
    assert left(h)[LONG_TERM] == 2_300_000
    assert left(h)["Thiết yếu"] == 11_000_000 - 300_000
    assert waiting(h) == {LONG_TERM: 0, FREEDOM: 2_000_000}
    adds_up(h)


def test_the_answer_uses_what_is_chua_chuyen_when_it_is_given(started: Harness) -> None:
    h = started
    confirmed(h)
    invest(h, 1_000_000)
    (question,) = tick(h)
    payday(h, days=20)  # 2 triệu more is Chưa chuyển in each
    essentials = left(h)["Thiết yếu"]
    h.tap(question, FREEDOM)
    assert left(h)["Thiết yếu"] == essentials
    assert waiting(h) == {LONG_TERM: 2_000_000, FREEDOM: 1_000_000}
    adds_up(h)


def test_a_payday_answer_after_one_lowers_nothing_twice(started: Harness) -> None:
    h = started
    message = payday(h)
    h.clock.advance(minutes=1)
    book(h, 4_000_000)
    (question,) = tick(h)
    h.tap(question, LONG_TERM)
    h.clock.advance(minutes=1)
    h.tap(message, "Đã chuyển")  # it still says 8 triệu
    assert "giờ cần chuyển 4.000.000đ" in shown(h, message).text
    h.tap(message, "Đã chuyển")
    assert (left(h)[LONG_TERM], left(h)[FREEDOM]) == (4_000_000, 4_000_000)
    assert waiting(h) == NOTHING
    adds_up(h)


def test_an_answer_works_once(started: Harness) -> None:
    h = started
    confirmed(h)
    invest(h, 500_000)
    (question,) = tick(h)
    h.messenger.refuse_edits = True  # the buttons are still there
    h.tap(question, ALREADY)
    jars = left(h)
    h.tap(question, FREEDOM)
    assert left(h) == jars
    assert "không còn" in web_place(h, "freedom", tx="2", amount="500000")
    assert left(h) == jars
    adds_up(h)


@pytest.mark.parametrize(
    "changed", [{"place": "play"}, {"amount": "1"}, {"tx": "999"}, {"tx": "x"}, {"amount": ""}]
)
def test_a_forged_or_old_form_changes_nothing(started: Harness, changed: dict[str, str]) -> None:
    h = started
    confirmed(h)
    invest(h, 500_000)
    jars = left(h)
    web_place(h, "freedom", **changed)
    assert left(h) == jars and "500.000đ" in held(h)


# --- later changes ------------------------------------------------------------------------------


def test_moving_it_out_takes_back_its_effect_and_its_question(started: Harness) -> None:
    h = started
    confirmed(h)
    jars = left(h)
    invested = invest(h, 500_000)
    (question,) = tick(h)
    h.tap(invested, "Chuyển nội bộ")
    h.tap(question, FREEDOM)  # still shown for a moment
    assert left(h) == jars
    tick(h)
    assert not shown(h, question).keyboard

    h.tap(invested, "Đổi danh mục")
    h.tap(invested, "Đầu tư/Tiết kiệm")
    (question,) = tick(h)  # asked again: it is a new investment
    h.tap(question, FREEDOM)
    assert left(h)[FREEDOM] == jars[FREEDOM] + 500_000
    h.tap(invested, "Đổi danh mục")
    h.tap(invested, "Cà phê")
    assert left(h) == jars | {"Hưởng thụ": jars["Hưởng thụ"] - 500_000}
    h.tap(invested, "Đổi danh mục")
    h.tap(invested, "Đầu tư/Tiết kiệm")
    assert left(h) == jars and "500.000đ" in held(h)  # the old answer is gone too
    adds_up(h)


def test_deleting_it_takes_back_its_question(started: Harness) -> None:
    h = started
    confirmed(h)
    jars = left(h)
    h.classifier.answer = "Đầu tư/Tiết kiệm"
    entry = say(h, "mua vang 300k")
    (question,) = tick(h)
    h.tap(entry, "Xoá")
    say(h, "mua vang 400k")  # takes the same number in the database
    h.tap(question, FREEDOM)
    assert left(h) == jars

    (second,) = tick(h)
    assert not shown(h, question).keyboard
    assert "400.000đ" in second.text
    h.tap(second, FREEDOM)
    assert left(h)[FREEDOM] == jars[FREEDOM] + 400_000
    adds_up(h)


def test_the_bank_copy_takes_over_the_answer_of_a_typed_one(started: Harness) -> None:
    h = started
    confirmed(h)
    h.classifier.answer = "Đầu tư/Tiết kiệm"
    say(h, "nap TCBS 500k")
    (question,) = tick(h)
    h.tap(question, FREEDOM)
    jars = left(h)
    h.clock.advance(minutes=1)
    copy = invest(h, 500_000)
    h.tap(copy, "Xoá khoản nhập tay")
    assert left(h) == jars and held(h) == ""
    assert tick(h) == []
    adds_up(h)


def test_choosing_the_same_danh_muc_again_keeps_the_answer(started: Harness) -> None:
    h = started
    confirmed(h)
    invested = invest(h, 500_000)
    (question,) = tick(h)
    h.tap(question, LONG_TERM)
    jars = left(h)
    h.tap(invested, "Đổi danh mục")
    h.tap(invested, "Đầu tư/Tiết kiệm")
    assert left(h) == jars and held(h) == ""


def test_money_back_that_cancels_it_ends_the_question(started: Harness) -> None:
    h = started
    confirmed(h)
    invest(h, 500_000)
    (question,) = tick(h)
    h.clock.advance(minutes=1)
    back = h.bank(transferType="in", transferAmount=500_000, content="TCBS HOAN")
    h.tap(back, "Hoàn tiền")
    h.tap(back, "Đầu tư/Tiết kiệm")
    assert tick(h) == []
    assert not shown(h, question).keyboard and held(h) == ""
    adds_up(h)


def refund(h: Harness, amount: int) -> None:
    h.clock.advance(minutes=1)
    back = h.bank(transferType="in", transferAmount=amount, content="HOAN LAI")
    h.tap(back, "Hoàn tiền")
    h.tap(back, "Đầu tư/Tiết kiệm")


@pytest.mark.parametrize(
    ("label", "long_term", "freedom"),
    [(ALREADY, 2_000_000, 2_000_000), (LONG_TERM, 2_300_000, 2_000_000)],
)
def test_an_answer_after_some_money_back_is_about_the_rest(
    started: Harness, label: str, long_term: int, freedom: int
) -> None:
    h = started
    confirmed(h)
    invest(h, 500_000)
    refund(h, 200_000)
    (question,) = tick(h)
    assert "300.000đ" in question.text
    h.tap(question, label)
    assert (left(h)[LONG_TERM], left(h)[FREEDOM]) == (long_term, freedom)
    assert waiting(h) == NOTHING
    adds_up(h)


def test_answering_one_leaves_what_the_other_question_asks(started: Harness) -> None:
    h = started
    confirmed(h)
    invest(h, 300_000)
    h.clock.advance(minutes=1)
    invest(h, 500_000)
    refund(h, 200_000)
    first, second = tick(h)
    assert "300.000đ" in first.text and "300.000đ" in second.text
    h.tap(second, ALREADY)
    tick(h)
    assert shown(h, first) == first
    adds_up(h)


def test_money_back_leaves_the_jar_it_was_put_in(started: Harness) -> None:
    h = started
    invest(h, 700_000)
    h.clock.advance(minutes=1)
    book(h, 1_000_000)
    (question,) = tick(h)
    h.tap(question, LONG_TERM)
    refund(h, 400_000)  # the latest one
    assert (left(h)[LONG_TERM], left(h)[FREEDOM]) == (600_000, 700_000)
    refund(h, 700_000)  # exactly the other one
    assert (left(h)[LONG_TERM], left(h)[FREEDOM]) == (600_000, 0)
    assert waiting(h) == {LONG_TERM: 1_400_000, FREEDOM: 2_000_000}
    adds_up(h)


@pytest.mark.parametrize(
    ("typed_place", "copy_place", "long_term", "freedom"),
    [
        (ALREADY, FREEDOM, 2_000_000, 2_500_000),  # what he said about the copy stands
        (LONG_TERM, ALREADY, 2_500_000, 2_000_000),  # counted already: by the typed one
        (LONG_TERM, FREEDOM, 2_000_000, 2_500_000),
    ],
)
def test_deleting_the_typed_one_when_both_were_answered(
    started: Harness, typed_place: str, copy_place: str, long_term: int, freedom: int
) -> None:
    h = started
    confirmed(h)
    h.classifier.answer = "Đầu tư/Tiết kiệm"
    say(h, "nap TCBS 500k")
    (question,) = tick(h)
    h.tap(question, typed_place)
    h.clock.advance(minutes=1)
    copy = invest(h, 500_000)
    (question,) = tick(h)
    h.tap(question, copy_place)

    h.tap(copy, "Xoá khoản nhập tay")

    assert (left(h)[LONG_TERM], left(h)[FREEDOM]) == (long_term, freedom)
    assert held(h) == ""
    adds_up(h)


def test_a_confirmation_that_is_used_up_asks_no_more(started: Harness) -> None:
    h = started
    confirmed(h)  # 4 triệu
    invest(h, 3_500_000)
    (first,) = tick(h)
    h.clock.advance(minutes=1)
    invest(h, 700_000)
    (second,) = tick(h)
    h.tap(first, ALREADY)
    assert tick(h) == []  # 500.000đ of it is still unmatched
    assert labels(shown(h, second)) == [ALREADY, LONG_TERM, FREEDOM]
    h.clock.advance(minutes=1)
    invest(h, 500_000)
    (third,) = tick(h)
    h.tap(third, ALREADY)

    assert tick(h) == []  # nothing left to repeat: 700.000đ counts by itself
    assert not shown(h, second).keyboard
    assert "đã tính vào hũ Tự do tài chính" in shown(h, second).text
    assert left(h)[FREEDOM] == 2_700_000 and held(h) == ""
    adds_up(h)
    invest(h, 100_000)
    assert tick(h) == []
    assert left(h)[FREEDOM] == 2_800_000


# --- the wipe and the upgrade -------------------------------------------------------------------


def test_a_wipe_forgets_questions_and_answers(started: Harness) -> None:
    h = started
    confirmed(h)
    invest(h, 500_000)
    (question,) = tick(h)
    say(h, "/xoadulieu")
    say(h, "XOÁ")
    assert tick(h) == []
    h.tap(question, FREEDOM)
    h.clock.advance(hours=1)
    salary(h)
    h.web_login()
    start(h)
    assert tick(h) == []
    assert left(h)[FREEDOM] == 0


def test_the_live_schema_upgrades_and_asks_about_what_was_left_waiting(tmp_path: Path) -> None:
    old_database(tmp_path / "app.db")
    db = storage.Database(tmp_path / "app.db")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:9])
        db.migrate()
    at = "2026-12-19T0{}:00:00+00:00"
    with db.connect() as conn:
        for hour, way, amount, memo, kind, category in (
            (1, "in", 20_000_000, "LUONG", "salary", None),
            (2, "out", 700_000, "NAP TIEN TCBS", "spending", "Đầu tư/Tiết kiệm"),
        ):
            conn.execute(
                """INSERT INTO transactions (user_id, linked_account_id, source, direction,
                       amount_vnd, content, occurred_at, kind, category, notified, payday_told,
                       created_at)
                   VALUES (1, 1, 'sepay', ?, ?, ?, ?, ?, ?, 1, 1, ?)""",
                (way, amount, memo, at.format(hour), kind, category, at.format(hour)),
            )
        conn.execute("INSERT INTO jar_starts VALUES (1, ?, 0, 0, ?)", (at.format(1),) * 2)
        conn.execute(
            """INSERT INTO jar_answers (user_id, answered_at, long_term_vnd, freedom_vnd,
                   moved_vnd) VALUES (1, '2026-12-19T01:30:00+00:00', 2000000, 2000000, 4000000)"""
        )

    h = make_harness(tmp_path)

    (question,) = tick(h)
    assert "700.000đ" in question.text
    h.web_login()
    assert left(h)[FREEDOM] == 2_000_000
    h.tap(question, FREEDOM)
    assert left(h)[FREEDOM] == 2_700_000
    assert text_of(h.page(JARS).text)
