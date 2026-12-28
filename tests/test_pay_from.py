"""Seam 1: Trả từ hũ khác, on the page of a transaction (F6.6, ticket #54, spec #48).

The clock starts at 10:00 on Saturday 19/12/2026 with 20 triệu of Lương, from which the jars
start. ``ok``: the jars add up (``adds_up``) with the opening amount.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from support import Harness, Sent, make_harness, old_database
from test_goals import FREE, added, goals, move
from test_jar_changes import (
    EDUCATION,
    ESSENTIALS,
    FREEDOM,
    GIVING,
    KEYS,
    LONG_TERM,
    PLAY,
    assign,
    spend,
)
from test_jars import adds_up, left, read, salary, say, start, text_of
from test_payday import income, invest, web_answer

from financial_advisor import db as storage

TITLES = ("Trả từ hũ khác", "Hoàn về hũ khác")


def tx_id(h: Harness, n: int = 0) -> int:
    """A transaction's id, the latest first, from the list."""
    found = re.findall(r'href="/tx/(\d+)\?', h.page("/", tab="tx").text)
    return int(found[n])


def options(h: Harness, tx: int) -> dict[str, tuple[str, bool]]:
    """What the page offers: name -> (the value its option sends, whether it is chosen)."""
    form = re.search(r'<select id="from".*?</select>', h.page(f"/tx/{tx}").text, re.S)
    if form is None:
        return {}
    found = re.findall(r'<option value="([^"]*)"( selected)?>(.*?)</option>', form.group())
    return {text_of(name).rsplit(" (", 1)[0]: (value, bool(on)) for value, on, name in found}


def chosen(h: Harness, tx: int) -> str:
    (name,) = [name for name, (_, on) in options(h, tx).items() if on]
    return name


def send(h: Harness, tx: int, source: str) -> Any:
    return h.web_post(f"/tx/{tx}", {"action": "pay", "from": source})


def pay(h: Harness, tx: int, name: str) -> str:
    """Choose what pays, by the name shown; the page Son lands on."""
    response = send(h, tx, options(h, tx)[name][0])
    assert response.status_code == 303
    return text_of(h.client.get(response.headers["location"]).text)


@pytest.fixture
def started(h: Harness) -> Harness:
    salary(h)
    h.web_login()
    assert start(h, long_term="10tr").status_code == 303
    h.clock.advance(minutes=1)
    return h


def ok(h: Harness) -> None:
    adds_up(h, opening=10_000_000)


# --- another jar ----------------------------------------------------------------------------------


def test_a_transaction_is_paid_from_another_jar_and_back(started: Harness) -> None:
    h = started
    spend(h, 1_500_000, "Mua sắm")
    tx = tx_id(h)
    before = left(h)
    assert before[PLAY] == 500_000
    assert TITLES[0] in text_of(h.page(f"/tx/{tx}").text)
    assert chosen(h, tx) == f"Theo danh mục: {PLAY}"

    assert "Đã trả 1.500.000đ từ hũ Giáo dục." in pay(h, tx, EDUCATION)
    assert left(h) == {**before, PLAY: 2_000_000, EDUCATION: 500_000}
    assert chosen(h, tx) == EDUCATION
    ok(h)

    assert "từ hũ Cho đi" in pay(h, tx, GIVING)
    assert left(h) == {**before, PLAY: 2_000_000, GIVING: -500_000}
    ok(h)

    assert "từ hũ Hưởng thụ, theo danh mục" in pay(h, tx, f"Theo danh mục: {PLAY}")
    assert left(h) == before
    assert chosen(h, tx) == f"Theo danh mục: {PLAY}"
    ok(h)


@pytest.mark.parametrize("jar", [ESSENTIALS, LONG_TERM, FREEDOM, EDUCATION, GIVING])
def test_any_jar_can_pay(started: Harness, jar: str) -> None:
    h = started
    spend(h, 700_000, "Cà phê")
    before = left(h)
    send(h, tx_id(h), KEYS[jar])
    assert left(h) == {**before, PLAY: before[PLAY] + 700_000, jar: before[jar] - 700_000}
    ok(h)


