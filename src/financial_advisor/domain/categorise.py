"""Phân loại: learned Quy tắc phân loại → built-in keywords → the LLM; "Khác" as fallback."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from financial_advisor.domain.ledger import Direction, Kind
from financial_advisor.domain.money import format_vnd
from financial_advisor.domain.text import contains_phrase, mask_digits, memo_key
from financial_advisor.ports import ClassificationRequest

FALLBACK_CATEGORY = "Khác"

STARTER_CATEGORIES: tuple[str, ...] = (
    "Ăn uống",
    "Cà phê",
    "Đi chợ/Siêu thị",
    "Di chuyển",
    "Nhà ở & Hoá đơn",
    "Mua sắm",
    "Sức khoẻ",
    "Giáo dục",
    "Giải trí",
    "Gia đình & Hiếu hỉ",
    "Đầu tư/Tiết kiệm",
    FALLBACK_CATEGORY,
)

# By starter, whatever it is called now.
# Folded phrases (lowercase, no accents), matched as whole words against the memo key.
KEYWORDS: dict[str, tuple[str, ...]] = {
    "Cà phê": (
        "cafe",
        "ca phe",
        "coffee",
        "highlands",
        "starbucks",
        "phuc long",
        "trung nguyen",
        "cong caphe",
        "katinat",
    ),
    "Ăn uống": (
        "grabfood",
        "shopeefood",
        "baemin",
        "com",
        "pho",
        "bun",
        "an trua",
        "an toi",
        "an sang",
        "nha hang",
        "kfc",
        "lotteria",
        "jollibee",
        "pizza",
    ),
    "Di chuyển": (
        "grab",
        "be bike",
        "be car",
        "xanh sm",
        "gojek",
        "taxi",
        "xang",
        "petrolimex",
        "vetc",
        "epass",
        "gui xe",
    ),
    "Đi chợ/Siêu thị": (
        "winmart",
        "coopmart",
        "co op",
        "bach hoa xanh",
        "lotte mart",
        "aeon",
        "go mart",
        "emart",
        "sieu thi",
        "di cho",
    ),
    "Nhà ở & Hoá đơn": (
        "tien dien",
        "evn",
        "tien nuoc",
        "internet",
        "fpt telecom",
        "vnpt",
        "viettel",
        "tien nha",
        "thue nha",
        "phi dich vu",
        "chung cu",
    ),
    "Mua sắm": (
        "shopee",
        "lazada",
        "tiki",
        "tiktok shop",
        "uniqlo",
        "the gioi di dong",
        "fpt shop",
    ),
    "Sức khoẻ": (
        "nha thuoc",
        "thuoc",
        "pharmacity",
        "long chau",
        "an khang",
        "benh vien",
        "phong kham",
    ),
    "Giáo dục": ("hoc phi", "fahasa", "udemy", "coursera", "khoa hoc"),
    "Giải trí": ("cgv", "lotte cinema", "bhd", "galaxy cinema", "netflix", "spotify", "steam"),
    "Gia đình & Hiếu hỉ": (
        "dam cuoi",
        "mung cuoi",
        "qua cuoi",
        "phung vieng",
        "bieu bo",
        "bieu me",
        "sinh nhat",
    ),
    "Đầu tư/Tiết kiệm": ("chung khoan", "gui tiet kiem", "mo so tiet kiem"),
}


@dataclass(frozen=True)
class Choices:
    """The visible Danh mục at one moment: all the bot may choose from."""

    ids: Mapping[str, int]  # by name, in display order
    by_starter: Mapping[str, str]  # starter → its name now


class RuleOutcome(StrEnum):
    CATEGORY = "category"
    INTERNAL_TRANSFER = "internal_transfer"
    SALARY = "salary"
    INCOME = "income"  # money in confirmed as ordinary Thu nhập: stop asking about Lương


@dataclass(frozen=True)
class Rule:
    """A learned Quy tắc phân loại. MVP rules match a memo key (SePay gives no counterpart)."""

    match_value: str
    outcome: RuleOutcome
    category: str | None = None


@dataclass(frozen=True)
class Categorised:
    kind: Kind
    category: str | None
    learned: bool  # a learned rule decided it (the message goes out silently)
    ask_salary: bool = False


def matching_rule(memo: str, rules: Sequence[Rule]) -> Rule | None:
    """The most specific (longest) learned rule whose words all appear in the memo."""
    key = memo_key(memo)
    hits = [r for r in rules if contains_phrase(key, r.match_value)]
    return max(hits, key=lambda r: len(r.match_value), default=None)


def keyword_category(memo: str, by_starter: Mapping[str, str]) -> str | None:
    """The category whose built-in keyword is the longest match; hidden ones do not count."""
    key = memo_key(memo)
    best: tuple[int, str] | None = None
    for starter, category in by_starter.items():
        for phrase in KEYWORDS.get(starter, ()):
            if contains_phrase(key, phrase) and (best is None or len(phrase) > best[0]):
                best = (len(phrase), category)
    return best[1] if best else None


def categorise(
    *,
    direction: Direction,
    amount_vnd: int,
    memo: str,
    rules: Sequence[Rule],
    choices: Choices,
    classify: Callable[[ClassificationRequest], str | None],
    salary_threshold_vnd: int,
) -> Categorised:
    # A rule for a hidden category pauses, as if it were not there.
    rule = matching_rule(memo, [r for r in rules if not r.category or r.category in choices.ids])
    if direction == "in":
        if rule and rule.outcome is RuleOutcome.SALARY:
            return Categorised(Kind.SALARY, None, learned=True)
        if rule and rule.outcome is RuleOutcome.INTERNAL_TRANSFER:
            return Categorised(Kind.INTERNAL_TRANSFER, None, learned=True)
        if rule and rule.outcome is RuleOutcome.INCOME:
            return Categorised(Kind.INCOME, None, learned=True)
        return Categorised(
            Kind.INCOME, None, learned=False, ask_salary=amount_vnd >= salary_threshold_vnd
        )

    if rule and rule.outcome is RuleOutcome.INTERNAL_TRANSFER:
        return Categorised(Kind.INTERNAL_TRANSFER, None, learned=True)
    if rule and rule.outcome is RuleOutcome.CATEGORY:
        return Categorised(Kind.SPENDING, rule.category, learned=True)

    category = keyword_category(memo, choices.by_starter)
    if category is None:
        answer = classify(
            ClassificationRequest(
                memo=mask_digits(memo),
                amount_text=format_vnd(amount_vnd),
                direction=direction,
                categories=tuple(choices.ids),
            )
        )
        category = answer if answer in choices.ids else FALLBACK_CATEGORY
    return Categorised(Kind.SPENDING, category, learned=False)
