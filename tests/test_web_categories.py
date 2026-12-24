"""Seam 1: the web app, slice S4 (F11, spec #33): Danh mục added, renamed and hidden on the web.

The clock starts at 10:00 on Saturday 19/12/2026.
"""

import html as entities
import re
import threading
from pathlib import Path
from typing import Any

import pytest
from support import ACCOUNT, OWNER_ID, Harness, Sent, labels, make_harness

from financial_advisor import db as storage
from financial_advisor.domain.categorise import STARTER_CATEGORIES
from financial_advisor.ports import ClassificationRequest

PAGE = "/settings/categories"
STARTERS = list(STARTER_CATEGORIES)


def say(h: Harness, text: str) -> list[Sent]:
    before = len(h.messenger.sent)
    assert h.say(text).status_code == 200
    return h.messenger.sent[before:]


def press(h: Harness, data: str, message_id: int = 1) -> None:
    """Tap a button carrying exactly this data (as an old message still may)."""
    callback = {
        "id": "cb",
        "from": {"id": OWNER_ID, "is_bot": False, "first_name": "Son"},
        "message": {"message_id": message_id, "chat": {"id": OWNER_ID, "type": "private"}},
        "data": data,
    }
    assert h._post_update({"callback_query": callback}).status_code == 200


def text_of(html: str) -> str:
    html = re.sub(r"<style>.*?</style>", " ", html, flags=re.S)
    return entities.unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def read(h: Harness, url: str) -> str:
    response = h.client.get(entities.unescape(url))
    assert response.status_code == 200, response.text[:300]
    return text_of(response.text)


def picker(h: Harness) -> list[str]:
    """The names /ngansach offers as buttons: what can be chosen now."""
    return labels(say(h, "/ngansach")[0])


# --- the release itself: migration, start-up and buttons on old messages ------------------------


def old_database(path: Path) -> None:
    """The live database as the release before S4 leaves it (schema 5)."""
    db = storage.Database(path)
    with db.connect() as conn:
        conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
        for version, sql in enumerate(storage.MIGRATIONS[:5], start=1):
            conn.executescript(sql)
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
        conn.execute("INSERT INTO users (id, telegram_id) VALUES (1, ?)", (OWNER_ID,))
        conn.execute(
            "INSERT INTO linked_accounts (id, user_id, bank, account_number, label)"
            " VALUES (1, 1, 'TPBank', ?, 'TPBank cá nhân')",
            (ACCOUNT,),
        )
        for position, name in enumerate(STARTERS):
            conn.execute(
                "INSERT INTO categories (user_id, name_vi, position) VALUES (1, ?, ?)",
                (name, position),
            )
        conn.executemany(
            """INSERT INTO transactions (id, user_id, linked_account_id, source, direction,
                   amount_vnd, content, occurred_at, category, kind, refund_category, notified,
                   telegram_message_id, created_at)
               VALUES (?, 1, 1, 'sepay', ?, ?, ?, '2026-12-18T03:00:00+00:00', ?, ?, ?, 1, ?,
                   '2026-12-18T03:00:00+00:00')""",
            [
                (1, "out", 45_000, "HIGHLANDS", "Cà phê", "spending", None, 501),
                (2, "in", 20_000, "BAN TRA", None, "refund", "Cà phê", 502),
            ],
        )
        conn.execute(
            """INSERT INTO categorisation_rules (user_id, match_type, match_value, outcome,
                   category, updated_at)
               VALUES (1, 'memo_keyword', 'quan ba ghien', 'category', 'Giải trí', '2026-12-18')"""
        )
        conn.execute("INSERT INTO budgets VALUES (1, 'Cà phê', '2026-11', 500000)")
        conn.execute(
            """INSERT INTO suggestions (user_id, source, text, month, category, threshold,
                   created_at)
               VALUES (1, 'budget_alert', 'Cà phê: đã chi 400.000đ', '2026-12', 'Cà phê', 80,
                   '2026-12-18T03:00:00+00:00')"""
        )


@pytest.fixture
def upgraded(tmp_path: Path) -> Harness:
    old_database(tmp_path / "app.db")
    return make_harness(tmp_path)


