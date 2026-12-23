"""Seam 1: the web app, slice S1 (F11, spec #22), driven through the browser edge.

The harness clock starts at 10:00 on Saturday 19/12/2026 in Vietnam: day 19 of 31.
"""

import re

from support import ACCOUNT, TEST_MODE_SECRET, Harness, Sent

REFUSED = "Đường dẫn đã hết hạn hoặc đã được dùng."


def say(h: Harness, text: str) -> list[Sent]:
    before = len(h.messenger.sent)
    assert h.say(text).status_code == 200
    return h.messenger.sent[before:]


def text_of(html: str) -> str:
    """The page as Son reads it: tags dropped, whitespace collapsed."""
    html = re.sub(r"<style>.*?</style>", " ", html, flags=re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def page(h: Harness, **params: str) -> str:
    response = h.page("/", **params)
    assert response.status_code == 200, response.text[:500]
    return text_of(response.text)


# --- login ------------------------------------------------------------------------------------


def test_web_sends_a_one_time_link_button(h: Harness) -> None:
    (reply,) = say(h, "/web")

    assert reply.text == "Đường dẫn vào ứng dụng web (dùng một lần, hết hạn sau 15 phút):"
    assert reply.keyboard is not None
    (button,) = reply.keyboard[0]
    assert button.text == "Mở ứng dụng"
    assert button.url is not None and button.url.startswith("https://testserver/login?t=")
    assert len(button.url.split("t=")[1]) >= 40  # 32 random bytes


def test_opening_the_link_does_not_use_it_only_the_tap_does(h: Harness) -> None:
    link = h.web_link()

    for _ in range(2):  # a link preview or scanner fetching it changes nothing
        opened = h.client.get(link)
        assert opened.status_code == 200
        assert "Vào ứng dụng" in opened.text

    token = link.split("t=")[1]
    tapped = h.client.post("/login", data={"t": token}, follow_redirects=False)
    assert tapped.status_code == 303
    assert tapped.headers["location"] == "/"
    cookie = tapped.headers["set-cookie"].lower()
    assert "secure" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    assert "max-age=2592000" in cookie  # 30 days
    assert "Tổng quan" in page(h)


def test_a_used_link_is_refused(h: Harness) -> None:
    link = h.web_link()
    token = link.split("t=")[1]
    h.client.post("/login", data={"t": token}, follow_redirects=False)
    h.client.cookies.clear()

    assert REFUSED in text_of(h.client.get(link).text)
    again = h.client.post("/login", data={"t": token}, follow_redirects=False)
    assert again.status_code == 401
    assert REFUSED in text_of(again.text)
    assert "Gõ /web trong Telegram để lấy đường dẫn mới." in text_of(again.text)


def test_a_link_expires_after_15_minutes(h: Harness) -> None:
    link = h.web_link()
    h.clock.advance(minutes=15)

    assert REFUSED in text_of(h.client.get(link).text)


def test_a_new_web_link_voids_the_previous_one(h: Harness) -> None:
    first = h.web_link()
    second = h.web_link()

    assert REFUSED in text_of(h.client.get(first).text)
    assert "Vào ứng dụng" in h.client.get(second).text


def test_no_session_shows_the_way_back_in(h: Harness) -> None:
    response = h.page("/")

    assert response.status_code == 401
    assert "Gõ /web trong Telegram để lấy đường dẫn mới." in text_of(response.text)


def test_a_session_lasts_30_days_without_extending(h: Harness) -> None:
    h.web_login()
    h.clock.advance(days=29)
    assert "Tổng quan" in page(h)

    h.clock.advance(days=1)
    assert h.page("/").status_code == 401


def test_dang_xuat_ends_only_this_device(h: Harness) -> None:
    h.web_login()
    phone = dict(h.client.cookies)
    h.client.cookies.clear()
    h.web_login()  # the laptop
    settings = h.page("/", tab="settings").text
    csrf = re.search(r'name="csrf" value="([^"]+)"', settings)
    assert csrf is not None
    assert "Thiết bị này đăng nhập đến 18/01/2027" in text_of(settings)

    out = h.client.post("/logout", data={"csrf": csrf.group(1)})
    assert "Đã đăng xuất trên thiết bị này." in text_of(out.text)
    assert h.page("/").status_code == 401

    h.client.cookies.clear()
    h.client.cookies.update(phone)
    assert h.page("/").status_code == 200


def test_logout_without_the_csrf_token_is_refused(h: Harness) -> None:
    h.web_login()

    assert h.client.post("/logout", data={}).status_code == 403
    assert h.client.post("/logout", data={"csrf": "forged"}).status_code == 403
    assert h.page("/").status_code == 200


def test_dangxuat_ends_every_session(h: Harness) -> None:
    h.web_login()
    phone = dict(h.client.cookies)
    h.web_login()

    (reply,) = say(h, "/dangxuat")

    assert reply.text == "Đã đăng xuất 2 phiên."
    assert h.page("/").status_code == 401
    h.client.cookies.clear()
    h.client.cookies.update(phone)
    assert h.page("/").status_code == 401
    assert say(h, "/dangxuat")[0].text == "Đã đăng xuất 0 phiên."


def test_xoadulieu_ends_every_session(h: Harness) -> None:
    h.web_login()

    say(h, "/xoadulieu")
    say(h, "XOÁ")

    assert h.page("/").status_code == 401


def test_web_and_dangxuat_are_in_help_and_start(h: Harness) -> None:
    (help_reply,) = say(h, "xin chào")
    (start,) = say(h, "/start")
    for text in (help_reply.text, start.text):
        assert "/web" in text and "/dangxuat" in text
    assert "cả trên ứng dụng web" in start.text


# --- Tổng quan --------------------------------------------------------------------------------


def test_month_total_matches_chi(h: Harness) -> None:
    say(h, "phở 90k")
    say(h, "cafe 45k")
    h.web_login()

    (chi,) = say(h, "/chi")
    home = page(h)

    assert chi.text.startswith("Chi tiêu tháng 12/2026: 135.000đ")
    assert "Đã chi tháng này 135.000đ" in home
    assert "Ăn uống 67% 90.000đ" in home and "Cà phê 33% 45.000đ" in home


def test_budgets_are_coloured_by_pace(h: Harness) -> None:
    say(h, "/ngansach ăn uống 1tr")
    say(h, "/ngansach cà phê 200k")
    say(h, "/ngansach đi chợ/siêu thị 100k")
    say(h, "phở 90k")  # 9% on day 19 of 31: on pace
    say(h, "cafe 150k")  # projects to 244.736đ: may go over
    say(h, "siêu thị 120k")  # over
    h.web_login()

    home = page(h)

    assert "Ăn uống 90k / 1tr Đúng nhịp Còn 910k · 70k/ngày" in home
    assert "Cà phê 150k / 200k Có thể vượt 44k Còn 50k · 3k/ngày" in home
    assert "Đi chợ/Siêu thị 120k / 100k Vượt 20k" in home
    assert "Còn 13 ngày" in home


def test_a_past_month_judges_budgets_on_the_final_amount(h: Harness) -> None:
    say(h, "/ngansach ăn uống 1tr")
    say(h, "phở 300k")
    h.clock.advance(days=20)  # 08/01/2027
    h.web_login()

    december = page(h, m="2026-12")

    assert "Đã chi tháng 12/2026 300.000đ" in december
    assert "Ăn uống 300k / 1tr Dư 700k" in december
    assert "Đã hết tháng" in december


def test_review_card_counts_transactions_in_khac(h: Harness) -> None:
    h.classifier.answer = None  # the LLM cannot tell: filed under Khác
    h.bank(content="CK 8812 XYZ", transferAmount=170_000)
    h.web_login()

    home = page(h)

    assert "1 Cần xem lại Đang ở Khác hoặc chờ xác nhận lương. Chạm để sửa." in home
    assert "tab=tx&amp;m=2026-12&amp;kind=review" in h.page("/").text


def test_money_in_and_out_over_a_period(h: Harness) -> None:
    say(h, "12/11 phở 100k")  # November
    say(h, "cafe 50k")  # December
    say(h, "+2tr thiết kế logo")  # Thu nhập
    (moved,) = bank_out(h, 5_000_000, "CHUYEN SANG TIET KIEM")
    h.tap(moved, "Chuyển nội bộ")  # neither in nor out
    (refund,) = say(h, "+20k Minh trả")
    h.tap(refund, "Hoàn tiền")
    h.tap(refund, "Cà phê")  # takes 20k off Cà phê
    h.web_login()

    one = page(h, p="1")
    three = page(h)  # 3 months by default

    assert "Tổng vào và ra Tháng 12/2026" in one
    assert "Tiền vào 2tr Tiền ra 30k Để dành +1,97tr" in one
    assert "Để dành 98% thu nhập" in one
    assert "VÀO TỪ Thu nhập 2tr" in one
    assert "10/2026 – 12/2026 · 3 tháng" in three
    assert "Tiền vào 2tr Tiền ra 130k" in three
    assert "TB/tháng: vào 667k · ra 43k" in three


def test_spending_more_than_income_reads_in_red(h: Harness) -> None:
    say(h, "phở 300k")
    h.web_login()

    assert "Chưa có tiền vào" in page(h, p="1")
    say(h, "+100k bán đồ cũ")
    assert "Chi nhiều hơn thu 200k" in page(h, p="1")


def test_a_custom_range_is_swapped_when_picked_backwards(h: Harness) -> None:
    say(h, "12/10 phở 100k")
    say(h, "cafe 50k")
    h.web_login()

    custom = page(h, p="custom", **{"from": "2026-12", "to": "2026-10"})

    assert "10/2026 – 12/2026 · 3 tháng" in custom
    assert "Tiền ra 150k" in custom
    assert "Từ tháng" in custom and "Đến tháng" in custom


def test_every_preset_period(h: Harness) -> None:
    h.web_login()
    for months, first in (("1", "Tháng 12/2026"), ("6", "7/2026 – 12/2026"), ("12", "1/2026")):
        assert first in page(h, p=months)
    assert "4/2026 – 12/2026 · 9 tháng" in page(h, p="9")


# --- Giao dịch --------------------------------------------------------------------------------


def bank_out(h: Harness, amount: int, content: str) -> list[Sent]:
    return [h.bank(transferAmount=amount, content=content)]


def test_transactions_grouped_by_day_with_totals(h: Harness) -> None:
    say(h, "hôm qua phở 90k")
    say(h, "cafe 45k")
    say(h, "grab 30k")
    h.web_login()

    tx = page(h, tab="tx")

    assert "3 giao dịch Chi 165.000đ · Vào 0đ" in tx
    assert tx.index("Hôm nay, 19/12 −75.000đ") < tx.index("Thứ Sáu, 18/12 −90.000đ")
    assert "Nhập tay" in tx


def test_filters_and_search(h: Harness) -> None:
    say(h, "phở 90k")
    say(h, "cafe highlands 45k")
    say(h, "+2tr thiết kế logo")
    h.web_login()

    assert "1 giao dịch" in page(h, tab="tx", kind="income")
    by_cat = page(h, tab="tx", cat="Cà phê")
    assert "Danh mục: Cà phê Bỏ lọc" in by_cat and "1 giao dịch" in by_cat
    found = page(h, tab="tx", q="HIGHLANDS")
    assert "1 giao dịch" in found and "cafe highlands" in found
    assert "Không có giao dịch nào khớp bộ lọc." in page(h, tab="tx", q="không có")


def test_fifty_per_page_then_more(h: Harness) -> None:
    for i in range(55):
        say(h, f"cafe {i + 1}k")
    h.web_login()

    first = h.page("/", tab="tx").text
    assert first.count("Nhập tay") == 50
    assert "Xem thêm" in first
    more = h.page("/", tab="tx", n="100").text
    assert more.count("Nhập tay") == 55 and "Xem thêm" not in more


def test_memos_are_masked_and_no_account_number_shows(h: Harness) -> None:
    h.bank(content="CK 1234567890 NGUYEN VAN A", transferAmount=170_000)
    h.web_login()

    for tab in ("home", "tx", "tips", "settings"):
        html = h.page("/", tab=tab).text
        assert ACCOUNT not in html and "1234567890" not in html
    assert "CK ****7890 NGUYEN VAN A" in page(h, tab="tx")


# --- Gợi ý ------------------------------------------------------------------------------------


def test_every_saved_goi_y_appears_with_its_next_step(h: Harness) -> None:
    say(h, "/ngansach cà phê 200k")
    say(h, "cafe 170k")  # a Cảnh báo ngân sách
    h.clock.advance(hours=11)  # 21:00
    h.app.run_summary()  # a Tóm tắt with Bước tiếp
    h.web_login()

    tips = page(h, tab="tips")

    for _source, text in h.app.suggestion_log():
        assert text.splitlines()[0] in tips
    assert "Cảnh báo ngân sách 19/12 10:00 Cà phê: đã chi 170.000đ / 200.000đ (85%)." in tips
    assert "Tóm tắt hàng ngày 19/12 21:00" in tips
    assert "Bước tiếp: Cà phê còn 30.000đ cho 13 ngày, khoảng 2.000đ/ngày." in tips
    assert "Đổi giờ hoặc tắt" not in tips


def test_a_month_without_goi_y(h: Harness) -> None:
    h.web_login()

    assert "Chưa có gợi ý nào trong tháng này." in page(h, tab="tips")


# --- the app as a whole -------------------------------------------------------------------------


def test_pages_are_never_indexed_or_cached(h: Harness) -> None:
    h.web_login()
    for response in (h.page("/"), h.page("/login", t="x"), h.page("/", tab="tx")):
        assert response.headers["x-robots-tag"].startswith("noindex")
        assert response.headers["cache-control"] == "no-store"


def test_test_mode_data_never_appears(h: Harness) -> None:
    payload = h.sepay_payload(content="TEST MODE PAYMENT", transferAmount=999_000)
    assert h.post_sepay(payload, secret=TEST_MODE_SECRET, path="/webhooks/sepay-test").status_code
    h.test_app.run_jobs()
    h.web_login()

    assert "TEST MODE PAYMENT" not in page(h, tab="tx")
    assert "999.000đ" not in page(h)


def test_a_web_visit_is_logged_once_a_day(h: Harness) -> None:
    h.web_login()
    page(h)
    page(h, tab="tx")
    h.clock.advance(days=1)
    page(h)

    assert [kind for kind, _ in h.app.interaction_log()].count("web") == 2


def test_cai_dat_lists_what_is_coming_and_ends_with_the_session(h: Harness) -> None:
    h.web_login()

    settings = page(h, tab="settings")

    assert settings.index("Sắp có") < settings.index("Phiên đăng nhập")
    assert "Đổi ngân sách, tóm tắt và các cài đặt khác trong Telegram" in settings
    assert settings.index("Phiên đăng nhập") < settings.index("Đăng xuất")


def test_session_expiry_shown_in_vietnam_time(h: Harness) -> None:
    h.web_login()
    h.clock.advance(hours=1)

    assert "đến 18/01/2027" in page(h, tab="settings")


def test_month_pills_switch_month(h: Harness) -> None:
    say(h, "12/11 phở 100k")
    h.web_login()

    november = page(h, m="2026-11")

    assert "Đã chi tháng 11/2026 100.000đ" in november
    assert "m=2026-11" in h.page("/", m="2026-11").text  # pills and tabs keep the month


def test_six_month_pills_even_without_data(h: Harness) -> None:
    h.web_login()

    html = h.page("/").text

    for month in ("2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"):
        assert f"m={month}" in html
    assert "Th 7" in text_of(html) and "Đã chi tháng 8/2026 0đ" in page(h, m="2026-08")


def test_the_chuyen_noi_bo_filter_totals_what_it_shows(h: Harness) -> None:
    (moved,) = bank_out(h, 5_000_000, "CHUYEN SANG TIET KIEM")
    h.tap(moved, "Chuyển nội bộ")
    say(h, "cafe 45k")
    h.web_login()

    assert "2 giao dịch Chi 45.000đ · Vào 0đ" in page(h, tab="tx")
    assert "1 giao dịch Chi 5.000.000đ · Vào 0đ" in page(h, tab="tx", kind="internal_transfer")


def test_the_review_card_and_the_khac_filter_agree(h: Harness) -> None:
    h.classifier.answer = None
    h.bank(content="CK 8812 XYZ", transferAmount=170_000)
    h.bank(content="CK 9911 ABC", transferAmount=90_000)
    say(h, "+50k khác")  # money in: not something to review
    h.web_login()

    assert "2 Cần xem lại" in page(h)
    assert "2 giao dịch" in page(h, tab="tx", cat="Khác")
    assert "2 giao dịch" in page(h, tab="tx", kind="review")


def test_pages_send_no_referrer(h: Harness) -> None:
    h.web_login()

    assert '<meta name="referrer" content="no-referrer">' in h.page("/").text
