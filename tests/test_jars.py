"""Seam 1: Hũ with balances, on the web and /hu (F6.1, ticket #49, spec #48).

The clock starts at 10:00 on Saturday 19/12/2026. ``adds_up`` checks the rule that must always
hold, from the CSV: jars plus Chưa chuyển = opening amounts + Thu nhập - Chi tiêu.
"""

import html as entities
import re
from pathlib import Path
from typing import Any

import pytest
from support import Harness, Sent, labels, make_harness, old_database

from financial_advisor import db as storage

JARS = "/jars"
NAMES = (
    "Thiết yếu",
    "Tiết kiệm dài hạn",
    "Tự do tài chính",
    "Giáo dục",
    "Hưởng thụ",
    "Cho đi",
)
AMOUNT = r"(−?[\d.]+)đ"
STARTED = "Đã bắt đầu chia tiền vào 6 hũ."
EMPTY = dict.fromkeys(NAMES, 0)


def say(h: Harness, text: str) -> Sent:
    before = len(h.messenger.sent)
    assert h.say(text).status_code == 200
    (sent,) = h.messenger.sent[before:]
    return sent


def text_of(html: str) -> str:
    html = re.sub(r"<style>.*?</style>", " ", html, flags=re.S)
    return entities.unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def read(h: Harness, path: str = JARS, **params: str) -> str:
    response = h.page(path, **params)
    assert response.status_code == 200, response.text[:300]
    return text_of(response.text)


def number(text: str) -> int:
    return int(text.replace(".", "").replace("−", "-"))


def left(h: Harness) -> dict[str, int]:
    """The six jars as the page shows them, checked against /hu and the CSV."""
    page = read(h)
    found = {name: re.search(f"{name} {AMOUNT}", page) for name in NAMES}
    jars = {name: number(m.group(1)) for name, m in found.items() if m}
    assert set(jars) == set(NAMES), page
    telegram = say(h, "/hu").text
    for name, amount in jars.items():
        shown = re.search(f"• {name}: {AMOUNT}", telegram)
        assert shown and number(shown.group(1)) == amount, telegram
    return jars


def waiting(h: Harness) -> dict[str, int]:
    """Chưa chuyển per saving jar, as on the page."""
    page = read(h)
    result = {}
    for name in ("Tiết kiệm dài hạn", "Tự do tài chính"):
        m = re.search(f"{name} {AMOUNT} Chưa chuyển {AMOUNT}", page)
        result[name] = number(m.group(2)) if m else 0
    return result


def adds_up(h: Harness, *, opening: int = 0, before: int = 0) -> None:
    """``before``: the part of the CSV's total that happened before the start."""
    total = 0
    for row in h.export_rows():
        amount = abs(number(row["Số tiền (VND)"]))
        investing = "Đầu tư/Tiết kiệm" in (row["Danh mục"], row["Danh mục hoàn tiền"])
        if row["Loại"] in ("Thu nhập", "Lương") or (row["Loại"] == "Hoàn tiền" and not investing):
            total += amount
        elif row["Loại"] == "Chi tiêu" and not investing:
            total -= amount
    assert sum(left(h).values()) + sum(waiting(h).values()) == opening + total - before


def salary(h: Harness, amount: int = 20_000_000) -> Sent:
    message = h.bank(transferType="in", transferAmount=amount, content="CTY ABC TRA LUONG")
    if "Đúng, là lương" in labels(message):  # the first time; then a rule knows it
        h.tap(message, "Đúng, là lương")
    return message


def start(h: Harness, long_term: str = "", freedom: str = "") -> Any:
    """Submit the start form as the page offers it."""
    page = h.page(JARS).text
    offered = re.search(r'name="salary" value="(\d+)"', page)
    assert offered, text_of(page)
    data = {"salary": offered.group(1), "long_term": long_term, "freedom": freedom}
    return h.web_post(JARS, data)


@pytest.fixture
def started(h: Harness) -> Harness:
    """20 triệu of Lương just arrived, and the jars start from it."""
    salary(h)
    h.web_login()
    assert start(h).status_code == 303
    return h