def test_the_upgrade_changes_nothing_son_can_see(upgraded: Harness) -> None:
    h = upgraded

    assert picker(h) == STARTERS
    assert "• Cà phê: 25.000đ / 500.000đ (5%)" in say(h, "/ngansach")[0].text
    assert [r["Danh mục"] for r in h.export_rows()] == ["Cà phê", ""]
    h.web_login()
    assert "Cà phê: đã chi 400.000đ" in text_of(h.page("/", tab="tips").text)
    learned = h.bank(content="QUAN BA GHIEN")
    assert "Giải trí" in learned.text and learned.silent


def test_buttons_on_old_messages_pick_the_category_they_showed(upgraded: Harness) -> None:
    h = upgraded

    press(h, "setcat:1:3", 501)  # 3 was Di chuyển's place in the list
    press(h, "refcat:2:0", 502)
    press(h, "bud:1")

    assert "Di chuyển" in h.messenger.edits[0].text
    assert "Hoàn tiền · Ăn uống" in h.messenger.edits[1].text
    assert h.messenger.last().text.startswith("Ngân sách Cà phê mỗi tháng?")
    for place in ("99", "x", "c999", ""):
        press(h, f"setcat:1:{place}", 501)
    assert h.export_rows()[0]["Danh mục"] == "Di chuyển"


# --- helpers for the page -----------------------------------------------------------------------


def ids(h: Harness) -> dict[str, int]:
    """Visible Danh mục that can be opened, by name, from the page's own links."""
    html = h.client.get(PAGE).text.partition("Đã ẩn</h2>")[0]
    found = re.findall(rf'href="{PAGE}/(\d+)"(.*?)</a>', html, flags=re.S)
    return {text_of("<a" + inner): int(i) for i, inner in found}


def hidden_ids(h: Harness) -> dict[str, int]:
    html = h.client.get(PAGE).text.partition("Đã ẩn")[2]
    found = re.findall(rf'data-name="([^"]+)" action="{PAGE}/(\d+)"', html)
    return {entities.unescape(name): int(i) for name, i in found}


def add(h: Harness, name: str, icon: str = "") -> Any:
    return h.web_post(f"{PAGE}/new", {"name": name, "icon": icon, "back": PAGE})


def edit(h: Harness, name: str, new: str, icon: str = "") -> Any:
    data = {"action": "save", "name": new, "icon": icon, "back": PAGE}
    return h.web_post(f"{PAGE}/{ids(h)[name]}", data)


def hide(h: Harness, name: str) -> Any:
    return h.web_post(f"{PAGE}/{ids(h)[name]}", {"action": "hide", "back": PAGE})


def show(h: Harness, name: str) -> Any:
    return h.web_post(f"{PAGE}/{hidden_ids(h)[name]}", {"action": "show", "back": PAGE})


def landed(h: Harness, response: Any) -> str:
    assert response.status_code == 303, response.text[:300]
    return read(h, response.headers["location"])


def refused(response: Any) -> str:
    assert response.status_code == 400, response.text[:300]
    return text_of(response.text)


# --- adding -------------------------------------------------------------------------------------


def test_the_page_lists_the_categories_and_cai_dat_links_to_it(h: Harness) -> None:
    h.web_login()

    assert f'href="{PAGE}"' in h.page("/", tab="settings").text
    assert "Sắp có" not in h.page("/", tab="settings").text
    assert list(ids(h)) == STARTERS[:-1]  # Khác is listed but cannot be opened
    page = read(h, PAGE)
    assert "Khác" in page and "Thêm danh mục" in page
    assert "Đã ẩn" not in page


