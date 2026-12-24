"""Seam 1: the web app, slice S3 (F11, spec #29): settings from the browser.

Ngân sách, Tóm tắt, the CSV and the delete request go through the same functions as /ngansach,
/tomtat, /export and /xoadulieu. The clock starts at 10:00 on Saturday 19/12/2026.
"""

import html as entities
import re
from typing import Any
from urllib.parse import quote

import pytest
from support import Harness, Sent

SETTINGS = "/?tab=settings"
BUDGETS = "/settings/budgets"


def say(h: Harness, text: str) -> list[Sent]:
    before = len(h.messenger.sent)
    assert h.say(text).status_code == 200
    return h.messenger.sent[before:]


def text_of(html: str) -> str:
    html = re.sub(r"<style>.*?</style>", " ", html, flags=re.S)
    return entities.unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def follow(h: Harness, url: str) -> Any:
    """Open a link as written on a page (its own query string kept)."""
    return h.client.get(entities.unescape(url))


def read(h: Harness, path: str, **params: str) -> str:
    response = follow(h, path) if not params else h.page(path, **params)
    assert response.status_code == 200, response.text[:300]
    return text_of(response.text)


def landed(h: Harness, response: Any) -> str:
    """Follow the redirect after a change; the page Son lands on, as text."""
    assert response.status_code == 303, response.text[:300]
    return read(h, response.headers["location"])


def set_budget(h: Harness, category: str, amount: str, back: str = BUDGETS, **more: str) -> Any:
    data = {"category": category, "amount": amount, "back": back, **more}
    return h.web_post(f"{BUDGETS}/edit", data)


# --- Ngân sách --------------------------------------------------------------------------------


def test_the_budget_page_lists_every_category(h: Harness) -> None:
    say(h, "/ngansach an uong 3tr")
    say(h, "pho 1200k")
    say(h, "cafe 45k")
    h.web_login()

    page = read(h, BUDGETS)

    assert "Ăn uống 1.200.000đ / 3.000.000đ (40%)" in page
    assert "Cà phê 45.000đ · chưa đặt" in page
    assert "Giáo dục 0đ · chưa đặt" in page


def test_setting_a_budget_confirms_on_the_web_only(h: Harness) -> None:
    say(h, "pho 1200k")
    h.web_login()
    sent = len(h.messenger.sent)

    page = landed(h, set_budget(h, "Ăn uống", "3tr"))

    assert "Ngân sách Ăn uống: 3.000.000đ/tháng. Tháng này đã chi 1.200.000đ (40%)." in page
    assert len(h.messenger.sent) == sent
    (telegram,) = say(h, "/ngansach")
    assert "• Ăn uống: 1.200.000đ / 3.000.000đ (40%)" in telegram.text


def test_the_form_opens_on_the_current_budget(h: Harness) -> None:
    say(h, "/ngansach cafe 0")  # unknown words change nothing
    say(h, "/ngansach ca phe 500k")
    say(h, "cafe 45k")
    h.web_login()

    page = read(h, f"{BUDGETS}/edit", cat="Cà phê")
    assert "Ngân sách Cà phê" in page
    assert "Đang đặt 500.000đ/tháng" in page
    assert "Tháng này đã chi 45.000đ" in page
    assert "Bỏ ngân sách" in page
    assert "Bỏ ngân sách" not in read(h, f"{BUDGETS}/edit", cat="Giáo dục")


@pytest.mark.parametrize("typed", ["3tr", "3 triệu", "3.000.000", "3000k"])
def test_amounts_read_like_the_bot(h: Harness, typed: str) -> None:
    h.web_login()

    assert "3.000.000đ/tháng" in landed(h, set_budget(h, "Mua sắm", typed))


@pytest.mark.parametrize("fields", [{"amount": "0"}, {"amount": "", "remove": "1"}])
def test_zero_or_the_button_removes_the_budget(h: Harness, fields: dict[str, str]) -> None:
    say(h, "/ngansach mua sam 2tr")
    h.web_login()

    page = landed(h, set_budget(h, "Mua sắm", **fields))

    assert "Đã bỏ ngân sách Mua sắm." in page
    assert "Mua sắm 0đ · chưa đặt" in page
    assert "Chưa có ngân sách nào" in say(h, "/ngansach")[0].text


