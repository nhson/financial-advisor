"""Seam 1: Sao lưu (feat-013, spec #61). The store is a fake; the encryption is real.

The clock starts at 10:00 in Vietnam on 19/12/2026. ``night`` is one look by the once-a-minute
backup loop.
"""

import hashlib
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import pyrage
import pytest
from pyrage import x25519
from support import Harness, make_harness, old_database

from financial_advisor.app.backup import BackupSetup
from financial_advisor.backup_check import check_backup
from financial_advisor.domain.ledger import BankTransaction
from financial_advisor.ports import BackupStoreError, StoredBackup

OTHERS = "holiday/photo.jpg"


class FakeStore:
    """A bucket in memory, which also holds something that is not the bot's."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {OTHERS: b"not a backup"}
        self.down = False
        self.cut_off = False
        self.puts = 0
        self.on_put: Callable[[], None] = lambda: None

    def _reach(self) -> None:
        if self.down:
            raise BackupStoreError("unreachable")

    def put(self, name: str, content: bytes) -> None:
        self.puts += 1
        self._reach()
        self.on_put()
        self.objects[name] = content[:100] if self.cut_off else content

    def stored(self) -> list[StoredBackup]:
        self._reach()
        return [
            StoredBackup(n, len(c), hashlib.md5(c).hexdigest()) for n, c in self.objects.items()
        ]

    def delete(self, name: str) -> None:
        self._reach()
        del self.objects[name]

    def backups(self) -> list[str]:
        return sorted(n for n in self.objects if n != OTHERS)


@dataclass
class Backed:
    h: Harness
    store: FakeStore
    key: x25519.Identity
    path: Path
    waits: list[float] = field(default_factory=list)

    def night(self, **later: float) -> list[str]:
        """What Son is sent when the loop looks, ``later`` than now."""
        self.h.clock.advance(**later)
        before = len(self.h.messenger.sent)
        self.h.app.run_backup()
        return self.h.messenger.texts()[before:]

    def opened(self, to: Path, name: str | None = None) -> Path:
        """The newest Sao lưu, decrypted as Son would on the Mac."""
        content = self.store.objects[name or self.store.backups()[-1]]
        to.write_bytes(pyrage.decrypt(content, [self.key]))
        return to

    def status(self) -> str:
        return str(self.h.page("/", tab="settings").text)

    def wipe(self) -> str:
        self.h.say("/xoadulieu")
        self.h.say("XOÁ")
        return self.h.messenger.last().text


def setup_with(store: FakeStore, key: x25519.Identity, **more: object) -> BackupSetup:
    return BackupSetup(store=store, public_key=str(key.to_public()), **more)  # type: ignore[arg-type]


@pytest.fixture
def b(tmp_path: Path) -> Backed:
    store, key = FakeStore(), x25519.Identity.generate()
    h = make_harness(tmp_path, setup_with(store, key))
    h.web_login()
    return Backed(h, store, key, tmp_path)


# --- every night --------------------------------------------------------------------------------


def test_the_first_one_comes_right_after_setup_and_then_one_a_night(b: Backed) -> None:
    assert b.night() == []
    assert len(b.store.backups()) == 1
    b.night(hours=16, minutes=59)  # 02:59
    assert len(b.store.backups()) == 1
    b.night(minutes=1)  # 03:00
    assert len(b.store.backups()) == 2
    b.night(hours=1)
    b.night(hours=22)
    assert len(b.store.backups()) == 2
    assert b.store.puts == 2


def test_a_night_missed_while_the_bot_was_down_is_made_up(b: Backed) -> None:
    b.night()
    b.night(days=1, hours=2)  # noon the next day
    assert len(b.store.backups()) == 2


def test_a_restore_brings_everything_back(b: Backed, tmp_path: Path) -> None:
    h = b.h
    h.bank(content="HIGHLANDS COFFEE")
    h.say("ăn trưa 60k")
    rows = h.export_rows()
    b.night()

    (tmp_path / "new").mkdir()
    b.opened(tmp_path / "new" / "app.db")
    restored = make_harness(tmp_path / "new", clock=h.clock)
    restored._update_id = 100  # Telegram goes on counting

    assert restored.export_rows() == rows and len(rows) == 2


def test_only_son_can_read_it_and_nothing_readable_stays_behind(b: Backed) -> None:
    b.h.bank(content="HIGHLANDS COFFEE")
    before = {p.name for p in b.path.iterdir()}
    b.night()
    (name,) = b.store.backups()
    assert b"HIGHLANDS" not in b.store.objects[name]
    with pytest.raises(pyrage.DecryptError):
        pyrage.decrypt(b.store.objects[name], [x25519.Identity.generate()])
    assert {p.name for p in b.path.iterdir()} == before


def test_what_son_deleted_is_not_in_a_later_one(b: Backed, tmp_path: Path) -> None:
    entry = b.h.say("bún bò bí mật 60k") and b.h.messenger.last()
    b.h.tap(entry, "Xoá")
    b.night()
    assert "bí mật".encode() not in b.opened(tmp_path / "plain.db").read_bytes()


def test_a_failure_is_tried_again_an_hour_later(b: Backed) -> None:
    b.store.down = True
    b.night()
    b.night(minutes=30)
    assert b.store.puts == 1
    b.store.down = False
    b.night(minutes=30)
    assert len(b.store.backups()) == 1


def test_a_cut_off_upload_does_not_count(b: Backed) -> None:
    b.store.cut_off = True
    b.night()
    assert "chưa có bản nào" in b.status()
    b.store.cut_off = False
    b.night(hours=1)
    assert len(b.store.backups()) == 1
    assert "11:00 19/12/2026" in b.status()


def test_a_damaged_database_is_not_stored(b: Backed, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("financial_advisor.app.backup.integrity_problem", lambda path: "damaged")
    b.night()
    assert b.store.backups() == []
    assert not list(b.path.glob("*backup*"))


def test_a_copy_left_by_a_crash_is_removed_at_the_next_start(b: Backed) -> None:
    left = b.path / "app.db.backup-tmp"
    left.write_bytes(b"readable")
    journal = b.path / "app.db.backup-tmp-journal"
    journal.write_bytes(b"readable")
    b.h.app.setup()
    assert not left.exists() and not journal.exists()


# --- keeping ------------------------------------------------------------------------------------


def test_thirty_days_are_kept_and_nothing_else_is_touched(b: Backed) -> None:
    b.night()
    for _ in range(35):
        b.night(days=1)
    names = b.store.backups()
    assert len(names) == 31  # today and the 30 days before
    assert "2026-12-24" in names[0] and "2027-01-23" in names[-1]
    assert OTHERS in b.store.objects


def test_old_ones_stay_until_a_new_one_succeeds(b: Backed) -> None:
    b.night()
    b.store.down = True
    for _ in range(40):
        b.night(days=1)
    assert len(b.store.backups()) == 1
    b.store.down = False
    b.night(days=1)
    (name,) = b.store.backups()
    assert "2027-01-29" in name


# --- deleting everything ------------------------------------------------------------------------


def test_a_wipe_erases_them_and_says_so(b: Backed) -> None:
    b.night()
    b.night(days=1)
    answer = b.wipe()
    assert "Đã xoá toàn bộ dữ liệu" in answer and "các bản Sao lưu cũng đã xoá" in answer
    assert b.store.backups() == [] and OTHERS in b.store.objects
    assert b.night(minutes=1) == []
    assert b.store.backups() == []  # the next one is tonight's
    b.night(days=1)
    assert len(b.store.backups()) == 1


def test_a_wipe_that_cannot_reach_the_store_keeps_trying(b: Backed) -> None:
    h = b.h
    h.bank()
    b.night()
    b.store.down = True
    answer = b.wipe()
    assert "chưa xoá được các bản Sao lưu" in answer
    assert h.export_rows() == []
    puts = b.store.puts
    h.web_login()
    assert "đang chờ xoá" in b.status()

    b.night(days=1)  # to 10:00 the next day
    assert b.store.puts == puts and len(b.store.backups()) == 1
    b.store.down = False
    h.app.setup()  # the bot restarts
    told = b.night(hours=1)
    assert told == ["Các bản Sao lưu cũ đã được xoá hết."]
    assert b.store.backups() == []
    assert b.night(hours=1) == []


def test_a_backup_under_way_during_a_wipe_does_not_survive(b: Backed) -> None:
    b.h.bank(content="HIGHLANDS COFFEE")
    wiping = threading.Thread(target=b.wipe)

    def wipe_meanwhile() -> None:
        b.store.on_put = lambda: None
        wiping.start()
        wiping.join(0.5)  # it waits for this upload

    b.store.on_put = wipe_meanwhile
    b.night()
    wiping.join(10)
    b.night(minutes=1)
    assert b.store.backups() == []


def test_a_wipe_after_the_settings_are_gone_says_they_are_out_of_reach(
    b: Backed, tmp_path: Path
) -> None:
    b.night()
    off = make_harness(tmp_path, clock=b.h.clock)
    off._update_id = 100
    off.say("/xoadulieu")
    off.say("XOÁ")
    assert "chưa xoá được các bản Sao lưu" in off.messenger.last().text


def test_a_wipe_without_backups_reads_as_before(h: Harness) -> None:
    h.say("/xoadulieu")
    h.say("XOÁ")
    assert "Sao lưu" not in h.messenger.last().text


# --- messages and status ------------------------------------------------------------------------


def test_two_days_without_a_good_one_is_told_once_and_so_is_the_recovery(b: Backed) -> None:
    b.night()  # 10:00 on the 19th
    b.store.down = True
    assert b.night(days=2, minutes=-1) == []
    (told,) = b.night(minutes=1)
    assert "2 ngày" in told and "Sao lưu" in told
    assert b.night(days=1) == []
    b.store.down = False
    (told,) = b.night(hours=1)
    assert "chạy lại" in told
    assert b.night(days=1) == []


def test_messages_wait_until_quiet_hours_are_over(b: Backed) -> None:
    b.night(hours=10)  # 20:00
    b.store.down = True
    assert b.night(days=2, hours=5) == []  # 01:00
    assert len(b.night(hours=9)) == 1  # 10:00


def test_a_message_telegram_refuses_is_sent_later(b: Backed) -> None:
    b.night()
    b.store.down = True
    b.h.messenger.fail_next = 1
    with pytest.raises(ConnectionError):
        b.night(days=3)
    assert len(b.night(minutes=1)) == 1


def test_losing_the_settings_after_it_worked_is_told_too(b: Backed, tmp_path: Path) -> None:
    b.night()
    off = make_harness(tmp_path, clock=b.h.clock)
    off.clock.advance(days=3)
    off.app.run_backup()
    assert "2 ngày" in off.messenger.last().text


def test_a_reminder_to_try_a_restore_every_three_months(b: Backed) -> None:
    b.night()
    told = [t for _ in range(200) for t in b.night(days=1)]
    assert len(told) == 2 and all("khôi phục thử" in t for t in told)


def test_the_settings_page_shows_the_last_good_one(b: Backed) -> None:
    assert "chưa có bản nào" in b.status()
    b.night()
    assert "10:00 19/12/2026" in b.status()


def test_the_settings_page_when_it_is_off_or_half_set_up(tmp_path: Path) -> None:
    h = make_harness(tmp_path)
    h.web_login()
    h.app.run_backup()
    assert "chưa bật" in h.page("/", tab="settings").text
    assert h.messenger.texts()[1:] == []

    half = make_harness(tmp_path, BackupSetup(problems=("BACKUP_R2_BUCKET",)), h.clock)
    half._update_id = 100
    half.web_login()
    half.app.run_backup()
    assert "BACKUP_R2_BUCKET" in half.page("/", tab="settings").text


# --- before a database change -------------------------------------------------------------------


def upgrade(tmp_path: Path, store: FakeStore, **more: object) -> tuple[Harness, x25519.Identity]:
    old_database(tmp_path / "app.db")
    key = x25519.Identity.generate()
    return make_harness(tmp_path, setup_with(store, key, **more)), key


def test_an_older_database_is_backed_up_before_it_changes(tmp_path: Path) -> None:
    store = FakeStore()
    h, key = upgrade(tmp_path, store)
    (name,) = store.backups()
    plain = tmp_path / "plain.db"
    plain.write_bytes(pyrage.decrypt(store.objects[name], [key]))
    conn = sqlite3.connect(plain)
    assert conn.execute("SELECT MAX(version) FROM schema_version").fetchone() == (5,)
    conn.close()
    assert h.messenger.sent == []
    assert len(h.export_rows()) == 2
    h.app.setup()  # nothing to change any more
    assert store.puts == 1


def test_no_change_and_one_message_until_the_backup_succeeds(tmp_path: Path) -> None:
    store = FakeStore()
    store.down = True
    schemas: list[int] = []

    def wait(seconds: float) -> None:
        conn = sqlite3.connect(tmp_path / "app.db")
        schemas.append(conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0])
        conn.close()
        assert 60 <= seconds <= 600
        store.down = len(schemas) < 3

    h, _ = upgrade(tmp_path, store, wait=wait)

    assert schemas == [5, 5, 5]
    (told,) = h.messenger.texts()
    assert "Sao lưu" in told and "dữ liệu" in told
    assert len(store.backups()) == 1
    assert len(h.export_rows()) == 2


def test_starting_again_and_again_does_not_pile_up_copies(tmp_path: Path) -> None:
    store = FakeStore()
    for run in range(3):  # each time as if the change itself had failed
        folder = tmp_path / str(run)
        folder.mkdir()
        upgrade(folder, store)
    assert store.puts == 3 and len(store.backups()) == 1


def test_a_pending_erase_comes_before_the_backup(b: Backed, tmp_path: Path) -> None:
    b.night()
    b.store.down = True
    b.wipe()
    b.store.down = False
    with sqlite3.connect(tmp_path / "app.db") as conn:  # as if this version had one change more
        conn.execute("DELETE FROM schema_version WHERE version = 10")
        conn.execute("DROP TABLE investment_questions")
        conn.execute("ALTER TABLE transactions DROP COLUMN place")
        conn.execute("ALTER TABLE transactions DROP COLUMN placed_at")
    conn.close()
    first = b.store.backups()
    make_harness(tmp_path, setup_with(b.store, b.key), b.h.clock)
    (only,) = b.store.backups()
    assert only not in first


def test_a_new_database_needs_no_backup(tmp_path: Path) -> None:
    store = FakeStore()
    make_harness(tmp_path, setup_with(store, x25519.Identity.generate()))
    assert store.puts == 0


# --- restoring ----------------------------------------------------------------------------------


def test_the_check_command_describes_a_file_without_showing_money(
    b: Backed, tmp_path: Path
) -> None:
    b.h.bank(content="HIGHLANDS COFFEE", transferAmount=45_123)
    b.night()
    plain = b.opened(tmp_path / "plain.db")
    before = plain.read_bytes()
    ok, text = check_backup(plain)
    assert ok
    assert "2026-12-19 10:00" in text and "transactions: 1" in text and "schema 10" in text
    assert "HIGHLANDS" not in text and "45" not in text and "0123456789" not in text
    assert plain.read_bytes() == before


def test_the_check_command_refuses_other_files(b: Backed, tmp_path: Path) -> None:
    b.night()
    locked = tmp_path / "locked.age"
    locked.write_bytes(b.store.objects[b.store.backups()[0]])
    ok, text = check_backup(locked)
    assert not ok and "still encrypted" in text
    cut = tmp_path / "cut.db"
    cut.write_bytes(b.opened(tmp_path / "plain.db").read_bytes()[:20_000])
    assert not check_backup(cut)[0]
    assert not check_backup(tmp_path / "none.db")[0]
    assert not (tmp_path / "none.db").exists()


def bank_tx(at: datetime, name: str) -> BankTransaction:
    return BankTransaction(
        account_number="0123456789",
        direction="out",
        amount_vnd=45_000,
        occurred_at=at,
        content=name,
        reference_code=name,
        balance_vnd=None,
        api_id=name,
    )


def test_a_restored_older_one_fetches_every_bank_transaction_since(
    b: Backed, tmp_path: Path
) -> None:
    h = b.h
    h.app.reconcile()  # the first one is the 90-day backfill
    h.app.reconcile()
    b.night()
    made = h.clock.now
    (tmp_path / "new").mkdir()
    b.opened(tmp_path / "new" / "app.db")
    h.clock.advance(days=12)
    restored = make_harness(tmp_path / "new", clock=h.clock)
    restored._update_id = 100  # Telegram goes on counting
    restored.api.transactions = [bank_tx(made + timedelta(hours=1), "EARLY")]
    restored.app.reconcile()
    assert [r["Nội dung"] for r in restored.export_rows()] == ["EARLY"]
    restored.app.reconcile()  # back to the usual window
    since, until = restored.api.calls[-1]
    assert until - since == timedelta(hours=48)


def test_a_failed_reconciliation_does_not_move_the_mark(h: Harness) -> None:
    h.app.reconcile()
    h.app.reconcile()
    good = h.api.list_transactions

    def fail(since: datetime, until: datetime) -> list[BankTransaction]:
        raise ConnectionError

    h.clock.advance(days=5)
    h.api.list_transactions = fail  # type: ignore[method-assign]
    with pytest.raises(ConnectionError):
        h.app.reconcile()
    h.api.list_transactions = good  # type: ignore[method-assign]
    h.app.reconcile()
    since, until = h.api.calls[-1]
    assert until - since >= timedelta(days=5)
    h.clock.advance(days=200)
    h.app.reconcile()
    since, until = h.api.calls[-1]
    assert until - since == timedelta(days=90)
