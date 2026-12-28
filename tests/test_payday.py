"""Seam 1: the payday message and its answers (F6.3, ticket #51, spec #48).

The clock starts at 10:00 on Saturday 19/12/2026 with 20 triệu of Lương, from which the jars
start: 2 triệu is Chưa chuyển in each saving jar. ``adds_up`` is checked after each step.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from support import Harness, Sent, labels, make_harness, old_database
from test_jars import JARS, adds_up, left, read, salary, say, start, text_of, waiting

from financial_advisor import db as storage

BUTTONS = ["Đã chuyển", "Số khác", "Bỏ qua lần này"]
LONG_TERM, FREEDOM = "Tiết kiệm dài hạn", "Tự do tài chính"


def tick(h: Harness) -> list[Sent]:
    """The background loop's minute passes; what it sent."""
    before = len(h.messenger.sent)
    h.app.run_paydays()
    return h.messenger.sent[before:]


def payday(h: Harness, amount: int = 20_000_000, days: float = 30) -> Sent:
    h.clock.advance(days=days)
    h.web_login()  # a session lasts 30 days
    salary(h, amount)
    (message,) = tick(h)
    return message


def income(h: Harness, amount: int, content: str = "BAN DO CU", **more: Any) -> Sent:
    message = h.bank(transferType="in", transferAmount=amount, content=content, **more)
    h.tap(message, "Đổi danh mục")
    h.tap(message, "Thu nhập")
    return message


def invest(h: Harness, amount: int, **more: Any) -> Sent:
    h.classifier.answer = "Đầu tư/Tiết kiệm"
    return h.bank(content="NAP TIEN TCBS", transferAmount=amount, **more)


def shown(h: Harness, message: Sent) -> Sent:
    """The message as Son sees it now."""
    edits = [e for e in h.messenger.edits if e.message_id == message.message_id]
    return edits[-1] if edits else message


def web_form(h: Harness) -> dict[str, str]:
    """The hidden fields the page Hũ offers for an answer."""
    page = h.page(JARS).text
    form = page.split('name="version"', 1)
    assert len(form) == 2, text_of(page)
    names = ("version", "long_term", "freedom")
    found = {n: re.search(f'name="{n}" value="([^"]*)"', page) for n in names}
    return {n: m.group(1) for n, m in found.items() if m}


def web_answer(h: Harness, answer: str, moved: str = "", form: dict[str, str] | None = None) -> str:
    """Answer on the page Hũ; the page Son lands on, with its one-time confirmation."""
    fields = web_form(h) if form is None else form
    response = h.web_post(JARS, {**fields, "answer": answer, "moved": moved})
    if response.status_code == 400:
        return text_of(response.text)
    assert response.status_code == 303 and response.headers["location"] == JARS
    return read(h)


@pytest.fixture
def started(h: Harness) -> Harness:
    salary(h)
    h.web_login()
    assert start(h).status_code == 303
    h.clock.advance(minutes=1)
    return h


# --- when it comes ------------------------------------------------------------------------------


def test_a_salary_known_by_rule_brings_one_message(started: Harness) -> None:
    h = started
    assert tick(h) == []  # starting sends none
    income(h, 1_000_000)
    assert tick(h) == []  # nor does other income
    h.classifier.requests.clear()

    message = payday(h)

    assert message.text == (
        "Lương 20.000.000đ ngày 18/01 được chia vào 6 hũ:\n"
        "• Thiết yếu: 11.000.000đ\n"
        "• Tiết kiệm dài hạn: 2.000.000đ\n"
        "• Tự do tài chính: 2.000.000đ\n"
        "• Giáo dục: 2.000.000đ\n"
        "• Hưởng thụ: 2.000.000đ\n"
        "• Cho đi: 1.000.000đ\n"
        "Bước tiếp: chuyển 8.200.000đ để dành (Tiết kiệm dài hạn 4.100.000đ, "
        "Tự do tài chính 4.100.000đ), gồm cả 4.200.000đ chưa chuyển từ trước."
    )
    assert labels(message) == BUTTONS and not message.silent
    assert h.classifier.requests == []
    assert ("payday", message.text) in h.app.suggestion_log()
    tips = read(h, "/", tab="tips", m="2027-01")
    assert "Nhận lương" in tips and "chuyển 8.200.000đ để dành" in tips
    assert tick(h) == []
    adds_up(h)


