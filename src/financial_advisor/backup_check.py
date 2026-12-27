"""``financial-advisor check-backup <file>``: is a decrypted Sao lưu whole, and from when?

For the Mac, so it needs none of the bot's settings. It only reads, and shows dates and counts,
never memos, amounts or account numbers.
"""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from financial_advisor.app.backup import LAST, integrity_problem
from financial_advisor.db import MIGRATIONS, get_meta
from financial_advisor.domain.ledger import VIETNAM


def check_backup(path: Path) -> tuple[bool, str]:
    """Whether the file can be restored, and what to print."""
    if not path.is_file():
        return False, f"No such file: {path}"
    with path.open("rb") as file:
        if file.read(18) == b"age-encryption.org":
            return False, "This file is still encrypted. Open it with your private key first."
    if (problem := integrity_problem(path)) is not None:
        return False, f"NOT usable: {problem}"
    try:
        with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            schema = int(conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0])
            made = get_meta(conn, LAST)
            tables = [
                str(r["name"])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                    " AND name NOT LIKE 'sqlite_%' ORDER BY name"
                )
            ]
            counts = [
                f"  {t}: {conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]}"
                for t in tables
            ]
    except (sqlite3.Error, TypeError) as exc:
        return False, f"NOT usable: this is not a database of the bot ({type(exc).__name__})"
    if schema > len(MIGRATIONS):
        return False, f"NOT usable here: schema {schema} is newer than this code. Update it first."
    when = "unknown"
    if made is not None:
        when = f"{datetime.fromisoformat(made).astimezone(VIETNAM):%Y-%m-%d %H:%M} (Vietnam)"
    return True, "\n".join([f"Good: made {when}, schema {schema}. Rows:", *counts])