def test_spending_figures_budgets_and_alerts_do_not_change(started: Harness) -> None:
    h = started
    h.web_post("/settings/budgets/edit", {"category": "Mua sắm", "amount": "2tr"})
    read(h, "/")  # the line that confirms it is shown once
    message: Sent = spend(h, 500_000, "Mua sắm")

    def figures() -> tuple[object, ...]:
        pages = ("home", "tips", "settings")
        shown = [text_of(h.page("/", tab=tab).text) for tab in pages]
        return (*shown, read(h, "/settings/budgets"), h.export_rows())

    before, sent, edits = figures(), len(h.messenger.sent), len(h.messenger.edits)
    page = pay(h, tx_id(h), EDUCATION)
    assert "Mua sắm" in page
    assert (len(h.messenger.sent), len(h.messenger.edits)) == (sent, edits)
    assert figures() == before
    assert "Mua sắm" in message.text
    h.post_sepay(h.sepay_payload(content="CUA HANG Mua sắm", transferAmount=1_200_000))
    h.app.run_jobs()  # 1,7 of 2 triệu: the alert counts both
    assert any("Mua sắm" in text and "1.700.000đ" in text for text in h.messenger.texts()[-3:])


def test_a_refund_returns_to_the_chosen_jar(started: Harness) -> None:
    h = started
    message = h.bank(transferType="in", transferAmount=300_000, content="HOAN TIEN GIAY")
    h.tap(message, "Đổi danh mục")
    h.tap(message, "Hoàn tiền")
    h.tap(message, "Mua sắm")
    before, tx = left(h), tx_id(h)
    assert TITLES[1] in text_of(h.page(f"/tx/{tx}").text)
    assert "Đã hoàn 300.000đ về hũ Giáo dục." in pay(h, tx, EDUCATION)
    assert left(h) == {
        **before,
        PLAY: before[PLAY] - 300_000,
        EDUCATION: before[EDUCATION] + 300_000,
    }
    ok(h)


# --- a Mục tiêu -----------------------------------------------------------------------------------


def saved(h: Harness, name: str, held: str) -> str:
    """A goal that already holds some of the opening amount; the address of its page."""
    url = added(h, name, "20tr")
    assert move(h, FREE, name, held).status_code == 303
    return url


def test_a_goal_pays_what_it_holds_and_chua_gan_the_rest(started: Harness) -> None:
    h = started
    saved(h, "Laptop", "6tr")
    assert goals(h) == {"Laptop": 6_000_000, FREE: 4_000_000}
    spend(h, 5_000_000, "Mua sắm")
    laptop = tx_id(h)
    before = left(h)
    assert "Đã trả 5.000.000đ từ mục tiêu Laptop." in pay(h, laptop, "Laptop")
    assert goals(h) == {"Laptop": 1_000_000, FREE: 4_000_000}
    assert left(h) == {**before, PLAY: 2_000_000, LONG_TERM: 5_000_000}
    assert chosen(h, laptop) == "Laptop"
    ok(h)

    h.clock.advance(minutes=1)
    spend(h, 3_000_000, "Mua sắm")
    bag = tx_id(h)
    page = pay(h, bag, "Laptop")
    assert "Laptop chỉ có 1.000.000đ, còn 2.000.000đ lấy từ Chưa gán." in page
    assert goals(h) == {"Laptop": 0, FREE: 2_000_000}
    ok(h)

    pay(h, laptop, f"Theo danh mục: {PLAY}")  # so the bag is paid by the goal in full
    assert goals(h) == {"Laptop": 3_000_000, FREE: 4_000_000}
    ok(h)
    pay(h, bag, f"{LONG_TERM} · {FREE}")
    assert goals(h) == {"Laptop": 6_000_000, FREE: 1_000_000}
    ok(h)


