"""Memo text helpers: masking account numbers and the normalised key rules match on."""

import re
import unicodedata

_LONG_DIGIT_RUN = re.compile(r"\d{6,}")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def mask_digits(text: str) -> str:
    """Hide every run of 6+ digits (account and card numbers) as ``****1234``."""
    return _LONG_DIGIT_RUN.sub(lambda m: "****" + m.group()[-4:], text)


def mask_account(account_number: str) -> str:
    return "****" + account_number[-4:]


def plain(text: str) -> str:
    """Lowercase without Vietnamese accents (đ → d); punctuation stays."""
    decomposed = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def fold(text: str) -> str:
    """``plain``, keeping only letters, digits and single spaces."""
    return " ".join(_NON_ALNUM.sub(" ", plain(text)).split())


def memo_key(text: str) -> str:
    """The words of a memo without numbers (references, dates, account numbers change each time)."""
    return " ".join(word for word in fold(text).split() if not any(ch.isdigit() for ch in word))


def contains_phrase(key: str, phrase: str) -> bool:
    """Whole-word match: ``"grab"`` matches ``"grab hcm"`` but not ``"grabfood"``."""
    return bool(phrase) and f" {phrase} " in f" {key} "


def shorten(text: str, limit: int = 80) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