def test_a_new_category_is_offered_everywhere_before_khac(h: Harness) -> None:
    h.web_login()
    sent = len(h.messenger.sent)

    page = landed(h, add(h, "  Du   lịch "))

    assert "Đã thêm danh mục Du lịch." in page
    assert len(h.messenger.sent) == sent
    expected = [*STARTERS[:-1], "Du lịch", "Khác"]
    assert picker(h) == expected
    out = h.bank(content="CK 1", transferAmount=90_000)
    h.tap(out, "Đổi danh mục")
    assert labels(h.messenger.last_edit()) == expected
    money_in = h.bank(content="CK 2", transferType="in", transferAmount=90_000)
    h.tap(money_in, "Hoàn tiền")
    assert labels(h.messenger.last_edit()) == expected
    form = h.page("/tx/new").text
    assert re.findall(r"<option>([^<]+)</option>", form)[-2:] == ["Du lịch", "Khác"]
    assert "Du lịch 0đ · chưa đặt" in read(h, "/settings/budgets")


def test_the_llm_can_choose_it_and_a_correction_teaches_a_rule(h: Harness) -> None:
    before = h.bank(content="VE MAY BAY VJ")  # the fake LLM says Mua sắm
    h.web_login()
    add(h, "Du lịch")
    h.classifier.answer = "Du lịch"

    assert "Du lịch" in h.bank(content="KHACH SAN DA LAT").text
    assert "Du lịch" in h.classifier.requests[-1].categories
    assert h.export_rows()[0]["Danh mục"] == "Mua sắm"  # old ones stay

    h.tap(before, "Đổi danh mục")
    h.tap(before, "Du lịch")
    h.clock.advance(minutes=5)
    h.classifier.answer = "Khác"
    again = h.bank(content="VE MAY BAY VJ")
    assert "Du lịch" in again.text and again.silent


def test_a_budget_for_it_alerts_and_the_shortcut_knows_it(h: Harness) -> None:
    h.web_login()
    add(h, "Du lịch")

    assert "Ngân sách Du lịch: 1.000.000đ/tháng" in say(h, "/ngansach du lich 1tr")[0].text
    h.classifier.answer = "Du lịch"
    assert "Du lịch: đã chi 900.000đ" in say(h, "khách sạn 900k")[-1].text


def test_an_icon_can_be_chosen(h: Harness) -> None:
    h.web_login()
    add(h, "Du lịch", icon="plane")
    form = h.client.get(f"{PAGE}/{ids(h)['Du lịch']}").text
    assert re.findall(r'name="icon" value="(\w*)" checked', form) == ["plane"]

    assert "Đã lưu danh mục Du lịch." in landed(h, edit(h, "Du lịch", "Du lịch", icon="gift"))

    form = h.client.get(f"{PAGE}/{ids(h)['Du lịch']}").text
    assert re.findall(r'name="icon" value="(\w*)" checked', form) == ["gift"]
    assert "Chọn một biểu tượng trong danh sách." in refused(add(h, "Thú cưng", icon="bomb"))


@pytest.mark.parametrize(
    ("typed", "says"),
    [
        ("", "Tên cần từ 1 đến 30 ký tự."),
        ("   ", "Tên cần từ 1 đến 30 ký tự."),
        ("\u200b", "Tên cần từ 1 đến 30 ký tự."),
        ("d" * 31, "Tên cần từ 1 đến 30 ký tự."),
        ("CA PHE", "Đã có danh mục Cà phê."),
        ("khac", "Đã có danh mục Khác."),
        ("luong", "Tên này đã dùng cho loại giao dịch. Chọn tên khác nhé."),
        ("Thu Nhập", "Tên này đã dùng cho loại giao dịch. Chọn tên khác nhé."),
        ("hoàn tiền", "Tên này đã dùng cho loại giao dịch. Chọn tên khác nhé."),
        ("Chuyển nội bộ", "Tên này đã dùng cho loại giao dịch. Chọn tên khác nhé."),
    ],
)
def test_names_that_are_refused(h: Harness, typed: str, says: str) -> None:
    h.web_login()

    response = add(h, typed)

    assert says in refused(response)
    assert f'value="{typed.strip()}"' in response.text
    assert says in refused(edit(h, "Giáo dục", typed))
    assert picker(h) == STARTERS


def test_a_name_may_have_thirty_characters_and_two_forms_of_accents(h: Harness) -> None:
    h.web_login()

    landed(h, add(h, "đ" * 30))
    landed(h, add(h, "Thu\u0301 cu\u031bng"))  # decomposed, as some keyboards send it

    assert picker(h)[-3:] == ["đ" * 30, "Thú cưng", "Khác"]
    assert "Đã có danh mục Thú cưng." in refused(add(h, "thú cưng"))


