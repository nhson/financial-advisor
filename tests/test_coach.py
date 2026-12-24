"""Seam 1: the coach answers questions about Chi tiêu, within its limits (F1.2, #40, ADR 0004).
The other lookups and follow-up questions are in test_coach_lookups.py.

The clock starts at 10:00 on Saturday 19/12/2026.
"""

import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from support import COACH_ANSWER, OWNER_ID, TELEGRAM_SECRET, Harness, Sent, labels

from financial_advisor.ports import CoachStep, LookupRequest, MessageKind

UNAVAILABLE = "Mình chưa trả lời được lúc này. Thử lại sau ít phút, hoặc xem /chi và /ngansach."
ASK = "tháng này tiêu bao nhiêu?"


def say(h: Harness, text: str) -> Sent:
    before = len(h.messenger.sent)
    assert h.say(text).status_code == 200
    assert len(h.messenger.sent) == before + 1, h.messenger.texts()[before:]
    return h.messenger.last()


def spend(h: Harness, text: str) -> None:
    assert say(h, text).text.startswith("Đã ghi")


def look(first: str = "2026-12-01", last: str = "2026-12-31", category: str = "") -> CoachStep:
    args = {"first": first, "last": last, "category": category}
    return CoachStep(lookups=(LookupRequest("chi_tieu", args),))


def answer(text: str) -> CoachStep:
    return CoachStep(answer=text)


def deliver(h: Harness, update_id: int, text: str) -> int:
    """Without waiting for the coach."""
    message = {
        "message_id": 1,
        "from": {"id": OWNER_ID},
        "chat": {"id": OWNER_ID, "type": "private"},
        "date": int(h.clock.now.timestamp()),
        "text": text,
    }
    headers = {"X-Telegram-Bot-Api-Secret-Token": TELEGRAM_SECRET}
    update = {"update_id": update_id, "message": message}
    return int(h.client.post("/webhooks/telegram", json=update, headers=headers).status_code)


# --- answers from real figures ------------------------------------------------------------------


def test_a_question_gets_an_answer_from_the_figures(h: Harness) -> None:
    spend(h, "cafe 45k")
    spend(h, "phở 60k")
    h.coach.script = [look(), answer("Tháng này bạn tiêu 105.000đ, nhiều nhất là Ăn uống.")]

    assert say(h, ASK).text == "Tháng này bạn tiêu 105.000đ, nhiều nhất là Ăn uống."

    first, second = h.coach.requests
    assert (first.question, first.today.isoformat()) == (ASK, "2026-12-19")
    assert first.results == ()
    (result,) = second.results
    assert "105.000đ" in result.text
    assert "Ăn uống: 60.000đ" in result.text and "Cà phê: 45.000đ" in result.text
    assert h.messenger.typing and set(h.messenger.typing) == {OWNER_ID}
    assert h.app.suggestion_log() == []


def figures(h: Harness, step: CoachStep) -> str:
    """What the lookup gave the model."""
    h.coach.requests.clear()
    h.coach.script = [step, answer("Xong.")]
    say(h, ASK)
    return h.coach.requests[-1].results[0].text


def test_the_figures_match_chi_with_refunds_transfers_and_renames(h: Harness) -> None:
    spend(h, "cafe 100k")
    spend(h, "phở 200k")
    refund = say(h, "+50k Minh trả")
    h.tap(refund, "Hoàn tiền")
    h.tap(refund, "Ăn uống")
    bank = h.bank(content="CHUYEN MOMO", transferAmount=2_000_000)
    h.tap(bank, "Chuyển nội bộ")
    h.web_login()
    page = h.client.get("/settings/categories").text
    coffee = page.split("Cà phê")[0].rsplit("/settings/categories/", 1)[1].split('"')[0]
    h.web_post(f"/settings/categories/{coffee}", {"action": "save", "name": "Đồ uống", "icon": ""})
    h.web_post(f"/settings/categories/{coffee}", {"action": "hide"})

    chi = say(h, "/chi").text
    text = figures(h, look())

    assert "Chi tiêu tháng 12/2026: 250.000đ" in chi
    assert "250.000đ" in text.splitlines()[0]
    for line in ("Ăn uống: 150.000đ", "Đồ uống: 100.000đ"):
        assert line in chi and line in text
    assert "2.000.000" not in text and "Minh" not in text and "MOMO" not in text