def test_the_salary_question_the_picker_the_web_and_a_typed_entry_bring_it(
    started: Harness,
) -> None:
    h = started
    h.clock.advance(days=1)
    asked = h.bank(transferType="in", transferAmount=9_000_000, content="CONG TY XYZ")
    assert tick(h) == []  # not answered yet
    h.tap(asked, "Đúng, là lương")
    (message,) = tick(h)
    assert "Lương 9.000.000đ" in message.text

    picked = h.bank(transferType="in", transferAmount=3_000_000, content="THUONG TET")
    h.tap(picked, "Đổi danh mục")
    h.tap(picked, "Lương")
    (message,) = tick(h)
    assert "Lương 3.000.000đ" in message.text

    fields = {"direction": "in", "amount": "4tr", "memo": "thu lao", "day": "2026-12-20"}
    h.web_post("/tx/new", {**fields, "kind": "salary", "back": JARS})
    (message,) = tick(h)
    assert "Lương 4.000.000đ" in message.text
    adds_up(h)


def test_once_per_transaction_even_when_corrected_back(started: Harness) -> None:
    h = started
    h.clock.advance(days=1)
    message = salary(h)
    assert len(tick(h)) == 1
    h.tap(message, "Đổi danh mục")
    h.tap(message, "Thu nhập")
    h.tap(message, "Đổi danh mục")
    h.tap(message, "Lương")
    assert tick(h) == []

    # Nor for the Lương the jars started from.
    for action in ("income", "salary"):
        h.web_post("/tx/1", {"action": action, "back": JARS})
    assert tick(h) == []


def test_a_new_entry_after_a_deleted_one_has_its_own_message(started: Harness) -> None:
    h = started
    entry = say(h, "luong thuong +5tr")
    h.tap(entry, "Lương")
    assert len(tick(h)) == 1
    h.tap(entry, "Xoá")
    entry = say(h, "luong thuong +6tr")  # a rule knows it now
    (message,) = tick(h)
    assert "Lương 6.000.000đ" in message.text


def test_not_before_the_start_nor_for_an_old_or_imported_one(h: Harness) -> None:
    salary(h)
    assert tick(h) == []  # the jars have not started
    h.web_login()
    start(h)
    h.clock.advance(days=8)
    late = h.bank(transferType="in", transferAmount=6_000_000, content="CONG TY XYZ")
    h.clock.advance(days=8)
    h.tap(late, "Đúng, là lương")
    assert tick(h) == []


def test_silent_at_night(started: Harness) -> None:
    h = started
    h.clock.advance(hours=13)  # 23:01
    salary(h)
    (message,) = tick(h)
    assert message.silent


def test_a_failed_send_is_tried_again_and_leaves_no_gợi_ý(started: Harness) -> None:
    h = started
    h.clock.advance(days=1)
    salary(h)
    h.messenger.fail_next = 1
    with pytest.raises(ConnectionError):
        h.app.run_paydays()
    assert not [s for s, _ in h.app.suggestion_log() if s == "payday"]
    (message,) = tick(h)
    h.tap(message, "Đã chuyển")
    assert left(h)[FREEDOM] == 4_000_000


# --- answering on Telegram ----------------------------------------------------------------------