def test_at_most_thirty_visible(h: Harness) -> None:
    h.web_login()
    for n in range(18):
        landed(h, add(h, f"Loại {n}"))
    limit = "Tối đa 30 danh mục đang hiện. Ẩn bớt một danh mục trước nhé."

    assert limit in refused(add(h, "Loại 99"))
    hide(h, "Loại 0")
    landed(h, add(h, "Loại 99"))
    assert limit in refused(show(h, "Loại 0"))
    assert len(picker(h)) == 30


# --- renaming -----------------------------------------------------------------------------------


def test_a_rename_covers_every_month_and_every_place(h: Harness) -> None:
    say(h, "/ngansach ca phe 500k")
    say(h, "cafe 45k")
    refund = h.bank(content="BAN TRA", transferType="in", transferAmount=20_000)
    h.tap(refund, "Hoàn tiền")
    h.tap(refund, "Cà phê")
    h.clock.advance(days=20)  # 08/01/2027
    say(h, "cafe 60k")
    h.web_login()

    page = landed(h, edit(h, "Cà phê", "Trà & cà phê"))

    assert "Đã đổi tên Cà phê thành Trà & cà phê." in page
    rows = h.export_rows()
    assert [r["Danh mục"] or r["Danh mục hoàn tiền"] for r in rows] == ["Trà & cà phê"] * 3
    (chi,) = say(h, "/chi")
    assert "• Trà & cà phê: 60.000đ / 500k (12%)" in chi.text
    h.tap(chi, "Tháng trước")
    assert "• Trà & cà phê: 25.000đ / 500k (5%)" in h.messenger.last_edit().text
    december = h.page("/", tab="tx", m="2026-12", cat="Trà & cà phê").text
    assert len(re.findall(r'href="/tx/\d+', december)) == 2
    assert "Trà & cà phê" in read(h, "/?tab=home&m=2026-12")
    h.clock.advance(hours=11)  # 21:00
    h.app.run_summary()
    assert "Trà & cà phê" in h.messenger.last().text


def test_rules_and_built_in_keywords_follow_a_rename(h: Harness) -> None:
    taught = h.bank(content="QUAN BA GHIEN")
    h.tap(taught, "Đổi danh mục")
    h.tap(taught, "Cà phê")
    h.web_login()
    edit(h, "Cà phê", "Đồ uống")
    asked = len(h.classifier.requests)
    h.clock.advance(minutes=5)

    assert "Đồ uống" in h.bank(content="HIGHLANDS LE LOI").text
    ruled = h.bank(content="QUAN BA GHIEN")
    assert "Đồ uống" in ruled.text and ruled.silent
    assert len(h.classifier.requests) == asked


def test_a_rename_never_alerts_and_keeps_sent_goi_y(h: Harness) -> None:
    say(h, "/ngansach ca phe 100k")
    say(h, "cafe 85k")  # the 80% alert
    alerts = h.app.suggestion_log()
    assert len(alerts) == 1
    h.web_login()
    sent = len(h.messenger.sent)

    edit(h, "Cà phê", "Đồ uống")

    assert len(h.messenger.sent) == sent
    assert len(say(h, "cafe 1k")) == 1  # still past 80%: not told again
    assert h.app.suggestion_log() == alerts
    assert "Đồ uống: đã vượt" in say(h, "cafe 20k")[-1].text


def test_a_budget_amount_being_waited_for_lands_after_a_rename(h: Harness) -> None:
    h.web_login()
    (message,) = say(h, "/ngansach")
    h.tap(message, "Cà phê")
    edit(h, "Cà phê", "Đồ uống")

    assert "Ngân sách Đồ uống: 300.000đ/tháng" in say(h, "300k")[0].text