def test_one_category_by_an_unaccented_name(h: Harness) -> None:
    spend(h, "cafe 45k")
    spend(h, "phở 60k")
    text = figures(h, look(category="ca phe"))
    assert "Cà phê" in text and "45.000đ" in text and "60.000đ" not in text


def test_days_are_vietnam_days(h: Harness) -> None:
    spend(h, "hôm qua cafe 45k")
    spend(h, "cafe 30k")
    assert "45.000đ" in figures(h, look("2026-12-18", "2026-12-18"))
    assert "30.000đ" in figures(h, look("2026-12-19", "2026-12-19"))


def test_an_empty_period_says_since_when_there_is_data(h: Harness) -> None:
    spend(h, "cafe 45k")
    text = figures(h, look("2026-10-01", "2026-10-31"))
    assert "0đ" in text and "19/12/2026" in text


@pytest.mark.parametrize(
    "bad",
    [
        look("2026-02-30", "2026-03-01"),
        look("2026-12-31", "2026-12-01"),
        look("2027-01-01", "2027-01-31"),
        look(category="Du thuyền"),
        CoachStep(lookups=(LookupRequest("chi_tieu", {}),)),
        CoachStep(lookups=(LookupRequest("xoa_het", {"first": "2026-12-01"}),)),
    ],
)
def test_a_bad_lookup_is_an_error_for_the_model_only(h: Harness, bad: CoachStep) -> None:
    spend(h, "cafe 45k")
    h.coach.script = [bad, look(), answer("Bạn tiêu 45k.")]

    assert say(h, ASK).text == "Bạn tiêu 45k."

    assert h.coach.requests[1].results[0].text.startswith("Lỗi")
    assert len(h.export_rows()) == 1


# --- the check on amounts -----------------------------------------------------------------------

SPENT = 2_347_500


@pytest.mark.parametrize(
    "text",
    [
        "Bạn tiêu 2.347.500đ.",
        "Bạn tiêu 2.347.500 đồng.",
        "Bạn tiêu khoảng 2,3 triệu.",
        "Bạn tiêu khoảng 2,35tr.",
        "Khoảng 2tr3 nhé.",
        "Bạn tiêu 2 triệu 348 nghìn.",
        "Khoảng 2 triệu, tức 100% ở Mua sắm, 1 khoản trong 19 ngày của tháng 12/2026.",
        "Bạn hỏi về 5 triệu; tháng này đã tiêu 2,3 triệu.",
        "Khoảng 23 trăm nghìn.",
        "Không có số nào ở đây.",
        "Mua sắm chiếm một tỷ lệ lớn. Trong tháng 12 tỷ lệ đó là 100%.",
        "Tính đến ngày 19 đồng thời là cuối tuần, bạn tiêu **2,3 triệu**.",
        "Từ 1/12 đến 19/12/2026: 2tr3đ, 1 khoản; top 1 là Mua sắm.",
        "Bạn tiêu 2,3 triệu 1 khoản.",
        "Bạn tiêu 2.347.500đ/tháng.",
        "1. Mua sắm 2,3tr\n2. Hết.",
    ],
)
def test_right_amounts_pass(h: Harness, text: str) -> None:
    h.bank(content="LAPTOP CU", transferAmount=SPENT)
    h.coach.script = [look(), answer(text)]
    h.reader.answer = MessageKind.QUESTION
    assert say(h, "đã tiêu bao nhiêu, mua nổi máy 5tr không?").text == text
    assert len(h.coach.requests) == 2