def test_da_chuyen_counts_the_amounts_shown(started: Harness) -> None:
    h = started
    message = payday(h)
    income(h, 1_000_000)  # after the message: not part of it

    h.tap(message, "Đã chuyển")

    now = shown(h, message)
    assert not now.keyboard
    assert now.text.startswith(message.text)
    assert "Đã ghi để dành 8.000.000đ" in now.text
    assert (left(h)[LONG_TERM], left(h)[FREEDOM]) == (4_000_000, 4_000_000)
    assert waiting(h) == {LONG_TERM: 100_000, FREEDOM: 100_000}
    adds_up(h)


def test_bo_qua_gives_it_to_thiet_yeu(started: Harness) -> None:
    h = started
    message = payday(h)
    h.tap(message, "Bỏ qua lần này")
    assert "8.000.000đ về hũ Thiết yếu" in shown(h, message).text
    assert left(h)["Thiết yếu"] == 22_000_000 + 8_000_000
    assert left(h)[LONG_TERM] == 0 and waiting(h) == {LONG_TERM: 0, FREEDOM: 0}
    adds_up(h)


@pytest.mark.parametrize(
    ("typed", "each", "essentials", "note"),
    [
        ("5tr", 2_500_000, 25_000_000, "3.000.000đ còn lại về hũ Thiết yếu"),
        ("9tr", 4_500_000, 21_000_000, "1.000.000đ nhiều hơn lấy từ hũ Thiết yếu"),
        ("8tr", 4_000_000, 22_000_000, "Đã ghi để dành 8.000.000đ"),
        ("0", 0, 30_000_000, "Đã bỏ qua"),
    ],
)
def test_so_khac_takes_what_he_really_moved(
    started: Harness, typed: str, each: int, essentials: int, note: str
) -> None:
    h = started
    message = payday(h)
    before = len(h.messenger.sent)
    h.tap(message, "Số khác")
    (question,) = h.messenger.sent[before:]
    assert "Bạn đã chuyển bao nhiêu" in question.text

    reply = say(h, typed)

    assert note in reply.text and note in shown(h, message).text
    assert not shown(h, message).keyboard
    jars = left(h)
    assert (jars[LONG_TERM], jars[FREEDOM], jars["Thiết yếu"]) == (each, each, essentials)
    adds_up(h)


def test_so_khac_waits_five_minutes_for_a_bare_amount(started: Harness) -> None:
    h = started
    message = payday(h)
    h.classifier.answer = "Ăn uống"
    h.tap(message, "Số khác")
    assert "Đã ghi: −45.000đ" in say(h, "pho 45k").text  # not an amount: as usual
    assert "Đã ghi" in say(h, "bun 5tr").text
    assert waiting(h)[FREEDOM] == 4_000_000

    h.tap(message, "Số khác")
    h.clock.advance(minutes=6)
    say(h, "5tr")
    assert waiting(h)[FREEDOM] == 4_000_000
    assert labels(shown(h, message)) == BUTTONS
    adds_up(h)


def test_a_second_tap_does_nothing(started: Harness) -> None:
    h = started
    message = payday(h)
    h.messenger.refuse_edits = True  # the buttons are still there
    h.tap(message, "Đã chuyển")
    jars = left(h)
    before = len(h.messenger.sent)
    for label in BUTTONS:
        h.tap(message, label)
    assert len(h.messenger.sent) == before
    assert left(h) == jars
    adds_up(h)


def test_no_answer_joins_the_next_payday(started: Harness) -> None:
    h = started
    first = payday(h)
    jars = left(h)
    assert jars[LONG_TERM] == 0
    second = payday(h, 10_000_000)

    assert "chuyển 10.000.000đ để dành" in second.text
    assert "gồm cả 8.000.000đ chưa chuyển từ trước" in second.text
    assert not shown(h, first).keyboard and "tin lương mới" in shown(h, first).text
    h.tap(second, "Đã chuyển")
    assert left(h)[LONG_TERM] == 5_000_000
    adds_up(h)