# --- starting ---------------------------------------------------------------------------------


def test_without_a_salary_the_page_says_how_to_mark_one(h: Harness) -> None:
    h.web_login()
    page = read(h)
    assert "Chưa có khoản nào được ghi là Lương" in page
    assert "Bắt đầu" not in page
    assert "Chưa có khoản nào được ghi là Lương" in say(h, "/hu").text


def test_starting_splits_the_latest_salary(h: Harness) -> None:
    salary(h, 15_000_000)
    h.clock.advance(days=30)
    salary(h, 20_000_000)
    h.web_login()
    offer = read(h)
    assert "20.000.000đ" in offer and "18/01/2026" not in offer and "18/01/2027" in offer
    assert "bấm Bắt đầu" in say(h, "/hu").text

    response = start(h, "5tr", "1tr")

    assert response.status_code == 303 and response.headers["location"] == JARS
    assert STARTED in read(h)
    assert left(h) == {
        "Thiết yếu": 11_000_000,
        "Tiết kiệm dài hạn": 5_000_000,
        "Tự do tài chính": 1_000_000,
        "Giáo dục": 2_000_000,
        "Hưởng thụ": 2_000_000,
        "Cho đi": 1_000_000,
    }
    assert waiting(h) == {"Tiết kiệm dài hạn": 2_000_000, "Tự do tài chính": 2_000_000}
    adds_up(h, opening=6_000_000, before=15_000_000)


@pytest.mark.parametrize("typed", ["abc", "-5tr", "9999999999999tr"])
def test_an_unreadable_opening_amount_changes_nothing(h: Harness, typed: str) -> None:
    salary(h)
    h.web_login()
    response = start(h, "5tr", typed)
    assert response.status_code == 400
    assert "Mình chưa đọc được số tiền" in text_of(response.text)
    assert 'value="5tr"' in response.text  # what was typed stays
    assert "Bắt đầu" in read(h)


def test_starting_twice_keeps_the_first(started: Harness) -> None:
    h = started
    again = {"salary": "1", "long_term": "9tr", "freedom": ""}
    assert h.web_post(JARS, again).status_code == 303
    assert STARTED not in read(h)
    assert left(h)["Tiết kiệm dài hạn"] == 0


def test_a_salary_that_changed_meanwhile_is_offered_again(h: Harness) -> None:
    old = salary(h)
    h.web_login()
    h.tap(old, "Chuyển nội bộ")
    response = h.web_post(JARS, {"salary": "1", "long_term": "", "freedom": ""})
    assert response.status_code == 303
    page = read(h)
    assert "vừa thay đổi" in page and "Chưa có khoản nào được ghi là Lương" in page


def test_the_page_needs_a_session_and_the_form_its_token(h: Harness) -> None:
    assert h.page(JARS).status_code == 401
    salary(h)
    h.web_login()
    data = {"salary": "1", "long_term": "", "freedom": ""}
    assert h.web_post(JARS, data, csrf="wrong").status_code == 403
    assert "Bắt đầu" in read(h)


# --- splitting and spending ---------------------------------------------------------------------


def test_each_starter_spends_from_its_jar(started: Harness) -> None:
    h = started
    for category, amount in (("Ăn uống", 100_000), ("Khác", 50_000), ("Cà phê", 45_000)):
        h.classifier.answer = category
        h.bank(content=f"QUAN {category}", transferAmount=amount)
    for text in ("đổ xăng 80k", "học phí 300k", "quà cưới 500k"):
        say(h, text)
    page = read(h)

    assert left(h) == {
        "Thiết yếu": 11_000_000 - 100_000 - 50_000 - 80_000,
        "Tiết kiệm dài hạn": 0,
        "Tự do tài chính": 0,
        "Giáo dục": 1_700_000,
        "Hưởng thụ": 1_955_000,
        "Cho đi": 500_000,
    }, page
    assert "Cà phê, Mua sắm, Giải trí" in page
    adds_up(h)