@pytest.mark.parametrize(
    "text",
    [
        "Bạn tiêu 2.347.000đ.",
        "Bạn tiêu 2,4 triệu.",
        "Bạn tiêu 3 triệu.",
        "Còn lại 7.652.500đ.",
        "Bạn tiêu 2,3 tỷ.",
        "Trung bình 123k mỗi ngày.",
        "Bạn tiêu hai triệu.",
        "Bạn tiêu 2 triệu rưỡi.",
        "Bạn tiêu 2347000 thôi.",
        "Bạn tiêu 0 triệu.",
        "Đã dùng 2,3 triệu/3 triệu.",
        "Bạn tiêu 2 triệu 9.",
        "Bạn tiêu 2 triệu 900.",
        "Đã tiêu 2.347.500/9.000.000.",
        "Bạn tiêu 5 chục triệu.",
        "Bạn tiêu 9 trăm triệu.",
        "Tháng 12 chín triệu nhé.",
        "Bạn tiêu 9trđ.",
        "Bạn tiêu 900kđ.",
        "Bạn tiêu 9M.",
        "Bạn tiêu 9 củ.",
        "Bạn tiêu **9** triệu.",
        "Bạn tiêu VND9.000.000.",
        "Bạn tiêu chín trăm đồng.",
        "Bạn tiêu 9000 thôi.",
        "Bạn tiêu tầm 2,9 thôi.",
    ],
)
def test_a_wrong_amount_is_rewritten_once(h: Harness, text: str) -> None:
    h.bank(content="LAPTOP CU", transferAmount=SPENT)
    h.coach.script = [look(), answer(text), answer("Bạn tiêu 2,3 triệu.")]

    assert say(h, ASK).text == "Bạn tiêu 2,3 triệu."

    assert h.coach.requests[2].correction and text in h.coach.requests[2].correction


def test_wrong_twice_sends_the_plain_figures(h: Harness) -> None:
    spend(h, "cafe 45k")
    h.coach.script = [look(), answer("Bạn tiêu 9 triệu.")]

    text = say(h, ASK).text

    assert "9 triệu" not in text
    assert "45.000đ" in text and "Cà phê" in text
    assert len(h.coach.requests) == 3


def test_an_invented_amount_without_any_lookup_is_never_sent(h: Harness) -> None:
    h.coach.script = [answer("Bạn tiêu 9 triệu.")]
    assert say(h, ASK).text == UNAVAILABLE


def test_an_amount_from_the_question_may_be_repeated(h: Harness) -> None:
    h.coach.script = [answer("Điện thoại 5 triệu thì mình chưa tính được.")]
    h.reader.answer = MessageKind.QUESTION
    assert "5 triệu" in say(h, "có nên mua máy 5tr không?").text


# --- failures and time --------------------------------------------------------------------------


def test_one_failure_is_tried_again(h: Harness) -> None:
    h.coach.fail_next = 1
    assert say(h, ASK).text == COACH_ANSWER


@pytest.mark.parametrize("unusable", [False, True])
def test_two_failures_say_so(h: Harness, unusable: bool) -> None:
    if unusable:
        h.coach.script = [None]
    else:
        h.coach.fail_next = 2
    assert say(h, ASK).text == UNAVAILABLE
    assert len(h.coach.requests) == 2


def test_at_most_four_calls_per_question(h: Harness) -> None:
    spend(h, "cafe 45k")
    h.coach.script = [look()]
    assert "45.000đ" in say(h, ASK).text  # it never got to an answer: the plain figures
    assert len(h.coach.requests) == 4


def slowly(gate: threading.Event, step: CoachStep) -> Callable[[], CoachStep]:
    def wait() -> CoachStep:
        assert gate.wait(timeout=10)
        return step

    return wait


def test_a_slow_model_is_cut_off(h: Harness) -> None:
    gate = threading.Event()
    h.coach.script = [slowly(gate, answer("Muộn rồi."))]
    h.app.coach.answer_seconds = 0.1

    assert say(h, ASK).text == UNAVAILABLE

    gate.set()
    h.app.coach.wait()
    assert "Muộn rồi." not in h.messenger.texts()