def test_a_rename_during_the_llm_call_does_not_lose_the_transaction(h: Harness) -> None:
    h.web_login()
    category = ids(h)["Mua sắm"]
    csrf = h.csrf()
    classify = h.classifier.classify

    def slow(request: ClassificationRequest) -> str | None:
        data = {"action": "save", "name": "Đồ dùng", "icon": "", "back": PAGE}
        assert h.web_post(f"{PAGE}/{category}", data, csrf=csrf).status_code == 303
        h.classifier.classify = classify  # type: ignore[method-assign]
        return "Mua sắm"

    h.classifier.classify = slow  # type: ignore[method-assign]
    assert "Đồ dùng" in h.bank(content="CUA HANG X").text


def test_a_restart_does_not_bring_the_old_name_back(h: Harness) -> None:
    h.web_login()
    edit(h, "Cà phê", "Đồ uống")
    hide(h, "Giáo dục")

    h.app.setup()

    assert "Cà phê" not in picker(h) and "Giáo dục" not in picker(h)
    assert len(picker(h)) == 11


def test_accents_and_capitals_of_a_name_can_change(h: Harness) -> None:
    h.web_login()

    assert "Đã đổi tên Cà phê thành cà Phê." in landed(h, edit(h, "Cà phê", "cà Phê"))
    assert "cà Phê" in picker(h)


def test_saving_without_a_change_says_and_logs_nothing(h: Harness) -> None:
    h.web_login()

    page = landed(h, edit(h, "Cà phê", "Cà phê"))

    assert "Đã" not in page
    assert "web_edit" not in [kind for kind, _ in h.app.interaction_log()]


def test_a_freed_name_can_be_used_again(h: Harness) -> None:
    say(h, "cafe 45k")
    h.web_login()
    edit(h, "Cà phê", "Đồ uống")

    landed(h, add(h, "Cà phê"))

    assert h.export_rows()[0]["Danh mục"] == "Đồ uống"
    h.clock.advance(minutes=1)
    assert "Đồ uống" in say(h, "highlands 50k")[0].text  # keywords stay with the renamed one


# --- hiding and showing again -------------------------------------------------------------------


def test_a_hidden_category_leaves_every_picker_but_keeps_its_money(h: Harness) -> None:
    h.classifier.answer = "Khác"
    taught = h.bank(content="QUAN BA GHIEN")
    h.tap(taught, "Đổi danh mục")
    h.tap(taught, "Cà phê")
    say(h, "cafe 45k")
    before = h.export_rows()
    h.web_login()

    page = landed(h, hide(h, "Cà phê"))

    assert "Đã ẩn danh mục Cà phê." in page
    assert list(hidden_ids(h)) == ["Cà phê"] and "Cà phê" not in ids(h)
    assert "Cà phê" not in picker(h)
    assert "Cà phê" not in h.page("/tx/new").text
    assert "Cà phê" not in read(h, "/settings/budgets")
    assert h.export_rows() == before
    assert "• Cà phê: 90.000đ" in say(h, "/chi")[0].text
    assert len(re.findall(r'href="/tx/\d+', h.page("/", tab="tx", cat="Cà phê").text)) == 2
    # Neither the keyword nor the rule nor the LLM picks it now.
    h.clock.advance(minutes=5)
    assert "Khác" in h.bank(content="HIGHLANDS").text
    assert "Khác" in h.bank(content="QUAN BA GHIEN").text
    assert all("Cà phê" not in r.categories for r in h.classifier.requests[-2:])


def test_the_llm_naming_a_category_hidden_meanwhile_ends_in_khac(h: Harness) -> None:
    h.web_login()
    category = ids(h)["Mua sắm"]
    csrf = h.csrf()

    def slow(request: ClassificationRequest) -> str | None:
        h.web_post(f"{PAGE}/{category}", {"action": "hide", "back": PAGE}, csrf=csrf)
        return "Mua sắm"

    h.classifier.classify = slow  # type: ignore[method-assign]
    assert "Khác" in h.bank(content="CUA HANG X").text


