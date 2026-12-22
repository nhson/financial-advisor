"""Seam 1: Ngân sách, Cảnh báo ngân sách and /chi (F4 slice 1, spec #16).

The harness clock starts at 10:00 on 19/12/2026 in Vietnam: 13 days left in December, today counted.
"""

from datetime import timedelta

from support import ACCOUNT, TEST_MODE_SECRET, Harness, Sent, labels

from financial_advisor.domain.categorise import STARTER_CATEGORIES
from financial_advisor.domain.ledger import BankTransaction

ASK_EAT = "Ngân sách Ăn uống mỗi tháng? Gõ số tiền, ví dụ 3tr. Gõ 0 để bỏ."


def say(h: Harness, text: str) -> list[Sent]:
    """Son sends a message; everything the bot sent in answer."""
    before = len(h.messenger.sent)
    assert h.say(text).status_code == 200
    return h.messenger.sent[before:]


def tap(h: Harness, message: Sent, label: str) -> list[Sent]:
    before = len(h.messenger.sent)
    assert h.tap(message, label).status_code == 200
    return h.messenger.sent[before:]


def bank(h: Harness, **overrides: object) -> list[Sent]:
    """A bank transaction arrives by webhook; everything the bot sent about it."""
    before = len(h.messenger.sent)
    assert h.post_sepay(h.sepay_payload(**overrides)).status_code == 200
    h.app.run_jobs()
    return h.messenger.sent[before:]


def set_budget(h: Harness, category_words: str, amount: str) -> Sent:
    (reply,) = say(h, f"/ngansach {category_words} {amount}")
    return reply


# --- setting a budget --------------------------------------------------------------------------


def test_set_a_budget_with_the_buttons(h: Harness) -> None:
    (view,) = say(h, "/ngansach")
    assert view.text.splitlines()[0] == "Ngân sách tháng 12/2026:"
    assert "Chưa có ngân sách nào." in view.text
    assert labels(view) == list(STARTER_CATEGORIES)  # every spending category, Khác included
    assert view.keyboard is not None and all(len(row) <= 2 for row in view.keyboard)

    (ask,) = tap(h, view, "Ăn uống")
    assert ask.text == ASK_EAT

    (done,) = say(h, "3tr")
    assert done.text == "Ngân sách Ăn uống: 3.000.000đ/tháng. Tháng này đã chi 0đ (0%)."

    (view,) = say(h, "/ngansach")
    assert "• Ăn uống: 0đ / 3.000.000đ (0%)" in view.text.splitlines()


def test_ngansach_lists_budgets_and_unbudgeted_spending_only(h: Harness) -> None:
    set_budget(h, "ăn uống", "1tr")
    say(h, "phở 90k")
    say(h, "cafe 45k")

    (view,) = say(h, "/ngansach")

    assert view.text.splitlines() == [
        "Ngân sách tháng 12/2026:",
        "• Ăn uống: 90.000đ / 1.000.000đ (9%)",
        "• Cà phê: 45.000đ (chưa đặt)",
        "",
        "Bấm một danh mục để đặt ngân sách mỗi tháng.",
    ]


def test_shortcut_ignores_accents_and_case(h: Harness) -> None:
    reply = set_budget(h, "AN UONG", "3 triệu")
    assert reply.text.startswith("Ngân sách Ăn uống: 3.000.000đ/tháng.")

    reply = set_budget(h, "di cho", "2tr")  # the part before "/" is enough
    assert reply.text.startswith("Ngân sách Đi chợ/Siêu thị: 2.000.000đ/tháng.")


def test_shortcut_with_an_unknown_category_offers_the_buttons(h: Harness) -> None:
    reply = set_budget(h, "xăng dầu", "2tr")

    assert reply.text == "Mình chưa rõ danh mục nào. Bấm một danh mục để đặt ngân sách."
    assert labels(reply) == list(STARTER_CATEGORIES)