def test_a_refund_goes_into_a_goal_and_taking_it_back_never_leaves_it_below_zero(
    started: Harness,
) -> None:
    h = started
    saved(h, "Laptop", "1tr")
    message = h.bank(transferType="in", transferAmount=3_000_000, content="HOAN TIEN GIAY")
    h.tap(message, "Đổi danh mục")
    h.tap(message, "Hoàn tiền")
    h.tap(message, "Mua sắm")
    refund = tx_id(h)
    assert "Đã hoàn 3.000.000đ về mục tiêu Laptop." in pay(h, refund, "Laptop")
    assert goals(h) == {"Laptop": 4_000_000, FREE: 9_000_000}
    ok(h)
    h.clock.advance(minutes=1)
    spend(h, 3_500_000, "Mua sắm")
    pay(h, tx_id(h), "Laptop")
    assert goals(h) == {"Laptop": 500_000, FREE: 9_000_000}

    h.tap(message, "Đổi danh mục")
    h.tap(message, "Thu nhập")  # so it was no refund
    assert goals(h)["Laptop"] == 0
    assert options(h, refund) == {}
    ok(h)


def test_a_goal_that_paid_does_not_take_it_all_back_at_the_next_sharing(started: Harness) -> None:
    h = started
    added(h, "Laptop", "12tr", "2027-06-19")
    added(h, "Xe", "50tr")
    move(h, FREE, "Laptop", "6tr")
    h.clock.advance(days=20)  # January: five months left
    h.web_login()
    spend(h, 5_000_000, "Mua sắm")
    pay(h, tx_id(h), "Laptop")
    assert goals(h)["Laptop"] == 1_000_000
    assert "Cần 2.200.000đ mỗi tháng" in read(h)  # 11tr over five months
    income(h, 40_000_000)
    web_answer(h, "done")  # 2tr from the start and 4tr now
    assert goals(h) == {"Laptop": 3_200_000, "Xe": 3_800_000, FREE: 4_000_000}
    ok(h)


def test_a_refund_into_a_late_goal_does_not_call_it_in_time(started: Harness) -> None:
    h = started
    added(h, "Laptop", "60tr", "2027-06-19")
    web_answer(h, "done")
    assert "Sẽ không kịp ngày cần" in read(h)
    h.clock.advance(days=5)
    message = h.bank(transferType="in", transferAmount=9_000_000, content="HOAN TIEN GIAY")
    h.tap(message, "Đổi danh mục")
    h.tap(message, "Hoàn tiền")
    h.tap(message, "Mua sắm")
    pay(h, tx_id(h), "Laptop")
    income(h, 1_000_000)
    web_answer(h, "done")
    assert goals(h)["Laptop"] == 11_100_000  # it still needs money this month
    assert "Sẽ không kịp ngày cần" in read(h) and "Đang kịp" not in read(h)


# --- the choice when something else changes -------------------------------------------------------


def test_the_choice_survives_another_category(started: Harness) -> None:
    h = started
    saved(h, "Laptop", "6tr")
    message, tx = spend(h, 1_000_000, "Mua sắm"), tx_id(h)
    pay(h, tx, "Laptop")
    before = left(h)
    h.tap(message, "Đổi danh mục")
    h.tap(message, "Giáo dục")
    assert left(h) == before and goals(h)["Laptop"] == 5_000_000
    assert chosen(h, tx) == "Laptop"
    ok(h)
    pay(h, tx, GIVING)
    assert goals(h)["Laptop"] == 6_000_000
    h.web_post(f"/tx/{tx}", {"action": "category", "category": "Gia đình & Hiếu hỉ"})
    assert chosen(h, tx) == GIVING  # now the jar of its Danh mục too
    h.web_post(f"/tx/{tx}", {"action": "category", "category": "Cà phê"})
    assert left(h)[GIVING] == 0
    ok(h)


@pytest.mark.parametrize(
    "to",
    [{"action": "internal_transfer"}, {"action": "category", "category": "Đầu tư/Tiết kiệm"}],
)
def test_the_choice_is_dropped_when_it_is_no_longer_spending(
    started: Harness, to: dict[str, str]
) -> None:
    h = started
    saved(h, "Laptop", "6tr")
    message, tx = spend(h, 1_000_000, "Mua sắm"), tx_id(h)
    pay(h, tx, "Laptop")
    assert h.web_post(f"/tx/{tx}", to).status_code == 303
    assert goals(h)["Laptop"] == 6_000_000
    assert options(h, tx) == {}
    ok(h)
    response = send(h, tx, KEYS[EDUCATION])  # a page still open from before
    assert "Không chọn được hũ" in text_of(h.client.get(response.headers["location"]).text)
    ok(h)
    h.tap(message, "Đổi danh mục")
    h.tap(message, "Mua sắm")
    assert goals(h)["Laptop"] == 6_000_000
    assert chosen(h, tx) == f"Theo danh mục: {PLAY}"
    assert left(h)[PLAY] == 1_000_000
    ok(h)


