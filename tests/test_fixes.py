"""Seam 1: fixing a transaction with buttons, and the Quy tắc phân loại it teaches (F2)."""

from support import Harness, labels


def test_change_category_offers_the_twelve_categories_and_edits_the_message(h: Harness) -> None:
    msg = h.bank(content="QUAN COM TAM BA GHIEN 0921", transferAmount=65_000)
    h.classifier.requests.clear()

    h.tap(msg, "Đổi danh mục")
    picker = h.messenger.last_edit()
    assert picker.message_id == msg.message_id
    assert len(labels(picker)) == 12
    assert "Ăn uống" in labels(picker) and "Khác" in labels(picker)

    h.tap(msg, "Ăn uống")
    fixed = h.messenger.last_edit()
    assert fixed.message_id == msg.message_id
    assert fixed.text.splitlines()[0] == "−65.000đ · Ăn uống"
    assert labels(fixed) == ["Đổi danh mục", "Chuyển nội bộ"]


def test_a_fix_is_learned_so_the_same_payee_is_categorised_silently_next_time(
    h: Harness,
) -> None:
    first = h.bank(content="QUAN COM TAM BA GHIEN 0921")
    h.tap(first, "Đổi danh mục")
    h.tap(first, "Ăn uống")
    h.classifier.requests.clear()

    again = h.bank(content="QUAN COM TAM BA GHIEN 1734")  # different number, same payee

    assert again.text.splitlines()[0] == "−45.000đ · Ăn uống"
    assert again.silent is True
    assert h.classifier.requests == []


def test_internal_transfer_is_not_spending_and_is_learned_for_that_wallet(h: Harness) -> None:
    msg = h.bank(content="NAP TIEN VI MOMO 0901234567", transferAmount=2_000_000)
    h.tap(msg, "Chuyển nội bộ")
    assert h.messenger.last_edit().text.splitlines()[0] == "−2.000.000đ · Chuyển nội bộ"

    later = h.bank(content="NAP TIEN VI MOMO 0901234567", transferAmount=500_000)
    assert later.text.splitlines()[0] == "−500.000đ · Chuyển nội bộ"
    assert later.silent is True

    kinds = [(r["Loại"], r["Danh mục"]) for r in h.export_rows()]
    assert kinds == [("Chuyển nội bộ", ""), ("Chuyển nội bộ", "")]


def test_refund_asks_which_category_it_reduces_and_is_not_learned(h: Harness) -> None:
    msg = h.bank(transferType="in", transferAmount=150_000, content="NGUYEN VAN B tra tien an")
    h.tap(msg, "Hoàn tiền")
    assert len(labels(h.messenger.last_edit())) == 12

    h.tap(msg, "Ăn uống")
    assert h.messenger.last_edit().text.splitlines()[0] == "+150.000đ · Hoàn tiền · Ăn uống"

    next_time = h.bank(
        transferType="in", transferAmount=150_000, content="NGUYEN VAN B tra tien an"
    )
    assert next_time.text.splitlines()[0] == "+150.000đ · Thu nhập"
    assert next_time.silent is False

    refund, income = h.export_rows()
    assert (refund["Loại"], refund["Danh mục hoàn tiền"]) == ("Hoàn tiền", "Ăn uống")
    assert income["Loại"] == "Thu nhập"


def test_large_money_in_asks_about_salary_and_yes_is_learned(h: Harness) -> None:
    msg = h.bank(transferType="in", transferAmount=20_000_000, content="CONG TY ABC TRA LUONG T12")
    assert "Đây có phải lương không?" in msg.text
    assert labels(msg) == [
        "Đổi danh mục",
        "Chuyển nội bộ",
        "Hoàn tiền",
        "Đúng, là lương",
        "Không",
    ]

    h.tap(msg, "Đúng, là lương")
    confirmed = h.messenger.last_edit()
    assert confirmed.text.splitlines()[0] == "+20.000.000đ · Lương"
    assert "Đây có phải lương không?" not in confirmed.text
    assert "Đúng, là lương" not in labels(confirmed)

    next_month = h.bank(
        transferType="in", transferAmount=20_500_000, content="CONG TY ABC TRA LUONG T01"
    )
    assert next_month.text.splitlines()[0] == "+20.500.000đ · Lương"
    assert "Đây có phải lương không?" not in next_month.text
    assert next_month.silent is True


def test_salary_no_keeps_it_as_income(h: Harness) -> None:
    msg = h.bank(transferType="in", transferAmount=8_000_000, content="BAN XE MAY CU")
    h.tap(msg, "Không")
    answered = h.messenger.last_edit()
    assert answered.text.splitlines()[0] == "+8.000.000đ · Thu nhập"
    assert "Đây có phải lương không?" not in answered.text
    assert h.export_rows()[0]["Loại"] == "Thu nhập"


def test_small_money_in_does_not_ask_about_salary(h: Harness) -> None:
    msg = h.bank(transferType="in", transferAmount=4_999_999, content="CHUYEN TIEN")
    assert "lương" not in msg.text.lower()


def test_changing_category_undoes_an_internal_transfer(h: Harness) -> None:
    msg = h.bank(content="CK CHO ANH TUAN", transferAmount=300_000)
    h.tap(msg, "Chuyển nội bộ")
    h.tap(msg, "Đổi danh mục")
    h.tap(msg, "Gia đình & Hiếu hỉ")
    assert h.messenger.last_edit().text.splitlines()[0] == "−300.000đ · Gia đình & Hiếu hỉ"
    assert h.export_rows()[0]["Loại"] == "Chi tiêu"


def test_salary_no_is_remembered_so_the_question_does_not_come_back(h: Harness) -> None:
    msg = h.bank(transferType="in", transferAmount=8_000_000, content="ME GUI TIEN T12")
    h.tap(msg, "Không")

    again = h.bank(transferType="in", transferAmount=9_000_000, content="ME GUI TIEN T01")
    assert again.text.splitlines()[0] == "+9.000.000đ · Thu nhập"
    assert "Đây có phải lương không?" not in again.text
    assert again.silent is True


def test_money_in_can_be_changed_back_to_income(h: Harness) -> None:
    msg = h.bank(transferType="in", transferAmount=300_000, content="NGUYEN VAN C CK")
    h.tap(msg, "Hoàn tiền")
    h.tap(msg, "Ăn uống")

    h.tap(msg, "Đổi danh mục")
    assert labels(h.messenger.last_edit()) == ["Thu nhập", "Lương", "Hoàn tiền", "Chuyển nội bộ"]
    h.tap(msg, "Thu nhập")

    assert h.messenger.last_edit().text.splitlines()[0] == "+300.000đ · Thu nhập"
    row = h.export_rows()[0]
    assert (row["Loại"], row["Danh mục hoàn tiền"]) == ("Thu nhập", "")