def test_shortcut_without_an_amount_asks_for_it(h: Harness) -> None:
    (ask,) = say(h, "/ngansach ăn uống")
    assert ask.text == ASK_EAT
    (done,) = say(h, "500k")
    assert done.text.startswith("Ngân sách Ăn uống: 500.000đ/tháng.")


def test_zero_removes_the_budget(h: Harness) -> None:
    set_budget(h, "ăn uống", "3tr")

    reply = set_budget(h, "ăn uống", "0")

    assert reply.text == "Đã bỏ ngân sách Ăn uống."
    (view,) = say(h, "/ngansach")
    assert "Chưa có ngân sách nào." in view.text


def test_anything_but_a_bare_amount_cancels_the_wait(h: Harness) -> None:
    (view,) = say(h, "/ngansach")
    tap(h, view, "Ăn uống")

    (reply,) = say(h, "cafe 45k")  # an entry, saved as usual

    assert reply.text.splitlines()[0] == "Đã ghi: −45.000đ · Cà phê"
    (reply,) = say(h, "3tr")  # the wait is over: this is an entry too
    assert reply.text.splitlines()[0] == "Đã ghi: −3.000.000đ · Khác"
    assert "Chưa có ngân sách nào." in say(h, "/ngansach")[0].text


def test_a_command_cancels_the_wait(h: Harness) -> None:
    (view,) = say(h, "/ngansach")
    tap(h, view, "Ăn uống")
    say(h, "/chi")

    (reply,) = say(h, "3tr")

    assert reply.text.startswith("Đã ghi:")


def test_the_wait_lasts_five_minutes(h: Harness) -> None:
    (view,) = say(h, "/ngansach")
    tap(h, view, "Ăn uống")
    h.clock.advance(minutes=6)

    (reply,) = say(h, "3tr")

    assert reply.text.startswith("Đã ghi:")


# --- alerts ------------------------------------------------------------------------------------


def test_alert_at_80_then_100_percent_once_each(h: Harness) -> None:
    set_budget(h, "ăn uống", "1tr")

    assert len(say(h, "phở 700k")) == 1  # 70%: just the reply
    reply, alert = say(h, "phở 100k")  # 80%
    assert reply.text.startswith("Đã ghi:")
    assert alert.text == (
        "Ăn uống: đã chi 800.000đ / 1.000.000đ (80%). "
        "Còn 200.000đ cho 13 ngày, khoảng 15.000đ/ngày."
    )
    assert not alert.silent
    assert len(say(h, "phở 100k")) == 1  # 90%: 80% already sent

    _, alert = say(h, "phở 150k")  # 105%
    assert alert.text == "Ăn uống: đã vượt 50.000đ (1.050.000đ / 1.000.000đ), còn 13 ngày."
    assert labels(alert) == ["Tăng ngân sách"]
    assert len(say(h, "phở 10k")) == 1  # 100% already sent


def test_exactly_100_percent_says_the_budget_is_used_up(h: Harness) -> None:
    set_budget(h, "ăn uống", "1tr")
    _, alert = say(h, "phở 1tr")
    assert alert.text == "Ăn uống: đã dùng hết ngân sách (1.000.000đ / 1.000.000đ), còn 13 ngày."


def test_jumping_past_100_sends_only_the_100_alert(h: Harness) -> None:
    set_budget(h, "ăn uống", "1tr")

    sent = say(h, "phở 1tr2")

    assert len(sent) == 2
    assert sent[1].text.startswith("Ăn uống: đã vượt 200.000đ")
    assert len(say(h, "phở 10k")) == 1  # 80% counts as passed too


def test_bank_transaction_alerts_after_its_message(h: Harness) -> None:
    set_budget(h, "cà phê", "100k")

    message, alert = bank(h, content="HIGHLANDS COFFEE LE LOI", transferAmount=90_000)

    assert message.text.startswith("−90.000đ · Cà phê")
    assert alert.text.startswith("Cà phê: đã chi 90.000đ / 100.000đ (90%).")