def test_deleting_the_transaction_drops_the_payment(started: Harness) -> None:
    h = started
    saved(h, "Laptop", "6tr")
    before = left(h)
    h.classifier.answer = "Mua sắm"
    typed = say(h, "mua chuot 500k")
    pay(h, tx_id(h), "Laptop")
    assert goals(h)["Laptop"] == 5_500_000
    ok(h)
    h.tap(typed, "Xoá")
    assert goals(h)["Laptop"] == 6_000_000 and left(h) == before
    ok(h)


@pytest.mark.parametrize("other", [None, GIVING])
@pytest.mark.parametrize("bank_first", [False, True])
def test_the_bank_copy_of_a_typed_entry_takes_over_the_choice(
    started: Harness, other: str | None, bank_first: bool
) -> None:
    h = started
    saved(h, "Laptop", "6tr")
    h.classifier.answer = "Mua sắm"
    if bank_first:
        h.bank(content="CUA HANG CHUOT", transferAmount=500_000)
        copy = tx_id(h)
    typed = say(h, "mua chuot 500k")
    entry = max(tx_id(h), tx_id(h, 1))
    pay(h, entry, "Laptop")
    if not bank_first:
        h.bank(content="CUA HANG CHUOT", transferAmount=500_000)
        copy = max(tx_id(h), tx_id(h, 1))
    if other:  # he chose for the copy itself
        pay(h, copy, other)
    h.tap(typed, "Xoá")
    assert chosen(h, copy) == (other or "Laptop")
    assert goals(h)["Laptop"] == (6_000_000 if other else 5_500_000)
    assert left(h)[PLAY] == 2_000_000
    ok(h)


def test_the_bank_copy_that_is_an_investment_takes_nothing_over(started: Harness) -> None:
    h = started
    saved(h, "Laptop", "6tr")
    h.classifier.answer = "Mua sắm"
    typed = say(h, "mua chuot 500k")
    pay(h, tx_id(h), "Laptop")
    invest(h, 500_000)
    h.tap(typed, "Xoá")
    assert goals(h)["Laptop"] == 6_000_000
    ok(h)


def test_an_ended_goal_leaves_the_payment_with_long_term(started: Harness) -> None:
    h = started
    url = saved(h, "Laptop", "6tr")
    spend(h, 5_000_000, "Mua sắm")
    tx, before = tx_id(h), left(h)
    pay(h, tx, "Laptop")
    key = options(h, tx)["Laptop"][0]
    assert h.web_post(url, {"action": "end"}).status_code == 303
    assert goals(h) == {FREE: 5_000_000}
    assert left(h) == {**before, PLAY: 2_000_000, LONG_TERM: 5_000_000}
    assert chosen(h, tx) == f"{LONG_TERM} · {FREE}"
    ok(h)
    spend(h, 100_000, "Mua sắm")
    response = send(h, tx_id(h), key)  # a page from before it ended
    assert "Chọn một hũ hoặc mục tiêu" in text_of(h.client.get(response.headers["location"]).text)
    assert left(h)[LONG_TERM] == 5_000_000
    pay(h, tx, f"Theo danh mục: {PLAY}")
    assert goals(h) == {FREE: 10_000_000}
    ok(h)


def test_a_category_moved_to_another_jar_leaves_the_choice_alone(started: Harness) -> None:
    h = started
    spend(h, 1_000_000, "Cà phê")
    pay(h, tx_id(h), EDUCATION)
    spend(h, 200_000, "Cà phê")
    assign(h, "Cà phê", GIVING)
    assert (left(h)[PLAY], left(h)[EDUCATION], left(h)[GIVING]) == (2_000_000, 1_000_000, 800_000)
    ok(h)