def test_other_income_is_split_and_an_internal_transfer_is_not(started: Harness) -> None:
    h = started
    extra = h.bank(transferType="in", transferAmount=1_000_000, content="BAN DO CU")
    h.tap(extra, "Đổi danh mục")
    h.tap(extra, "Thu nhập")
    assert left(h)["Hưởng thụ"] == 2_100_000
    adds_up(h)

    h.tap(extra, "Chuyển nội bộ")
    assert left(h)["Hưởng thụ"] == 2_000_000
    adds_up(h)


def test_a_refund_returns_to_the_jar_of_its_category(started: Harness) -> None:
    h = started
    h.classifier.answer = "Mua sắm"
    h.bank(content="SHOP", transferAmount=500_000)
    back = h.bank(transferType="in", transferAmount=200_000, content="SHOP HOAN")
    h.tap(back, "Hoàn tiền")
    h.tap(back, "Mua sắm")
    assert left(h)["Hưởng thụ"] == 1_700_000
    adds_up(h)


def test_corrections_and_xoa_move_the_money(started: Harness) -> None:
    h = started
    entry = say(h, "cafe 45k")
    assert left(h)["Hưởng thụ"] == 1_955_000
    h.tap(entry, "Đổi danh mục")
    h.tap(entry, "Giáo dục")
    jars = left(h)
    assert (jars["Hưởng thụ"], jars["Giáo dục"]) == (2_000_000, 1_955_000)
    adds_up(h)
    h.tap(entry, "Xoá")
    assert left(h)["Giáo dục"] == 2_000_000
    adds_up(h)


def test_nothing_before_the_start_counts(h: Harness) -> None:
    say(h, "cafe 45k")
    h.clock.advance(hours=1)
    salary(h)
    h.web_login()
    start(h)
    say(h, "hôm qua cafe 100k")
    assert left(h)["Hưởng thụ"] == 2_000_000
    adds_up(h, before=-145_000)


def test_what_is_left_carries_over_and_can_go_below_zero(started: Harness) -> None:
    h = started
    say(h, "cafe 2tr5")
    assert left(h)["Hưởng thụ"] == -500_000
    assert "−500.000đ" in read(h)

    h.clock.advance(days=20)  # 08/01/2027: a new budget month
    assert left(h)["Hưởng thụ"] == -500_000
    salary(h)
    assert left(h)["Hưởng thụ"] == 1_500_000
    adds_up(h)


def test_correcting_the_starting_salary_keeps_the_start(started: Harness) -> None:
    h = started
    say(h, "cafe 45k")
    h.web_post("/tx/1", {"action": "internal_transfer", "back": JARS})
    assert left(h) == EMPTY | {"Hưởng thụ": -45_000}
    assert waiting(h) == {"Tiết kiệm dài hạn": 0, "Tự do tài chính": 0}
    adds_up(h)


# --- Đầu tư/Tiết kiệm ---------------------------------------------------------------------------


def test_an_investment_is_put_in_not_spent(started: Harness) -> None:
    h = started
    h.classifier.answer = "Đầu tư/Tiết kiệm"
    h.bank(content="NAP TIEN TCBS", transferAmount=1_500_000)
    jars = left(h)
    assert (jars["Tự do tài chính"], jars["Thiết yếu"]) == (1_500_000, 11_000_000)
    assert waiting(h)["Tự do tài chính"] == 500_000
    adds_up(h)

    h.bank(content="NAP TIEN TCBS", transferAmount=700_000)  # 200.000đ over its share
    jars = left(h)
    assert (jars["Tự do tài chính"], jars["Thiết yếu"]) == (2_200_000, 10_800_000)
    assert waiting(h)["Tự do tài chính"] == 0
    adds_up(h)


def test_a_returned_investment_leaves_the_jars_as_before(started: Harness) -> None:
    h = started
    before = left(h), waiting(h)
    h.classifier.answer = "Đầu tư/Tiết kiệm"
    h.bank(content="NAP TIEN TCBS", transferAmount=5_000_000)
    back = h.bank(transferType="in", transferAmount=5_000_000, content="TCBS HOAN")
    h.tap(back, "Hoàn tiền")
    h.tap(back, "Đầu tư/Tiết kiệm")
    assert (left(h), waiting(h)) == before
    adds_up(h)


