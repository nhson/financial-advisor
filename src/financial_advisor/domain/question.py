"""Does a typed text with a number look like a Câu hỏi rather than a Nhập tay?

A sign only earns the text a closer look by the LLM, so a false match ("cà phê không đường 35k")
costs one cheap call and never loses an entry.
"""

import re
import unicodedata

from financial_advisor.domain.text import plain

_SIGNS = re.compile(r"\?|\bbao nhiêu\b|\bcó nên\b|\bkhông\b|\bchưa\b|\btháng \d|\btop \d")
_UNACCENTED = re.compile(r"\?|\bbao nhieu\b|\bco nen\b|\bkhong\b|\bchua\b|\bthang \d|\btop \d")


def looks_like_question(text: str) -> bool:
    """Accents count when Son typed any: "sữa chua" is not "chưa"."""
    typed = " ".join(unicodedata.normalize("NFC", text).lower().split())
    accented = plain(typed) != typed
    return bool((_SIGNS if accented else _UNACCENTED).search(typed))