def test_a_tap_on_a_replaced_message_does_nothing(started: Harness) -> None:
    h = started
    first = payday(h)
    h.messenger.refuse_edits = True
    second = payday(h)
    h.tap(first, "Bỏ qua lần này")
    assert waiting(h)[FREEDOM] == 6_000_000
    h.messenger.refuse_edits = False
    h.tap(second, "Đã chuyển")
    assert left(h)[FREEDOM] == 6_000_000


# --- answering on the web -----------------------------------------------------------------------


def test_the_web_offers_the_same_right_after_starting(started: Harness) -> None:
    h = started
    page = read(h)
    assert all(label in page for label in ("Đã chuyển", "Bỏ qua lần này", "Số khác"))
    assert "Đã ghi để dành 4.000.000đ" in web_answer(h, "done")
    assert left(h)[LONG_TERM] == 2_000_000
    assert "Đã chuyển" not in read(h)
    adds_up(h)


def test_an_answer_on_the_web_settles_the_message(started: Harness) -> None:
    h = started
    message = payday(h)
    web_answer(h, "other", "5tr")
    now = shown(h, message)
    assert not now.keyboard and "Đã ghi để dành 5.000.000đ" in now.text
    assert left(h)[FREEDOM] == 2_500_000
    adds_up(h)


def test_the_web_after_telegram_or_twice_changes_nothing(started: Harness) -> None:
    h = started
    message = payday(h)
    form = web_form(h)
    h.tap(message, "Đã chuyển")
    payday(h)  # as much is Chưa chuyển again, but it is not what the open page showed
    jars, rest = left(h), waiting(h)
    assert "vừa thay đổi" in web_answer(h, "skip", form=form)
    assert (left(h), waiting(h)) == (jars, rest)

    form = web_form(h)
    web_answer(h, "done", form=form)
    jars = left(h)
    web_answer(h, "done", form=form)
    assert left(h) == jars
    adds_up(h)


def test_the_amount_typed_after_the_web_answered_changes_nothing(started: Harness) -> None:
    h = started
    message = payday(h)
    form = web_form(h)
    h.tap(message, "Số khác")
    web_answer(h, "done", form=form)
    entries = len(h.messenger.sent)

    reply = say(h, "5tr")  # not a Nhập tay either

    assert "đã được trả lời rồi" in reply.text and len(h.messenger.sent) == entries + 1
    assert left(h)[FREEDOM] == 4_000_000
    adds_up(h)


@pytest.mark.parametrize("typed", ["", "abc", "-5tr"])
def test_an_unreadable_amount_changes_nothing(started: Harness, typed: str) -> None:
    h = started
    assert "Mình chưa đọc được số tiền" in web_answer(h, "other", typed)
    assert waiting(h)[FREEDOM] == 2_000_000


@pytest.mark.parametrize(
    "form",
    [
        {"version": "x", "long_term": "1", "freedom": "1"},
        {"long_term": "-5", "freedom": "9999999999999999999999"},
        {"long_term": "0", "freedom": "0"},
        {},
    ],
)
def test_a_forged_form_changes_nothing(started: Harness, form: dict[str, str]) -> None:
    h = started
    fields = form if "version" in form else {"version": web_form(h)["version"], **form}
    web_answer(h, "done", form=fields)
    assert waiting(h) == {LONG_TERM: 2_000_000, FREEDOM: 2_000_000}
    assert h.web_post(JARS, {**web_form(h), "answer": "x"}).status_code == 303
    assert waiting(h) == {LONG_TERM: 2_000_000, FREEDOM: 2_000_000}


# --- Đầu tư/Tiết kiệm around an answer ----------------------------------------------------------


def test_an_investment_before_the_message_lowers_what_it_asks(started: Harness) -> None:
    h = started
    invest(h, 1_500_000)
    message = payday(h)
    assert "chuyển 6.500.000đ để dành" in message.text
    h.tap(message, "Đã chuyển")
    assert left(h)[FREEDOM] == 4_000_000
    adds_up(h)