def test_the_update_is_accepted_and_the_rest_goes_on_while_it_thinks(h: Harness) -> None:
    gate = threading.Event()
    h.coach.script = [slowly(gate, answer("Một.")), answer("Hai.")]

    assert deliver(h, 900, ASK) == 200
    assert deliver(h, 901, "còn gì nữa không?") == 200
    h.bank(content="HIGHLANDS")
    assert deliver(h, 902, "phở 60k") == 200
    assert "−60.000đ" in h.messenger.last().text
    count = len(h.messenger.sent)
    gate.set()
    h.app.coach.wait()

    assert [s.text for s in h.messenger.sent[count:]] == ["Một.", "Hai."]


def test_a_question_that_waited_too_long_gets_no_late_answer(h: Harness) -> None:
    gate = threading.Event()
    h.coach.script = [slowly(gate, answer("Một."))]
    h.app.coach.answer_seconds = 0.5
    deliver(h, 900, ASK)
    h.app.coach.answer_seconds = 0.1  # over while the first one is still being answered
    deliver(h, 901, ASK)
    h.app.coach.wait()
    gate.set()
    assert h.messenger.texts() == [UNAVAILABLE, UNAVAILABLE]
    assert len(h.coach.requests) == 2  # both for the first question


def test_a_hung_call_is_tried_again_in_time(h: Harness) -> None:
    gate = threading.Event()
    h.coach.script = [slowly(gate, answer("Muộn rồi.")), answer("Kịp rồi.")]
    h.app.coach.answer_seconds = 1
    assert say(h, ASK).text == "Kịp rồi."
    gate.set()


