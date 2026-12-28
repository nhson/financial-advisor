"""SQLite storage: one file, WAL mode, numbered migrations applied at start-up."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

# Append new migrations; never edit an applied one. Money is INTEGER VND, times are UTC ISO-8601.
MIGRATIONS: list[str] = [
    """
    CREATE TABLE users (
        id INTEGER PRIMARY KEY,
        telegram_id INTEGER NOT NULL UNIQUE,
        data_cleared_at TEXT
    );
    CREATE TABLE linked_accounts (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        provider TEXT NOT NULL DEFAULT 'sepay',
        bank TEXT NOT NULL,
        account_number TEXT NOT NULL UNIQUE,
        label TEXT NOT NULL
    );
    CREATE TABLE categories (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        name_vi TEXT NOT NULL,
        keywords TEXT NOT NULL DEFAULT '',
        position INTEGER NOT NULL,
        UNIQUE (user_id, name_vi)
    );
    CREATE TABLE transactions (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        linked_account_id INTEGER REFERENCES linked_accounts(id),
        source TEXT NOT NULL,
        direction TEXT NOT NULL CHECK (direction IN ('in', 'out')),
        amount_vnd INTEGER NOT NULL,
        content TEXT NOT NULL,
        reference_code TEXT,
        balance_vnd INTEGER,
        occurred_at TEXT NOT NULL,
        category TEXT,
        kind TEXT NOT NULL,
        refund_category TEXT,
        learned INTEGER NOT NULL DEFAULT 0,
        asking_salary INTEGER NOT NULL DEFAULT 0,
        sepay_webhook_id INTEGER UNIQUE,
        sepay_api_id TEXT UNIQUE,
        notified INTEGER NOT NULL DEFAULT 0,
        telegram_message_id INTEGER,
        created_at TEXT NOT NULL
    );
    CREATE INDEX transactions_match ON transactions (linked_account_id, direction, amount_vnd);
    CREATE TABLE categorisation_rules (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        match_type TEXT NOT NULL,
        match_value TEXT NOT NULL,
        outcome TEXT NOT NULL,
        category TEXT,
        updated_at TEXT NOT NULL,
        UNIQUE (user_id, match_type, match_value)
    );
    CREATE TABLE budgets (
        user_id INTEGER NOT NULL REFERENCES users(id),
        category TEXT NOT NULL,
        month TEXT NOT NULL,
        limit_vnd INTEGER NOT NULL,
        PRIMARY KEY (user_id, category, month)
    );
    CREATE TABLE goals (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        name TEXT NOT NULL,
        target_vnd INTEGER NOT NULL,
        due_date TEXT,
        saved_vnd INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE messages (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        role TEXT NOT NULL,
        text TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE interactions (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        kind TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE raw_webhooks (
        id INTEGER PRIMARY KEY,
        sepay_id INTEGER NOT NULL UNIQUE,
        account_number TEXT,
        payload TEXT NOT NULL,
        received_at TEXT NOT NULL,
        processed INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE jobs (
        id INTEGER PRIMARY KEY,
        type TEXT NOT NULL,
        payload TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        attempts INTEGER NOT NULL DEFAULT 0,
        run_after TEXT NOT NULL,
        last_error TEXT
    );
    CREATE TABLE llm_usage (
        id INTEGER PRIMARY KEY,
        user_id INTEGER,
        model TEXT NOT NULL,
        input_tokens INTEGER NOT NULL,
        output_tokens INTEGER NOT NULL,
        cost_vnd INTEGER NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE pending_actions (
        user_id INTEGER PRIMARY KEY REFERENCES users(id),
        action TEXT NOT NULL,
        expires_at TEXT NOT NULL
    );
    CREATE TABLE meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    """,
    # 2 (feat-005, Nhập tay): entries typed in one message share its reply; a reply that listed
    # several entries keeps its numbered list after Xoá leaves one.
    """
    ALTER TABLE transactions ADD COLUMN in_list INTEGER NOT NULL DEFAULT 0;
    CREATE INDEX transactions_reply ON transactions (user_id, telegram_message_id);
    """,
    # 3 (feat-007, Ngân sách): every Gợi ý is saved when sent (ADR 0001); which budget thresholds
    # have alerted (or count as passed) per category and month.
    """
    CREATE TABLE suggestions (
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        source TEXT NOT NULL,
        text TEXT NOT NULL,
        month TEXT NOT NULL,
        category TEXT,
        threshold INTEGER,
        telegram_message_id INTEGER,
        created_at TEXT NOT NULL
    );
    CREATE TABLE budget_alerts (
        user_id INTEGER NOT NULL REFERENCES users(id),
        category TEXT NOT NULL,
        month TEXT NOT NULL,
        threshold INTEGER NOT NULL,
        PRIMARY KEY (user_id, category, month, threshold)
    );
    """,
    # 4 (feat-008, Tóm tắt): the summary setting (no row = daily at 21:00) and the days that
    # already got one, so a day is never summarised twice. /xoadulieu keeps both.
    """
    CREATE TABLE summary_settings (
        user_id INTEGER PRIMARY KEY REFERENCES users(id),
        kind TEXT NOT NULL CHECK (kind IN ('daily', 'weekly', 'off')),
        hour INTEGER NOT NULL
    );
    CREATE TABLE summary_sends (
        user_id INTEGER NOT NULL REFERENCES users(id),
        day TEXT NOT NULL,
        kind TEXT NOT NULL,
        PRIMARY KEY (user_id, day)
    );
    """,
    # 5 (feat-002, F11 S1 web app, ADR 0003): one-time login links from /web and the server-side
    # sessions they open. Only hashes are stored. /xoadulieu and /dangxuat delete them.
    """
    CREATE TABLE web_login_tokens (
        token_hash TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        expires_at TEXT NOT NULL,
        used INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE web_sessions (
        session_hash TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        csrf TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expires_at TEXT NOT NULL
    );
    """,
    # 6 (feat-012, F11 S4 categories): which starter a category came from (built-in keywords and
    # icon follow it, not the name; NULL: added by Son), hidden ones, a chosen icon. Until now
    # every category is a starter under its own name. The table is rebuilt for AUTOINCREMENT:
    # Telegram buttons carry ids, so the id of a deleted category must never come back.
    """
    CREATE TABLE new_categories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        name_vi TEXT NOT NULL,
        keywords TEXT NOT NULL DEFAULT '',
        position INTEGER NOT NULL,
        starter TEXT,
        hidden INTEGER NOT NULL DEFAULT 0,
        icon TEXT,
        UNIQUE (user_id, name_vi)
    );
    INSERT INTO new_categories (id, user_id, name_vi, keywords, position, starter)
        SELECT id, user_id, name_vi, keywords, position, name_vi FROM categories;
    DROP TABLE categories;
    ALTER TABLE new_categories RENAME TO categories;
    """,
    # 7 (feat-014, F1.1): Telegram updates already handled, which update a Nhập tay came from (a
    # repeated one must not save it again), and typed texts held until Son says whether they are
    # an entry or a question (text NULL: used or expired). AUTOINCREMENT: a button must never
    # find a later text.
    """
    CREATE TABLE telegram_updates (
        update_id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        handled_at TEXT NOT NULL
    );
    ALTER TABLE transactions ADD COLUMN update_id INTEGER;
    CREATE TABLE held_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        text TEXT,
        typed_at TEXT NOT NULL,
        used INTEGER NOT NULL DEFAULT 0
    );
    """,
    # 8 (feat-018, F6.1 Hũ): when Son started the jars and what the two saving jars held then.
    # Balances are never stored (ADR 0005). /xoadulieu deletes it.
    """
    CREATE TABLE jar_starts (
        user_id INTEGER PRIMARY KEY REFERENCES users(id),
        started_at TEXT NOT NULL,
        long_term_vnd INTEGER NOT NULL,
        freedom_vnd INTEGER NOT NULL,
        created_at TEXT NOT NULL
    );
    """,
    # 9 (feat-020, F6.3 payday): Son's answers about what was Chưa chuyển, and the messages that
    # ask (at most one open). On transactions, so that they go with a deleted entry whose id is
    # used again: payday_told, the message for this Lương went out (those known before this
    # upgrade never get one); known_since, the first answer given when this investment was
    # already recorded. AUTOINCREMENT: an old button or page must never find a later answer.
    # /xoadulieu deletes both tables.
    """
    CREATE TABLE jar_answers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        answered_at TEXT NOT NULL,
        long_term_vnd INTEGER NOT NULL,
        freedom_vnd INTEGER NOT NULL,
        moved_vnd INTEGER NOT NULL
    );
    CREATE TABLE paydays (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        suggestion_id INTEGER REFERENCES suggestions(id),
        long_term_vnd INTEGER NOT NULL,
        freedom_vnd INTEGER NOT NULL,
        open INTEGER NOT NULL DEFAULT 0
    );
    ALTER TABLE transactions ADD COLUMN payday_told INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE transactions ADD COLUMN known_since INTEGER;
    UPDATE transactions SET payday_told = 1 WHERE kind = 'salary';
    """,
    # 10 (feat-021, F6.4): where Son says an investment belongs, and when he said it; on
    # transactions, so that it goes with a deleted entry. The questions that ask him: one open
    # per transaction, its transaction_id NULL once that is deleted. AUTOINCREMENT: an old
    # button must never find a later question. /xoadulieu deletes them.
    """
    ALTER TABLE transactions ADD COLUMN place TEXT;
    ALTER TABLE transactions ADD COLUMN placed_at TEXT;
    CREATE TABLE investment_questions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        transaction_id INTEGER REFERENCES transactions(id) ON DELETE SET NULL,
        text TEXT NOT NULL,
        telegram_message_id INTEGER,
        open INTEGER NOT NULL DEFAULT 0
    );
    """,
    # 11 (feat-022, F6.5 Mục tiêu): the goals table of migration 1 was never used; it is made
    # again without its saved amount, because what a goal holds is the sum of its goal_moves:
    # its part of money that entered the jar (shared = 1, also when that was 0), or what Son
    # moved. transaction_id: the investment it came with, so that one is never shared twice.
    # changed_after: the last move before its target or date changed. What the jar holds beyond
    # the goals is Chưa gán, never stored. /xoadulieu deletes both tables.
    """
    DROP TABLE goals;
    CREATE TABLE goals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        name TEXT NOT NULL,
        target_vnd INTEGER NOT NULL,
        due_date TEXT,
        changed_after INTEGER NOT NULL DEFAULT 0,
        ended INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE goal_moves (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        goal_id INTEGER NOT NULL REFERENCES goals(id),
        moved_at TEXT NOT NULL,
        amount_vnd INTEGER NOT NULL,
        shared INTEGER NOT NULL,
        transaction_id INTEGER REFERENCES transactions(id) ON DELETE SET NULL
    );
    """,
    # 12 (feat-019, F6.2): what Son changes about the jars. The percentages he set, each from the
    # moment it took effect (none: the defaults); the jar he chose for a Danh mục (NULL: its
    # default); and the money he moved between jars. AUTOINCREMENT: an old page must never match
    # a later move. /xoadulieu deletes both tables and clears the column.
    """
    ALTER TABLE categories ADD COLUMN jar TEXT;
    CREATE TABLE jar_percents (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        since TEXT NOT NULL,
        essentials INTEGER NOT NULL,
        long_term INTEGER NOT NULL,
        freedom INTEGER NOT NULL,
        education INTEGER NOT NULL,
        play INTEGER NOT NULL,
        giving INTEGER NOT NULL
    );
    CREATE TABLE jar_moves (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL REFERENCES users(id),
        moved_at TEXT NOT NULL,
        from_jar TEXT NOT NULL,
        to_jar TEXT NOT NULL,
        amount_vnd INTEGER NOT NULL
    );
    """,
    # 13 (feat-023, F6.6 Trả từ hũ khác): the jar Son chose to pay for a transaction (NULL: the
    # one of its Danh mục); it goes with a deleted transaction. When a goal pays, paid_jar is
    # long_term and one goal_moves row carries the whole amount, with pays_id: the transaction it
    # pays for, whose deletion takes it back. (transaction_id is for money coming in.)
    """
    ALTER TABLE transactions ADD COLUMN paid_jar TEXT;
    ALTER TABLE goal_moves
        ADD COLUMN pays_id INTEGER REFERENCES transactions(id) ON DELETE CASCADE;
    """,
]


class Database:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """One unit of work: committed on success, rolled back on error."""
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def schema(self) -> int:
        """The last migration applied; 0 for a database that does not exist yet."""
        if not Path(self.path).exists():
            return 0
        with self.connect() as conn:
            try:
                row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
            except sqlite3.OperationalError:  # an empty file
                return 0
        return int(row[0] or 0)

    def migrate(self) -> None:
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
            row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
            current = row[0] or 0
            for version, sql in enumerate(MIGRATIONS, start=1):
                if version > current:
                    # All or nothing: interrupted half-way, the next start does it again.
                    conn.executescript(
                        f"BEGIN IMMEDIATE;{sql};"
                        f"INSERT INTO schema_version (version) VALUES ({version});COMMIT;"
                    )


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    """``meta``: a few facts about this installation, which /xoadulieu leaves alone."""
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return None if row is None else str(row[0])


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?)"
        " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def delete_meta(conn: sqlite3.Connection, key: str) -> None:
    conn.execute("DELETE FROM meta WHERE key = ?", (key,))


def open_read_only(path: Path) -> sqlite3.Connection:
    """Another database file; it is never created or changed."""
    conn = sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn
