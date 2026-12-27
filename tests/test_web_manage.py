"""Seam 1: the web app, slice S2 (F11, spec #25): managing transactions from the browser.

Every action here has a Telegram twin; both go through the same App functions, so a change on
the web learns the same Quy tắc phân loại, sends the same Cảnh báo ngân sách to Telegram and
silently redraws the transaction's Telegram message. The clock starts at 10:00 on 19/12/2026.
"""

import html as entities
import re
from collections.abc import Callable
from typing import Any
from urllib.parse import quote

import pytest
from support import Harness, Sent, labels

LIST = "/?tab=tx&m=2026-12"


def say(h: Harness, text: str) -> list[Sent]:
    before = len(h.messenger.sent)
    assert h.say(text).status_code == 200
    return h.messenger.sent[before:]


def text_of(html: str) -> str:
    html = re.sub(r"<style>.*?</style>", " ", html, flags=re.S)
    return entities.unescape(" ".join(re.sub(r"<[^>]+>", " ", html).split()))


def tx_ids(h: Harness, **params: str) -> list[int]:
    """The transactions listed on Giao dịch, newest first, as links to their pages."""
    html = h.page("/", tab="tx", **params).text
    return [int(i) for i in re.findall(r'href="/tx/(\d+)\?', html)]


def latest(h: Harness) -> int:
    return tx_ids(h)[0]


def detail(h: Harness, tx_id: int, back: str = LIST) -> str:
    response = h.page(f"/tx/{tx_id}", back=back)
    assert response.status_code == 200, response.text[:300]
    return text_of(response.text)


def act(h: Harness, tx_id: int, action: str, category: str = "", back: str = LIST) -> Any:
    data = {"action": action, "back": back}
    if category:
        data["category"] = category
    return h.web_post(f"/tx/{tx_id}", data)


def landed(h: Harness, response: Any) -> str:
    """Follow the redirect after an action; the page Son lands on, as text."""
    assert response.status_code == 303, response.text[:300]
    target = h.client.get(response.headers["location"])
    assert target.status_code == 200
    return text_of(target.text)


def add(h: Harness, **fields: str) -> Any:
    data = {"direction": "out", "amount": "", "memo": "", "day": "2026-12-19"}
    data.update(fields)
    return h.web_post("/tx/new", {"back": LIST, **data})


def bank_out(h: Harness, amount: int, content: str) -> Sent:
    return h.bank(transferAmount=amount, content=content)


# --- the transaction page ----------------------------------------------------------------------


def test_a_row_opens_its_page_with_what_telegram_shows(h: Harness) -> None:
    h.bank(content="HIGHLANDS COFFEE 0912345678", transferAmount=45_000, accumulated=12_455_000)
    h.web_login()

    page = detail(h, latest(h))

    assert "−45.000đ Cà phê" in page
    assert "HIGHLANDS COFFEE ****5678" in page and "0912345678" not in page
    assert "Thứ Bảy, 19/12/2026 10:00" in page
    assert "TPBank cá nhân" in page
    assert "Số dư: 12.455.000đ" in page
    assert "Giao dịch ngân hàng không xoá được" in page
    assert "/xoa" not in h.page(f"/tx/{latest(h)}").text


def test_a_missing_transaction_is_not_found(h: Harness) -> None:
    h.web_login()

    response = h.page("/tx/999", back=LIST)

    assert response.status_code == 404
    assert "Không tìm thấy giao dịch" in text_of(response.text)
    assert f'href="{LIST}"'.replace("&", "&amp;") in response.text


def test_pages_need_a_session(h: Harness) -> None:
    h.bank()
    h.web_login()
    tx_id = latest(h)
    csrf = h.csrf()
    h.client.cookies.clear()

    assert h.page(f"/tx/{tx_id}").status_code == 401
    assert h.page("/tx/new").status_code == 401
    assert h.web_post(f"/tx/{tx_id}", {"action": "internal_transfer"}, csrf=csrf).status_code == 401


# --- Đổi danh mục ------------------------------------------------------------------------------


