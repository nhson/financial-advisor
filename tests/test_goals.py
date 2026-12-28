"""Seam 1: Mục tiêu on the page Hũ and /muctieu (F6.5, ticket #53, spec #48).

The clock starts at 10:00 on Saturday 19/12/2026 with 20 triệu of Lương, from which the jars
start: 2 triệu is Chưa chuyển for Tiết kiệm dài hạn. ``goals`` checks each time that the page and
/muctieu agree, and that the goals plus Chưa gán equal the jar.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from support import Harness, make_harness, old_database
from test_jars import AMOUNT, JARS, adds_up, left, number, read, salary, say, start, text_of
from test_payday import payday, shown, web_answer, web_form

from financial_advisor import db as storage

GOALS = "/jars/goals"
LONG_TERM = "Tiết kiệm dài hạn"
FREE = "Chưa gán"


def add(h: Harness, name: str, target: str, due: str = "") -> Any:
    return h.web_post(f"{GOALS}/new", {"name": name, "target": target, "due": due})


def added(h: Harness, name: str, target: str, due: str = "") -> str:
    """Add a goal; the address of its page."""
    assert add(h, name, target, due).status_code == 303
    return page_of(h, name)


def page_of(h: Harness, name: str) -> str:
    found = re.search(
        rf'href="({GOALS}/\d+)[^"]*"[^>]*>(?:\s*<[^>]+>)*\s*{name}<', h.page(JARS).text
    )
    assert found, name
    return found.group(1)


def goals(h: Harness) -> dict[str, int]:
    """What each goal holds, and Chưa gán."""
    page = read(h)
    section = page.split("Mục tiêu trong hũ", 1)[1]
    rows = dict(re.findall(rf"(\S+) {AMOUNT} / [\d.]+đ", section))
    held = {name: number(amount) for name, amount in rows.items()}
    unassigned = re.search(rf"{FREE} {AMOUNT}", section)
    assert unassigned, section
    held[FREE] = number(unassigned.group(1))
    assert sum(held.values()) == left(h)[LONG_TERM], page
    telegram = say(h, "/muctieu").text
    lines = {**dict(re.findall(rf"• (\S+): {AMOUNT} / ", telegram))}
    found = re.search(rf"{FREE}: {AMOUNT}", telegram)
    assert (
        found and {n: number(a) for n, a in lines.items()} | {FREE: number(found.group(1))} == held
    ), telegram
    return held


def move(h: Harness, source: str, to: str, amount: str, form: dict[str, str] | None = None) -> Any:
    """Submit the form that moves money, by the names it shows."""
    page = h.page(f"{GOALS}/move").text
    picks = {n: v for v, n in re.findall(r'<option value="(\d+)"[^>]*>(\w+)', page)}
    picks[FREE] = "0"
    version = re.search(r'name="version" value="([^"]*)"', page)
    assert version
    fields = form or {"version": version.group(1)}
    return h.web_post(
        f"{GOALS}/move", {"from": picks[source], "to": picks[to], "amount": amount, **fields}
    )


@pytest.fixture
def started(h: Harness) -> Harness:
    salary(h)
    h.web_login()
    assert start(h).status_code == 303
    h.clock.advance(minutes=1)
    return h


# --- adding, editing, ending ----------------------------------------------------------------------


def test_a_new_goal_starts_empty_and_a_confirmation_fills_it(started: Harness) -> None:
    h = started
    response = add(h, "Laptop", "12tr", "2027-06-19")
    assert response.status_code == 303 and response.headers["location"] == JARS
    page = read(h)
    assert "Đã thêm mục tiêu Laptop" in page and "19/06/2027" in page
    assert "Cần 2.000.000đ mỗi tháng" in page
    assert goals(h) == {"Laptop": 0, FREE: 0}

    web_answer(h, "done")
    assert goals(h) == {"Laptop": 2_000_000, FREE: 0}
    assert "Đang kịp ngày cần" in read(h) and "Đang kịp ngày cần" in say(h, "/muctieu").text
    adds_up(h)


def test_a_goal_is_edited_and_ended(started: Harness) -> None:
    h = started
    url = added(h, "Laptop", "12tr", "2027-06-19")
    web_answer(h, "done")
    page = h.page(url)
    assert 'value="12.000.000"' in page.text and 'value="2027-06-19"' in page.text
    form = {"name": "Macbook", "target": "12.000.000", "due": "", "action": "save"}
    assert h.web_post(url, form).status_code == 303
    assert goals(h) == {"Macbook": 2_000_000, FREE: 0}
    assert "Đang kịp" not in read(h) and "19/06/2027" not in read(h)

    response = h.web_post(url, {"action": "end"})
    assert response.status_code == 303
    assert "Đã kết thúc mục tiêu Macbook. 2.000.000đ về Chưa gán" in read(h)
    assert goals(h) == {FREE: 2_000_000}
    assert h.web_post(url, {"action": "end"}).status_code == 303  # a second tap
    assert h.web_post(url, form).status_code == 404 and h.page(url).status_code == 404
    assert goals(h) == {FREE: 2_000_000}
    assert add(h, "Macbook", "12tr").status_code == 303  # the name is free again


def test_at_most_five_at_once(started: Harness) -> None:
    h = started
    urls = [added(h, f"Goal{n}", "1tr") for n in range(1, 6)]
    assert "Thêm mục tiêu" not in read(h)
    refused = add(h, "Goal6", "1tr")
    assert refused.status_code == 400 and "Tối đa 5 mục tiêu" in text_of(refused.text)
    h.web_post(urls[0], {"action": "end"})
    assert add(h, "Goal6", "1tr").status_code == 303


@pytest.mark.parametrize(
    ("name", "target", "due", "why"),
    [
        ("", "1tr", "", "Tên cần từ 1 đến 40 ký tự"),
        ("x" * 41, "1tr", "", "Tên cần từ 1 đến 40 ký tự"),
        ("LAPTOP", "1tr", "", "Đã có mục tiêu Laptop"),  # also a form sent twice
        ("chua gan", "1tr", "", "Chọn tên khác"),
        ("Xe", "nhiều", "", "chưa đọc được số tiền"),
        ("Xe", "0", "", "chưa đọc được số tiền"),
        ("Xe", "1tr", "2026-12-18", "từ hôm nay trở đi"),
        ("Xe", "1tr", "mai", "Chọn một ngày"),
    ],
)
def test_what_the_form_refuses(
    started: Harness, name: str, target: str, due: str, why: str
) -> None:
    h = started
    added(h, "Laptop", "12tr")
    response = add(h, name, target, due)
    assert response.status_code == 400 and why in text_of(response.text)
    assert goals(h) == {"Laptop": 0, FREE: 0}


def test_a_goal_whose_date_has_passed_can_still_be_renamed(started: Harness) -> None:
    h = started
    url = added(h, "Laptop", "12tr", "2026-12-25")
    h.clock.advance(days=10)
    assert "Đã quá ngày cần" in read(h)
    form = {"name": "Macbook", "target": "12tr", "due": "2026-12-25"}
    assert h.web_post(url, form).status_code == 303
    assert h.web_post(url, {**form, "due": "2026-12-26"}).status_code == 400


def test_names_are_shown_as_typed(started: Harness) -> None:
    h = started
    add(h, "<b>Xe</b> & máy", "1tr")
    assert "<b>Xe</b>" not in h.page(JARS).text
    assert "<b>Xe</b> & máy" in read(h) and "<b>Xe</b> & máy" in say(h, "/muctieu").text


def test_only_with_a_session_and_its_token(started: Harness) -> None:
    h = started
    url = added(h, "Laptop", "12tr")
    for path in (f"{GOALS}/new", f"{GOALS}/move", url):
        assert h.web_post(path, {"action": "end"}, csrf="wrong").status_code == 403
    h.client.cookies.clear()
    for path in (f"{GOALS}/new", f"{GOALS}/move", url):
        assert h.page(path).status_code == 401
        assert h.client.post(path, data={}).status_code == 401


# --- sharing ------------------------------------------------------------------------------------


def test_what_came_before_the_first_goal_is_chua_gan(h: Harness) -> None:
    salary(h)
    h.web_login()
    start(h, long_term="5tr")
    web_answer(h, "done")
    added(h, "Laptop", "12tr")
    assert goals(h) == {"Laptop": 0, FREE: 7_000_000}


def test_dated_goals_first_then_the_others_equally(started: Harness) -> None:
    h = started
    added(h, "Xe", "3tr")
    added(h, "Tet", "300k", "2027-01-20")  # all of it now
    added(h, "Laptop", "3tr", "2027-06-19")  # 500k a month
    added(h, "Sach", "200k")
    message = payday(h, 10_000_000, days=6)  # 25/12: 2tr + 1tr to share
    h.tap(message, "Đã chuyển")
    assert goals(h) == {
        "Tet": 300_000,
        "Laptop": 500_000,
        "Sach": 200_000,
        "Xe": 2_000_000,
        FREE: 0,
    }
    note = shown(h, message).text
    assert "Vào mục tiêu: Xe 2.000.000đ, Tet 300.000đ, Laptop 500.000đ, Sach 200.000đ." in note
    assert "Tet: Đã đủ tiền." in note and "Sach: Đã đủ tiền." in note
    assert "Laptop:" not in note

    message = payday(h, 40_000_000)  # 4tr: 500k, then 1tr is all that Xe misses
    h.tap(message, "Đã chuyển")
    assert goals(h) == {
        "Tet": 300_000,
        "Laptop": 1_000_000,
        "Sach": 200_000,
        "Xe": 3_000_000,
        FREE: 2_500_000,
    }
    assert "Chưa gán 2.500.000đ." in shown(h, message).text
    assert "Tet:" not in shown(h, message).text  # said once
    adds_up(h)


def test_so_khac_shares_what_was_moved_and_bo_qua_nothing(started: Harness) -> None:
    h = started
    added(h, "Laptop", "12tr")
    web_answer(h, "other", "1tr")  # half of it for each saving jar
    assert goals(h) == {"Laptop": 500_000, FREE: 0}
    h.tap(payday(h), "Bỏ qua lần này")
    assert goals(h) == {"Laptop": 500_000, FREE: 0}


def test_an_answer_sent_twice_shares_once(started: Harness) -> None:
    h = started
    added(h, "Laptop", "12tr")
    form = web_form(h)
    web_answer(h, "done", form=form)
    web_answer(h, "done", form=form)
    assert goals(h) == {"Laptop": 2_000_000, FREE: 0}


def test_an_investment_placed_there_is_shared_and_its_correction_is_not(started: Harness) -> None:
    h = started
    added(h, "Laptop", "12tr")
    sent = invest_book(h, 1_500_000)
    h.app.run_investments()
    question = h.messenger.last()
    assert "Khoản này để dành cho hũ nào?" in question.text
    h.tap(question, LONG_TERM)
    assert goals(h) == {"Laptop": 1_500_000, FREE: 0}
    assert "Vào mục tiêu: Laptop 1.500.000đ." in shown(h, question).text

    h.tap(sent, "Đổi danh mục")  # it was not an investment after all
    h.tap(sent, "Ăn uống")
    assert goals(h) == {"Laptop": 1_500_000, FREE: -1_500_000}
    assert f"{FREE} −1.500.000đ" in read(h)
    adds_up(h)

    second = invest_book(h, 500_000, "GUI TIEN GUI KY HAN")
    h.app.run_investments()
    h.tap(h.messenger.last(), "Tự do tài chính")  # the other jar: nothing for the goals
    assert second and goals(h) == {"Laptop": 1_500_000, FREE: -1_500_000}


def invest_book(h: Harness, amount: int, memo: str = "GUI TIET KIEM ONLINE") -> Any:
    h.classifier.answer = "Đầu tư/Tiết kiệm"
    return h.bank(content=memo, transferAmount=amount)


def test_an_investment_corrected_and_placed_again_is_shared_once(started: Harness) -> None:
    h = started
    added(h, "Laptop", "12tr")
    sent = invest_book(h, 1_500_000)
    h.app.run_investments()
    h.tap(h.messenger.last(), LONG_TERM)
    h.tap(sent, "Đổi danh mục")
    h.tap(sent, "Ăn uống")
    h.tap(sent, "Đổi danh mục")
    h.tap(sent, "Đầu tư/Tiết kiệm")
    h.app.run_investments()
    question = h.messenger.last()
    h.tap(question, LONG_TERM)
    assert goals(h) == {"Laptop": 1_500_000, FREE: 0}
    assert "Vào mục tiêu" not in shown(h, question).text


def test_the_same_when_the_bank_copy_took_over_from_a_typed_entry(started: Harness) -> None:
    h = started
    added(h, "Laptop", "12tr")
    h.classifier.answer = "Đầu tư/Tiết kiệm"
    typed = say(h, "gui tiet kiem 1tr5")
    h.app.run_investments()
    h.tap(h.messenger.last(), LONG_TERM)
    copy = invest_book(h, 1_500_000)
    h.tap(typed, "Xoá")
    assert goals(h) == {"Laptop": 1_500_000, FREE: 0}
    for category in ("Ăn uống", "Đầu tư/Tiết kiệm"):
        h.tap(copy, "Đổi danh mục")
        h.tap(copy, category)
    h.app.run_investments()
    h.tap(h.messenger.last(), LONG_TERM)
    assert goals(h) == {"Laptop": 1_500_000, FREE: 0}


# --- moving money ---------------------------------------------------------------------------------


def test_moving_between_goals_and_chua_gan(h: Harness) -> None:
    salary(h)
    h.web_login()
    start(h, long_term="5tr")
    added(h, "Laptop", "12tr")
    added(h, "Xe", "9tr")
    assert move(h, FREE, "Laptop", "3tr").status_code == 303
    assert "Đã chuyển 3.000.000đ từ Chưa gán sang Laptop" in read(h)
    assert move(h, "Laptop", "Xe", "1tr").status_code == 303
    assert move(h, "Xe", FREE, "400k").status_code == 303
    assert goals(h) == {"Laptop": 2_000_000, "Xe": 600_000, FREE: 2_400_000}
    adds_up(h, opening=5_000_000)


@pytest.mark.parametrize(
    ("source", "to", "amount", "why"),
    [
        ("Laptop", "Xe", "3.000.001", "Laptop chỉ có 3.000.000đ"),
        (FREE, "Xe", "2.000.001", "Chưa gán chỉ có 2.000.000đ"),
        ("Laptop", "Laptop", "1tr", "Chọn nơi nhận khác"),
        ("Laptop", "Xe", "0", "lớn hơn 0"),
        ("Laptop", "Xe", "hết", "chưa đọc được số tiền"),
    ],
)
def test_what_cannot_be_moved(h: Harness, source: str, to: str, amount: str, why: str) -> None:
    salary(h)
    h.web_login()
    start(h, long_term="5tr")
    added(h, "Laptop", "12tr")
    added(h, "Xe", "9tr")
    move(h, FREE, "Laptop", "3tr")
    response = move(h, source, to, amount)
    assert response.status_code == 400 and why in text_of(response.text)
    assert goals(h) == {"Laptop": 3_000_000, "Xe": 0, FREE: 2_000_000}


def test_a_move_sent_twice_moves_once(h: Harness) -> None:
    salary(h)
    h.web_login()
    start(h, long_term="5tr")
    added(h, "Laptop", "12tr")
    page = h.page(f"{GOALS}/move").text
    found = re.search(r'name="version" value="([^"]*)"', page)
    assert found
    form = {"version": found.group(1)}
    assert move(h, FREE, "Laptop", "1tr", form).status_code == 303
    again = move(h, FREE, "Laptop", "1tr", form)
    assert again.status_code == 303 and "vừa thay đổi" in read(h)
    assert goals(h) == {"Laptop": 1_000_000, FREE: 4_000_000}


# --- in time or not -------------------------------------------------------------------------------


def test_a_goal_that_will_be_late_says_when(started: Harness) -> None:
    h = started
    added(h, "Laptop", "24tr", "2027-06-19")  # 4tr a month, and 2tr comes in
    message = payday(h, 20_000, days=6)
    h.tap(message, "Đã chuyển")
    # 25/12: 2.002.000đ came in; 21.998.000đ is 11 more months
    late = "Sẽ không kịp ngày cần: với mức hiện tại, dự kiến đủ vào tháng 11/2027."
    assert f"Laptop: {late}" in shown(h, message).text
    assert late in read(h) and late in say(h, "/muctieu").text


def test_a_changed_goal_is_not_called_late_before_money_comes_again(started: Harness) -> None:
    h = started
    url = added(h, "Laptop", "6tr", "2027-06-19")
    web_answer(h, "done")  # it needed 1tr of the 2tr
    form = {"name": "Laptop", "target": "11tr", "due": "2027-06-19"}
    h.web_post(url, form)
    assert "Sẽ không kịp" not in read(h) and "Cần 1.833.334đ mỗi tháng" in read(h)
    h.tap(payday(h), "Đã chuyển")
    assert "Đang kịp ngày cần" in read(h)
    h.web_post(url, {**form, "name": "Macbook"})  # a new name changes nothing else
    assert "Đang kịp ngày cần" in read(h)


def test_a_goal_with_enough_gets_no_more(started: Harness) -> None:
    h = started
    added(h, "Laptop", "1tr", "2027-06-19")
    move_all = web_answer(h, "done")  # 166.667đ this month, the rest is Chưa gán
    assert "Đã ghi để dành" in move_all
    assert goals(h) == {"Laptop": 166_667, FREE: 1_833_333}
    move(h, FREE, "Laptop", "833.333")
    assert "Đã đủ tiền" in read(h) and "Đã đủ tiền" in say(h, "/muctieu").text
    h.tap(payday(h), "Đã chuyển")
    assert goals(h) == {"Laptop": 1_000_000, FREE: 3_000_000}


# --- Quỹ khẩn cấp ---------------------------------------------------------------------------------


def spend(h: Harness, amount: int, day: str, category: str) -> None:
    h.classifier.answer = category
    h.bank(content=f"CUA HANG {category}", transferAmount=amount, transactionDate=f"{day} 10:00:00")


def test_the_emergency_fund_is_three_months_of_thiet_yeu(started: Harness) -> None:
    h = started
    assert "Quỹ khẩn cấp: chưa đề xuất được số tiền vì chưa có tháng nào đủ dữ liệu" in read(h)
    spend(h, 900_000, "2026-09-01", "Ăn uống")  # September is not known to be complete
    spend(h, 4_000_001, "2026-10-05", "Ăn uống")
    spend(h, 2_000_001, "2026-11-05", "Di chuyển")
    spend(h, 5_000_000, "2026-11-06", "Mua sắm")  # Hưởng thụ
    spend(h, 7_000_000, "2026-12-05", "Ăn uống")  # nor is December

    page = read(h)
    assert "Quỹ khẩn cấp: đề xuất 9.000.003đ" in page  # 6.000.002 / 2 = 3.000.001, times 3
    assert "trung bình 3.000.001đ mỗi tháng, tính từ 2 tháng đủ dữ liệu: 10/2026, 11/2026" in page
    form = h.page(f"{GOALS}/new", emergency="1").text
    assert 'value="Quỹ khẩn cấp"' in form and 'value="9.000.003"' in form

    assert add(h, "Quỹ khẩn cấp", "9.000.003").status_code == 303
    assert "đề xuất 9.000.003đ" not in read(h)


def test_a_typed_entry_does_not_make_a_month_complete(started: Harness) -> None:
    h = started
    h.classifier.answer = "Ăn uống"
    say(h, "1/10 pho 45k")
    assert "chưa có tháng nào đủ dữ liệu" in read(h)


# --- Telegram, before the start, wiping and upgrading ----------------------------------------


def test_muctieu_opens_the_page_and_is_in_the_help(started: Harness) -> None:
    h = started
    message = say(h, "/muctieu")
    assert "Bạn chưa có mục tiêu nào" in message.text
    ((button,),) = message.keyboard or []
    assert button.url and button.url.endswith("&to=%2Fjars")
    assert "không phải tiền thật ở ngân hàng" in message.text
    assert "số dư" not in message.text.lower()
    assert "/muctieu" in say(h, "/start").text and "/muctieu" in say(h, "/help").text


def test_before_the_jars_start_there_are_no_goals(h: Harness) -> None:
    assert "Chưa có khoản nào được ghi là Lương" in say(h, "/muctieu").text
    h.web_login()
    assert "Mục tiêu" not in read(h)
    assert h.page(f"{GOALS}/new").url.path == JARS and h.page(f"{GOALS}/move").url.path == JARS
    assert add(h, "Laptop", "12tr").status_code == 400


def test_a_wipe_forgets_the_goals(started: Harness) -> None:
    h = started
    added(h, "Laptop", "12tr")
    web_answer(h, "done")
    say(h, "/xoadulieu")
    say(h, "XOÁ")
    h.clock.advance(hours=1)
    salary(h)
    h.web_login()
    start(h)
    assert goals(h) == {FREE: 0}


def test_the_live_schema_upgrades(tmp_path: Path) -> None:
    """Jars started, and money already confirmed, on schema 10."""
    old_database(tmp_path / "app.db")
    db = storage.Database(tmp_path / "app.db")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:10])
        db.migrate()
    at = "2026-12-19T02:00:00+00:00"
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO transactions (user_id, linked_account_id, source, direction, amount_vnd,
                   content, occurred_at, kind, notified, created_at)
               VALUES (1, 1, 'sepay', 'in', 20000000, 'LUONG', ?, 'salary', 1, ?)""",
            (at, at),
        )
        conn.execute("INSERT INTO jar_starts VALUES (1, ?, 1000000, 0, ?)", (at, at))
        conn.execute("INSERT INTO jar_answers VALUES (1, 1, ?, 2000000, 2000000, 4000000)", (at,))

    h = make_harness(tmp_path)
    h.web_login()
    assert goals(h) == {FREE: 3_000_000}
    added(h, "Laptop", "12tr")
    move(h, FREE, "Laptop", "3tr")
    assert goals(h) == {"Laptop": 3_000_000, FREE: 0}
