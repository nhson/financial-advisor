"""Giao dịch (transactions) as they arrive from a linked account, and their kinds."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Literal
from zoneinfo import ZoneInfo

Direction = Literal["in", "out"]

# Budget months, quiet hours and everything shown to the user use Vietnam time.
VIETNAM = ZoneInfo("Asia/Ho_Chi_Minh")
WEEKDAYS = ("Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ nhật")


class Kind(StrEnum):
    """What a transaction means for the user's money (see CONTEXT.md)."""

    SPENDING = "spending"  # Chi tiêu
    INCOME = "income"  # Thu nhập
    SALARY = "salary"  # Lương
    REFUND = "refund"  # Hoàn tiền
    INTERNAL_TRANSFER = "internal_transfer"  # Chuyển nội bộ


KIND_LABELS = {
    Kind.SPENDING: "Chi tiêu",
    Kind.INCOME: "Thu nhập",
    Kind.SALARY: "Lương",
    Kind.REFUND: "Hoàn tiền",
    Kind.INTERNAL_TRANSFER: "Chuyển nội bộ",
}


@dataclass(frozen=True)
class BankTransaction:
    """One money movement reported by the bank source, before it is stored or categorised."""

    account_number: str
    direction: Direction
    amount_vnd: int
    occurred_at: datetime  # timezone-aware, UTC
    content: str
    reference_code: str | None
    balance_vnd: int | None
    webhook_id: int | None = None
    api_id: str | None = None
