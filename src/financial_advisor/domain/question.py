"""Does a typed text with a number look like a Câu hỏi rather than a Nhập tay?

A sign only earns the text a closer look by the LLM, so a false match ("cà phê không đường 35k")
costs one cheap call and never loses an entry.
"""

import re
import unicodedata

from financial_advisor.domain.text import plain

# Read without accents, which Son often leaves out, in whole or in part.
_SIGNS = re.compile(r"\?|\b(bao nhieu|co nen|khong)\b|\b(thang|top) \d")
_NOT_YET = re.compile(r"\bchưa\b")
_NOT_YET_PLAIN = re.compile(r"\bchua\b")


def looks_like_question(text: str) -> bool:
    typed = " ".join(unicodedata.normalize("NFC", text).lower().split())
    if _SIGNS.search(plain(typed)) or _NOT_YET.search(typed):
        return True
    # "chua" is a word of its own ("sữa chua"): it counts only in a text without any accents.
    accented = any(unicodedata.combining(ch) for ch in unicodedata.normalize("NFD", typed))
    return not accented and bool(_NOT_YET_PLAIN.search(typed))