@pytest.mark.parametrize(
    "typed", ["", "nhiều lắm", "3tr nhé", "-3tr", "9999999999999tr", "9" * 400]
)
def test_an_unreadable_amount_keeps_what_was_typed(h: Harness, typed: str) -> None:
    say(h, "/ngansach mua sam 2tr")
    h.web_login()

    response = set_budget(h, "Mua sắm", typed)

    assert response.status_code == 400
    assert "Mình chưa đọc được số tiền. Ví dụ: 3tr hoặc 500k." in text_of(response.text)
    assert f'value="{typed}"' in response.text
    assert "2.000.000đ" in say(h, "/ngansach")[0].text


def test_an_unknown_category_is_refused(h: Harness) -> None:
    h.web_login()

    assert set_budget(h, "Du lịch", "3tr").status_code == 404
    assert h.page(f"{BUDGETS}/edit", cat="Du lịch").status_code == 404
    assert "Chưa có ngân sách nào" in say(h, "/ngansach")[0].text


def test_a_web_budget_repeats_and_past_months_keep_theirs(h: Harness) -> None:
    say(h, "/ngansach an uong 3tr")
    say(h, "pho 100k")
    h.clock.advance(days=20)  # 08/01/2027
    say(h, "pho 100k")
    h.web_login()
    set_budget(h, "Ăn uống", "5tr")

    assert "/ 3tr" in read(h, "/", tab="home", m="2026-12")
    assert "/ 5tr" in read(h, "/", tab="home", m="2027-01")
    h.clock.advance(days=31)
    say(h, "pho 100k")
    assert "/ 5tr" in say(h, "/chi")[0].text


def test_a_passed_threshold_is_silent_and_the_next_one_alerts(h: Harness) -> None:
    say(h, "pho 850k")
    h.web_login()
    sent = len(h.messenger.sent)
    set_budget(h, "Ăn uống", "1tr")  # already at 85%
    assert len(h.messenger.sent) == sent

    assert len(say(h, "pho 50k")) == 1  # the entry's reply, no 80% alert
    alert = say(h, "pho 150k")[-1]
    assert "Ăn uống: đã vượt 50.000đ" in alert.text


def test_sua_on_tong_quan_for_this_month_only(h: Harness) -> None:
    say(h, "/ngansach an uong 3tr")
    h.clock.advance(days=20)
    h.web_login()

    assert "Sửa" not in read(h, "/", tab="home", m="2026-12")
    html = h.page("/", tab="home", m="2027-01").text
    link = re.search(r'href="(/settings/budgets\?back=[^"]+)"[^>]*>Sửa<', html)
    assert link

    # Editing from Tổng quan ends back on Tổng quan.
    listing = follow(h, link.group(1)).text
    edit = re.search(r'href="(/settings/budgets/edit\?[^"]*)"', listing)
    assert edit
    form = follow(h, edit.group(1)).text
    back = re.search(r'name="back" value="([^"]+)"', form)
    assert back
    page = landed(h, set_budget(h, "Ăn uống", "4tr", back=entities.unescape(back.group(1))))
    assert "Ngân sách Ăn uống: 4.000.000đ/tháng" in page
    assert "Tổng vào và ra" in page
    # The rest of the card still opens the transactions.
    assert f"cat={quote('Ăn')}" in html


def test_editing_from_cai_dat_returns_to_the_list(h: Harness) -> None:
    h.web_login()

    form = h.page(f"{BUDGETS}/edit", cat="Mua sắm").text

    assert f'name="back" value="{BUDGETS}"' in form


# --- Tóm tắt ----------------------------------------------------------------------------------

SUMMARY = "/settings/summary"


def set_summary(h: Harness, kind: str, hour: str = "") -> Any:
    return h.web_post(SUMMARY, {"kind": kind, "hour": hour, "back": SETTINGS})


def summaries_sent(h: Harness) -> list[str]:
    before = len(h.messenger.sent)
    h.app.run_summary()
    return [s.text for s in h.messenger.sent[before:]]