def test_changing_the_category_into_a_budget_alerts(h: Harness) -> None:
    set_budget(h, "ăn uống", "110k")
    (reply,) = say(h, "bánh tráng trộn 90k")  # the classifier says Mua sắm

    tap(h, reply, "Đổi danh mục")
    sent = tap(h, reply, "Ăn uống")

    assert [s.text for s in sent] == [
        "Ăn uống: đã chi 90.000đ / 110.000đ (81%). Còn 20.000đ cho 13 ngày, khoảng 1.000đ/ngày."
    ]


def test_several_entries_alert_once_per_category(h: Harness) -> None:
    set_budget(h, "ăn uống", "100k")
    set_budget(h, "cà phê", "50k")

    sent = say(h, "phở 50k\nbún 40k\ncafe 45k")

    assert len(sent) == 3  # the reply, then one alert per category
    assert sent[1].text.startswith("Ăn uống: đã chi 90.000đ")
    assert sent[2].text.startswith("Cà phê: đã chi 45.000đ")


def test_alerts_in_quiet_hours_are_silent(h: Harness) -> None:
    set_budget(h, "ăn uống", "100k")
    h.clock.advance(hours=13)  # 23:00

    reply, alert = say(h, "phở 90k")

    assert not reply.silent  # Son's own entry is answered with sound
    assert alert.silent
    assert "cho 13 ngày" in alert.text  # still 19/12


def test_no_alert_for_a_past_month_or_without_a_budget(h: Harness) -> None:
    assert len(say(h, "phở 900k")) == 1  # no budget yet
    set_budget(h, "ăn uống", "100k")

    assert len(say(h, "12/11 phở 900k")) == 1  # November is over


def test_backfill_never_alerts(h: Harness) -> None:
    set_budget(h, "cà phê", "10k")
    h.api.transactions = [
        BankTransaction(
            account_number=ACCOUNT,
            direction="out",
            amount_vnd=45_000,
            content="HIGHLANDS COFFEE",
            occurred_at=h.clock.now - timedelta(days=1),
            reference_code="FT1",
            balance_vnd=None,
            webhook_id=None,
            api_id="uuid-1",
        )
    ]
    before = len(h.messenger.sent)

    h.app.run_backfill()
    h.app.run_jobs()

    assert len(h.messenger.sent) == before + 1  # the backfill summary only


def test_lowering_spending_never_alerts(h: Harness) -> None:
    set_budget(h, "ăn uống", "100k")
    (reply,) = say(h, "phở 50k")

    before = len(h.messenger.sent)
    h.tap(reply, "Xoá")
    (refund,) = say(h, "+20k Minh trả")
    h.tap(refund, "Hoàn tiền")
    h.tap(refund, "Ăn uống")

    assert len(h.messenger.sent) == before + 1  # only the refund's reply


def test_a_new_month_rearms_the_alerts(h: Harness) -> None:
    set_budget(h, "ăn uống", "1tr")
    assert len(say(h, "phở 900k")) == 2

    h.clock.advance(days=14)  # 2/1/2027: the budget repeats
    _, alert = say(h, "phở 900k")

    assert alert.text.startswith("Ăn uống: đã chi 900.000đ / 1.000.000đ (90%).")
    assert "cho 30 ngày" in alert.text


def test_lowering_a_budget_mid_month_shows_where_it_stands_without_an_alert(h: Harness) -> None:
    set_budget(h, "ăn uống", "2tr")
    say(h, "phở 900k")

    sent = say(h, "/ngansach ăn uống 800k")

    assert [s.text for s in sent] == [
        "Ngân sách Ăn uống: 800.000đ/tháng. Tháng này đã chi 900.000đ (112%)."
    ]
    assert len(say(h, "phở 10k")) == 1  # 80% and 100% count as passed


def test_raising_a_budget_rearms_the_thresholds_ahead(h: Harness) -> None:
    set_budget(h, "ăn uống", "1tr")
    _, alert = say(h, "phở 1tr2")  # 100%

    tap(h, alert, "Tăng ngân sách")
    (done,) = say(h, "2tr")
    assert done.text == "Ngân sách Ăn uống: 2.000.000đ/tháng. Tháng này đã chi 1.200.000đ (60%)."

    _, alert = say(h, "phở 400k")
    assert alert.text.startswith("Ăn uống: đã chi 1.600.000đ / 2.000.000đ (80%).")


