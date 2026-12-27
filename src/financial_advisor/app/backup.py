"""Sao lưu (feat-013, ADR 0006): an encrypted copy of the live database every night, kept away
from the server, and one before a new version changes the database.

Only the public key is here, so the bot can make a Sao lưu but never read one. What exists is
what the store lists; ``meta`` only remembers when things happened. A wipe leaves ``meta`` alone,
so an erase that could not be finished is still known afterwards.
"""

import hashlib
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import pyrage

from financial_advisor.app.budgets import Outbox
from financial_advisor.db import (
    MIGRATIONS,
    Database,
    delete_meta,
    get_meta,
    open_read_only,
    set_meta,
)
from financial_advisor.domain.ledger import VIETNAM
from financial_advisor.ports import BackupStore, BackupStoreError

log = logging.getLogger(__name__)

HOUR = 3  # Vietnam time
KEPT = timedelta(days=30)
RETRY = timedelta(hours=1)
ALERT_AFTER = timedelta(days=2)
REMIND_EVERY = timedelta(days=91)
# Several tries before Coolify gives up on a version that does not get healthy (~2 minutes).
RETRY_BEFORE_CHANGE_SECONDS = 30.0
WAIT_FOR_UPLOAD_SECONDS = 20.0  # how long an XOÁ waits for a Sao lưu under way

PREFIX = "financial-advisor/"  # of every Sao lưu in the store
_NAME = re.compile(
    re.escape(PREFIX) + r"(\d{4}-\d{2}-\d{2})(T\d{6})?-v\d+(-before-update)?\.db\.age"
)

# meta keys; times are ISO-8601 UTC
LAST = "backup_last"  # the last good one; also written into each copy, so a file knows its age
_SINCE = "backup_since"  # when backups were first on
_PLACES = "backup_places"  # where Sao lưu may be, one a line, even if none was ever confirmed
_ERASE = "backup_erase"  # PENDING, then TELL once the store is empty
_ERASED = "backup_erased"  # when they were last erased
_ALERTED = "backup_alerted"
_REMINDED = "backup_reminded"
_WAITING = "backup_waiting"  # the schema version whose wait for a Sao lưu Son was told about
PENDING, TELL = "pending", "tell"

ERASED_TEXT = "Các bản Sao lưu cũ đã được xoá hết."
ERASED_WITH_DATA_TEXT = "Tất cả các bản Sao lưu cũng đã xoá."
NOT_ERASED_TEXT = (
    "Nhưng mình chưa xoá được các bản Sao lưu ở nơi lưu. "
    "Mình sẽ thử lại mỗi giờ, và báo bạn khi đã xoá hết."
)
LEFT_BEHIND_TEXT = (
    "Các bản Sao lưu ở nơi đang dùng đã xoá. Nhưng nơi lưu cũ {places} có thể vẫn còn bản cũ: "
    "mình không vào được đó, bạn cần tự xoá."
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
    "⚠️ Phiên bản mới cần đổi cấu trúc dữ liệu nhưng chưa tạo được Sao lưu, nên nó chưa chạy và "
    "chưa đổi gì. Dữ liệu vẫn nguyên. Mình đang tự thử lại; nếu Coolify báo deploy lỗi, "
    "hãy bấm Redeploy khi nơi lưu hoạt động lại."
)