@pytest.mark.parametrize(
    ("kind", "hour", "says"),
    [
        ("daily", "18", "Tóm tắt: hàng ngày lúc 18:00."),
        ("weekly", "7", "Tóm tắt: hàng tuần, Chủ nhật lúc 07:00."),
        ("off", "18", "Tóm tắt: đang tắt."),
    ],
)
def test_saving_the_summary_setting(h: Harness, kind: str, hour: str, says: str) -> None:
    h.web_login()
    sent = len(h.messenger.sent)

    page = landed(h, set_summary(h, kind, hour))

    assert says in page
    assert len(h.messenger.sent) == sent
    assert says in say(h, "/tomtat")[0].text


def test_the_form_opens_on_the_setting_made_in_telegram(h: Harness) -> None:
    (message,) = say(h, "/tomtat")
    h.tap(message, "Hàng tuần")
    h.tap(message, "12:00")
    h.web_login()

    html = h.page(SUMMARY).text

    assert re.findall(r'value="(\w+)" checked', html) == ["weekly", "12"]
    assert re.findall(r'name="hour" value="(\d+)"', html) == ["7", "12", "18", "20", "21"]


def test_tat_keeps_the_time_for_later(h: Harness) -> None:
    h.web_login()
    set_summary(h, "daily", "18")
    set_summary(h, "off", "7")

    (message,) = say(h, "/tomtat")
    h.tap(message, "Hàng ngày")

    assert "hàng ngày lúc 18:00" in h.messenger.last_edit().text


@pytest.mark.parametrize(
    ("kind", "hour"), [("daily", "23"), ("daily", "x"), ("daily", ""), ("monthly", "21"), ("", "7")]
)
def test_a_choice_not_on_offer_changes_nothing(h: Harness, kind: str, hour: str) -> None:
    h.web_login()

    response = set_summary(h, kind, hour)

    assert response.status_code == 400
    assert "Chọn một kiểu và một giờ trong danh sách." in text_of(response.text)
    assert "hàng ngày lúc 21:00" in say(h, "/tomtat")[0].text


def test_the_scheduler_follows_and_never_sends_twice_a_day(h: Harness) -> None:
    h.web_login()
    set_summary(h, "daily", "12")
    h.clock.advance(hours=2)  # 12:00
    assert len(summaries_sent(h)) == 1

    set_summary(h, "daily", "18")
    h.clock.advance(hours=6)
    assert summaries_sent(h) == []

    set_summary(h, "off")
    h.clock.advance(days=1)
    assert summaries_sent(h) == []


# --- Xuất CSV ---------------------------------------------------------------------------------

EXPORT = "/settings/export.csv"


def test_the_download_is_the_export_file(h: Harness) -> None:
    h.bank(content="HIGHLANDS COFFEE 0912345678")
    say(h, "Minh trả +100k")
    h.web_login()
    documents = len(h.messenger.documents)

    response = h.page(EXPORT)

    assert response.status_code == 200
    assert len(h.messenger.documents) == documents
    assert response.headers["content-type"].startswith("text/csv")
    disposition = response.headers["content-disposition"]
    assert disposition == 'attachment; filename="giao-dich-20261219.csv"'
    assert response.headers["cache-control"] == "no-store"
    assert "0912345678" not in response.text and "****5678" in response.text
    h.say("/export")
    sent = h.messenger.documents[-1]
    assert (sent.content, sent.filename) == (response.content, "giao-dich-20261219.csv")
    assert sent.caption == "2 giao dịch"


def test_an_empty_download_has_only_the_header(h: Harness) -> None:
    h.web_login()

    lines = h.page(EXPORT).content.decode("utf-8-sig").splitlines()

    assert len(lines) == 1 and lines[0].startswith("Ngày giờ,")


# --- Xoá dữ liệu ------------------------------------------------------------------------------

WIPE = "/settings/delete"


def request_delete(h: Harness) -> Any:
    return h.web_post(WIPE, {"back": SETTINGS})


def test_the_delete_page_says_what_is_lost_and_kept(h: Harness) -> None:
    h.web_login()

    page = read(h, WIPE)

    for part in ("tất cả giao dịch", "quy tắc phân loại", "ngân sách", "không thể hoàn tác"):
        assert part in page
    assert "SePay" in page
    assert "Gửi xác nhận tới Telegram" in page