def test_changing_the_category_learns_redraws_telegram_and_goes_back(h: Harness) -> None:
    msg = bank_out(h, 120_000, "CK 8812 NGUYEN VAN A")  # the classifier says Mua sắm
    h.web_login()
    tx_id = latest(h)
    sends = len(h.messenger.sent)

    back = f"{LIST}&q=nguyen"
    response = act(h, tx_id, "category", "Di chuyển", back=back)

    assert response.headers["location"] == back
    page = landed(h, response)
    assert "Đã đổi sang Di chuyển · lần sau mình nhớ" in page
    assert "Di chuyển" in page
    # Telegram: the same message now shows the new category; nothing new was sent.
    assert len(h.messenger.sent) == sends
    redrawn = h.messenger.last_edit()
    assert redrawn.message_id == msg.message_id
    assert redrawn.text.startswith("−120.000đ · Di chuyển")
    # The rule: the next GRAB payment is sorted without the LLM.
    asked = len(h.classifier.requests)
    assert h.bank(transferAmount=80_000, content="CK 9921 NGUYEN VAN A").text.startswith(
        "−80.000đ · Di chuyển"
    )
    assert len(h.classifier.requests) == asked


def test_the_confirmation_is_shown_once(h: Harness) -> None:
    bank_out(h, 120_000, "CK 8812 NGUYEN VAN A")
    h.web_login()

    assert "Đã đổi sang" in landed(h, act(h, latest(h), "category", "Di chuyển"))
    assert "Đã đổi sang" not in text_of(h.page("/", tab="tx", m="2026-12").text)


def test_web_and_telegram_end_the_same(h: Harness) -> None:
    by_tap = bank_out(h, 120_000, "CK 8812 NGUYEN VAN A")
    h.tap(by_tap, "Đổi danh mục")
    h.tap(by_tap, "Di chuyển")
    tapped = h.messenger.last_edit().text
    by_web = bank_out(h, 120_000, "CK 7731 TRAN THI B")
    h.web_login()

    act(h, latest(h), "category", "Di chuyển")

    assert h.messenger.last_edit().message_id == by_web.message_id
    assert h.messenger.last_edit().text.splitlines()[0] == tapped.splitlines()[0]
    assert [r["Danh mục"] for r in h.export_rows()] == ["Di chuyển", "Di chuyển"]


@pytest.mark.parametrize(
    ("taps", "action", "category"),
    [
        (["Chuyển nội bộ"], "internal_transfer", ""),
        (["Đổi danh mục", "Thu nhập"], "income", ""),
        (["Đổi danh mục", "Lương"], "salary", ""),
        (["Hoàn tiền", "Ăn uống"], "refund", "Ăn uống"),
    ],
)
def test_every_money_in_action_ends_as_its_telegram_twin(
    h: Harness, taps: list[str], action: str, category: str
) -> None:
    by_tap = h.bank(transferType="in", transferAmount=300_000, content="NGUYEN VAN A CK")
    for label in taps:
        h.tap(by_tap, label)
    tapped = h.messenger.last_edit()
    by_web = h.bank(transferType="in", transferAmount=300_000, content="TRAN THI B CK")
    h.web_login()

    act(h, latest(h), action, category)

    redrawn = h.messenger.last_edit()
    assert redrawn.message_id == by_web.message_id
    assert redrawn.text.splitlines()[0] == tapped.text.splitlines()[0]
    assert labels(redrawn) == labels(tapped)
    web_row, tap_row = h.export_rows()[::-1][:2]
    assert (web_row["Loại"], web_row["Danh mục hoàn tiền"]) == (
        tap_row["Loại"],
        tap_row["Danh mục hoàn tiền"],
    )


def test_xoa_ends_as_its_telegram_twin(h: Harness) -> None:
    (by_tap,) = say(h, "cafe 45k")
    h.tap(by_tap, "Xoá")
    tapped = h.messenger.last_edit().text
    (by_web,) = say(h, "trà sữa 45k")
    h.web_login()

    act(h, latest(h), "delete")

    assert h.messenger.last_edit().message_id == by_web.message_id
    assert h.messenger.last_edit().text == tapped.replace("cafe", "trà sữa")
    assert h.export_rows() == []