def test_an_investment_between_the_message_and_the_tap_is_shown_first(started: Harness) -> None:
    h = started
    message = payday(h)
    h.clock.advance(minutes=1)
    invest(h, 3_000_000)
    h.clock.advance(minutes=1)

    h.tap(message, "Đã chuyển")

    now = shown(h, message)
    assert labels(now) == BUTTONS
    assert "giờ cần chuyển 5.000.000đ" in now.text and "8.000.000đ" not in now.text
    assert ("payday", now.text) in h.app.suggestion_log()  # the web shows the same step
    assert left(h)[FREEDOM] == 3_000_000  # nothing confirmed yet
    adds_up(h)
    h.tap(message, "Đã chuyển")
    assert left(h)[FREEDOM] == 4_000_000
    assert not shown(h, message).keyboard
    adds_up(h)


def test_investments_that_covered_everything_close_the_message(started: Harness) -> None:
    h = started
    h.web_post(JARS, {**web_form(h), "answer": "skip"})
    h.clock.advance(days=1)
    received = salary(h)
    (message,) = tick(h)
    h.tap(received, "Chuyển nội bộ")  # it was not income after all
    h.tap(message, "Đã chuyển")
    now = shown(h, message)
    assert not now.keyboard and "Không còn gì cần chuyển" in now.text
    adds_up(h)


def test_an_investment_after_the_confirmation_counts_nowhere_yet(started: Harness) -> None:
    h = started
    web_answer(h, "done")
    jars = left(h)
    h.clock.advance(minutes=5)
    invest(h, 2_000_000)

    assert left(h) == jars
    page = read(h)
    assert "Chưa tính vào hũ" in page and "2.000.000đ" in page.split("Chưa tính vào hũ")[1]
    adds_up(h)

    h.clock.advance(days=30)
    h.web_login()
    salary(h)  # a new payday: investing fills Chưa chuyển again
    h.clock.advance(minutes=5)
    invest(h, 1_000_000)
    assert left(h)[FREEDOM] == jars[FREEDOM] + 1_000_000
    adds_up(h)


def test_one_the_bank_reports_after_the_confirmation_is_not_counted_twice(
    started: Harness,
) -> None:
    h = started
    h.clock.advance(minutes=10)
    web_answer(h, "done")
    jars = left(h)
    invest(h, 2_000_000, transactionDate="2026-12-19 10:05:00")  # made before the tap
    assert left(h) == jars
    assert "Chưa tính vào hũ" in read(h)
    adds_up(h)


def test_one_already_counted_stays_counted_after_the_confirmation(started: Harness) -> None:
    h = started
    invest(h, 500_000)
    h.clock.advance(minutes=5)
    web_answer(h, "done")
    assert left(h)[FREEDOM] == 2_000_000
    assert "Chưa tính vào hũ" not in read(h)
    adds_up(h)


def test_so_khac_first_uses_what_came_in_after_the_message(started: Harness) -> None:
    h = started
    message = payday(h)
    income(h, 10_000_000)  # 2 triệu more is Chưa chuyển
    essentials = left(h)["Thiết yếu"]
    h.tap(message, "Số khác")

    reply = say(h, "10tr")

    assert "lấy từ hũ" not in reply.text and "còn lại" not in reply.text
    assert waiting(h) == {LONG_TERM: 0, FREEDOM: 0}
    assert left(h)["Thiết yếu"] == essentials
    adds_up(h)


def test_deleting_the_typed_copy_of_a_known_investment_keeps_its_place(started: Harness) -> None:
    h = started
    h.classifier.answer = "Đầu tư/Tiết kiệm"
    say(h, "nap TCBS 1tr")
    h.clock.advance(minutes=1)
    web_answer(h, "done")
    jars = left(h)
    h.clock.advance(minutes=1)
    copy = invest(h, 1_000_000)
    assert left(h) == jars

    h.tap(copy, "Xoá khoản nhập tay")

    assert (left(h), waiting(h)) == (jars, {LONG_TERM: 0, FREEDOM: 0})
    assert "Chưa tính vào hũ" not in read(h)
    adds_up(h)


