"""Table tests for the Tóm tắt text pieces (F4 slice 2), where a table is clearer than seam 1."""

import pytest

from financial_advisor.domain.summary import BudgetLine, category_line, change_text, next_step


@pytest.mark.parametrize(
    ("spending", "line"),
    [
        ({}, None),
        ({"Cà phê": 0, "Khác": -5_000}, None),
        ({"Cà phê": 45_000, "Ăn uống": 90_000}, "Ăn uống 90.000đ, Cà phê 45.000đ"),
        (
            {f"D{i}": (i + 1) * 1_000 for i in range(5)},
            "D4 5.000đ, D3 4.000đ, D2 3.000đ, D1 2.000đ, D0 1.000đ",
        ),
        (
            {f"D{i}": (i + 1) * 1_000 for i in range(7)},
            "D6 7.000đ, D5 6.000đ, D4 5.000đ, D3 4.000đ, D2 3.000đ và 2 danh mục khác",
        ),
    ],
)
def test_category_line_caps_at_five(spending: dict[str, int], line: str | None) -> None:
    assert category_line(spending, 5) == line


def test_week_top_three_has_no_rest() -> None:
    spending = {f"D{i}": (i + 1) * 1_000 for i in range(5)}
    assert category_line(spending, 3, rest=False) == "D4 5.000đ, D3 4.000đ, D2 3.000đ"


@pytest.mark.parametrize(
    ("this_week", "last_week", "text"),
    [
        (135_000, 100_000, "tăng 35%"),
        (92_000, 100_000, "giảm 8%"),
        (100_200, 100_000, "bằng"),
        (0, 100_000, "giảm 100%"),
        (100_000, 0, None),
        (0, 0, None),
    ],
)
def test_change_against_last_week(this_week: int, last_week: int, text: str | None) -> None:
    assert change_text(this_week, last_week) == text


@pytest.mark.parametrize(
    ("budgets", "text"),
    [
        ([], None),
        (
            [BudgetLine("Ăn uống", 900_000, 3_000_000), BudgetLine("Cà phê", 150_000, 200_000)],
            "Bước tiếp: Cà phê còn 50.000đ cho 10 ngày, khoảng 5.000đ/ngày.",
        ),
        (
            [BudgetLine("Cà phê", 150_000, 100_000), BudgetLine("Ăn uống", 0, 1_000_000)],
            "Bước tiếp: Ăn uống còn 1.000.000đ cho 10 ngày, khoảng 100.000đ/ngày.",
        ),
        (
            [BudgetLine("Cà phê", 199_500, 200_000)],
            "Bước tiếp: Cà phê còn 500đ cho 10 ngày.",
        ),
        (
            [BudgetLine("Cà phê", 150_000, 100_000), BudgetLine("Ăn uống", 300_000, 50_000)],
            "Bước tiếp: Ăn uống đã vượt 250.000đ; tạm dừng chi đến hết tháng "
            "hoặc tăng ngân sách bằng /ngansach.",
        ),
        (
            [BudgetLine("Cà phê", 100_000, 100_000)],
            "Bước tiếp: Cà phê đã dùng hết ngân sách; tạm dừng chi đến hết tháng.",
        ),
    ],
)
def test_next_step(budgets: list[BudgetLine], text: str | None) -> None:
    assert next_step(budgets, 10) == text