# --- Danh mục -----------------------------------------------------------------------------------


def test_renamed_hidden_and_new_categories(started: Harness) -> None:
    h = started
    say(h, "cafe 45k")
    form = {"action": "save", "name": "Đồ uống", "icon": "", "back": JARS}
    h.web_post("/settings/categories/2", form)
    assert "Đồ uống, Mua sắm, Giải trí" in read(h)
    h.web_post("/settings/categories/2", {"action": "hide", "back": JARS})
    read(h)  # shows the confirmation, which names it, once
    page = read(h)
    assert "Đồ uống" not in page
    assert left(h)["Hưởng thụ"] == 1_955_000

    h.web_post("/settings/categories/new", {"name": "Du lịch", "icon": "", "back": JARS})
    entry = say(h, "khách sạn 1tr")
    h.tap(entry, "Đổi danh mục")
    h.tap(entry, "Du lịch")
    assert left(h)["Thiết yếu"] == 10_000_000
    adds_up(h)


# --- where it shows -------------------------------------------------------------------------------


def test_hu_opens_the_page_on_the_web(started: Harness) -> None:
    h = started
    message = say(h, "/hu")
    assert "19/12/2026" in message.text
    assert "Chưa chuyển: 4.000.000đ" in message.text
    assert "Tổng chưa chuyển: 4.000.000đ" in read(h)
    ((button,),) = message.keyboard or []
    assert button.url
    h.client.cookies.clear()

    path = button.url.removeprefix("https://testserver")
    login = h.client.get(path)
    fields = dict(re.findall(r'name="(\w+)" value="([^"]*)"', login.text))
    response = h.client.post("/login", data=fields, follow_redirects=False)

    assert response.headers["location"] == JARS
    assert "Hưởng thụ" in read(h)


def test_the_login_link_only_leads_to_this_app(h: Harness) -> None:
    token = h.web_link().split("t=", 1)[1]
    data = {"t": token, "to": "https://evil.example"}
    response = h.client.post("/login", data=data, follow_redirects=False)
    assert response.headers["location"] == "/"


def test_the_page_is_linked_and_never_speaks_of_a_bank_balance(started: Harness) -> None:
    h = started
    for tab in ("home", "settings"):
        assert f'href="{JARS}' in h.page("/", tab=tab).text
    for text in (read(h), say(h, "/hu").text):
        assert "số dư" not in text.lower()
        assert "không phải tiền thật ở ngân hàng" in text
    assert "/hu" in say(h, "/start").text and "/hu" in say(h, "/help").text


def test_the_other_figures_do_not_change(h: Harness) -> None:
    say(h, "/ngansach ca phe 500k")
    say(h, "cafe 45k")
    salary(h)
    h.web_login()
    figures = [say(h, "/chi").text, say(h, "/ngansach").text, read(h, "/")]
    start(h)
    read(h)
    assert [say(h, "/chi").text, say(h, "/ngansach").text, read(h, "/")] == figures


# --- /xoadulieu and the upgrade ----------------------------------------------------------


def test_a_wipe_forgets_the_start(started: Harness) -> None:
    h = started
    assert "hũ" in say(h, "/xoadulieu").text
    say(h, "XOÁ")
    assert "Chưa có khoản nào được ghi là Lương" in say(h, "/hu").text

    h.clock.advance(hours=1)
    h.web_login()
    salary(h, 10_000_000)
    assert "Bắt đầu" in read(h)
    start(h)
    assert left(h)["Thiết yếu"] == 5_500_000


def test_the_live_schema_upgrades(tmp_path: Path) -> None:
    old_database(tmp_path / "app.db")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(storage, "MIGRATIONS", storage.MIGRATIONS[:7])
        storage.Database(tmp_path / "app.db").migrate()

    h = make_harness(tmp_path)

    assert len(h.export_rows()) == 2
    h.web_login()
    salary(h)
    start(h)
    assert left(h)["Hưởng thụ"] == 2_000_000