def test_hiding_drops_the_budget_from_this_month_on(h: Harness) -> None:
    say(h, "/ngansach ca phe 500k")
    say(h, "cafe 45k")
    h.clock.advance(days=20)
    say(h, "cafe 45k")
    h.web_login()
    form = h.client.get(f"{PAGE}/{ids(h)['Cà phê']}").text
    warning = "Ngân sách của danh mục này bị bỏ từ tháng này."
    assert warning in text_of(form)

    hide(h, "Cà phê")

    (chi,) = say(h, "/chi")
    assert "• Cà phê: 45.000đ" in chi.text.splitlines()
    h.tap(chi, "Tháng trước")
    assert "• Cà phê: 45.000đ / 500k (9%)" in h.messenger.last_edit().text
    show(h, "Cà phê")
    assert "• Cà phê: 45.000đ (chưa đặt)" in say(h, "/ngansach")[0].text


def test_showing_again_brings_back_the_pickers_and_rules(h: Harness) -> None:
    taught = h.bank(content="QUAN BA GHIEN")
    h.tap(taught, "Đổi danh mục")
    h.tap(taught, "Cà phê")
    h.web_login()
    hide(h, "Cà phê")

    assert "Danh mục Cà phê đã hiện lại." in landed(h, show(h, "Cà phê"))

    assert picker(h) == STARTERS
    h.clock.advance(minutes=5)
    again = h.bank(content="QUAN BA GHIEN")
    assert "Cà phê" in again.text and again.silent


def test_a_hidden_name_offers_hien_lai(h: Harness) -> None:
    h.web_login()
    hide(h, "Cà phê")
    hidden = hidden_ids(h)["Cà phê"]

    response = add(h, "ca phe")

    assert "Danh mục Cà phê đang ẩn." in refused(response)
    assert f'action="{PAGE}/{hidden}"' in response.text and "Hiện lại" in response.text


def test_a_button_for_a_hidden_category_offers_the_current_ones(h: Harness) -> None:
    out = h.bank(content="CK 1")
    h.tap(out, "Đổi danh mục")
    old = next(b.data for row in h.messenger.last_edit().keyboard or [] for b in row)
    h.web_login()
    hide(h, "Ăn uống")

    for data in (old, old.rsplit(":", 1)[0] + ":0"):
        press(h, data, out.message_id)
        assert labels(h.messenger.last_edit()) == STARTERS[1:]
    press(h, "bud:0")
    assert "Mình chưa rõ danh mục nào" in h.messenger.last().text
    assert labels(h.messenger.last()) == STARTERS[1:]
    assert h.export_rows()[0]["Danh mục"] == "Mua sắm"


def test_stale_web_forms_cannot_use_a_hidden_category(h: Harness) -> None:
    say(h, "cafe 45k")
    h.web_login()
    hide(h, "Di chuyển")
    tx = re.findall(r'href="/tx/(\d+)', h.page("/", tab="tx").text)[0]

    h.web_post(f"/tx/{tx}", {"action": "category", "category": "Di chuyển"})
    budget = h.web_post("/settings/budgets/edit", {"category": "Di chuyển", "amount": "1tr"})
    entry = h.web_post(
        "/tx/new", {"direction": "out", "amount": "5k", "day": "", "category": "Di chuyển"}
    )

    assert (budget.status_code, entry.status_code) == (404, 400)
    assert [r["Danh mục"] for r in h.export_rows()] == ["Cà phê"]


def test_hiding_or_showing_twice_changes_nothing(h: Harness) -> None:
    h.web_login()
    category = ids(h)["Cà phê"]
    hide(h, "Cà phê")

    again = h.web_post(f"{PAGE}/{category}", {"action": "hide", "back": PAGE})
    assert "Đã ẩn danh mục" not in landed(h, again)
    show(h, "Cà phê")
    again = h.web_post(f"{PAGE}/{category}", {"action": "show", "back": PAGE})
    assert "đã hiện lại" not in landed(h, again)
    assert [k for k, _ in h.app.interaction_log()].count("web_edit") == 2


# --- Khác, /xoadulieu and safety ----------------------------------------------------------------