# --- where it is not offered ----------------------------------------------------------------------


def test_not_offered_before_the_start_or_for_other_kinds(h: Harness) -> None:
    spend(h, 100_000, "Mua sắm")
    old = "2026-12-18 09:00:00"
    h.classifier.answer = "Mua sắm"
    h.bank(content="CUA HANG CU", transferAmount=50_000, transactionDate=old)
    h.clock.advance(minutes=1)
    h.web_login()
    ids = [tx_id(h, n) for n in range(2)]
    for tx in ids:
        assert options(h, tx) == {}
        send(h, tx, KEYS[EDUCATION])
    salary(h)
    start(h)
    for tx in ids:  # they do not count in the jars
        assert options(h, tx) == {}
        send(h, tx, KEYS[EDUCATION])
    assert left(h)[EDUCATION] == 2_000_000
    invest(h, 100_000)
    assert options(h, tx_id(h)) == {}
    income(h, 100_000)
    assert options(h, tx_id(h)) == {}


def test_only_with_a_session_its_token_and_a_known_choice(started: Harness) -> None:
    h = started
    spend(h, 100_000, "Mua sắm")
    tx, before = tx_id(h), left(h)
    fields = {"action": "pay", "from": KEYS[EDUCATION]}
    assert h.web_post(f"/tx/{tx}", fields, csrf="wrong").status_code == 403
    for source in ("lọ", "goal:99", "goal:"):
        assert send(h, tx, source).status_code == 303
    assert h.web_post("/tx/9999", fields).status_code == 404
    assert left(h) == before
    h.client.cookies.clear()
    assert h.client.post(f"/tx/{tx}", data=fields).status_code == 401


def test_a_wipe_forgets_the_choices(started: Harness) -> None:
    h = started
    saved(h, "Laptop", "6tr")
    spend(h, 1_000_000, "Mua sắm")
    pay(h, tx_id(h), "Laptop")
    say(h, "/xoadulieu")
    say(h, "XOÁ")
    h.clock.advance(hours=1)
    salary(h)
    h.web_login()
    start(h)
    spend(h, 100_000, "Mua sắm")
    assert chosen(h, tx_id(h)) == f"Theo danh mục: {PLAY}"
    assert left(h)[PLAY] == 1_900_000 and left(h)[LONG_TERM] == 0


def test_the_live_schema_upgrades(tmp_path: Path) -> None:
    """Jars started, with a goal that holds money and one transaction, on schema 12."""
    old_database(tmp_path / "app.db")
    db = storage.Database(tmp_path / "app.db")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:12])
        db.migrate()
    with db.connect() as conn:
        for hour, way, amount, kind, category in (
            (2, "in", 20_000_000, "salary", None),
            (3, "out", 100_000, "spending", "Cà phê"),
        ):
            when = f"2026-12-19T0{hour}:00:00+00:00"
            conn.execute(
                """INSERT INTO transactions (user_id, linked_account_id, source, direction,
                       amount_vnd, content, occurred_at, kind, category, notified, created_at)
                   VALUES (1, 1, 'sepay', ?, ?, 'X', ?, ?, ?, 1, ?)""",
                (way, amount, when, kind, category, when),
            )
        at = "2026-12-19T02:00:00+00:00"
        conn.execute("INSERT INTO jar_starts VALUES (1, ?, 1000000, 0, ?)", (at, at))
        conn.execute(
            "INSERT INTO goals (id, user_id, name, target_vnd) VALUES (1, 1, 'Xe', 900000)"
        )
        conn.execute(
            "INSERT INTO goal_moves (user_id, goal_id, moved_at, amount_vnd, shared)"
            " VALUES (1, 1, ?, 60000, 0)",
            (at,),
        )
    h = make_harness(tmp_path)
    h.web_login()
    assert goals(h) == {"Xe": 60_000, FREE: 940_000} and left(h)[PLAY] == 1_900_000
    pay(h, tx_id(h), "Xe")
    assert goals(h) == {"Xe": 0, FREE: 900_000} and left(h)[PLAY] == 2_000_000