def test_a_memo_without_words_learns_nothing(h: Harness) -> None:
    say(h, "45k")
    h.web_login()

    page = landed(h, act(h, latest(h), "category", "Ăn uống"))

    assert "Đã đổi sang Ăn uống" in page and "lần sau mình nhớ" not in page


def test_a_web_change_into_a_budget_alerts_in_telegram(h: Harness) -> None:
    say(h, "/ngansach ăn uống 110k")
    say(h, "bánh tráng trộn 90k")  # the classifier says Mua sắm
    h.web_login()
    sends = len(h.messenger.sent)

    page = landed(h, act(h, latest(h), "category", "Ăn uống"))

    (alert,) = h.messenger.sent[sends:]
    assert alert.text.startswith("Ăn uống: đã chi 90.000đ / 110.000đ (81%).")
    assert "đã chi 90.000đ" not in page  # the alert lives in Telegram only


def test_chuyen_noi_bo_on_money_out(h: Harness) -> None:
    bank_out(h, 5_000_000, "CHUYEN SANG TIET KIEM")
    h.web_login()

    page = landed(h, act(h, latest(h), "internal_transfer"))

    assert "Đã ghi là Chuyển nội bộ · lần sau mình nhớ" in page
    assert h.messenger.last_edit().text.startswith("−5.000.000đ · Chuyển nội bộ")
    assert h.bank(transferAmount=3_000_000, content="CHUYEN SANG TIET KIEM").text.startswith(
        "−3.000.000đ · Chuyển nội bộ"
    )


def test_an_unknown_category_or_a_wrong_action_changes_nothing(h: Harness) -> None:
    bank_out(h, 120_000, "CK 8812 NGUYEN VAN A")
    h.web_login()
    tx_id = latest(h)
    edits = len(h.messenger.edits)

    for response in (
        act(h, tx_id, "category", "Không có"),
        act(h, tx_id, "salary"),  # money out cannot be Lương
        act(h, tx_id, "nonsense"),
    ):
        assert response.headers["location"].startswith(f"/tx/{tx_id}?")
    assert len(h.messenger.edits) == edits
    assert h.export_rows()[0]["Danh mục"] == "Mua sắm"


# --- money in ----------------------------------------------------------------------------------


def test_money_in_kinds_learn_but_a_refund_does_not(h: Harness) -> None:
    h.bank(transferType="in", transferAmount=300_000, content="MINH CHUYEN TIEN AN")
    h.web_login()
    tx_id = latest(h)

    assert "Đã ghi là Hoàn tiền · Ăn uống" in landed(h, act(h, tx_id, "refund", "Ăn uống"))
    assert "lần sau mình nhớ" not in text_of(h.page("/").text)
    again = h.bank(transferType="in", transferAmount=200_000, content="MINH CHUYEN TIEN AN")
    assert again.text.startswith("+200.000đ · Thu nhập")  # no rule from a refund

    assert "Đã ghi là Thu nhập · lần sau mình nhớ" in landed(h, act(h, tx_id, "income"))
    assert [r["Loại"] for r in h.export_rows()] == ["Thu nhập", "Thu nhập"]


def test_a_refund_lowers_spending_and_removing_it_alerts(h: Harness) -> None:
    say(h, "/ngansach ăn uống 100k")
    h.bank(transferType="in", transferAmount=50_000, content="MINH TRA TIEN PHO")
    h.web_login()
    refund_id = latest(h)
    act(h, refund_id, "refund", "Ăn uống")
    say(h, "phở 120k")  # 70k after the refund: no alert yet
    sends = len(h.messenger.sent)

    landed(h, act(h, refund_id, "income"))  # the refund is gone: Ăn uống back to 120k

    assert any(s.text.startswith("Ăn uống: đã vượt") for s in h.messenger.sent[sends:])