def test_khac_cannot_be_renamed_or_hidden(h: Harness) -> None:
    h.web_login()
    khac = ids(h)["Đầu tư/Tiết kiệm"] + 1

    assert h.client.get(f"{PAGE}/{khac}").status_code == 404
    for action in ("save", "hide", "show"):
        response = h.web_post(f"{PAGE}/{khac}", {"action": action, "name": "Linh tinh"})
        assert response.status_code == 404
    assert h.client.get(f"{PAGE}/999").status_code == 404
    assert picker(h) == STARTERS


def test_xoadulieu_returns_to_the_starters(h: Harness) -> None:
    h.web_login()
    line = "các danh mục bạn đã thêm, đổi tên hoặc ẩn"
    assert line in read(h, "/settings/delete")
    add(h, "Du lịch")
    edit(h, "Mua sắm", "Đồ dùng")
    edit(h, "Cà phê", "Mua sắm")  # a starter now carrying another starter's name
    hide(h, "Giáo dục")

    assert line in say(h, "/xoadulieu")[0].text
    say(h, "XOÁ")

    assert picker(h) == STARTERS
    h.clock.advance(minutes=1)
    assert "Cà phê" in h.bank(content="HIGHLANDS").text


def test_session_csrf_back_and_log(h: Harness) -> None:
    h.web_login()
    category = ids(h)["Cà phê"]
    csrf = h.csrf()
    for path in (f"{PAGE}/new", f"{PAGE}/{category}"):
        assert h.web_post(path, {"action": "hide", "name": "X"}, csrf="forged").status_code == 403
    away = h.web_post(f"{PAGE}/new", {"name": "Du lịch", "back": "//evil.example"})
    assert away.headers["location"] == PAGE
    add(h, "du lich")  # refused: not logged
    assert [k for k, _ in h.app.interaction_log()].count("web_edit") == 1

    h.client.cookies.clear()
    for path in (PAGE, f"{PAGE}/new", f"{PAGE}/{category}"):
        assert h.client.get(path).status_code == 401
    for path in (f"{PAGE}/new", f"{PAGE}/{category}"):
        assert h.web_post(path, {"action": "hide"}, csrf=csrf).status_code == 401
    assert picker(h) == [*STARTERS[:-1], "Du lịch", "Khác"]


# --- found in review: interrupted upgrades, changes at the same moment, awkward names ------------


def test_an_interrupted_upgrade_starts_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old_database(tmp_path / "app.db")
    with monkeypatch.context() as patch:
        broken = [*storage.MIGRATIONS[:5], storage.MIGRATIONS[5] + "\nSELECT * FROM nowhere;"]
        patch.setattr(storage, "MIGRATIONS", broken)
        with pytest.raises(Exception, match="nowhere"):
            make_harness(tmp_path)

    h = make_harness(tmp_path)

    assert picker(h) == STARTERS
    assert len(h.export_rows()) == 2


def test_the_upgraded_database_renames_and_restarts(upgraded: Harness) -> None:
    h = upgraded
    h.web_login()
    edit(h, "Cà phê", "Đồ uống")
    add(h, "Du lịch")
    h.app.setup()

    assert picker(h) == ["Ăn uống", "Đồ uống", *STARTERS[2:-1], "Du lịch", "Khác"]
    press(h, "setcat:1:1", 501)  # its old place still means the renamed one
    assert "Đồ uống" in h.messenger.last_edit().text
    press(h, "setcat:1:11", 501)
    assert "Khác" in h.messenger.last_edit().text
    press(h, "refcat:2:1", 502)
    assert "Hoàn tiền · Đồ uống" in h.messenger.last_edit().text
    press(h, "bud:1")
    assert h.messenger.last().text.startswith("Ngân sách Đồ uống mỗi tháng?")
    hide(h, "Đồ uống")
    press(h, "refcat:2:1", 502)
    assert "Đồ uống" not in labels(h.messenger.last_edit())


def rename_while_sending(h: Harness, part: str, old: str, new: str) -> threading.Thread:
    """Son renames on the web at the very moment a message with ``part`` goes to Telegram."""
    data = {"csrf": h.csrf(), "action": "save", "name": new, "icon": "", "back": PAGE}
    url = f"{PAGE}/{ids(h)[old]}"
    rename = threading.Thread(target=lambda: h.client.post(url, data=data, follow_redirects=False))
    send = h.messenger.send_message

    def sending(chat_id: int, text: str, *args: Any) -> int:
        if part in text:
            h.messenger.send_message = send  # type: ignore[method-assign]
            rename.start()
            rename.join(timeout=0.3)
        return send(chat_id, text, *args)

    h.messenger.send_message = sending  # type: ignore[method-assign,assignment]
    return rename


