"""Sao lưu (feat-013, ADR 0006): an encrypted copy of the live database every night, kept away
from the server, and one before a new version changes the database.

Only the public key is here, so the bot can make a Sao lưu but never read one. What exists is
what the store lists; ``meta`` only remembers when things happened. A wipe leaves ``meta`` alone,
so an erase that could not be finished is still known afterwards.
"""

import hashlib
import logging
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import pyrage

from financial_advisor.app.budgets import Outbox
from financial_advisor.db import MIGRATIONS, Database, get_meta, set_meta
from financial_advisor.domain.ledger import VIETNAM
from financial_advisor.ports import BackupStore, BackupStoreError

log = logging.getLogger(__name__)

HOUR = 3  # Vietnam time
KEPT = timedelta(days=30)
RETRY = timedelta(hours=1)
ALERT_AFTER = timedelta(days=2)
REMIND_EVERY = timedelta(days=91)
RETRY_BEFORE_CHANGE_SECONDS = 300.0
WAIT_FOR_UPLOAD_SECONDS = 20.0  # how long an XOÁ waits for a Sao lưu under way

PREFIX = "financial-advisor/"  # the adapter lists nothing else
_NAME = re.compile(re.escape(PREFIX) + r"(\d{4}-\d{2}-\d{2})-v\d+(-before-update)?\.db\.age")

# meta keys; times are ISO-8601 UTC
LAST = "backup_last"  # the last good one; also written into each copy, so a file knows its age
_SINCE = "backup_since"  # when backups were first on, or last started afresh after an erase
_MADE = "backup_made"  # the store may hold something, even if no upload was ever confirmed
_ERASE = "backup_erase"  # PENDING, then TELL once the store is empty
_ALERTED = "backup_alerted"
_REMINDED = "backup_reminded"
PENDING, TELL = "pending", "tell"

ERASED_TEXT = "Các bản Sao lưu cũ đã được xoá hết."
ERASED_WITH_DATA_TEXT = "Tất cả các bản Sao lưu cũng đã xoá."
NOT_ERASED_TEXT = (
    "Nhưng mình chưa xoá được các bản Sao lưu vì không kết nối được với nơi lưu. "
    "Mình sẽ thử lại mỗi giờ, và báo bạn khi đã xoá hết."
)
OUT_OF_REACH_TEXT = (
    "Nhưng mình chưa xoá được các bản Sao lưu vì cài đặt sao lưu không còn đủ. "
    "Hãy đặt lại cài đặt, hoặc tự xoá các tệp đó ở nơi lưu."
)
STALE_TEXT = (
    "⚠️ Đã hơn 2 ngày chưa có bản Sao lưu nào tốt. Bot vẫn chạy và sẽ tự thử lại; "
    "xem mục Sao lưu trong Cài đặt trên web."
)
WORKS_AGAIN_TEXT = "Sao lưu đã chạy lại bình thường."
REMINDER_TEXT = (
    "Đến lúc khôi phục thử một bản Sao lưu trên máy Mac, để chắc chắn bạn vẫn mở được. "
    "Các bước nằm trong docs/backups.md."
)
WAITING_TEXT = (
    "⚠️ Phiên bản mới cần đổi cấu trúc dữ liệu, nhưng chưa tạo được Sao lưu nên mình chưa đổi gì "
    "và tạm ngừng chạy. Dữ liệu vẫn nguyên. Mình tự thử lại vài phút một lần, xong là chạy tiếp."
)


@dataclass(frozen=True)
class BackupSetup:
    """``store`` None: backups are off, because nothing or not everything is set."""

    store: BackupStore | None = None
    public_key: str = ""
    problems: tuple[str, ...] = ()  # names of the settings missing or wrong
    wait: Callable[[float], None] = time.sleep