def test_the_time_the_question_check_takes_counts(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(text: str) -> MessageKind:
        time.sleep(0.3)
        return MessageKind.QUESTION

    monkeypatch.setattr(h.reader, "read", slow)
    h.app.coach.answer_seconds = 0.2
    assert say(h, "tháng 11 tiêu bao nhiêu").text == UNAVAILABLE
    assert h.coach.requests == []


def test_an_answer_held_up_until_too_late_is_not_sent(h: Harness) -> None:
    gate = threading.Event()
    h.coach.script = [slowly(gate, answer("Muộn rồi."))]
    h.app.coach.answer_seconds = 1
    assert deliver(h, 900, ASK) == 200
    with h.app.categories.steady:  # a slow Telegram send elsewhere holds this
        gate.set()
        time.sleep(1.1)
    h.app.coach.wait()
    assert h.messenger.texts() == [UNAVAILABLE]


def test_a_question_that_arrives_long_after_it_was_sent_gets_no_answer(h: Harness) -> None:
    update = {
        "message_id": 1,
        "from": {"id": OWNER_ID},
        "chat": {"id": OWNER_ID, "type": "private"},
        "date": int(h.clock.now.timestamp()),
        "text": ASK,
    }
    h.clock.advance(hours=1)
    assert h._post_update({"message": update}).status_code == 200
    assert h.messenger.texts() == [UNAVAILABLE]
    assert h.coach.requests == []


def test_an_answer_telegram_refused_once_is_sent_again(h: Harness) -> None:
    h.messenger.fail_next = 1
    assert say(h, ASK).text == COACH_ANSWER
    assert len(h.coach.requests) == 1


def test_messages_stay_within_what_telegram_takes(h: Harness) -> None:
    spend(h, "cafe 45k")
    days = [look(f"2026-{m:02d}-{d:02d}", "2026-12-19") for m in (10, 11) for d in range(1, 29)]
    many = CoachStep(lookups=tuple(r for step in days for r in step.lookups))
    h.coach.script = [many, answer("9 triệu " * 1000), answer("9 triệu"), answer("9 triệu")]
    text = say(h, ASK).text
    assert "45.000đ" in text and len(text) < 4096


def test_an_ungrouped_amount_in_the_question_reaches_the_model(h: Harness) -> None:
    h.reader.answer = MessageKind.QUESTION
    h.coach.script = [answer("Xe 500.000.000đ thì mình chưa tính được.")]
    assert "500.000.000đ" in say(h, "có nên mua xe 500000000đ không?").text
    assert h.coach.requests[0].question == "có nên mua xe 500.000.000đ không?"


def test_typing_that_cannot_be_shown_does_not_matter(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(chat_id: int) -> None:
        raise ConnectionError("telegram unreachable")

    monkeypatch.setattr(h.messenger, "send_typing", fail)
    assert say(h, ASK).text == COACH_ANSWER


def test_a_wipe_meanwhile_leaves_the_question_unanswered(h: Harness) -> None:
    gate = threading.Event()
    h.coach.script = [slowly(gate, answer("Bạn vừa hỏi."))]
    deliver(h, 900, ASK)
    h.clock.advance(seconds=1)
    deliver(h, 901, "/xoadulieu")
    deliver(h, 902, "XOÁ")
    gate.set()
    h.app.coach.wait()
    assert h.messenger.last().text.startswith("Đã xoá toàn bộ dữ liệu")


# --- limits -------------------------------------------------------------------------------------


def use(h: Harness, vnd: float) -> None:
    h.app.record_llm_usage("m", 1, 1, vnd)


def test_one_message_at_80_percent(h: Harness) -> None:
    use(h, 79_999)
    h.app.check_llm_cost()
    assert h.messenger.sent == []
    use(h, 1)
    h.messenger.fail_next = 1
    with pytest.raises(ConnectionError):
        h.app.check_llm_cost()
    for _ in range(3):
        h.app.check_llm_cost()
    (notice,) = h.messenger.sent
    assert "80%" in notice.text and "100.000đ" in notice.text
    assert say(h, ASK).text == COACH_ANSWER
    assert h.app.suggestion_log() == []

    h.clock.now = datetime(2027, 1, 31, 17, 0, tzinfo=UTC)  # 1/2 in Vietnam
    use(h, 80_000)
    h.app.check_llm_cost()
    assert "80%" in h.messenger.last().text


def test_at_100_percent_the_coach_pauses_and_the_rest_goes_on(h: Harness) -> None:
    use(h, 100_000)

    assert "đến tháng sau" in say(h, ASK).text
    asked = say(h, "tháng 11 tiêu bao nhiêu")
    assert labels(asked) == ["Ghi khoản này", "Trả lời câu hỏi"]
    h.tap(asked, "Trả lời câu hỏi")
    assert "đến tháng sau" in h.messenger.last().text
    assert h.coach.requests == [] and h.reader.requests == []

    h.bank(content="CUA HANG LA")
    spend(h, "zzz 45k")
    assert h.classifier.requests

    h.clock.now = datetime(2026, 12, 31, 17, 0, tzinfo=UTC)  # 1/1 in Vietnam
    assert say(h, ASK).text == COACH_ANSWER


def test_thirty_questions_a_day_and_a_wipe_resets_nothing(h: Harness) -> None:
    for _ in range(30):
        assert say(h, ASK).text == COACH_ANSWER
    assert "ngày mai" in say(h, ASK).text
    use(h, 85_000)
    h.app.check_llm_cost()
    say(h, "/xoadulieu")
    say(h, "XOÁ")
    assert "ngày mai" in say(h, ASK).text
    count = len(h.messenger.sent)
    h.app.check_llm_cost()
    assert len(h.messenger.sent) == count
    assert len(h.coach.requests) == 30

    h.clock.advance(hours=14)  # after midnight in Vietnam
    h.app.clean_up()
    assert say(h, ASK).text == COACH_ANSWER


# --- privacy and copy ---------------------------------------------------------------------------


def test_long_numbers_are_masked(h: Harness) -> None:
    h.reader.answer = MessageKind.QUESTION
    say(h, "đã chuyển vào 0123456789 bao nhiêu?")
    assert [r.question for r in h.coach.requests] == ["đã chuyển vào ****6789 bao nhiêu?"]


def test_start_and_help_describe_the_coach(h: Harness) -> None:
    start, help_text = say(h, "/start").text, say(h, "/khongco").text
    assert "câu hỏi" in start and "gửi cho AI" in start
    assert "bản sau" not in help_text and "tháng này tiêu bao nhiêu" in help_text
