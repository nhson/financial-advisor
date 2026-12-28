"""Seam 1: changing percentages, a Danh mục's jar, and moving money between jars (F6.2, ticket
#50, spec #48).

The clock starts at 10:00 on Saturday 19/12/2026 with 20 triệu of Lương, from which the jars
start. ``adds_up`` is checked after each step.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from support import Harness, Sent, make_harness, old_database
from test_goals import FREE, added, goals
from test_jars import (
    JARS,
    NAMES,
    adds_up,
    left,
    read,
    salary,
    say,
    start,
    text_of,
    waiting,
)
from test_payday import income, invest, payday, web_answer

from financial_advisor import db as storage

PERCENTS = f"{JARS}/percents"
CATEGORIES = f"{JARS}/categories"
MOVE = f"{JARS}/move"
ESSENTIALS, LONG_TERM, FREEDOM, EDUCATION, PLAY, GIVING = NAMES
KEYS = dict(
    zip(NAMES, ("essentials", "long_term", "freedom", "education", "play", "giving"), strict=True)
)


def set_percents(h: Harness, *percents: object) -> Any:
    fields = dict(zip(KEYS.values(), map(str, percents), strict=True))
    return h.web_post(PERCENTS, fields)


def spend(h: Harness, amount: int, category: str) -> Sent:
    h.classifier.answer = category
    return h.bank(content=f"CUA HANG {category}", transferAmount=amount)


def page_of(h: Harness, category: str) -> str:
    """The address of the page that moves this Danh mục."""
    links = re.findall(rf'href="({CATEGORIES}/\d+)[^"]*"[^>]*>(.*?)</a>', h.page(CATEGORIES).text)
    found = [url for url, inner in links if category in text_of(inner)]
    assert len(found) == 1, (category, links)
    return str(found[0])


def preview(h: Harness, category: str, jar: str) -> tuple[str, dict[str, str]]:
    """Pick a jar: the page with old and new amounts, and the fields its button sends."""
    page = h.page(page_of(h, category), jar=KEYS[jar])
    assert page.status_code == 200
    form = page.text.split('method="post"', 1)
    names = re.findall(r'type="hidden" name="(\w+)" value="([^"]*)"', form[1]) if form[1:] else []
    return text_of(page.text), {n: v for n, v in names if n != "csrf"}


def assign(h: Harness, category: str, jar: str) -> Any:
    _, form = preview(h, category, jar)
    return h.web_post(page_of(h, category), form)


def move(h: Harness, source: str, to: str, amount: str, version: str | None = None) -> Any:
    if version is None:
        found = re.search(r'name="version" value="([^"]*)"', h.page(MOVE).text)
        assert found
        version = found.group(1)
    fields = {"from": KEYS[source], "to": KEYS[to], "amount": amount, "version": version}
    return h.web_post(MOVE, fields)


@pytest.fixture
def started(h: Harness) -> Harness:
    salary(h)
    h.web_login()
    assert start(h).status_code == 303
    h.clock.advance(minutes=1)
    return h


# --- percentages ----------------------------------------------------------------------------------


def test_new_percentages_apply_to_later_income_only(started: Harness) -> None:
    h = started
    before = left(h)
    h.clock.advance(days=1)
    response = set_percents(h, 50, 20, 5, 10, 10, 5)
    assert response.status_code == 303 and response.headers["location"] == JARS
    page = read(h)
    assert "Đã đổi tỷ lệ" in page and "20% thu nhập" in page
    assert left(h) == before
    adds_up(h)

    h.clock.advance(hours=1)
    income(h, 1_000_000)
    after = left(h)
    assert after[ESSENTIALS] == before[ESSENTIALS] + 500_000
    assert after[PLAY] == before[PLAY] + 100_000
    assert waiting(h) == {LONG_TERM: 2_200_000, FREEDOM: 2_050_000}
    adds_up(h)


def test_income_uses_the_percentages_of_when_it_occurred(started: Harness) -> None:
    h = started
    h.clock.advance(days=2)
    set_percents(h, 100, 0, 0, 0, 0, 0)
    h.clock.advance(days=2)
    set_percents(h, 0, 0, 0, 0, 0, 100)
    before = left(h)
    # The bank reports one from before both changes, then one from between them.
    income(h, 1_000_000, transactionDate="2026-12-20 09:00:00")
    income(h, 2_000_000, content="BAN XE", transactionDate="2026-12-22 09:00:00")
    income(h, 4_000_000, content="THUONG")
    after = left(h)
    assert after[ESSENTIALS] == before[ESSENTIALS] + 550_000 + 2_000_000
    assert after[GIVING] == before[GIVING] + 50_000 + 4_000_000
    assert waiting(h)[LONG_TERM] == 2_100_000
    adds_up(h)


def test_a_payday_message_splits_by_the_new_percentages(started: Harness) -> None:
    h = started
    set_percents(h, 40, 30, 10, 10, 10, 0)
    message = payday(h, 10_000_000)
    assert "• Thiết yếu: 4.000.000đ" in message.text
    assert "• Tiết kiệm dài hạn: 3.000.000đ" in message.text
    assert "• Cho đi: 0đ" in message.text
    assert "chuyển 8.000.000đ để dành" in message.text  # 4tr from the start, 4tr now
    assert "gồm cả 4.000.000đ chưa chuyển từ trước" in message.text
    h.tap(message, "Đã chuyển")
    assert (left(h)[LONG_TERM], left(h)[FREEDOM]) == (5_000_000, 3_000_000)
    adds_up(h)


@pytest.mark.parametrize(
    ("percents", "why"),
    [
        ((55, 10, 10, 10, 10, 4), "Tổng đang là 99%"),
        ((55, 10, 10, 10, 10, 6), "Tổng đang là 101%"),
        ((55.5, 9.5, 10, 10, 10, 5), "số nguyên từ 0 đến 100"),
        ((-5, 65, 10, 10, 15, 5), "số nguyên từ 0 đến 100"),
        ((101, 0, 0, 0, 0, 0), "số nguyên từ 0 đến 100"),
        (("", 45, 10, 20, 20, 5), "số nguyên từ 0 đến 100"),
    ],
)
def test_percentages_that_are_refused(
    started: Harness, percents: tuple[object, ...], why: str
) -> None:
    h = started
    response = set_percents(h, *percents)
    assert response.status_code == 400 and why in text_of(response.text)
    assert f'value="{percents[1]}"' in response.text  # what he typed is still there
    assert "55% thu nhập" in read(h)


def test_a_percent_sign_is_fine_and_the_same_again_changes_nothing(started: Harness) -> None:
    h = started
    assert set_percents(h, "50%", "15 %", 10, 10, 10, 5).status_code == 303
    assert "Đã đổi tỷ lệ" in read(h)
    set_percents(h, 50, 15, 10, 10, 10, 5)
    assert "Đã đổi tỷ lệ" not in read(h)


# --- a Danh mục's jar -----------------------------------------------------------------------------


def test_moving_a_category_shows_the_balances_first_and_recounts_from_the_start(
    started: Harness,
) -> None:
    h = started
    spend(h, 500_000, "Cà phê")
    h.clock.advance(days=40)
    h.web_login()
    spend(h, 200_000, "Cà phê")
    before = left(h)
    assert before[PLAY] == 1_300_000

    page, form = preview(h, "Cà phê", GIVING)
    assert f"{PLAY} 1.300.000đ → 2.000.000đ" in page
    assert f"{GIVING} 1.000.000đ → 300.000đ" in page
    assert f"{EDUCATION} 2.000.000đ →" not in page  # only what changes
    assert left(h) == before  # nothing yet

    response = h.web_post(page_of(h, "Cà phê"), form)
    assert response.status_code == 303
    assert "Cà phê giờ chi từ hũ Cho đi" in read(h)
    assert left(h) == {**before, PLAY: 2_000_000, GIVING: 300_000}
    assert "chi cho Cà phê, Gia đình & Hiếu hỉ" in read(h)
    adds_up(h)

    spend(h, 100_000, "Cà phê")
    assert left(h)[GIVING] == 200_000
    adds_up(h)


def test_a_confirmation_of_amounts_that_changed_since_shows_them_again(started: Harness) -> None:
    h = started
    spend(h, 500_000, "Cà phê")
    _, form = preview(h, "Cà phê", GIVING)
    spend(h, 100_000, "Cà phê")
    before = left(h)
    response = h.web_post(page_of(h, "Cà phê"), form)
    page = text_of(response.text)
    assert response.status_code == 400 and "vừa thay đổi" in page
    assert f"{GIVING} 1.000.000đ → 400.000đ" in page
    assert left(h) == before


def test_a_renamed_hidden_or_added_category_keeps_its_jar(started: Harness) -> None:
    h = started
    h.web_post("/settings/categories/new", {"name": "Du lịch", "icon": ""})
    spend(h, 300_000, "Du lịch")
    assert left(h)[ESSENTIALS] == 10_700_000  # until he says otherwise
    assign(h, "Du lịch", EDUCATION)
    assert left(h)[EDUCATION] == 1_700_000

    number_of = page_of(h, "Du lịch").rsplit("/", 1)[1]
    settings = f"/settings/categories/{number_of}"
    h.web_post(settings, {"action": "save", "name": "Đi chơi", "icon": ""})
    assert left(h)[EDUCATION] == 1_700_000
    h.web_post(settings, {"action": "hide"})
    assert left(h)[EDUCATION] == 1_700_000
    assign(h, "Đi chơi", PLAY)  # hidden, but its spending still counts
    assert left(h)[PLAY] == 1_700_000 and left(h)[EDUCATION] == 2_000_000
    adds_up(h)


def test_a_refund_follows_its_category(started: Harness) -> None:
    h = started
    spend(h, 500_000, "Mua sắm")
    back = h.bank(transferType="in", transferAmount=200_000, content="SHOP HOAN")
    h.tap(back, "Đổi danh mục")
    h.tap(back, "Hoàn tiền")
    h.tap(back, "Mua sắm")
    assign(h, "Mua sắm", ESSENTIALS)
    assert left(h)[PLAY] == 2_000_000 and left(h)[ESSENTIALS] == 10_700_000
    adds_up(h)


def test_khac_may_move_and_investing_may_not(started: Harness) -> None:
    h = started
    spend(h, 500_000, "Khác")
    assign(h, "Khác", PLAY)
    assert left(h)[PLAY] == 1_500_000
    adds_up(h)

    listed = h.page(CATEGORIES).text
    assert "Đầu tư/Tiết kiệm" in text_of(listed)
    addresses = set(re.findall(rf"{CATEGORIES}/(\d+)", listed))
    everything = set(re.findall(r"/settings/categories/(\d+)", h.page("/settings/categories").text))
    ids = {int(n) for n in addresses | everything}
    missing = {n for n in range(1, max(ids) + 1)} - {int(n) for n in addresses}
    (investing,) = missing  # the only Danh mục with no page here
    before = left(h)
    for jar in KEYS.values():
        assert h.page(f"{CATEGORIES}/{investing}", jar=jar).status_code == 404
        assert h.web_post(f"{CATEGORIES}/{investing}", {"jar": jar}).status_code == 404
    assert left(h) == before


def test_spending_from_a_saving_jar_comes_out_of_chua_gan(started: Harness) -> None:
    h = started
    web_answer(h, "done")
    added(h, "Laptop", "12tr")
    spend(h, 300_000, "Sức khoẻ")
    assign(h, "Sức khoẻ", LONG_TERM)
    assert left(h)[LONG_TERM] == 1_700_000 and left(h)[ESSENTIALS] == 11_000_000
    assert goals(h) == {"Laptop": 0, FREE: 1_700_000}
    adds_up(h)


def test_an_unknown_jar_or_category_changes_nothing(started: Harness) -> None:
    h = started
    url = page_of(h, "Cà phê")
    before = read(h)
    assert "Chọn một hũ" in text_of(h.web_post(url, {"jar": "nowhere"}).text)
    assert "→" not in read(h, url, jar="nowhere")
    assert h.page(f"{CATEGORIES}/999").status_code == 404
    assert h.web_post(f"{CATEGORIES}/999", {"jar": "play"}).status_code == 404
    assert read(h) == before


# --- moving money ---------------------------------------------------------------------------------


def test_moving_money_between_jars(started: Harness) -> None:
    h = started
    spend(h, 1_300_000, "Gia đình & Hiếu hỉ")
    assert left(h)[GIVING] == -300_000
    response = move(h, PLAY, GIVING, "500k")
    assert response.status_code == 303 and response.headers["location"] == JARS
    assert "Đã chuyển 500.000đ từ hũ Hưởng thụ sang hũ Cho đi" in read(h)
    assert left(h)[GIVING] == 200_000 and left(h)[PLAY] == 1_500_000
    assert waiting(h) == {LONG_TERM: 2_000_000, FREEDOM: 2_000_000}
    adds_up(h)
    move(h, ESSENTIALS, FREEDOM, "1tr")
    assert left(h)[FREEDOM] == 1_000_000
    assert waiting(h) == {LONG_TERM: 2_000_000, FREEDOM: 2_000_000}  # still to be set aside
    adds_up(h)


@pytest.mark.parametrize(
    ("source", "to", "amount", "why"),
    [
        (PLAY, GIVING, "2.000.001", "Hưởng thụ chỉ có 2.000.000đ"),
        (LONG_TERM, PLAY, "1k", "Tiết kiệm dài hạn chỉ có 0đ"),
        (PLAY, PLAY, "1tr", "Chọn nơi nhận khác"),
        (PLAY, GIVING, "0", "lớn hơn 0"),
        (PLAY, GIVING, "nhiều", "chưa đọc được số tiền"),
    ],
)
def test_what_cannot_be_moved(
    started: Harness, source: str, to: str, amount: str, why: str
) -> None:
    h = started
    before = left(h)
    response = move(h, source, to, amount)
    assert response.status_code == 400 and why in text_of(response.text)
    assert left(h) == before


def test_a_move_sent_twice_moves_once(started: Harness) -> None:
    h = started
    found = re.search(r'name="version" value="([^"]*)"', h.page(MOVE).text)
    assert found
    move(h, PLAY, GIVING, "500k", found.group(1))
    again = move(h, PLAY, GIVING, "500k", found.group(1))
    assert again.status_code == 303 and "vừa thay đổi" in read(h)
    assert left(h)[PLAY] == 1_500_000


def test_money_moved_into_long_term_is_shared_and_only_chua_gan_leaves(started: Harness) -> None:
    h = started
    added(h, "Laptop", "600k")
    move(h, PLAY, LONG_TERM, "1tr")
    assert goals(h) == {"Laptop": 600_000, FREE: 400_000}
    refused = move(h, LONG_TERM, PLAY, "500k")
    assert refused.status_code == 400
    assert "Chưa gán chỉ có 400.000đ" in text_of(refused.text)
    move(h, LONG_TERM, PLAY, "400k")
    assert goals(h) == {"Laptop": 600_000, FREE: 0}
    assert left(h)[PLAY] == 1_400_000
    adds_up(h)


def test_every_change_together_still_adds_up(started: Harness) -> None:
    h = started
    invest(h, 2_500_000)
    adds_up(h)
    set_percents(h, 30, 30, 10, 10, 10, 10)
    h.clock.advance(minutes=1)
    income(h, 3_333_333)
    adds_up(h)
    assign(h, "Cà phê", FREEDOM)
    spend(h, 77_777, "Cà phê")
    adds_up(h)
    web_answer(h, "other", "1tr")
    adds_up(h)
    move(h, LONG_TERM, GIVING, "100k")
    adds_up(h)


# --- access, wiping and upgrading -----------------------------------------------------------------


def test_only_with_a_session_its_token_and_started_jars(h: Harness) -> None:
    h.web_login()
    for path in (PERCENTS, CATEGORIES, MOVE, f"{CATEGORIES}/1"):
        assert h.page(path).url.path == JARS  # nothing to change before the start
    assert set_percents(h, 100, 0, 0, 0, 0, 0).headers["location"] == JARS
    salary(h)
    start(h)
    assert "55% thu nhập" in read(h)
    for path in (PERCENTS, MOVE, f"{CATEGORIES}/1"):
        assert h.web_post(path, {}, csrf="wrong").status_code == 403
    h.client.cookies.clear()
    for path in (PERCENTS, CATEGORIES, MOVE, f"{CATEGORIES}/1"):
        assert h.page(path).status_code == 401
        assert h.client.post(path, data={}).status_code in (401, 405)


def test_a_wipe_restores_the_defaults(started: Harness) -> None:
    h = started
    set_percents(h, 100, 0, 0, 0, 0, 0)
    assign(h, "Cà phê", GIVING)
    move(h, PLAY, GIVING, "500k")
    say(h, "/xoadulieu")
    say(h, "XOÁ")
    h.clock.advance(hours=1)
    salary(h)
    h.web_login()
    start(h)
    spend(h, 100_000, "Cà phê")
    assert left(h) == {
        ESSENTIALS: 11_000_000,
        LONG_TERM: 0,
        FREEDOM: 0,
        EDUCATION: 2_000_000,
        PLAY: 1_900_000,
        GIVING: 1_000_000,
    }


def test_the_live_schema_upgrades(tmp_path: Path) -> None:
    """Jars started, with a goal and money in it, on schema 11."""
    old_database(tmp_path / "app.db")
    db = storage.Database(tmp_path / "app.db")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:11])
        db.migrate()
    at = "2026-12-19T02:00:00+00:00"
    with db.connect() as conn:
        for hour, way, amount, kind, category in (
            (0, "in", 20_000_000, "salary", None),
            (1, "out", 100_000, "spending", "Cà phê"),
        ):
            when = f"2026-12-19T0{2 + hour}:00:00+00:00"
            conn.execute(
                """INSERT INTO transactions (user_id, linked_account_id, source, direction,
                       amount_vnd, content, occurred_at, kind, category, notified, created_at)
                   VALUES (1, 1, 'sepay', ?, ?, 'X', ?, ?, ?, 1, ?)""",
                (way, amount, when, kind, category, when),
            )
        conn.execute("INSERT INTO jar_starts VALUES (1, ?, 1000000, 0, ?)", (at, at))
        conn.execute("INSERT INTO goals (id, user_id, name, target_vnd) VALUES (1, 1, 'Xe', 9)")
        conn.execute(
            "INSERT INTO goal_moves (user_id, goal_id, moved_at, amount_vnd, shared)"
            " VALUES (1, 1, ?, 5, 0)",
            (at,),
        )

    h = make_harness(tmp_path)
    h.web_login()
    assert goals(h) == {"Xe": 5, FREE: 999_995}
    assert left(h)[PLAY] == 1_900_000 and "55% thu nhập" in read(h)
    assign(h, "Cà phê", GIVING)
    set_percents(h, 100, 0, 0, 0, 0, 0)
    assert left(h)[GIVING] == 900_000 and left(h)[ESSENTIALS] == 11_000_000


# --- from the review ------------------------------------------------------------------------------


def test_money_moved_by_hand_says_nothing_of_a_goals_pace(started: Harness) -> None:
    h = started
    web_answer(h, "skip")
    added(h, "Laptop", "12tr", "2027-12-19")
    h.clock.advance(days=1)
    payday(h, 20_000_000)
    web_answer(h, "done")
    assert "Đang kịp ngày cần" in read(h)
    h.clock.advance(days=29)
    h.web_login()
    move(h, PLAY, LONG_TERM, "50k")
    page = read(h)
    assert "Đang kịp ngày cần" in page and "Sẽ không kịp" not in page
    assert "Sẽ không kịp" not in say(h, "/muctieu").text


def test_a_saving_jar_tells_spending_from_money_put_in(started: Harness) -> None:
    h = started
    assert "nhận tiền từ Đầu tư/Tiết kiệm" in read(h)
    assign(h, "Sức khoẻ", LONG_TERM)
    assign(h, "Cà phê", FREEDOM)
    page = read(h)
    assert "10% thu nhập · chi cho Sức khoẻ" in page
    assert "10% thu nhập · nhận tiền từ Đầu tư/Tiết kiệm · chi cho Cà phê" in page