class Backups:
    def __init__(
        self, db: Database, outbox: Outbox, clock: Callable[[], datetime], setup: BackupSetup
    ) -> None:
        self.db = db
        self.outbox = outbox
        self.clock = clock
        self.setup = setup
        self._busy = threading.Lock()  # making and erasing never overlap
        self._tried: datetime | None = None  # the last failure, for the hourly retry

    # --- before a database change -------------------------------------------------------------
    def before_migrations(self) -> None:
        """Return once it is safe to change the database. Without a Sao lưu it is not: Son is
        told once, and this waits, so nothing is served and nothing is changed."""
        self._clear_temporary()  # a readable copy left by a crash
        schema = self.db.schema()
        if self.setup.store is None or schema in (0, len(MIGRATIONS)):
            return
        told = False
        while not self._attempt("-before-update"):
            if not told:
                try:
                    self.outbox.send(WAITING_TEXT)
                    told = True
                except Exception as exc:  # noqa: BLE001 - tried again with the backup
                    log.warning("backup message not sent: %s", type(exc).__name__)
            self.setup.wait(RETRY_BEFORE_CHANGE_SECONDS)
        self._tried = None

    # --- every minute -------------------------------------------------------------------------
    def tick(self) -> None:
        now = self.clock()
        if self.setup.store is not None:
            with self.db.connect() as conn:
                if get_meta(conn, _SINCE) is None:
                    set_meta(conn, _SINCE, now.isoformat())
                pending = get_meta(conn, _ERASE) == PENDING
            if (pending or self._due(now)) and (self._tried is None or now - self._tried >= RETRY):
                self._attempt()
        if not self.outbox.quiet_now():
            self._tell(now)

    def _due(self, now: datetime) -> bool:
        """Nothing good since the last 03:00. After an erase the next 03:00 is the first."""
        local = now.astimezone(VIETNAM)
        slot = local.replace(hour=HOUR, minute=0, second=0, microsecond=0)
        if slot > local:
            slot -= timedelta(days=1)
        with self.db.connect() as conn:
            last = _time(conn, LAST)
            if last is None and get_meta(conn, _MADE) == "erased":
                last = _time(conn, _SINCE)
        return last is None or last < slot

    def _tell(self, now: datetime) -> None:
        """At most what changed: a message that fails to send is sent the next minute."""
        with self.db.connect() as conn:
            last, since = _time(conn, LAST), _time(conn, _SINCE)
            alerted, reminded = _time(conn, _ALERTED), _time(conn, _REMINDED)
            erased = get_meta(conn, _ERASE) == TELL
        if erased:
            self.outbox.send(ERASED_TEXT)
            with self.db.connect() as conn:
                conn.execute("DELETE FROM meta WHERE key = ? AND value = ?", (_ERASE, TELL))
        good = max((t for t in (last, since) if t is not None), default=None)
        if good is None:
            return
        if alerted is None and now - good >= ALERT_AFTER:
            self.outbox.send(STALE_TEXT)
            self._remember(_ALERTED, now)
        elif alerted is not None and last is not None and last > alerted:
            self.outbox.send(WORKS_AGAIN_TEXT)
            with self.db.connect() as conn:
                conn.execute("DELETE FROM meta WHERE key = ?", (_ALERTED,))
        if self.setup.store is None or last is None:
            return
        if reminded is None:
            self._remember(_REMINDED, now)  # the first one counts from the first good Sao lưu
        elif now - reminded >= REMIND_EVERY:
            self.outbox.send(REMINDER_TEXT)
            self._remember(_REMINDED, now)

    def _remember(self, key: str, at: datetime) -> None:
        with self.db.connect() as conn:
            set_meta(conn, key, at.isoformat())

    # --- making one ---------------------------------------------------------------------------
    def _attempt(self, suffix: str = "") -> bool:
        """Finish a pending erase, else make a Sao lưu; before a change, both. False if it failed,
        which is logged and tried again."""
        with self._busy:
            try:
                with self.db.connect() as conn:
                    pending = get_meta(conn, _ERASE) == PENDING
                if pending:
                    self._erase(TELL)
                if suffix or not pending:
                    self._make(suffix)
            except Exception as exc:  # noqa: BLE001 - disk, database or store: all retried
                reason = str(exc) if isinstance(exc, BackupStoreError) else type(exc).__name__
                log.warning("backup failed: %s", reason)
                self._tried = self.clock()
                return False
            self._tried = None
            return True

    def _make(self, suffix: str) -> None:
        store, now = self._store(), self.clock()
        today = now.astimezone(VIETNAM).date()
        name = f"{PREFIX}{today}-v{self.db.schema()}{suffix}.db.age"
        content = self._locked_copy(now)
        with self.db.connect() as conn:
            set_meta(conn, _MADE, "yes")
        store.put(name, content)
        stored = {s.name: s for s in store.stored()}
        found = stored.get(name)
        if (
            found is None
            or found.size != len(content)
            or found.md5 != hashlib.md5(content, usedforsecurity=False).hexdigest()
        ):
            raise BackupStoreError("the upload is not complete")
        self._remember(LAST, now)
        for other in stored:
            made = _day(other)
            if made is not None and today - made > KEPT:
                try:
                    store.delete(other)
                except BackupStoreError as exc:  # the new one is good; the next night tries again
                    log.warning("old backup not deleted: %s", exc)

    def _locked_copy(self, now: datetime) -> bytes:
        """The database, encrypted. A compacted copy: a plain one keeps deleted text."""
        copy = self._temporary()
        self._clear_temporary()
        try:
            with self.db.connect() as conn:
                conn.execute("VACUUM INTO ?", (str(copy),))
            with closing(sqlite3.connect(copy)) as conn, conn:
                set_meta(conn, LAST, now.isoformat())
            if (problem := integrity_problem(copy)) is not None:
                raise sqlite3.DatabaseError(problem)
            recipient = pyrage.x25519.Recipient.from_str(self.setup.public_key)
            return pyrage.encrypt(copy.read_bytes(), [recipient])
        finally:
            self._clear_temporary()

    def _temporary(self) -> Path:
        return Path(self.db.path + ".backup-tmp")

    def _clear_temporary(self) -> None:
        for path in (self._temporary(), Path(f"{self._temporary()}-journal")):
            path.unlink(missing_ok=True)

    def _store(self) -> BackupStore:
        if self.setup.store is None:
            raise BackupStoreError("backups are off")
        return self.setup.store

    # --- erasing them all ---------------------------------------------------------------------
    def data_wiped(self, conn: sqlite3.Connection) -> None:
        """Inside the wipe's transaction: from here on every Sao lưu has to go."""
        if self.setup.store is not None or get_meta(conn, _MADE) == "yes":
            set_meta(conn, _ERASE, PENDING)

    def erase_after_wipe(self) -> str | None:
        """Right after the wipe; what to add to the answer. A failure is retried by ``tick``."""
        with self.db.connect() as conn:
            if get_meta(conn, _ERASE) != PENDING:
                return None
        if self.setup.store is None:
            return OUT_OF_REACH_TEXT
        if not self._busy.acquire(timeout=WAIT_FOR_UPLOAD_SECONDS):
            return NOT_ERASED_TEXT
        try:
            self._erase(None)
        except BackupStoreError as exc:
            log.warning("backups not erased: %s", exc)
            self._tried = self.clock()
            return NOT_ERASED_TEXT
        finally:
            self._busy.release()
        return ERASED_WITH_DATA_TEXT

    def _erase(self, then: str | None) -> None:
        """Delete every Sao lưu and start afresh; ``then`` TELL leaves a message for Son."""
        store = self._store()
        for stored in store.stored():
            if _day(stored.name) is not None:
                store.delete(stored.name)
        if any(_day(s.name) is not None for s in store.stored()):
            raise BackupStoreError("some backups are still there")
        with self.db.connect() as conn:
            conn.execute("DELETE FROM meta WHERE key IN (?, ?)", (_ERASE, LAST))
            set_meta(conn, _MADE, "erased")
            set_meta(conn, _SINCE, self.clock().isoformat())
            if then is not None:
                set_meta(conn, _ERASE, then)

    # --- Cài đặt ------------------------------------------------------------------------------
    def status(self) -> str:
        with self.db.connect() as conn:
            last, erase = _time(conn, LAST), get_meta(conn, _ERASE)
        if erase == PENDING:
            return "đang chờ xoá các bản cũ"
        if self.setup.problems:
            return "chưa bật, thiếu hoặc sai " + ", ".join(self.setup.problems)
        if self.setup.store is None:
            return "chưa bật"
        if last is None:
            return "đã bật, chưa có bản nào"
        return f"gần nhất {last.astimezone(VIETNAM):%H:%M %d/%m/%Y}"


def integrity_problem(path: Path) -> str | None:
    """What SQLite finds wrong with a database file, which it only reads; None when it is whole."""
    try:
        with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode=ro", uri=True)) as conn:
            result = str(conn.execute("PRAGMA integrity_check").fetchone()[0])
    except sqlite3.Error as exc:
        return str(exc)
    return None if result == "ok" else result


def _day(name: str) -> date | None:
    """The day of one of the bot's own Sao lưu; None for anything else in the store."""
    match = _NAME.fullmatch(name)
    return date.fromisoformat(match[1]) if match else None


def _time(conn: sqlite3.Connection, key: str) -> datetime | None:
    value = get_meta(conn, key)
    return None if value is None else datetime.fromisoformat(value)