def test_a_change_applies_from_this_month_and_past_months_keep_their_limit(h: Harness) -> None:
    set_budget(h, "ăn uống", "1tr")
    say(h, "phở 100k")
    h.clock.advance(days=14)  # January
    set_budget(h, "ăn uống", "2tr")

    (chi,) = say(h, "/chi")
    tap(h, chi, "Tháng trước")

    assert "• Ăn uống: 100.000đ / 1tr (10%)" in h.messenger.last_edit().text.splitlines()


def test_every_alert_is_a_saved_goi_y(h: Harness) -> None:
    set_budget(h, "ăn uống", "1tr")
    sent = say(h, "phở 850k") + say(h, "phở 200k")
    alert_texts = [s.text for s in sent if not s.text.startswith("Đã ghi")]

    assert len(alert_texts) == 2
    assert h.app.suggestion_log() == [("budget_alert", t) for t in alert_texts]


def test_test_mode_keeps_its_own_budgets(h: Harness) -> None:
    set_budget(h, "cà phê", "50k")

    assert len(bank(h, transferAmount=45_000)) == 2  # the real instance alerts
    before = len(h.messenger.sent)
    payload = h.sepay_payload(transferAmount=45_000)
    h.post_sepay(payload, path="/webhooks/sepay-test", secret=TEST_MODE_SECRET)
    h.test_app.run_jobs()
    assert len(h.messenger.sent) == before + 1  # the test instance has no budget


def test_a_back_dated_entry_in_the_same_message_does_not_hide_the_alert(h: Harness) -> None:
    h.clock.advance(days=13)  # 1/1/2027
    set_budget(h, "ăn uống", "100k")

    sent = say(h, "phở 90k\nhôm qua bún 5k")  # the bún is from December

    assert len(sent) == 2
    assert sent[1].text.startswith("Ăn uống: đã chi 90.000đ / 100.000đ (90%).")


def test_no_per_day_figure_when_it_would_round_to_nothing(h: Harness) -> None:
    set_budget(h, "ăn uống", "100k")

    _, alert = say(h, "phở 95k")

    assert alert.text == "Ăn uống: đã chi 95.000đ / 100.000đ (95%). Còn 5.000đ cho 13 ngày."


def test_shortcut_reads_a_two_word_amount(h: Harness) -> None:
    reply = set_budget(h, "ăn uống", "3tr 5")
    assert reply.text.startswith("Ngân sách Ăn uống: 3.500.000đ/tháng.")


def test_an_alert_that_failed_to_send_comes_with_the_retry(h: Harness) -> None:
    set_budget(h, "cà phê", "50k")
    h.messenger.fail_once_containing = "Cà phê: đã chi"

    sent = bank(h, transferAmount=45_000)
    assert [s.text.splitlines()[0] for s in sent] == ["−45.000đ · Cà phê"]

    h.clock.advance(minutes=3)
    before = len(h.messenger.sent)
    h.app.run_jobs()
    assert [s.text for s in h.messenger.sent[before:]][0].startswith("Cà phê: đã chi 45.000đ")


def test_a_reconciled_transaction_alerts(h: Harness) -> None:
    h.app.run_backfill()
    set_budget(h, "cà phê", "50k")
    h.api.transactions = [
        BankTransaction(
            account_number=ACCOUNT,
            direction="out",
            amount_vnd=45_000,
            content="HIGHLANDS COFFEE",
            occurred_at=h.clock.now - timedelta(minutes=30),
            reference_code="FT9",
            balance_vnd=None,
            api_id="uuid-9",
        )
    ]
    before = len(h.messenger.sent)

    h.app.reconcile()
    h.app.run_jobs()

    assert h.messenger.texts()[-1].startswith("Cà phê: đã chi 45.000đ / 50.000đ (90%).")
    assert len(h.messenger.sent) == before + 3  # the reconcile note, the message, the alert