def test_the_salary_question_on_the_web(h: Harness) -> None:
    msg = h.bank(transferType="in", transferAmount=20_000_000, content="CONG TY ABC TRA LUONG T12")
    h.web_login()
    tx_id = latest(h)

    listed = text_of(h.page("/", tab="tx").text)
    assert "Lương?" in listed
    assert "1 Cần xem lại" in text_of(h.page("/").text)
    assert "Đây có phải lương không? Đúng, là lương Không" in detail(h, tx_id)

    page = landed(h, act(h, tx_id, "salary"))

    assert "Đã ghi là Lương · lần sau mình nhớ" in page
    redrawn = h.messenger.last_edit()
    assert redrawn.message_id == msg.message_id
    assert redrawn.text.splitlines()[0] == "+20.000.000đ · Lương"
    assert "Đúng, là lương" not in labels(redrawn)
    assert "Lương?" not in text_of(h.page("/", tab="tx").text)
    assert "Cần xem lại" not in text_of(h.page("/").text)


def test_answering_in_telegram_settles_it_on_the_web(h: Harness) -> None:
    msg = h.bank(transferType="in", transferAmount=8_000_000, content="BAN XE MAY CU")
    h.tap(msg, "Không")
    h.web_login()

    assert "Đây có phải lương không?" not in detail(h, latest(h))
    assert "Lương?" not in text_of(h.page("/", tab="tx").text)


# --- Cần xem lại -------------------------------------------------------------------------------


def test_review_card_opens_the_list_and_fixing_empties_it(h: Harness) -> None:
    h.classifier.answer = None  # the LLM cannot tell: filed under Khác
    bank_out(h, 170_000, "CK 8812 XYZ")
    h.bank(transferType="in", transferAmount=20_000_000, content="CONG TY ABC TRA LUONG T12")
    say(h, "cafe 45k")
    h.web_login()

    home = h.page("/").text
    assert "2 Cần xem lại" in text_of(home)
    assert "tab=tx&amp;m=2026-12&amp;kind=review" in home
    review = f"{LIST}&kind=review"
    first, second = tx_ids(h, m="2026-12", kind="review")

    page = landed(h, act(h, second, "category", "Mua sắm", back=review))
    assert "1 giao dịch" in page
    page = landed(h, act(h, first, "income", back=review))
    assert "0 giao dịch" in page and "Không có giao dịch nào khớp bộ lọc." in page


# --- Xoá ---------------------------------------------------------------------------------------


def test_xoa_asks_once_then_deletes_and_redraws_the_telegram_reply(h: Harness) -> None:
    (reply,) = say(h, "cafe 45k")
    h.web_login()
    tx_id = latest(h)
    assert f"/tx/{tx_id}/xoa" in h.page(f"/tx/{tx_id}", back=LIST).text

    confirm = text_of(h.page(f"/tx/{tx_id}/xoa", back=LIST).text)
    assert "Xoá khoản này? −45.000đ · cafe" in confirm
    assert "Huỷ" in confirm
    assert h.export_rows()  # nothing deleted by looking

    page = landed(h, act(h, tx_id, "delete"))

    assert "Đã xoá: −45.000đ · cafe" in page
    assert h.messenger.last_edit().message_id == reply.message_id
    assert h.messenger.last_edit().text == "Đã xoá: −45.000đ · cafe"
    assert h.export_rows() == []
    assert h.page(f"/tx/{tx_id}").status_code == 404


def test_a_second_tap_on_xoa_says_it_is_gone(h: Harness) -> None:
    say(h, "cafe 45k")
    say(h, "phở 60k")
    h.web_login()
    tx_id = next(i for i in tx_ids(h) if "cafe" in detail(h, i))
    act(h, tx_id, "delete")
    edits = len(h.messenger.edits)

    page = landed(h, act(h, tx_id, "delete"))

    assert "Khoản này không còn nữa." in page
    assert [row["Số tiền (VND)"] for row in h.export_rows()] == ["60000"]
    assert len(h.messenger.edits) == edits


