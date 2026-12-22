"""Gợi ý: the one way a suggestion reaches Son. Saved first, then sent (ADR 0001).

The web page (F11) shows saved Gợi ý only, so a suggestion sent any other way would be lost to it.
"""

import sqlite3
from datetime import datetime

from financial_advisor.db import Database
from financial_advisor.ports import Keyboard, Messenger


def save_and_send(
    db: Database,
    messenger: Messenger,
    *,
    user_id: int,
    chat_id: int,
    source: str,
    text: str,
    month: str,
    now: datetime,
    keyboard: Keyboard | None = None,
    silent: bool = False,
    category: str | None = None,
    threshold: int | None = None,
) -> int:
    """Save the Gợi ý, send it, and remember its message; returns the suggestion id.

    If the send fails the row is removed again and the error raised, so the caller can retry and
    the web page never shows a Gợi ý Son did not get.
    """
    with db.connect() as conn:
        cur = conn.execute(
            """INSERT INTO suggestions (user_id, source, text, month, category, threshold,
                   created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (user_id, source, text, month, category, threshold, now.isoformat()),
        )
    suggestion_id = int(cur.lastrowid or 0)
    try:
        message_id = messenger.send_message(chat_id, text, keyboard, silent)
    except Exception:
        with db.connect() as conn:
            conn.execute("DELETE FROM suggestions WHERE id = ?", (suggestion_id,))
        raise
    with db.connect() as conn:
        conn.execute(
            "UPDATE suggestions SET telegram_message_id = ? WHERE id = ?",
            (message_id, suggestion_id),
        )
    return suggestion_id


def saved(conn: sqlite3.Connection, user_id: int) -> list[tuple[str, str]]:
    """(source, text) of every saved Gợi ý, oldest first."""
    rows = conn.execute(
        "SELECT source, text FROM suggestions WHERE user_id = ? ORDER BY id", (user_id,)
    ).fetchall()
    return [(str(r["source"]), str(r["text"])) for r in rows]