def test_one_moved_away_and_back_is_held_only_if_an_answer_came_between(started: Harness) -> None:
    h = started
    invested = invest(h, 1_000_000)

    def move(category: str) -> None:
        h.tap(invested, "Đổi danh mục")
        h.tap(invested, category)
        h.clock.advance(minutes=1)

    web_answer(h, "done")
    jars = left(h)
    move("Cà phê")
    move("Đầu tư/Tiết kiệm")
    assert left(h) == jars  # a slip of the finger changes nothing

    move("Cà phê")
    web_answer(h, "done")  # the 1 triệu that was Chưa chuyển again
    move("Đầu tư/Tiết kiệm")
    assert left(h)[FREEDOM] == 2_000_000
    assert "Chưa tính vào hũ" in read(h)
    adds_up(h)


def test_a_bank_clock_ahead_of_ours_changes_nothing(started: Harness) -> None:
    h = started
    web_answer(h, "skip")
    h.clock.advance(days=1)
    h.bank(
        transferType="in",
        transferAmount=20_000_000,
        content="CTY ABC TRA LUONG",
        transactionDate="2026-12-20 10:04:00",  # it is 10:01
    )
    (message,) = tick(h)
    essentials = left(h)["Thiết yếu"]
    h.tap(message, "Đã chuyển")
    assert waiting(h) == {LONG_TERM: 0, FREEDOM: 0}
    assert left(h)["Thiết yếu"] == essentials
    adds_up(h)


def test_a_held_one_moved_to_another_danh_muc_is_spending(started: Harness) -> None:
    h = started
    web_answer(h, "done")
    h.clock.advance(minutes=5)
    held = invest(h, 300_000)
    h.tap(held, "Đổi danh mục")
    h.tap(held, "Cà phê")
    assert left(h)["Hưởng thụ"] == 1_700_000
    assert "Chưa tính vào hũ" not in read(h)
    adds_up(h)


# --- /xoadulieu and the upgrade -----------------------------------------------------------------


def test_a_wipe_forgets_answers_and_messages(started: Harness) -> None:
    h = started
    message = payday(h)
    h.tap(message, "Đã chuyển")
    second = payday(h)
    say(h, "/xoadulieu")
    say(h, "XOÁ")
    h.tap(second, "Đã chuyển")

    h.clock.advance(hours=1)
    salary(h, 10_000_000)
    h.web_login()
    start(h)
    assert tick(h) == []
    assert left(h)[LONG_TERM] == 0
    assert waiting(h) == {LONG_TERM: 1_000_000, FREEDOM: 1_000_000}


def test_the_live_schema_upgrades(tmp_path: Path) -> None:
    """Jars already started on schema 8: no message for a Lương known before the upgrade."""
    old_database(tmp_path / "app.db")
    db = storage.Database(tmp_path / "app.db")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:8])
        db.migrate()
    at = "2026-12-19T02:00:00+00:00"
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO transactions (user_id, linked_account_id, source, direction, amount_vnd,
                   content, occurred_at, kind, notified, created_at)
               VALUES (1, 1, 'sepay', 'in', 20000000, 'CTY ABC TRA LUONG', ?, 'salary', 1, ?)""",
            (at, at),
        )
        conn.execute("INSERT INTO jar_starts VALUES (1, ?, 5000000, 0, ?)", (at, at))

    h = make_harness(tmp_path)

    assert tick(h) == []
    h.web_login()
    assert left(h)[LONG_TERM] == 5_000_000
    web_answer(h, "done")
    assert left(h)[LONG_TERM] == 7_000_000
    message = payday(h)
    assert "chuyển 4.000.000đ để dành" in message.text