def test_the_page_does_not_wait_for_telegram_to_redraw(h: Harness) -> None:
    say(h, "cafe 45k")
    h.web_login()
    tx_id = latest(h)
    waiting: list[Callable[[], None]] = []
    h.app.aside = waiting.append  # Telegram is slow: nothing sent aside has run yet
    edits = len(h.messenger.edits)

    assert "Đã đổi sang Mua sắm" in landed(h, act(h, tx_id, "category", "Mua sắm"))
    assert "Đã xoá: −45.000đ · cafe" in landed(h, act(h, tx_id, "delete"))
    assert len(h.messenger.edits) == edits

    for work in waiting:
        work()
    assert "Mua sắm" in h.messenger.edits[-2].text
    assert h.messenger.last_edit().text == "Đã xoá: −45.000đ · cafe"


def test_a_bank_transaction_cannot_be_deleted(h: Harness) -> None:
    h.bank()
    h.web_login()
    tx_id = latest(h)

    confirm = h.page(f"/tx/{tx_id}/xoa", back=LIST)
    assert confirm.status_code == 200  # sent back to its page, which has no Xoá
    assert "Giao dịch ngân hàng không xoá được" in text_of(confirm.text)
    response = act(h, tx_id, "delete")

    assert response.headers["location"].startswith(f"/tx/{tx_id}?")
    assert len(h.export_rows()) == 1


def test_deleting_a_refund_re_checks_its_budget(h: Harness) -> None:
    say(h, "/ngansach ăn uống 100k")
    say(h, "Minh trả +50k")
    h.web_login()
    refund_id = latest(h)
    act(h, refund_id, "refund", "Ăn uống")
    say(h, "phở 120k")  # 70k after the refund: no alert yet
    sends = len(h.messenger.sent)

    act(h, refund_id, "delete")

    assert any(s.text.startswith("Ăn uống: đã vượt") for s in h.messenger.sent[sends:])


# --- possible duplicates -----------------------------------------------------------------------


def test_duplicates_show_on_both_pages_and_xoa_from_the_bank_page(h: Harness) -> None:
    say(h, "cafe 45k")  # 10:00
    h.clock.advance(minutes=2)
    msg = h.bank(content="HIGHLANDS COFFEE LE LOI", transferAmount=45_000)
    h.web_login()
    bank_id, manual_id = tx_ids(h)

    bank_page = detail(h, bank_id)
    assert "Có thể trùng với khoản nhập tay 'cafe' lúc 10:00" in bank_page
    assert "Xoá khoản nhập tay" in bank_page
    assert "Có thể trùng với giao dịch TPBank lúc 10:02" in detail(h, manual_id)

    here = f"/tx/{bank_id}?back={quote(LIST, safe='')}"
    bank_html = h.page(f"/tx/{bank_id}", back=LIST).text
    assert f"/tx/{manual_id}/xoa?back={quote(here, safe='')}" in bank_html
    page = landed(h, act(h, manual_id, "delete", back=here))

    assert "Đã xoá: −45.000đ · cafe" in page
    assert "Có thể trùng" not in page
    edits = {e.message_id: e for e in h.messenger.edits}
    assert "Có thể trùng" not in edits[msg.message_id].text
    assert "Xoá khoản nhập tay" not in labels(edits[msg.message_id])


# --- + Thêm khoản nhập tay ----------------------------------------------------------------------


def test_adding_an_entry_opens_its_page_and_sends_nothing_to_telegram(h: Harness) -> None:
    h.web_login()
    sends = len(h.messenger.sent)

    response = add(h, amount="45k", memo="bánh mì")

    assert response.headers["location"].startswith("/tx/")
    page = landed(h, response)
    assert "Đã ghi: −45.000đ · Mua sắm" in page  # the classifier's answer
    assert "lần sau mình nhớ" not in page  # Tự động teaches nothing
    assert "Nhập tay" in page and "Xoá" in page
    assert len(h.messenger.sent) == sends
    h.classifier.answer = "Giải trí"  # Tự động taught no rule: the LLM is asked again
    (reply,) = say(h, "bánh mì 20k")
    assert reply.text.startswith("Đã ghi: −20.000đ · Giải trí")
    row = h.export_rows()[0]
    assert (row["Số tiền (VND)"], row["Nội dung"], row["Nguồn"]) == ("45000", "bánh mì", "Nhập tay")
    assert h.classifier.requests[-1].memo == "bánh mì"