def test_the_web_only_asks_and_xoa_in_telegram_deletes(h: Harness) -> None:
    say(h, "cafe 45k")
    h.web_login()
    h.clock.advance(hours=13)  # 23:00, quiet hours

    page = landed(h, request_delete(h))

    assert "Đã gửi. Mở Telegram và gõ XOÁ trong 5 phút tới." in page
    warning = h.messenger.last()
    assert not warning.silent
    assert "Đã huỷ" in say(h, "thôi")[0].text
    assert len(h.export_rows()) == 1  # asking alone deleted nothing

    request_delete(h)
    from_web = h.messenger.last().text
    assert "Đã xoá toàn bộ dữ liệu" in say(h, "XOÁ")[0].text
    assert h.page("/").status_code == 401  # every web session ended
    assert h.export_rows() == []
    assert say(h, "/xoadulieu")[0].text == from_web == warning.text


def test_other_words_or_waiting_cancel_a_web_delete(h: Harness) -> None:
    say(h, "cafe 45k")
    h.web_login()

    request_delete(h)
    assert "Đã huỷ" in say(h, "thôi")[0].text
    say(h, "XOÁ")
    request_delete(h)
    h.clock.advance(minutes=6)
    say(h, "XOÁ")

    assert len(h.export_rows()) == 1


def test_an_unsent_warning_leaves_no_delete_waiting(h: Harness) -> None:
    say(h, "cafe 45k")
    h.web_login()
    request_delete(h)  # an earlier request, still waiting
    h.messenger.fail_next = 1

    response = request_delete(h)

    assert response.status_code == 503
    assert "Chưa gửi được tin tới Telegram nên chưa có gì bị xoá." in text_of(response.text)
    say(h, "XOÁ")
    assert len(h.export_rows()) == 1


# --- Cài đặt and safety -----------------------------------------------------------------------


def test_cai_dat_links_to_every_setting(h: Harness) -> None:
    h.web_login()
    set_summary(h, "weekly", "18")

    html = h.page("/", tab="settings").text
    page = text_of(html)

    for path in (BUDGETS, SUMMARY, EXPORT, WIPE):
        assert f'href="{path}"' in html
    assert "Tóm tắt Hàng tuần, Chủ nhật lúc 18:00" in page
    assert "Danh mục Sắp có" in page
    assert page.count("Sắp có") == 1


def test_everything_needs_a_session(h: Harness) -> None:
    h.web_login()
    csrf = h.csrf()
    h.client.cookies.clear()
    sent = len(h.messenger.sent)

    for path in (BUDGETS, f"{BUDGETS}/edit", SUMMARY, EXPORT, WIPE):
        assert h.page(path).status_code == 401
    for path in (f"{BUDGETS}/edit", SUMMARY, WIPE):
        assert h.web_post(path, {}, csrf=csrf).status_code == 401
    assert len(h.messenger.sent) == sent


def test_every_change_needs_the_csrf_token(h: Harness) -> None:
    say(h, "cafe 45k")
    h.web_login()
    sent = len(h.messenger.sent)

    for path, data in (
        (f"{BUDGETS}/edit", {"category": "Ăn uống", "amount": "3tr"}),
        (SUMMARY, {"kind": "off"}),
        (WIPE, {}),
    ):
        assert h.web_post(path, data, csrf="forged").status_code == 403

    assert len(h.messenger.sent) == sent
    assert "Chưa có ngân sách nào" in say(h, "/ngansach")[0].text
    assert "21:00" in say(h, "/tomtat")[0].text


def test_back_stays_on_the_app(h: Harness) -> None:
    h.web_login()

    response = set_budget(h, "Ăn uống", "3tr", back="//evil.example")

    assert response.headers["location"] == BUDGETS
    for path, data in ((SUMMARY, {"kind": "off"}), (WIPE, {})):
        response = h.web_post(path, {**data, "back": "//evil.example"})
        assert response.headers["location"] == SETTINGS
    assert "evil" not in h.page(BUDGETS, back="https://evil.example").text


def test_only_saved_changes_are_logged(h: Harness) -> None:
    h.web_login()
    set_budget(h, "Ăn uống", "3tr")
    set_budget(h, "Ăn uống", "không biết")
    set_summary(h, "off")
    h.page(EXPORT)
    request_delete(h)

    kinds = [kind for kind, _ in h.app.interaction_log()]

    assert kinds.count("web_edit") == 2
    assert kinds.count("web") == 1