def test_a_refund_turned_into_income_checks_the_category_it_left(h: Harness) -> None:
    set_budget(h, "ăn uống", "100k")
    (refund,) = say(h, "+60k Minh trả")
    h.tap(refund, "Hoàn tiền")
    h.tap(refund, "Ăn uống")
    assert len(say(h, "phở 135k")) == 1  # 75%

    h.tap(refund, "Đổi danh mục")
    sent = tap(h, refund, "Thu nhập")

    assert [s.text for s in sent] == [
        "Ăn uống: đã vượt 35.000đ (135.000đ / 100.000đ), còn 13 ngày."
    ]


def test_deleting_a_refund_checks_its_category(h: Harness) -> None:
    set_budget(h, "ăn uống", "100k")
    (refund,) = say(h, "+60k Minh trả")
    h.tap(refund, "Hoàn tiền")
    h.tap(refund, "Ăn uống")
    say(h, "phở 135k")

    sent = tap(h, refund, "Xoá")

    assert [s.text for s in sent] == [
        "Ăn uống: đã vượt 35.000đ (135.000đ / 100.000đ), còn 13 ngày."
    ]


# --- /chi --------------------------------------------------------------------------------------


def test_chi_shows_this_month_by_category_largest_first(h: Harness) -> None:
    set_budget(h, "ăn uống", "1tr")
    say(h, "phở 90k")
    say(h, "cafe 45k")
    say(h, "grab 32.000")
    (refund,) = say(h, "+20k Minh trả tiền phở")
    h.tap(refund, "Hoàn tiền")
    h.tap(refund, "Ăn uống")
    (transfer,) = bank(h, content="CHUYEN TIEN MOMO", transferAmount=500_000)
    h.tap(transfer, "Chuyển nội bộ")
    say(h, "12/11 phở 77k")  # last month

    (chi,) = say(h, "/chi")

    assert chi.text.splitlines() == [
        "Chi tiêu tháng 12/2026: 147.000đ",
        "• Ăn uống: 70.000đ / 1tr (7%)",
        "• Cà phê: 45.000đ",
        "• Di chuyển: 32.000đ",
    ]
    assert labels(chi) == ["Tháng trước"]

    tap(h, chi, "Tháng trước")
    last = h.messenger.last_edit()
    assert last.text.splitlines() == [
        "Chi tiêu tháng 11/2026: 77.000đ",
        "• Ăn uống: 77.000đ",  # the budget starts in December
    ]
    assert labels(last) == ["Tháng này"]

    tap(h, chi, "Tháng này")
    assert h.messenger.last_edit().text.splitlines()[0] == "Chi tiêu tháng 12/2026: 147.000đ"


def test_chi_for_an_empty_month(h: Harness) -> None:
    (chi,) = say(h, "/chi")
    assert chi.text == "Tháng 12/2026 chưa có chi tiêu nào."
    assert labels(chi) == ["Tháng trước"]


# --- finding it, and data rules -----------------------------------------------------------------


def test_start_and_help_mention_chi_and_ngansach(h: Harness) -> None:
    for text in (say(h, "/start")[0].text, say(h, "xin chào")[0].text):
        assert "• /chi: chi tiêu tháng này theo danh mục." in text
        assert "• /ngansach: xem và đặt ngân sách từng danh mục." in text


def test_xoadulieu_removes_budgets_and_goi_y(h: Harness) -> None:
    set_budget(h, "ăn uống", "100k")
    say(h, "phở 90k")
    assert h.app.suggestion_log()

    say(h, "/xoadulieu")
    say(h, "XOÁ")

    assert h.app.suggestion_log() == []
    assert "Chưa có ngân sách nào." in say(h, "/ngansach")[0].text


def test_interactions_are_logged(h: Harness) -> None:
    (view,) = say(h, "/ngansach")
    tap(h, view, "Ăn uống")
    say(h, "3tr")
    say(h, "/chi")

    assert [kind for kind, _ in h.app.interaction_log()] == [
        "command",
        "button",
        "message",
        "command",
    ]