def test_a_rename_while_an_alert_is_sent_does_not_repeat_it(h: Harness) -> None:
    say(h, "/ngansach ca phe 100k")
    h.web_login()
    rename = rename_while_sending(h, "Cà phê: đã chi", "Cà phê", "Đồ uống")
    say(h, "cafe 85k")
    rename.join()

    assert "Đồ uống" in picker(h)
    assert len(say(h, "cafe 1k")) == 1


@pytest.mark.parametrize("source", ["typed", "bank"])
def test_a_rename_while_the_reply_is_sent_does_not_lose_the_alert(h: Harness, source: str) -> None:
    say(h, "/ngansach ca phe 100k")
    h.web_login()
    before = len(h.messenger.sent)
    if source == "typed":
        rename = rename_while_sending(h, "Đã ghi", "Cà phê", "Đồ uống")
        say(h, "cafe 85k")
    else:
        rename = rename_while_sending(h, "−85.000đ", "Cà phê", "Đồ uống")
        assert h.post_sepay(h.sepay_payload(transferAmount=85_000)).status_code == 200
        h.app.run_jobs()
    rename.join()

    assert "Đồ uống" in picker(h)
    alerts = [s.text for s in h.messenger.sent[before:] if "đã chi 85.000đ" in s.text]
    assert len(alerts) == 1


def test_a_button_from_before_a_wipe_is_not_another_category(h: Harness) -> None:
    h.web_login()
    add(h, "Du lịch")
    (message,) = say(h, "/ngansach")
    say(h, "/xoadulieu")
    say(h, "XOÁ")
    h.web_login()
    add(h, "Thú cưng")

    h.tap(message, "Du lịch")

    assert "Mình chưa rõ danh mục nào" in h.messenger.last().text


def test_the_shortcut_with_awkward_names(h: Harness) -> None:
    h.web_login()
    add(h, "Đi chợ")
    add(h, "Quỹ 2025")

    assert "Ngân sách Đi chợ: 1.000.000đ" in say(h, "/ngansach di cho 1tr")[0].text
    assert "Ngân sách Quỹ 2025: 1.000.000đ" in say(h, "/ngansach quy 2025 1tr")[0].text
    assert "Ngân sách Quỹ 2025 mỗi tháng?" in say(h, "/ngansach quy 2025")[0].text
    assert "Đã có danh mục Cà phê." in refused(add(h, "Cà-phê"))
    assert "Đã có danh mục Khác." in refused(add(h, "Khác\u200b"))
    landed(h, add(h, "🐶"))
    assert "🐶" in picker(h)


def test_no_name_blocks_the_wipe(h: Harness) -> None:
    h.web_login()
    edit(h, "Giáo dục", f"tmp {ids(h)['Cà phê']}")
    say(h, "/xoadulieu")

    assert "Đã xoá toàn bộ dữ liệu" in say(h, "XOÁ")[0].text
    assert picker(h) == STARTERS


def test_each_refusal_sits_where_it_belongs(h: Harness) -> None:
    h.web_login()

    name, icon = add(h, "luong").text, add(h, "Du lịch", icon="bomb").text

    assert 'id="name-err"' in name and 'id="icon-err"' not in name
    assert 'id="icon-err"' in icon and 'id="name-err"' not in icon


def test_a_stale_transaction_form_says_why_nothing_changed(h: Harness) -> None:
    say(h, "cafe 45k")
    h.web_login()
    hide(h, "Di chuyển")
    tx = re.findall(r'href="/tx/(\d+)', h.page("/", tab="tx").text)[0]

    stale = h.web_post(f"/tx/{tx}", {"action": "category", "category": "Di chuyển"})

    assert "Chọn một danh mục trong danh sách." in landed(h, stale)