def test_the_form_reads_amounts_like_the_bot(h: Harness) -> None:
    h.web_login()

    for typed, expected in (("2tr", "2000000"), ("1tr2", "1200000"), ("45.000", "45000")):
        landed(h, add(h, amount=typed, memo="x"))
        assert h.export_rows()[-1]["Số tiền (VND)"] == expected


def test_picking_a_category_learns_a_rule(h: Harness) -> None:
    h.web_login()

    page = landed(h, add(h, amount="30k", memo="gửi xe", category="Di chuyển"))

    assert "Đã ghi: −30.000đ · Di chuyển · lần sau mình nhớ" in page
    asked = len(h.classifier.requests)
    (reply,) = say(h, "gửi xe 5k")
    assert reply.text.startswith("Đã ghi: −5.000đ · Di chuyển")
    assert len(h.classifier.requests) == asked


def test_a_past_day_keeps_the_time_and_the_future_is_refused(h: Harness) -> None:
    h.web_login()

    landed(h, add(h, amount="90k", memo="phở", day="2026-11-30"))
    future = add(h, amount="90k", memo="phở", day="2026-12-20")

    assert h.export_rows()[0]["Ngày giờ"].startswith("2026-11-30 10:00")
    assert future.status_code == 400
    page = text_of(future.text)
    assert "Không ghi được ngày trong tương lai." in page
    assert 'value="90k"' in future.text and 'value="phở"' in future.text


def test_form_errors_sit_next_to_the_field(h: Harness) -> None:
    h.web_login()

    missing = add(h, amount="", memo="cafe")
    zero = add(h, amount="0", memo="cafe")
    refund = add(h, direction="in", amount="50k", memo="Minh trả", kind="refund")

    assert "Nhập số tiền, ví dụ 45k, 2tr hoặc 45.000." in text_of(missing.text)
    assert "Số tiền phải lớn hơn 0." in text_of(zero.text)
    assert "Hoàn tiền: chọn danh mục được hoàn." in text_of(refund.text)
    assert 'aria-invalid="true"' in refund.text
    assert all(r.status_code == 400 for r in (missing, zero, refund))
    assert h.export_rows() == []


def test_money_in_on_the_form(h: Harness) -> None:
    h.web_login()

    auto = landed(h, add(h, direction="in", amount="100k", memo="bán sách cũ"))
    refund = landed(
        h, add(h, direction="in", amount="50k", memo="Minh trả", kind="refund", category="Ăn uống")
    )
    salary = landed(h, add(h, direction="in", amount="15tr", memo="lương freelance", kind="salary"))

    assert "Đã ghi: +100.000đ · Thu nhập" in auto and "lần sau mình nhớ" not in auto
    assert "Đã ghi: +50.000đ · Hoàn tiền · Ăn uống" in refund and "lần sau" not in refund
    assert "Đã ghi: +15.000.000đ · Lương · lần sau mình nhớ" in salary
    assert [(r["Loại"], r["Danh mục hoàn tiền"]) for r in h.export_rows()] == [
        ("Thu nhập", ""),
        ("Hoàn tiền", "Ăn uống"),
        ("Lương", ""),
    ]


def test_when_the_llm_is_down_the_entry_lands_in_khac(h: Harness) -> None:
    h.web_login()
    h.classifier.fail_next = 1

    page = landed(h, add(h, amount="70k", memo="đồ lặt vặt"))

    assert "Đã ghi: −70.000đ · Khác (chưa phân loại được, chọn danh mục bên dưới)" in page


def test_a_web_entry_can_tip_a_budget(h: Harness) -> None:
    say(h, "/ngansach ăn uống 100k")
    h.web_login()
    sends = len(h.messenger.sent)

    landed(h, add(h, amount="90k", memo="phở", category="Ăn uống"))

    (alert,) = h.messenger.sent[sends:]
    assert alert.text.startswith("Ăn uống: đã chi 90.000đ / 100.000đ (90%).")


