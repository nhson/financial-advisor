"""Does a typed text with a number look like a Câu hỏi, or a request to the bot ("đặt ngân sách
cà phê 300k giúp mình"), rather than a Nhập tay?

A sign only earns the text a closer look by the LLM, so a false match ("cà phê không đường 35k")
costs one cheap call and never loses an entry.
"""

import re
import unicodedata

from financial_advisor.domain.text import plain

# Read without accents, which Son often leaves out, in whole or in part.
_SIGNS = re.compile(r"\?|\b(bao nhieu|co nen|khong|ko)\b|\b(thang|top) \d")
_REQUEST = re.compile(
    r"\b(ngan sach|han muc|gioi han|giup (minh|toi|em|voi)|nhac (minh|toi|em))\b"
    r"|\b(xoa|huy|bo|sua|doi)( giup)? (khoan|giao dich|danh muc)\b"
    r"|^(xoa|huy|tim|liet ke)\b|^(doi|chuyen) .* sang\b|^(tang|giam) .* (len|xuong|con)\b"
    r"|\b(cac|nhung) khoan\b|\b(lon|nho|nhieu|it) nhat\b|\b(muon|dinh|tinh) mua\b"
)
_NOT_YET = re.compile(r"\bchưa\b")
_NOT_YET_PLAIN = re.compile(r"\bchua\b")


def may_not_be_an_entry(text: str) -> bool:
    typed = " ".join(unicodedata.normalize("NFC", text).lower().split())
    read = plain(typed)
    if _SIGNS.search(read) or _REQUEST.search(read) or _NOT_YET.search(typed):
        return True
    # "chua" is a word of its own ("sữa chua"): it counts only in a text without any accents.
    accented = any(unicodedata.combining(ch) for ch in unicodedata.normalize("NFD", typed))
    return not accented and bool(_NOT_YET_PLAIN.search(typed))