@dataclass(frozen=True)
class BackupSetup:
    """``store`` None: backups are off, because nothing or not everything is set."""

    store: BackupStore | None = None
    public_key: str = ""
    place: str = ""  # the store's name, as Son knows it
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
        for left in self._temporaries("*"):  # readable copies left by a crash
            left.unlink(missing_ok=True)
        schema = self.db.schema()
        if self.setup.store is None or schema == 0 or schema >= len(MIGRATIONS):
            return
        while not self._attempt(before_update=True):
            try:
                self._tell_waiting()
            except Exception as exc:  # noqa: BLE001 - tried again with the backup
                log.warning("backup message not sent: %s", type(exc).__name__)
            self.setup.wait(RETRY_BEFORE_CHANGE_SECONDS)
        with self.db.connect() as conn:
            delete_meta(conn, _WAITING)

    def _tell_waiting(self) -> None:
        """Once for each version, however often it is restarted."""
        version = str(len(MIGRATIONS))
        with self.db.connect() as conn:
            if get_meta(conn, _WAITING) == version:
                return
        self.outbox.send(WAITING_TEXT)
        with self.db.connect() as conn:
            set_meta(conn, _WAITING, version)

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
            last = _latest(_time(conn, LAST), _time(conn, _ERASED))
        return last is None or last < slot

    def _tell(self, now: datetime) -> None:
        """At most what changed: a message that fails to send is sent the next minute."""
        with self.db.connect() as conn:
            last = _time(conn, LAST)
            good = _latest(last, _time(conn, _SINCE), _time(conn, _ERASED))
            alerted, reminded = _time(conn, _ALERTED), _time(conn, _REMINDED)
            erased = get_meta(conn, _ERASE) == TELL
            elsewhere = _places(conn)
        if erased:
            self.outbox.send(_erased_text(ERASED_TEXT, elsewhere - {self.setup.place}))
            with self.db.connect() as conn:
                conn.execute("DELETE FROM meta WHERE key = ? AND value = ?", (_ERASE, TELL))
        if good is None:
            return
        if alerted is None and now - good >= ALERT_AFTER:
            self.outbox.send(STALE_TEXT)
            self._remember(_ALERTED, now)
        elif alerted is not None and last is not None and last > alerted:
            self.outbox.send(WORKS_AGAIN_TEXT)
            with self.db.connect() as conn:
                delete_meta(conn, _ALERTED)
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
    def _attempt(self, *, before_update: bool = False) -> bool:
        """Finish a pending erase, else make a Sao lưu; before an update, both. False if it
        failed, which is logged and tried again."""
        with self._busy:
            try:
                with self.db.connect() as conn:
                    pending = get_meta(conn, _ERASE) == PENDING
                if pending:
                    self._erase(TELL)
                if before_update or not pending:
                    self._make(before_update)
            except Exception as exc:  # noqa: BLE001 - disk, database or store: all retried
                log.warning("backup failed: %s", _reason(exc))
                self._tried = self.clock()
                return False
            self._tried = None
            return True

    def _make(self, before_update: bool) -> None:
        store, now = self._store(), self.clock()
        local, schema = now.astimezone(VIETNAM), self.db.schema()
        # A name of its own, so that no other database ever replaces a good one. Before an
        # update one a day is enough: a version that keeps restarting must not pile them up.
        name = f"{PREFIX}{local:%Y-%m-%dT%H%M%S}-v{schema}.db.age"
        if before_update:
            name = f"{PREFIX}{local:%Y-%m-%d}-v{schema}-before-update.db.age"
        with self.db.connect() as conn:
            erased = get_meta(conn, _ERASED)
            set_meta(conn, _PLACES, "\n".join(sorted(_places(conn) | {self.setup.place})))
        content = self._locked_copy(now)
        store.put(name, content)
        try:
            stored = {s.name: s for s in store.stored()}
            found = stored.get(name)
            md5 = hashlib.md5(content, usedforsecurity=False).hexdigest()
            if found is None or (found.size, found.md5) != (len(content), md5):
                raise BackupStoreError("the upload is not complete")
            with self.db.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                # Another process may serve the same database while a new version starts.
                if get_meta(conn, _ERASE) == PENDING or get_meta(conn, _ERASED) != erased:
                    raise BackupStoreError("the data was wiped meanwhile")
                set_meta(conn, LAST, now.isoformat())
        except Exception:
            store.delete(name)
            raise
        for other in stored:
            made = _day(other)
            if made is not None and local.date() - made > KEPT:
                try:
                    store.delete(other)
                except BackupStoreError as exc:  # the new one is good; the next night tries again
                    log.warning("old backup not deleted: %s", exc)

    def _locked_copy(self, now: datetime) -> bytes:
        """The database, encrypted. A compacted copy: a plain one keeps deleted text."""
        tag = uuid.uuid4().hex  # another process may be making one too
        copy = Path(f"{self.db.path}.backup-tmp-{tag}")
        try:
            os.close(os.open(copy, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            with self.db.connect() as conn:
                conn.execute("VACUUM INTO ?", (str(copy),))
            with closing(sqlite3.connect(copy)) as conn, conn:
                set_meta(conn, LAST, now.isoformat())
            if (problem := integrity_problem(copy)) is not None:
                raise sqlite3.DatabaseError(problem)
            recipient = pyrage.x25519.Recipient.from_str(self.setup.public_key)
            return pyrage.encrypt(copy.read_bytes(), [recipient])
        finally:
            for path in self._temporaries(tag):
                path.unlink(missing_ok=True)

    def _temporaries(self, tag: str) -> list[Path]:
        """The readable copies, with their journals."""
        database = Path(self.db.path)
        return list(database.parent.glob(f"{database.name}.backup-tmp-{tag}*"))

    def _store(self) -> BackupStore:
        if self.setup.store is None:
            raise BackupStoreError("backups are off")
        return self.setup.store

    # --- erasing them all ---------------------------------------------------------------------
    def data_wiped(self, conn: sqlite3.Connection) -> None:
        """Inside the wipe's transaction: from here on every Sao lưu has to go."""
        if self.setup.store is not None or _places(conn):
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
        except Exception as exc:  # noqa: BLE001 - the data is gone, and Son must hear that
            log.warning("backups not erased: %s", _reason(exc))
            self._tried = self.clock()
            return NOT_ERASED_TEXT
        finally:
            self._busy.release()
        with self.db.connect() as conn:
            return _erased_text(ERASED_WITH_DATA_TEXT, _places(conn))

    def _erase(self, then: str | None) -> None:
        """Delete every Sao lưu and start afresh; ``then`` TELL leaves a message for Son."""
        store = self._store()
        for stored in store.stored():
            if _day(stored.name) is not None:
                store.delete(stored.name)
        if any(_day(s.name) is not None for s in store.stored()):
            raise BackupStoreError("some backups are still there")
        with self.db.connect() as conn:
            delete_meta(conn, _ERASE)
            delete_meta(conn, LAST)
            set_meta(conn, _PLACES, "\n".join(sorted(_places(conn) - {self.setup.place})))
            set_meta(conn, _ERASED, self.clock().isoformat())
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
        with closing(open_read_only(path)) as conn:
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


def _latest(*times: datetime | None) -> datetime | None:
    return max((t for t in times if t is not None), default=None)


def _places(conn: sqlite3.Connection) -> set[str]:
    return set((get_meta(conn, _PLACES) or "").split("\n")) - {""}


def _erased_text(text: str, elsewhere: set[str]) -> str:
    """``text``, unless an earlier store may still hold some."""
    if not elsewhere:
        return text
    return LEFT_BEHIND_TEXT.format(places=", ".join(sorted(elsewhere)))


def _reason(exc: Exception) -> str:
    """For the log: only the store's own errors are known to hold nothing private."""
    return str(exc) if isinstance(exc, BackupStoreError) else type(exc).__name__