def test_a_later_bank_payment_flags_the_web_entry(h: Harness) -> None:
    h.web_login()
    landed(h, add(h, amount="45k", memo="cafe"))
    h.clock.advance(minutes=5)

    msg = h.bank(content="HIGHLANDS COFFEE LE LOI", transferAmount=45_000)

    assert "Có thể trùng với khoản nhập tay 'cafe' lúc 10:00" in msg.text
    assert "Xoá khoản nhập tay" in labels(msg)


# --- safety and bookkeeping --------------------------------------------------------------------


def test_writes_need_the_csrf_token(h: Harness) -> None:
    bank_out(h, 120_000, "CK 8812 NGUYEN VAN A")
    h.web_login()
    tx_id = latest(h)

    for path, data in (
        (f"/tx/{tx_id}", {"action": "category", "category": "Di chuyển"}),
        ("/tx/new", {"amount": "45k", "memo": "cafe"}),
    ):
        assert h.web_post(path, data, csrf="").status_code == 403
        assert h.web_post(path, data, csrf="wrong").status_code == 403
    assert [r["Danh mục"] for r in h.export_rows()] == ["Mua sắm"]


def test_back_never_leaves_the_app(h: Harness) -> None:
    bank_out(h, 120_000, "CK 8812 NGUYEN VAN A")
    h.web_login()
    tx_id = latest(h)

    for evil in ("https://evil.example/", "//evil.example/", "/\\evil.example"):
        response = act(h, tx_id, "internal_transfer", back=evil)
        assert response.headers["location"] == "/?tab=tx"


def test_web_changes_are_logged(h: Harness) -> None:
    bank_out(h, 120_000, "CK 8812 NGUYEN VAN A")
    h.web_login()
    act(h, latest(h), "category", "Di chuyển")
    landed(h, add(h, amount="45k", memo="cafe"))
    act(h, latest(h), "delete")

    kinds = [kind for kind, _ in h.app.interaction_log()]
    assert kinds.count("web_edit") == 2
    assert kinds.count("manual_entry") == 1


def test_giao_dich_offers_thêm(h: Harness) -> None:
    h.web_login()

    html = h.page("/", tab="tx", m="2026-12").text

    assert "Thêm khoản nhập tay" in text_of(html)
    assert 'href="/tx/new?back=' in html
    form = h.page("/tx/new", back=LIST)
    assert form.status_code == 200
    page = text_of(form.text)
    for label in ("Tiền ra", "Tiền vào", "Số tiền", "Nội dung", "Ngày", "Danh mục", "Loại"):
        assert label in page
    assert 'max="2026-12-19"' in form.text


def test_telegram_refusing_the_edit_does_not_fail_the_web_change(h: Harness) -> None:
    bank_out(h, 120_000, "CK 8812 NGUYEN VAN A")
    h.web_login()
    h.messenger.refuse_edits = True

    page = landed(h, act(h, latest(h), "category", "Di chuyển"))

    assert "Đã đổi sang Di chuyển · lần sau mình nhớ" in page
    assert h.export_rows()[0]["Danh mục"] == "Di chuyển"


def test_a_stale_telegram_button_acts_on_the_current_state(h: Harness) -> None:
    (reply,) = say(h, "cafe 45k")
    h.web_login()
    act(h, latest(h), "delete")

    edits = len(h.messenger.edits)

    # Buttons still showing on an old copy of the message: nothing left for them to act on.
    for label in ("Xoá", "Đổi danh mục"):
        data = next(b.data for row in reply.keyboard or [] for b in row if b.text == label)
        callback = {
            "id": f"cb-{label}",
            "from": {"id": reply.chat_id, "is_bot": False, "first_name": "Son"},
            "message": {"message_id": reply.message_id, "chat": {"id": reply.chat_id}},
            "data": data,
        }
        assert h._post_update({"callback_query": callback}).status_code == 200

    assert h.export_rows() == []
    assert len(h.messenger.edits) == edits
