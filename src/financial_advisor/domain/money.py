"""VND amounts as integers, written the Vietnamese way (45.000đ)."""

from financial_advisor.domain.ledger import Direction


def format_vnd(amount: int) -> str:
    return f"{amount:,}".replace(",", ".") + "đ"


def format_balance(amount: int) -> str:
    """What is left somewhere: a minus only when it is below zero."""
    return format_vnd(amount) if amount >= 0 else "−" + format_vnd(-amount)


def format_signed(amount: int, direction: Direction) -> str:
    sign = "+" if direction == "in" else "−"  # U+2212 minus, as in the PRD
    return sign + format_vnd(amount)
