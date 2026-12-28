"""The application core: every inbound edge (SePay, Telegram, scheduler) lands on ``App``."""

import csv
import hmac
import io
import json
import logging
import sqlite3
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any
from urllib.parse import quote

from financial_advisor.app import suggestions
from financial_advisor.app.backup import Backups, BackupSetup
from financial_advisor.app.budgets import Budgets, Outbox
from financial_advisor.app.categories import Categories, Category
from financial_advisor.app.coach import Coach
from financial_advisor.app.goals import Goals
from financial_advisor.app.inbox import Inbox, Turn, Typed, wiped_since
from financial_advisor.app.investments import Investments
from financial_advisor.app.jarchanges import JarChanges
from financial_advisor.app.jars import Jars
from financial_advisor.app.limits import NOTICE_PERCENT, Limits
from financial_advisor.app.paidfrom import PaidFrom
from financial_advisor.app.payday import Payday
from financial_advisor.app.summary import Summaries
from financial_advisor.app.websessions import WebSessions
from financial_advisor.db import Database, get_meta, set_meta
from financial_advisor.domain.budgets import month_of
from financial_advisor.domain.categorise import (
    FALLBACK_CATEGORY,
    Categorised,
    Choices,
    Rule,
    RuleOutcome,
    categorise,
)
from financial_advisor.domain.entry import (
    Entry,
    NotAnEntry,
    PatternMiss,
    Retype,
    at_day,
    check_entries,
    parse_entries,
)
from financial_advisor.domain.ledger import KIND_LABELS, VIETNAM, BankTransaction, Direction, Kind
from financial_advisor.domain.money import format_signed, format_vnd
from financial_advisor.domain.question import may_not_be_an_entry
from financial_advisor.domain.text import mask_account, mask_digits, memo_key, shorten
from financial_advisor.ports import (
    BankSource,
    Button,
    ClassificationRequest,
    Classifier,
    ClassifierUnavailable,
    CoachModel,
    EntryParser,
    EntryParserUnavailable,
    Keyboard,
    MessageKind,
    MessageReader,
    MessageReaderUnavailable,
    Messenger,
)

log = logging.getLogger(__name__)

MATCH_WINDOW = timedelta(minutes=2)
BACKFILL_WINDOW = timedelta(days=90)
RECONCILE_WINDOW = timedelta(hours=48)
RECONCILED = "reconciled_at"  # meta: when the last reconciliation that worked began
MAX_JOB_ATTEMPTS = 5
DUPLICATE_WINDOW = timedelta(hours=24)
LATE_AFTER = timedelta(minutes=2)  # a question is not answered this long after it was sent
MANUAL = "manual"  # transactions.source of a Nhập tay entry

ENTRY_HINT = (
    "• Gõ 'cafe 45k' để ghi chi tiêu bằng tiền mặt hoặc ví; "
    "'+' trước số tiền là tiền vào ('Minh trả +100k').\n"
)
BUDGET_HINT = (
    "• /chi: chi tiêu tháng này theo danh mục.\n• /ngansach: xem và đặt ngân sách từng danh mục.\n"
    "• /hu: xem 6 hũ còn bao nhiêu.\n"
    "• /muctieu: xem các mục tiêu tiết kiệm đã được bao nhiêu.\n"
    "• /tomtat: tóm tắt chi tiêu hàng ngày (mặc định 21:00) hoặc hàng tuần; đổi giờ hoặc tắt.\n"
    "• /web: mở ứng dụng web để xem tổng quan, giao dịch và gợi ý; /dangxuat: đăng xuất mọi "
    "thiết bị.\n"
)
QUESTION_HINT = (
    '• Hỏi về tiền của bạn bằng lời, ví dụ "tháng này tiêu bao nhiêu?", "còn bao nhiêu ngân sách '
    'ăn uống?", "hũ Hưởng thụ còn bao nhiêu?".\n'
)
RETYPE_TEXTS = {
    "zero": "Số tiền phải lớn hơn 0. Gõ lại giúp mình, ví dụ 'cafe 45k'.",
    "huge": "Số tiền lớn quá (tối đa 1.000 tỷ). Gõ lại giúp mình, ví dụ 'cafe 45k'.",
    "future": "Ngày đó chưa tới. Gõ lại giúp mình, ví dụ 'hôm qua cafe 45k'.",
    "date": "Ngày không hợp lệ. Gõ lại giúp mình, ví dụ '12/12 cafe 45k'.",
}
UNREADABLE_TEXT = "Mình chưa đọc được. Gõ lại giúp mình, ví dụ 'cafe 45k'."
# The buttons under a text the bot is unsure about: callback action → its meaning and label.
CHOICES = {
    "hent": (MessageKind.ENTRY, "Ghi khoản này"),
    "hask": (MessageKind.QUESTION, "Trả lời câu hỏi"),
}
UNSURE_TEXT = 'Mình chưa rõ "{text}" là một khoản cần ghi hay một câu hỏi. Chưa ghi gì cả.'
HELD_EXPIRED_TEXT = "Tin đó đã quá 24 giờ nên mình không còn giữ. Gõ lại giúp mình nhé."
UNCLASSIFIED_NOTE = "(chưa phân loại được, bấm Đổi danh mục)"

START_TEXT = (
    "Chào bạn! Mình là trợ lý tiền bạc của bạn trên Telegram.\n\n"
    "• Mỗi khi tài khoản liên kết có tiền vào hoặc ra, mình gửi một tin ngắn kèm danh mục. "
    "Đoán sai thì bấm nút để sửa, lần sau mình nhớ.\n"
    f"{ENTRY_HINT}"
    f"{QUESTION_HINT}"
    f"{BUDGET_HINT}"
    "• /export: gửi toàn bộ giao dịch dạng file CSV (mở được bằng Excel).\n"
    "• /xoadulieu: xoá toàn bộ dữ liệu.\n\n"
    "Lưu ý: việc phân loại và trả lời câu hỏi có dùng AI (Claude), nên đôi khi có thể sai. Khi bạn "
    "hỏi, câu hỏi, đoạn trò chuyện gần đây và các số liệu hoặc giao dịch cần để trả lời được gửi "
    "cho AI; mình giữ đoạn trò chuyện 30 ngày. Mình chỉ đọc được giao dịch, không thể chuyển hay "
    "rút tiền.\n\n"
    "Dữ liệu tiền bạc của bạn (cả trên ứng dụng web) nằm sau tài khoản Telegram này, nên hãy bật "
    "xác minh hai bước: "
    "Cài đặt → Quyền riêng tư và bảo mật → Xác minh hai bước."
)

HELP_TEXT = (
    "Mình làm được mấy việc này:\n"
    "• Báo từng giao dịch của tài khoản liên kết, kèm nút Đổi danh mục, Chuyển nội bộ, "
    "Hoàn tiền.\n"
    f"{ENTRY_HINT}"
    f"{QUESTION_HINT}"
    f"{BUDGET_HINT}"
    "• /export: gửi file CSV toàn bộ giao dịch.\n"
    "• /xoadulieu: xoá toàn bộ dữ liệu."
)

DELETE_INTRO = "Bạn sắp xoá toàn bộ dữ liệu của mình trong bot:"
DELETE_LOSES = (  # also listed on the web's Xoá dữ liệu page
    "tất cả giao dịch",
    "các quy tắc phân loại bot đã học",
    "ngân sách, 6 hũ và mục tiêu tiết kiệm",
    "các gợi ý bot đã gửi",
    "các danh mục bạn đã thêm, đổi tên hoặc ẩn",
    "lịch sử trò chuyện và nhật ký sử dụng",
)
DELETE_KEEPS = (
    "Việc này không thể hoàn tác. Cấu hình tài khoản liên kết và Telegram của bạn vẫn được giữ "
    "để bot tiếp tục chạy. Bản dữ liệu SePay lưu riêng không bị ảnh hưởng (bạn tự quản lý ở "
    "my.sepay.vn)."
)
DELETE_CONFIRM_TEXT = (
    "\n".join([DELETE_INTRO, *(f"• {lost}" for lost in DELETE_LOSES)]) + f"\n\n{DELETE_KEEPS}\n\n"
    "Để xác nhận, gõ đúng chữ XOÁ trong 5 phút tới. Gõ bất kỳ gì khác để huỷ."
)
DELETE_DONE_TEXT = "Đã xoá toàn bộ dữ liệu. Giao dịch mới vẫn sẽ được báo như bình thường."
DELETE_CANCELLED_TEXT = "Đã huỷ, dữ liệu vẫn còn nguyên."
WEB_LINK_TEXT = "Đường dẫn vào ứng dụng web (dùng một lần, hết hạn sau 15 phút):"
LINK_NOTE = "Nút bên dưới dùng một lần, hết hạn sau 15 phút."
JARS_PAGE = "/jars"  # on the web app
WEB_UNAVAILABLE_TEXT = "Ứng dụng web chưa được bật trên máy chủ này."
DELETE_WORD = "XOÁ"
DELETE_CONFIRM_WINDOW = timedelta(minutes=5)

CSV_COLUMNS = [
    "Ngày giờ",
    "Chiều",
    "Số tiền (VND)",
    "Danh mục",
    "Loại",
    "Danh mục hoàn tiền",
    "Nội dung",
    "Nguồn",
]


@dataclass(frozen=True)
class LinkedAccountConfig:
    bank: str
    account_number: str
    label: str


@dataclass(frozen=True)
class AppConfig:
    owner_telegram_id: int
    telegram_webhook_secret: str
    linked_accounts: list[LinkedAccountConfig] = field(default_factory=list)
    salary_threshold_vnd: int = 5_000_000
    quiet_start_hour: int = 22
    quiet_end_hour: int = 7
    label_prefix: str = ""  # set for the SePay test-mode instance
    llm_monthly_limit_vnd: int = 100_000  # all LLM use; at 100% the coach pauses
    web_base_url: str = ""  # https://… where the web app (F11) is served; "" = no /web


@dataclass(frozen=True)
class Ingested:
    tx_id: int | None  # None: unknown account, or deleted by /xoadulieu
    created: bool


@dataclass(frozen=True)
class WebResponse:
    status: int
    body: dict[str, object]


class TxChange(StrEnum):
    """What Son can do to one transaction, from a Telegram button or the web (F11 S2)."""

    CATEGORY = "category"  # money out: this Danh mục
    INTERNAL_TRANSFER = "internal_transfer"
    INCOME = "income"  # money in (also "Không" to the Lương question)
    SALARY = "salary"  # money in
    REFUND = "refund"  # money in: Hoàn tiền for this Danh mục


# What each change makes of a transaction: its kind, the rule it teaches (a Hoàn tiền is a
# one-off, never learned) and the only direction it applies to (None: both).
CHANGES: dict[TxChange, tuple[Kind, RuleOutcome | None, Direction | None]] = {
    TxChange.CATEGORY: (Kind.SPENDING, RuleOutcome.CATEGORY, "out"),
    TxChange.INTERNAL_TRANSFER: (Kind.INTERNAL_TRANSFER, RuleOutcome.INTERNAL_TRANSFER, None),
    TxChange.INCOME: (Kind.INCOME, RuleOutcome.INCOME, "in"),
    TxChange.SALARY: (Kind.SALARY, RuleOutcome.SALARY, "in"),
    TxChange.REFUND: (Kind.REFUND, None, "in"),
}


@dataclass(frozen=True)
class Changed:
    label: str  # what the transaction now shows: "Ăn uống", "Hoàn tiền · Ăn uống", "Lương"
    learned: bool  # a Quy tắc phân loại was saved from its memo


@dataclass(frozen=True)
class NewEntry:
    """A Nhập tay from the web form; ``choice`` None means Tự động."""

    direction: Direction
    amount_vnd: int
    memo: str
    occurred_at: datetime
    choice: TxChange | None = None
    category: str | None = None  # for TxChange.CATEGORY and TxChange.REFUND


@dataclass(frozen=True)
class Duplicate:
    """The other side of a possible double count between a Nhập tay and a bank transaction."""

    id: int
    manual: bool  # the other one is the Nhập tay (offered with Xoá khoản nhập tay)
    text: str


@dataclass(frozen=True)
class Added:
    tx_id: int
    label: str
    learned: bool
    unclassified: bool  # the LLM could not be reached: filed under Khác


@dataclass(frozen=True)
class CsvFile:
    name: str
    content: bytes
    count: int  # transactions in it


class App:
    def __init__(
        self,
        db: Database,
        config: AppConfig,
        messenger: Messenger,
        source: BankSource,
        classifier: Classifier,
        clock: Callable[[], datetime],
        entry_parser: EntryParser,
        message_reader: MessageReader,
        coach_model: CoachModel,
        aside: Callable[[Callable[[], None]], object] = lambda work: work(),
        backup: BackupSetup | None = None,
    ) -> None:
        """``aside`` runs the silent redraws of Telegram messages, one at a time and in order.
        Production gives it a thread, so that a slow Telegram does not hold up a web page."""
        self.db = db
        self.config = config
        self.messenger = messenger
        self.source = source
        self.classifier = classifier
        self.clock = clock
        self.entry_parser = entry_parser
        self.message_reader = message_reader
        self.aside = aside
        self.inbox = Inbox(db, clock, self._owner_id)
        self.categories = Categories(db, self._owner_id)
        outbox = Outbox(messenger, config.owner_telegram_id, self._with_prefix, self._quiet_now)
        self.outbox = outbox
        self.backups = Backups(db, outbox, clock, backup or BackupSetup())
        self.budgets = Budgets(
            db,
            outbox,
            clock,
            self._owner_id,
            self.categories,
        )
        self.jars = Jars(db, clock, self._owner_id, self.categories)
        self.goals = Goals(db, clock, self._owner_id, self.categories, self.jars)
        self.jar_changes = JarChanges(
            db, clock, self._owner_id, self.categories, self.jars, self.goals
        )
        self.paid_from = PaidFrom(db, self.categories, self.jars, self.goals)
        self.payday = Payday(
            db,
            outbox,
            clock,
            self._owner_id,
            self.categories,
            self.jars,
            self.goals,
            self._edit_quietly,
        )
        self.investments = Investments(
            db,
            outbox,
            clock,
            self._owner_id,
            self.categories,
            self.jars,
            self.goals,
            self._edit_quietly,
        )
        self.limits = Limits(db, clock, config.llm_monthly_limit_vnd)
        self.coach = Coach(
            db,
            outbox,
            clock,
            self._owner_id,
            self.categories,
            self.budgets,
            coach_model,
            self.limits,
            self.jars,
            self.goals,
        )
        self.web = WebSessions(db, clock, self._owner_id)
        self.summaries = Summaries(
            db,
            outbox,
            clock,
            self._owner_id,
            enabled=not config.label_prefix,  # the test-mode instance never sends summaries
            quiet_hours=(config.quiet_start_hour, config.quiet_end_hour),
        )

    # --- start-up ------------------------------------------------------------------------------
    def setup(self) -> None:
        """Migrate (after a Sao lưu, when one is due), then load the owner and the linked-account
        config into the database."""
        self.backups.before_migrations()
        self.db.migrate()
        with self.db.connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO users (telegram_id) VALUES (?)",
                (self.config.owner_telegram_id,),
            )
            user_id = self._owner_id(conn)
            for acc in self.config.linked_accounts:
                conn.execute(
                    """INSERT INTO linked_accounts (user_id, bank, account_number, label)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT (account_number) DO UPDATE SET bank = excluded.bank,
                           label = excluded.label, user_id = excluded.user_id""",
                    (user_id, acc.bank, acc.account_number, acc.label),
                )
            self.categories.seed(conn)

    def _owner_id(self, conn: sqlite3.Connection) -> int:
        row = conn.execute(
            "SELECT id FROM users WHERE telegram_id = ?", (self.config.owner_telegram_id,)
        ).fetchone()
        return int(row["id"])

    def healthy(self) -> bool:
        try:
            with self.db.connect() as conn:
                conn.execute("SELECT 1 FROM schema_version").fetchone()
        except sqlite3.Error:
            return False
        return True

    def record_llm_usage(
        self, model: str, input_tokens: int, output_tokens: int, cost_vnd: float
    ) -> None:
        """What ``Limits`` adds up: the 80% notice and the pause at 100%.

        One call costs well under 1đ, so the cost is kept fractional (SQLite stores it as REAL).
        """
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO llm_usage
                       (user_id, model, input_tokens, output_tokens, cost_vnd, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    self._owner_id(conn),
                    model,
                    input_tokens,
                    output_tokens,
                    cost_vnd,
                    _iso(self.clock()),
                ),
            )

    def check_llm_cost(self) -> None:
        """Every minute: one message a month once the LLM has used 80% of its limit."""
        spent = self.limits.notice_due()
        if spent is None:
            return
        limit = self.limits.monthly_vnd
        self._alert(
            f"AI đã dùng {format_vnd(spent)} trong hạn mức {format_vnd(limit)} của tháng này "
            f"(quá {NOTICE_PERCENT}%). Dùng hết thì mình tạm ngừng trả lời câu hỏi đến tháng sau; "
            "ghi khoản và phân loại vẫn chạy."
        )
        self.limits.noticed()

    # --- SePay webhook edge -------------------------------------------------------------------
    def receive_bank_webhook(self, body: bytes, headers: Mapping[str, str]) -> WebResponse:
        """Verify, store the raw payload once, enqueue processing. Never do slow work here."""
        now = self.clock()
        if not self.source.verify_webhook(body, headers, now):
            return WebResponse(401, {"success": False, "message": "Invalid signature"})
        try:
            tx = self.source.parse_webhook(body)
        except ValueError:
            return WebResponse(400, {"success": False, "message": "Invalid payload"})
        if tx.webhook_id is None:
            return WebResponse(400, {"success": False, "message": "Missing transaction id"})
        with self.db.connect() as conn:
            cur = conn.execute(
                """INSERT OR IGNORE INTO raw_webhooks
                       (sepay_id, account_number, payload, received_at)
                   VALUES (?, ?, ?, ?)""",
                (tx.webhook_id, tx.account_number, body.decode(), _iso(now)),
            )
            if cur.rowcount:
                self._enqueue(conn, "ingest_webhook", {"raw_id": cur.lastrowid})
        return WebResponse(200, {"success": True})

    # --- Telegram edge -----------------------------------------------------------------------
    def receive_telegram_update(self, update: dict[str, Any], secret_token: str | None) -> int:
        """Handle one Telegram update; returns the HTTP status for Telegram."""
        if not secret_token or not hmac.compare_digest(
            secret_token, self.config.telegram_webhook_secret
        ):
            return 403
        callback = update.get("callback_query")
        message = update.get("message")
        sender = (callback or message or {}).get("from", {}).get("id")
        if sender != self.config.owner_telegram_id:
            return 200  # strangers get no reply at all
        with self.inbox.update(int(update["update_id"])) as turn:
            if turn is Turn.OURS:
                self._handle_update(int(update["update_id"]), callback, message)
        return 503 if turn is Turn.BUSY else 200  # busy: Telegram keeps it until we are done

    def _handle_update(
        self, update_id: int, callback: dict[str, Any] | None, message: dict[str, Any] | None
    ) -> None:
        if callback:
            self._log_interaction("button")
            self.messenger.answer_callback(str(callback["id"]))
            if self._take_pending() == "delete_all":
                self._reply(DELETE_CANCELLED_TEXT)  # any other reply cancels the delete
            message_id = int(callback.get("message", {}).get("message_id", 0))
            self._on_button(str(callback.get("data", "")), message_id, update_id)
        elif message and isinstance(message.get("text"), str):
            text = str(message["text"]).strip()
            if text.startswith("/"):
                self._log_interaction("command")
            now = self.clock()
            sent = datetime.fromtimestamp(int(message["date"]), UTC)
            self._on_text(Typed(text, min(sent, now), update_id, now, late=now - sent > LATE_AFTER))

    def _on_text(self, typed: Typed) -> None:
        text = typed.text
        if not text.startswith("/"):
            self._on_plain_text(typed)
            return
        if self._take_pending() == "delete_all":  # a command cancels any wait
            self._reply(DELETE_CANCELLED_TEXT)
            return
        command, _, args = text.partition(" ")
        command = command.split("@")[0].lower()
        if command == "/start":
            self._reply(START_TEXT)
        elif command == "/chi":
            self.budgets.command_chi()
        elif command == "/ngansach":
            self.budgets.command_ngansach(args)
        elif command == "/hu":
            self._send_with_jars_page(self.jars.text())
        elif command == "/muctieu":
            self._send_with_jars_page(self.goals.text())
        elif command == "/tomtat":
            self.summaries.command_tomtat()
        elif command == "/web":
            self._send_web_link()
        elif command == "/dangxuat":
            ended = self.web.end_all()
            self._reply(f"Đã đăng xuất {ended} phiên.")
        elif command == "/export":
            self._export()
        elif command == "/xoadulieu":
            self._ask_delete()
        else:
            self._reply(HELP_TEXT)

    # --- F3: Nhập tay ------------------------------------------------------------------------
    def _on_plain_text(self, typed: Typed) -> None:
        """A delete confirmation, a budget amount, a Nhập tay or a Câu hỏi."""
        if self._finish_saved(typed):
            return
        with self.categories.steady:  # a budget wait holds a name
            waiting = self._take_pending()  # any text ends a wait; an expired one is ignored
            if waiting and self._answer_wait(waiting, typed.text):
                return
        kind = self._kind_of(typed.text)
        if kind is MessageKind.ENTRY:
            self._on_entry(typed)
            return
        self._log_interaction("message")
        if kind is MessageKind.QUESTION:
            self.coach.ask(typed)
        elif (held := self.inbox.hold(typed)) is not None:
            self.messenger.send_message(
                self.config.owner_telegram_id,
                self._with_prefix(UNSURE_TEXT.format(text=shorten(typed.text))),
                [[Button(label, f"{action}:{held}") for action, (_, label) in CHOICES.items()]],
            )

    def _answer_wait(self, waiting: str, text: str) -> bool:
        """True when the text answered what the bot was waiting for. The answer has then taken
        effect, so a reply that cannot be sent is not a reason to handle the text again: without
        the wait, "500k" would be a Nhập tay."""
        try:
            if waiting == "delete_all":
                self._log_interaction("message")  # before a wipe, which clears the log too
                self._answer_delete(text)
                return True
            if not (
                self.budgets.answer_wait(waiting, text) or self.payday.answer_wait(waiting, text)
            ):
                return False
            self._log_interaction("message")
        except Exception:
            log.exception("reply to an awaited answer not sent")
        return True

    def _kind_of(self, text: str) -> MessageKind:
        """Without a number it is a Câu hỏi; with one and no sign of a question or request, a
        Nhập tay. The LLM looks only at a number with such a sign."""
        if not any(ch.isdigit() for ch in text):
            return MessageKind.QUESTION
        if not may_not_be_an_entry(text):
            return MessageKind.ENTRY
        if self.limits.used_up():
            return MessageKind.UNSURE  # Son decides instead: recording goes on
        self.outbox.typing()
        try:
            return self.message_reader.read(mask_digits(text))
        except MessageReaderUnavailable as exc:
            log.warning("message reader unavailable: %s", exc)
            return MessageKind.UNSURE

    def _on_entry(self, typed: Typed, *, chosen: bool = False) -> None:
        """Save what was typed; ``chosen``: Son himself said it is an entry."""
        result = self._read_entries(typed.text, typed.sent_at)
        if isinstance(result, list):
            self._log_interaction("manual_entry")
            self._save_entries(result, typed)
            return
        self._log_interaction("message")
        if isinstance(result, Retype):
            self._reply(RETYPE_TEXTS[result.reason])
        elif isinstance(result, PatternMiss) or chosen:
            self._reply(UNREADABLE_TEXT)
        else:
            self.coach.ask(typed)

    def _on_held(self, typed: Typed, kind: MessageKind, label: str, message_id: int) -> None:
        """Son tapped what a text the bot was unsure about is."""
        if not typed.text:
            self._reply(HELD_EXPIRED_TEXT)
            return
        if kind is MessageKind.QUESTION:
            self.coach.ask(typed)
        elif not self._finish_saved(typed):
            self._on_entry(typed, chosen=True)
        text = self._with_prefix(f'"{shorten(typed.text)}"\nBạn chọn: {label}.')
        self._edit_quietly(message_id, text, None)

    def clean_up(self) -> None:
        """About once an hour: drop held texts past their window, old update ids and old chat."""
        self.inbox.clean_up()
        self.coach.clean_up()

    def _read_entries(
        self, text: str, now: datetime
    ) -> list[Entry] | Retype | PatternMiss | NotAnEntry:
        """The pattern first; the LLM parser only for what it cannot read (PatternMiss)."""
        result = parse_entries(text, now)
        if not isinstance(result, PatternMiss):
            return result
        today = now.astimezone(VIETNAM).date()
        try:
            parsed = self.entry_parser.parse(mask_digits(text), today)
        except EntryParserUnavailable as exc:
            log.warning("entry parser unavailable: %s", exc)
            return result
        if not parsed:
            return NotAnEntry()  # the LLM sees no entry either
        entries = [
            Entry(
                p.direction,
                p.amount_vnd,
                p.memo.strip(),
                now if p.day is None or p.day == today else at_day(p.day, now),
            )
            for p in parsed
        ]
        return check_entries(entries, now)

    def _save_entries(self, entries: list[Entry], typed: Typed) -> None:
        """Save every entry at once, then one reply listing them with Đổi danh mục and Xoá."""
        with self.db.connect() as conn:
            user_id = self._owner_id(conn)
            rules = self._rules(conn, user_id)
            choices = self.categories.choices()
        results = [self._categorise_or_khac(entry, rules, choices) for entry in entries]
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")  # no rename between settling a name and storing it
            if wiped_since(conn, user_id, typed.since):
                return
            ids = [
                self._insert_manual(
                    conn,
                    user_id,
                    entry,
                    result,
                    choices,
                    refund_category=None,
                    in_list=len(entries) > 1,
                    update_id=typed.update_id,
                )
                for entry, (result, _) in zip(entries, results, strict=True)
            ]
        self._report_entries(
            ids, {i for i, (_, failed) in zip(ids, results, strict=True) if failed}
        )

    def _finish_saved(self, typed: Typed) -> bool:
        """This update's entries were saved, but its handling failed or was cut off after that:
        do only what is missing. False when it saved none."""
        with self.db.connect() as conn:
            ids = [
                int(r["id"])
                for r in conn.execute(
                    "SELECT id FROM transactions WHERE user_id = ? AND update_id = ? ORDER BY id",
                    (self._owner_id(conn), typed.update_id),
                )
            ]
        if ids:
            self._report_entries(ids, set())
        return bool(ids)

    def _report_entries(self, ids: list[int], unclassified: set[int]) -> None:
        """The reply, unless it went out already, then the budget checks."""
        with self.categories.steady:
            rows = self._rows_by_id(ids)
            if rows and rows[0]["telegram_message_id"] is None:
                message_id = self.messenger.send_message(
                    self.config.owner_telegram_id,
                    self._render_entries(rows, unclassified),
                    self._entries_keyboard(rows, first=True),
                )
                with self.db.connect() as conn:
                    conn.executemany(
                        "UPDATE transactions SET telegram_message_id = ? WHERE id = ?",
                        [(message_id, i) for i in ids],
                    )
            # One check per category, after the reply, with an entry from this month if it has one
            # (a back-dated entry in the same message must not hide this month's alert).
            this_month = month_of(self.clock())
            checks: dict[str, datetime] = {}
            for row in rows:
                if category := _spending_category(row):
                    if category not in checks or month_of(_at(row)) == this_month:
                        checks[category] = _at(row)
            for category, occurred_at in checks.items():
                self.budgets.spending_went_up(category, occurred_at)

    def _categorise_or_khac(
        self, entry: Entry, rules: list[Rule], choices: Choices
    ) -> tuple[Categorised, bool]:
        """Categorise a Nhập tay; if the LLM cannot be reached, file it under Khác now (Son is
        waiting for the answer and can fix it with a tap). True when it was filed that way."""
        try:
            return self._categorise_entry(entry, rules, choices), False
        except ClassifierUnavailable as exc:
            log.warning("categoriser unavailable for a manual entry: %s", exc)
            return Categorised(Kind.SPENDING, FALLBACK_CATEGORY, learned=False), True

    def _insert_manual(
        self,
        conn: sqlite3.Connection,
        user_id: int,
        entry: Entry,
        result: Categorised,
        choices: Choices,
        *,
        refund_category: str | None,
        in_list: bool,
        update_id: int | None = None,
    ) -> int:
        """Inside the caller's write transaction (BEGIN IMMEDIATE)."""
        cur = conn.execute(
            """INSERT INTO transactions (user_id, source, direction, amount_vnd, content,
                   occurred_at, category, kind, refund_category, learned, notified, in_list,
                   update_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)""",
            (
                user_id,
                MANUAL,
                entry.direction,
                entry.amount_vnd,
                entry.memo,
                _iso(entry.occurred_at),
                self.categories.settle(conn, choices, result.category),
                result.kind.value,
                self.categories.settle(conn, choices, refund_category),
                int(result.learned),
                int(in_list),
                update_id,
                _iso(self.clock()),
            ),
        )
        return int(cur.lastrowid or 0)

    def _categorise_entry(self, entry: Entry, rules: list[Rule], choices: Choices) -> Categorised:
        def classify(request: ClassificationRequest) -> str | None:
            return self.classifier.classify(request) if request.memo.strip() else None

        result = categorise(
            direction=entry.direction,
            amount_vnd=entry.amount_vnd,
            memo=entry.memo,
            rules=rules,
            choices=choices,
            classify=classify,
            salary_threshold_vnd=self.config.salary_threshold_vnd,
        )
        return replace(result, ask_salary=False)  # the kind picker already offers Lương

    def _rows_by_id(self, ids: list[int]) -> list[sqlite3.Row]:
        with self.db.connect() as conn:
            marks = ",".join("?" * len(ids))
            return list(
                conn.execute(f"SELECT * FROM transactions WHERE id IN ({marks}) ORDER BY id", ids)
            )

    def _reply_rows(self, message_id: int) -> list[sqlite3.Row]:
        """The manual entries shown in one reply, in the order they were typed."""
        with self.db.connect() as conn:
            return list(
                conn.execute(
                    """SELECT * FROM transactions WHERE user_id = ? AND source = ?
                           AND telegram_message_id = ? ORDER BY id""",
                    (self._owner_id(conn), MANUAL, message_id),
                )
            )

    def _render_entries(self, rows: list[sqlite3.Row], unclassified: set[int] | None = None) -> str:
        unclassified = unclassified or set()
        as_list = _is_list(rows)
        lines = [f"Đã ghi {len(rows)} khoản:"] if as_list else []
        for number, row in enumerate(rows, start=1):
            summary = f"{_signed(row)} · {self._label(row)}{self._day_suffix(row)}"
            memo = _memo(row)
            notes = []
            if int(row["id"]) in unclassified:
                notes.append(UNCLASSIFIED_NOTE)
            if duplicate := self._bank_duplicate(row):
                notes.append(duplicate)
            if as_list:
                lines.append(f"{number}. {summary}" + (f" · {memo}" if memo else ""))
                lines.extend(f"   {note}" for note in notes)
            else:
                lines.append(f"Đã ghi: {summary}")
                if memo:
                    lines.append(memo)
                lines.extend(notes)
        return self._with_prefix("\n".join(lines))

    def _entries_keyboard(self, rows: list[sqlite3.Row], *, first: bool = False) -> Keyboard:
        if not _is_list(rows):
            tx_id = int(rows[0]["id"])
            if first and rows[0]["direction"] == "in":
                # A new money-in entry starts with the kind picker, as for bank money in.
                return [*self._kind_picker(tx_id), [Button("Xoá", f"del:{tx_id}")]]
            return [[Button("Đổi danh mục", f"cat:{tx_id}"), Button("Xoá", f"del:{tx_id}")]]
        return [
            [Button(f"Đổi danh mục {n}", f"cat:{r['id']}"), Button(f"Xoá {n}", f"del:{r['id']}")]
            for n, r in enumerate(rows, start=1)
        ]

    def _delete_entry(self, row: sqlite3.Row) -> str:
        """Xoá: delete a manual entry at once and update the messages that showed it: its own
        reply, and any bank message whose duplicate note pointed at it."""
        reply_id = row["telegram_message_id"]
        gone = f"Đã xoá: {_signed(row)}" + (f" · {memo}" if (memo := _memo(row)) else "")
        noting = self._bank_rows_noting(row)
        copy = noting[0] if noting else self._counterpart(row, earlier_only=False)
        with self.db.connect() as conn:
            if noting:
                self.jars.pass_on_known(conn, int(row["id"]), int(noting[0]["id"]))
            if copy is not None:  # the bank's may have come first
                self.paid_from.pass_on(conn, int(row["id"]), int(copy["id"]))
            conn.execute("DELETE FROM transactions WHERE id = ?", (row["id"],))
        if row["kind"] == Kind.REFUND.value and row["refund_category"]:
            refunded = str(row["refund_category"])  # without the refund, spending goes back up
        else:
            refunded = None
        if reply_id:
            remaining = self._reply_rows(int(reply_id))
            text = f"{self._render_entries(remaining)}\n{gone}" if remaining else gone
            keyboard = self._entries_keyboard(remaining) if remaining else None
            self._edit_quietly(
                int(reply_id), text if remaining else self._with_prefix(text), keyboard
            )
        for bank in noting:
            self._redraw(bank)  # without the duplicate note and its Xoá button
        if refunded:
            self.budgets.spending_went_up(refunded, _at(row))
        return gone

    def _bank_rows_noting(self, manual: sqlite3.Row) -> list[sqlite3.Row]:
        """Bank transactions whose Telegram message carries a duplicate note for this entry."""
        with self.db.connect() as conn:
            later = conn.execute(
                """SELECT * FROM transactions WHERE user_id = ? AND source != ?
                       AND direction = 'out' AND amount_vnd = ? AND id > ?
                       AND telegram_message_id IS NOT NULL""",
                (manual["user_id"], MANUAL, manual["amount_vnd"], manual["id"]),
            ).fetchall()
        return [
            b
            for b in later
            if (m := self._manual_duplicate(b)) is not None and m["id"] == manual["id"]
        ]

    # --- duplicates between Nhập tay and a linked account ------------------------------------
    def possible_duplicate(self, tx_id: int) -> Duplicate | None:
        """For the web page of a money out: its counterpart on the other side (Nhập tay vs
        bank) within ±24 h, whichever arrived first, so the pair shows on both pages."""
        row = self._owned_transaction(tx_id)
        match = self._counterpart(row, earlier_only=False) if row is not None else None
        if row is None or match is None:
            return None
        manual = match["source"] == MANUAL
        return Duplicate(int(match["id"]), manual, _duplicate_note(match, row))

    def _bank_duplicate(self, row: sqlite3.Row) -> str | None:
        """For a manual money-out: the note about a linked-account money-out that arrived before
        it (the note goes on whichever message came second)."""
        match = self._counterpart(row, earlier_only=True) if row["source"] == MANUAL else None
        return _duplicate_note(match, row) if match is not None else None

    def _manual_duplicate(self, row: sqlite3.Row) -> sqlite3.Row | None:
        """For a linked-account money-out: a manual money-out that arrived before it."""
        return self._counterpart(row, earlier_only=True) if row["source"] != MANUAL else None

    def _counterpart(self, row: sqlite3.Row, *, earlier_only: bool) -> sqlite3.Row | None:
        """The nearest money out of the same amount from the other side within ±24 h."""
        if row["direction"] != "out":
            return None
        other_is_manual = row["source"] != MANUAL
        with self.db.connect() as conn:
            candidates = conn.execute(
                f"""SELECT t.id, t.source, t.content, t.occurred_at, a.bank FROM transactions t
                        LEFT JOIN linked_accounts a ON a.id = t.linked_account_id
                    WHERE t.user_id = ? AND t.direction = 'out' AND t.amount_vnd = ?
                        AND t.source {"=" if other_is_manual else "!="} ?
                        {"AND t.id < ?" if earlier_only else "AND t.id != ?"}""",
                (row["user_id"], row["amount_vnd"], MANUAL, row["id"]),
            ).fetchall()
        return _nearest(candidates, row["occurred_at"])

    def _take_pending(self) -> str | None:
        """Clear whatever Son's next message was awaited for (the /xoadulieu confirmation or a
        budget amount); its action if still within its window."""
        with self.db.connect() as conn:
            user_id = self._owner_id(conn)
            pending = conn.execute(
                "SELECT action, expires_at FROM pending_actions WHERE user_id = ?", (user_id,)
            ).fetchone()
            conn.execute("DELETE FROM pending_actions WHERE user_id = ?", (user_id,))
        if pending is None or datetime.fromisoformat(pending["expires_at"]) < self.clock():
            return None
        return str(pending["action"])

    def request_delete(self) -> bool:
        """The web's delete request: ask in Telegram, where only XOÁ deletes. False if the
        warning could not be sent; then nothing is waiting for an XOÁ."""
        try:
            self._ask_delete()
        except Exception as exc:  # the adapter's error type is not the core's business
            log.warning("delete warning not sent: %s", exc)
            return False
        return True

    def _ask_delete(self) -> None:
        """Send the warning (with sound, always), then wait for XOÁ: an unsent warning leaves
        no wait, not even an earlier one."""
        self._take_pending()
        self._reply(DELETE_CONFIRM_TEXT)
        with self.db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO pending_actions (user_id, action, expires_at)"
                " VALUES (?, 'delete_all', ?)",
                (self._owner_id(conn), _iso(self.clock() + DELETE_CONFIRM_WINDOW)),
            )

    def _answer_delete(self, text: str) -> None:
        """The /xoadulieu confirmation: XOÁ wipes, anything else cancels."""
        if unicodedata.normalize("NFC", text) == unicodedata.normalize("NFC", DELETE_WORD):
            with self.db.connect() as conn:
                user_id = self._owner_id(conn)
            self._delete_all_data(user_id)
            backups = self.backups.erase_after_wipe()
            self._reply(DELETE_DONE_TEXT + (f"\n\n{backups}" if backups else ""))
        else:
            self._reply(DELETE_CANCELLED_TEXT)

    def _delete_all_data(self, user_id: int) -> None:
        """Wipe everything about the user's money; keep the user row and linked accounts."""
        with self.db.connect() as conn:
            accounts = [
                str(r["account_number"])
                for r in conn.execute(
                    "SELECT account_number FROM linked_accounts WHERE user_id = ?", (user_id,)
                )
            ]
            for table in (
                "investment_questions",
                "transactions",
                "categorisation_rules",
                "budgets",
                "jar_starts",
                "jar_answers",
                "jar_percents",
                "jar_moves",
                "paydays",  # before suggestions, which it points at
                "goal_moves",  # before goals, which it points at
                "goals",
                "messages",
                "interactions",
                "pending_actions",
                "suggestions",
                "budget_alerts",
                "web_sessions",
                "web_login_tokens",
                "held_messages",
                # telegram_updates stays: a repeated XOÁ must not be read as something new.
            ):
                conn.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
            conn.executemany(
                "DELETE FROM raw_webhooks WHERE account_number = ?", [(a,) for a in accounts]
            )
            self.categories.reset(conn)
            self.backups.data_wiped(conn)
            # Reconciliation must not re-import what was just deleted.
            conn.execute(
                "UPDATE users SET data_cleared_at = ? WHERE id = ?", (_iso(self.clock()), user_id)
            )

    def _on_button(self, data: str, message_id: int, update_id: int) -> None:
        action, _, rest = data.partition(":")
        if (
            self.budgets.on_button(action, rest, message_id)
            or self.summaries.on_button(action, rest, message_id)
            or self.payday.on_button(action, rest)
            or self.investments.on_button(action, rest)
        ):
            return
        if action in CHOICES:
            if rest.isdecimal():
                with self.inbox.held(int(rest), update_id) as typed:
                    if typed is not None:
                        self._on_held(typed, *CHOICES[action], message_id)
            return
        parts = rest.split(":")
        row = self._owned_transaction(int(parts[0])) if parts[0].isdigit() else None
        if row is None:
            return
        tx_id = int(row["id"])
        if action == "del":
            self.delete_manual_entry(tx_id)  # bank transactions are refused there
        elif action == "cat" and row["direction"] == "in":
            # Money in has no spending category: "Đổi danh mục" picks what kind of money it is.
            self._edit(row, self._kind_picker(tx_id))
        elif action == "cat":
            self._edit(row, self.categories.keyboard(f"setcat:{tx_id}:"))
        elif action == "ref" and row["direction"] == "in":
            self._edit(row, self.categories.keyboard(f"refcat:{tx_id}:"))
        elif action in ("setcat", "refcat") and len(parts) == 2:
            with self.categories.steady:
                category = self.categories.by_ref(parts[1])
                if category is not None:
                    change = TxChange.CATEGORY if action == "setcat" else TxChange.REFUND
                    self.change_transaction(tx_id, change, category)
                else:  # hidden since: offer what can be chosen now
                    self._edit(row, self.categories.keyboard(f"{action}:{tx_id}:"))
        elif action == "int":
            self.change_transaction(tx_id, TxChange.INTERNAL_TRANSFER)
        elif action == "sal" and len(parts) == 2:
            yes = parts[1] == "1"
            self.change_transaction(tx_id, TxChange.SALARY if yes else TxChange.INCOME)
        elif action == "kin":
            self.change_transaction(tx_id, TxChange.INCOME)

    # --- changing a transaction: the same for a Telegram button and the web (ADR 0003) --------
    def transaction(self, tx_id: int) -> sqlite3.Row | None:
        """Son's transaction with this id, or None."""
        return self._owned_transaction(tx_id)

    def hide_category(self, category: Category) -> str | None:
        """Ẩn: its Ngân sách goes from this month on, then it leaves every picker."""
        with self.categories.steady:
            now = self.categories.get(category.id)
            if now is None or now.hidden:
                return None
            budget = next((b for b in self.budgets.this_month() if b.category == now.name), None)
            if budget is not None and budget.limit is not None:
                self.budgets.set_limit(now.name, 0)
            return self.categories.hide(now)

    def change_transaction(
        self, tx_id: int, change: TxChange, category: str | None = None
    ) -> Changed | None:
        """Apply Son's answer: kind and categories, the Quy tắc phân loại it teaches (never for
        a Hoàn tiền), a silent redraw of the Telegram message, and the budget re-check for every
        category whose Chi tiêu may have gone up. None when it does not apply to this one."""
        with self.categories.steady:
            row = self._owned_transaction(tx_id)
            if row is None:
                return None
            kind, outcome, direction = CHANGES[change]
            if direction is not None and row["direction"] != direction:
                return None
            needs_category = change in (TxChange.CATEGORY, TxChange.REFUND)
            if needs_category and category not in self.categories.names():
                return None
            if row["kind"] == Kind.REFUND.value and row["refund_category"]:
                left_refund: str | None = str(row["refund_category"])
            else:
                left_refund = None
            self._set_kind(
                tx_id,
                kind=kind,
                category=category if change is TxChange.CATEGORY else None,
                refund_category=category if change is TxChange.REFUND else None,
            )
            learned = outcome is not None and self._learn(
                row, outcome, category if change is TxChange.CATEGORY else None
            )
            raised = [category] if change is TxChange.CATEGORY and category else []
            updated = self._owned_transaction(tx_id)
            assert updated is not None
            self._redraw(updated)
            if left_refund and (
                updated["kind"] != Kind.REFUND.value or updated["refund_category"] != left_refund
            ):
                raised.append(left_refund)  # the refund no longer lowers that category
            for name in raised:
                self.budgets.spending_went_up(name, _at(updated))
            return Changed(self._label(updated), learned)

    def delete_manual_entry(self, tx_id: int) -> str | None:
        """Xoá a Nhập tay ("Đã xoá: …"), or None: bank transactions would come back with
        reconciliation, so they cannot be deleted."""
        with self.categories.steady:
            row = self._owned_transaction(tx_id)
            if row is None or row["source"] != MANUAL:
                return None
            return self._delete_entry(row)

    def add_manual_entry(self, new: NewEntry) -> Added:
        """A Nhập tay from the web: categorised as a typed one when Tự động; an explicit choice
        teaches a rule as an immediate Đổi danh mục would. No Telegram message is sent."""
        with self.db.connect() as conn:
            user_id = self._owner_id(conn)
            rules = self._rules(conn, user_id)
            choices = self.categories.choices()
        unclassified = False
        if new.choice is None:
            entry = Entry(new.direction, new.amount_vnd, new.memo, new.occurred_at)
            result, unclassified = self._categorise_or_khac(entry, rules, choices)
        else:
            kind = CHANGES[new.choice][0]
            result = Categorised(kind, new.category if kind is Kind.SPENDING else None, False)
        refund_category = new.category if new.choice is TxChange.REFUND else None
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")  # no rename between settling a name and storing it
            tx_id = self._insert_manual(
                conn,
                user_id,
                Entry(new.direction, new.amount_vnd, new.memo, new.occurred_at),
                result,
                choices,
                refund_category=refund_category,
                in_list=False,
            )
        with self.categories.steady:
            self._log_interaction("manual_entry")
            row = self._owned_transaction(tx_id)
            assert row is not None
            outcome = CHANGES[new.choice][1] if new.choice is not None else None
            learned = outcome is not None and self._learn(row, outcome, row["category"])
            if category := _spending_category(row):
                self.budgets.spending_went_up(category, _at(row))
            return Added(tx_id, self._label(row), learned, unclassified)

    def log_web_edit(self) -> None:
        self._log_interaction("web_edit")

    @staticmethod
    def _kind_picker(tx_id: int) -> Keyboard:
        return [
            [Button("Thu nhập", f"kin:{tx_id}"), Button("Lương", f"sal:{tx_id}:1")],
            [Button("Hoàn tiền", f"ref:{tx_id}"), Button("Chuyển nội bộ", f"int:{tx_id}")],
        ]

    def _set_kind(
        self, tx_id: int, *, kind: Kind, category: str | None, refund_category: str | None
    ) -> None:
        """Apply Son's answer: kind and categories; the salary question counts as settled. What
        he said about it as an investment goes when it leaves that Danh mục."""
        with self.db.connect() as conn:
            conn.execute(
                """UPDATE transactions SET kind = ?, category = ?, refund_category = ?,
                       asking_salary = 0,
                       place = CASE WHEN category IS ? THEN place END,
                       placed_at = CASE WHEN category IS ? THEN placed_at END
                   WHERE id = ?""",
                (kind.value, category, refund_category, category, category, tx_id),
            )
            self.paid_from.recheck(conn, tx_id)

    def _learn(self, row: sqlite3.Row, outcome: RuleOutcome, category: str | None) -> bool:
        """Create or update the Quy tắc phân loại for this memo (numbers stripped); False when
        the memo has nothing to remember."""
        key = memo_key(str(row["content"]))
        if not key:
            return False
        with self.db.connect() as conn:
            conn.execute(
                """INSERT INTO categorisation_rules
                       (user_id, match_type, match_value, outcome, category, updated_at)
                   VALUES (?, 'memo_keyword', ?, ?, ?, ?)
                   ON CONFLICT (user_id, match_type, match_value) DO UPDATE SET
                       outcome = excluded.outcome, category = excluded.category,
                       updated_at = excluded.updated_at""",
                (row["user_id"], key, outcome.value, category, _iso(self.clock())),
            )
        return True

    def _owned_transaction(self, tx_id: int) -> sqlite3.Row | None:
        with self.db.connect() as conn:
            row: sqlite3.Row | None = conn.execute(
                "SELECT * FROM transactions WHERE id = ? AND user_id = ?",
                (tx_id, self._owner_id(conn)),
            ).fetchone()
        return row

    def _edit(
        self, row: sqlite3.Row, keyboard: Keyboard | None = None, *, quietly: bool = False
    ) -> None:
        if not row["telegram_message_id"]:
            return
        message_id = int(row["telegram_message_id"])
        if row["source"] == MANUAL:
            rows = self._reply_rows(message_id)
            text, default = self._render_entries(rows), self._entries_keyboard(rows)
        else:
            text, default = self._render(row), self._keyboard(row)
        if quietly:
            self._edit_quietly(message_id, text, keyboard if keyboard is not None else default)
            return
        self.messenger.edit_message(
            self.config.owner_telegram_id,
            message_id,
            text,
            keyboard if keyboard is not None else default,
        )

    def _redraw(self, row: sqlite3.Row) -> None:
        """Bring the transaction's Telegram message up to date after a change (no notification);
        a message Telegram will not edit any more is left as it is."""
        self._edit(row, quietly=True)

    def _edit_quietly(self, message_id: int, text: str, keyboard: Keyboard | None) -> None:
        """Only the call to Telegram is guarded: the change is saved whatever Telegram says
        (the adapter's error type is not the core's business), rendering bugs still raise.
        Nobody waits for it either: it goes through ``aside``."""

        def edit() -> None:
            try:
                self.messenger.edit_message(
                    self.config.owner_telegram_id, message_id, text, keyboard
                )
            except Exception as exc:
                log.warning("telegram message %s not updated: %s", message_id, exc)

        self.aside(edit)

    def _reply(self, text: str) -> None:
        self.messenger.send_message(self.config.owner_telegram_id, text)

    def _log_interaction(self, kind: str) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO interactions (user_id, kind, created_at) VALUES (?, ?, ?)",
                (self._owner_id(conn), kind, _iso(self.clock())),
            )

    def suggestion_log(self) -> list[tuple[str, str]]:
        """(source, text) of every saved Gợi ý: what the web page (F11) will show."""
        with self.db.connect() as conn:
            return suggestions.saved(conn, self._owner_id(conn))

    def interaction_log(self) -> list[tuple[str, str]]:
        """(kind, Vietnam date) of every interaction Son started: the 5-days-a-week measure."""
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT kind, created_at FROM interactions WHERE user_id = ? ORDER BY id",
                (self._owner_id(conn),),
            ).fetchall()
        return [(str(r["kind"]), _vn(r["created_at"]).date().isoformat()) for r in rows]

    # --- F5: export ---------------------------------------------------------------------------
    # --- F11: web app ------------------------------------------------------------------------
    def _send_web_link(self) -> None:
        button = self._web_button("Mở ứng dụng")
        if button is None:
            self._reply(WEB_UNAVAILABLE_TEXT)
            return
        self.messenger.send_message(self.config.owner_telegram_id, WEB_LINK_TEXT, [[button]])

    def _web_button(self, label: str, page: str = "") -> Button | None:
        """A one-time link into the web app, opening ``page``; None where it is not served."""
        if not self.config.web_base_url or self.config.label_prefix:
            return None
        url = f"{self.config.web_base_url}/login?t={self.web.new_link_token()}"
        return Button(label, "", url=url + (f"&to={quote(page, safe='')}" if page else ""))

    def _send_with_jars_page(self, text: str) -> None:
        """/hu and /muctieu: both are on the page Hũ."""
        button = self._web_button("Mở trang Hũ", JARS_PAGE)
        if button is not None:
            text += f"\n{LINK_NOTE}"
        self.messenger.send_message(
            self.config.owner_telegram_id,
            self._with_prefix(text),
            None if button is None else [[button]],
        )

    def log_web_visit(self) -> None:
        """At most one ``web`` interaction a Vietnam day."""
        today = self.clock().astimezone(VIETNAM).date()
        with self.db.connect() as conn:
            user_id = self._owner_id(conn)
            for r in conn.execute(
                "SELECT created_at FROM interactions WHERE user_id = ? AND kind = 'web'",
                (user_id,),
            ):
                if _vn(r["created_at"]).date() == today:
                    return
            conn.execute(
                "INSERT INTO interactions (user_id, kind, created_at) VALUES (?, 'web', ?)",
                (user_id, _iso(self.clock())),
            )

    def _export(self) -> None:
        file = self.export_csv()
        self.messenger.send_document(
            self.config.owner_telegram_id, file.name, file.content, f"{file.count} giao dịch"
        )

    def export_csv(self) -> CsvFile:
        """Every transaction as CSV: what /export sends and the web downloads."""
        with self.db.connect() as conn:
            rows = conn.execute(
                """SELECT t.*, a.label AS account_label FROM transactions t
                       LEFT JOIN linked_accounts a ON a.id = t.linked_account_id
                   WHERE t.user_id = ? ORDER BY t.occurred_at, t.id""",
                (self._owner_id(conn),),
            ).fetchall()
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(CSV_COLUMNS)
        for r in rows:
            writer.writerow(
                [
                    _vn(r["occurred_at"]).strftime("%Y-%m-%d %H:%M"),
                    "Tiền vào" if r["direction"] == "in" else "Tiền ra",
                    r["amount_vnd"],
                    r["category"] or "",
                    KIND_LABELS[Kind(r["kind"])],
                    r["refund_category"] or "",
                    mask_digits(str(r["content"])),
                    "Nhập tay" if r["source"] == MANUAL else (r["account_label"] or ""),
                ]
            )
        today = self.clock().astimezone(VIETNAM).strftime("%Y%m%d")
        content = ("\ufeff" + out.getvalue()).encode("utf-8")  # BOM so Excel reads Vietnamese
        return CsvFile(f"giao-dich-{today}.csv", content, len(rows))

    # --- jobs --------------------------------------------------------------------------------
    def _enqueue(self, conn: sqlite3.Connection, job_type: str, payload: dict[str, object]) -> None:
        conn.execute(
            "INSERT INTO jobs (type, payload, run_after) VALUES (?, ?, ?)",
            (job_type, json.dumps(payload), _iso(self.clock())),
        )

    def run_jobs(self) -> int:
        """Run every due job once. Failures retry with backoff; the 5th failure alerts Son."""
        with self.db.connect() as conn:
            due = conn.execute(
                """SELECT id, type, payload, attempts FROM jobs
                   WHERE status = 'pending' AND run_after <= ? ORDER BY id""",
                (_iso(self.clock()),),
            ).fetchall()
        for job in due:
            try:
                self._run_job(str(job["type"]), json.loads(job["payload"]))
            except Exception as exc:  # noqa: BLE001 - any failure is retried
                self._job_failed(int(job["id"]), str(job["type"]), int(job["attempts"]) + 1, exc)
            else:
                with self.db.connect() as conn:
                    conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (job["id"],))
        return len(due)

    def _job_failed(self, job_id: int, job_type: str, attempts: int, exc: Exception) -> None:
        log.warning("job %s (%s) failed, attempt %s: %s", job_id, job_type, attempts, exc)
        status = "failed" if attempts >= MAX_JOB_ATTEMPTS else "pending"
        retry_at = self.clock() + timedelta(minutes=2**attempts)
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE jobs SET attempts = ?, status = ?, run_after = ?, last_error = ? "
                "WHERE id = ?",
                (attempts, status, _iso(retry_at), repr(exc)[:500], job_id),
            )
        if status == "failed":
            self._alert(f"Một việc nền thất bại {attempts} lần ({job_type}). Kiểm tra log máy chủ.")

    def _run_job(self, job_type: str, payload: dict[str, object]) -> None:
        if job_type == "ingest_webhook":
            self._ingest_webhook(int(str(payload["raw_id"])))
        elif job_type == "notify":
            self._notify(int(str(payload["tx_id"])))
        else:
            raise ValueError(f"unknown job type {job_type}")

    def _ingest_webhook(self, raw_id: int) -> None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT payload FROM raw_webhooks WHERE id = ?", (raw_id,)
            ).fetchone()
        if row is None:  # wiped by /xoadulieu meanwhile
            return
        tx = self.source.parse_webhook(str(row["payload"]).encode())
        result = self._ingest(tx, source="sepay", alert_unknown=True)
        if result.tx_id is not None:
            with self.db.connect() as conn:
                conn.execute("UPDATE raw_webhooks SET processed = 1 WHERE id = ?", (raw_id,))
            self._notify(result.tx_id)

    # --- scheduler edge: backfill and reconciliation -----------------------------------------
    def run_backfill(self) -> None:
        """First run only: load the last 90 days, categorised, and send one summary message."""
        if self._backfill_done():
            return
        now = self.clock()
        money_in = money_out = count = 0
        for tx in self._fetch(BACKFILL_WINDOW):
            result = self._ingest(tx, source="backfill", notified=True)
            if result.created:
                count += 1
                if tx.direction == "in":
                    money_in += tx.amount_vnd
                else:
                    money_out += tx.amount_vnd
        with self.db.connect() as conn:
            set_meta(conn, "backfill_done", _iso(now))
            set_meta(conn, RECONCILED, _iso(now))
        text = (
            f"Đã tải lịch sử 90 ngày: {count} giao dịch.\n"
            f"Tiền vào: {format_vnd(money_in)}\n"
            f"Tiền ra: {format_vnd(money_out)}\n"
            "Từ giờ mỗi giao dịch mới sẽ được báo ngay. Gõ /export để xem toàn bộ."
        )
        self.messenger.send_message(
            self.config.owner_telegram_id, self._with_prefix(text), silent=self._quiet_now()
        )

    def run_summary(self) -> None:
        """About once a minute: send the daily or weekly Tóm tắt when it is due."""
        self.summaries.tick()

    def run_paydays(self) -> None:
        """About once a minute: the payday message for a new Lương."""
        self.payday.tick()

    def run_investments(self) -> None:
        """About once a minute: ask where an investment belongs, when only Son knows."""
        self.investments.tick()

    def run_backup(self) -> None:
        """About once a minute: the nightly Sao lưu, when due, and what Son must know of it."""
        self.backups.tick()

    def reconcile(self) -> None:
        """Hourly: catch transactions that never arrived by webhook, from 48 h before the last
        time this worked. After a long outage or a restored Sao lưu that closes the gap."""
        if not self._backfill_done():
            self.run_backfill()
            return
        now = self.clock()
        with self.db.connect() as conn:
            # A database from before RECONCILED was kept still knows when its history began.
            last = get_meta(conn, RECONCILED) or get_meta(conn, "backfill_done")
        window = RECONCILE_WINDOW
        if last is not None:
            window += max(timedelta(0), now - datetime.fromisoformat(last))
        found = 0
        for tx in self._fetch(min(window, BACKFILL_WINDOW)):
            result = self._ingest(tx, source="reconcile")
            if result.created and result.tx_id is not None:
                found += 1
                with self.db.connect() as conn:
                    self._enqueue(conn, "notify", {"tx_id": result.tx_id})
        with self.db.connect() as conn:
            set_meta(conn, RECONCILED, _iso(now))
        if found:
            self._alert(
                f"Đối soát với SePay tìm thấy {found} giao dịch mà webhook bỏ lỡ. "
                "Mình đã thêm và báo từng giao dịch bên dưới."
            )

    # --- ingest (one path for webhook, reconcile and backfill) -------------------------------
    def _backfill_done(self) -> bool:
        with self.db.connect() as conn:
            return bool(conn.execute("SELECT 1 FROM meta WHERE key = 'backfill_done'").fetchone())

    def _fetch(self, window: timedelta) -> list[BankTransaction]:
        """Transactions from the bank source for the last ``window``, oldest first."""
        now = self.clock()
        return sorted(self.source.list_transactions(now - window, now), key=lambda t: t.occurred_at)

    def _ingest(
        self,
        tx: BankTransaction,
        *,
        source: str,
        notified: bool = False,
        alert_unknown: bool = False,
    ) -> Ingested:
        """Store a transaction once, categorised; the same path for every source."""
        with self.db.connect() as conn:
            account = conn.execute(
                "SELECT id, user_id FROM linked_accounts WHERE account_number = ?",
                (tx.account_number,),
            ).fetchone()
            if account is None:
                unknown = True
            else:
                unknown = False
                existing = self._find_existing(conn, int(account["id"]), tx)
                if existing is not None:
                    return Ingested(existing, created=False)
                user_id = int(account["user_id"])
                cleared = conn.execute(
                    "SELECT data_cleared_at FROM users WHERE id = ?", (user_id,)
                ).fetchone()["data_cleared_at"]
                if cleared and tx.occurred_at <= datetime.fromisoformat(cleared):
                    return Ingested(None, created=False)  # deleted by /xoadulieu
                rules = self._rules(conn, user_id)
                choices = self.categories.choices()
        if unknown:
            # The API lists every account in the SePay company; only a webhook for an
            # unconfigured account points at a misconfiguration worth an alert.
            if alert_unknown:
                self._alert(
                    f"Nhận giao dịch từ {mask_account(tx.account_number)}, chưa có trong cấu "
                    "hình tài khoản liên kết. Giao dịch đã được lưu nhưng chưa xử lý; nếu đúng là "
                    "tài khoản của bạn, thêm nó vào cấu hình tài khoản liên kết."
                )
            return Ingested(None, created=False)

        result = categorise(
            direction=tx.direction,
            amount_vnd=tx.amount_vnd,
            memo=tx.content,
            rules=rules,
            choices=choices,
            classify=self.classifier.classify,
            salary_threshold_vnd=self.config.salary_threshold_vnd,
        )
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")  # no rename between settling the name and storing it
            cur = conn.execute(
                """INSERT INTO transactions (user_id, linked_account_id, source, direction,
                       amount_vnd, content, reference_code, balance_vnd, occurred_at, category,
                       kind, learned, asking_salary, sepay_webhook_id, sepay_api_id, notified,
                       created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    user_id,
                    int(account["id"]),
                    source,
                    tx.direction,
                    tx.amount_vnd,
                    tx.content,
                    tx.reference_code,
                    tx.balance_vnd,
                    _iso(tx.occurred_at),
                    self.categories.settle(conn, choices, result.category),
                    result.kind.value,
                    int(result.learned),
                    int(result.ask_salary and not notified),  # no message, no question
                    tx.webhook_id,
                    tx.api_id,
                    int(notified),
                    _iso(self.clock()),
                ),
            )
            return Ingested(cur.lastrowid, created=True)

    def _find_existing(
        self, conn: sqlite3.Connection, account_id: int, tx: BankTransaction
    ) -> int | None:
        """The stored copy of this transaction, from any source; records the other source's id.

        The webhook id and the v2 API id differ, so a copy from the other source is recognised by
        linked account, direction, amount, reference code (or memo when one side has none) and a
        time within ±2 minutes.
        """
        for column, value in (("sepay_webhook_id", tx.webhook_id), ("sepay_api_id", tx.api_id)):
            if value is not None:
                row = conn.execute(
                    f"SELECT id FROM transactions WHERE {column} = ?", (value,)
                ).fetchone()
                if row is not None:
                    return int(row["id"])
        candidates = conn.execute(
            """SELECT id, reference_code, content, occurred_at, sepay_webhook_id, sepay_api_id
               FROM transactions
               WHERE linked_account_id = ? AND direction = ? AND amount_vnd = ?""",
            (account_id, tx.direction, tx.amount_vnd),
        ).fetchall()
        for row in candidates:
            close = abs(datetime.fromisoformat(row["occurred_at"]) - tx.occurred_at) <= MATCH_WINDOW
            if row["reference_code"] and tx.reference_code:
                same = row["reference_code"] == tx.reference_code
            else:
                same = row["content"] == tx.content
            if close and same:
                conn.execute(
                    """UPDATE transactions SET sepay_webhook_id = COALESCE(sepay_webhook_id, ?),
                           sepay_api_id = COALESCE(sepay_api_id, ?) WHERE id = ?""",
                    (tx.webhook_id, tx.api_id, row["id"]),
                )
                return int(row["id"])
        return None

    def _rules(self, conn: sqlite3.Connection, user_id: int) -> list[Rule]:
        rows = conn.execute(
            "SELECT match_value, outcome, category FROM categorisation_rules WHERE user_id = ?",
            (user_id,),
        ).fetchall()
        return [Rule(r["match_value"], RuleOutcome(r["outcome"]), r["category"]) for r in rows]

    # --- messages to Son ---------------------------------------------------------------------
    def _notify(self, tx_id: int) -> None:
        """Send the transaction message once (safe to call again after a failed send)."""
        with self.categories.steady:
            with self.db.connect() as conn:
                row = conn.execute("SELECT * FROM transactions WHERE id = ?", (tx_id,)).fetchone()
            if row is None:
                return
            if not row["notified"]:
                silent = bool(row["learned"]) or self._quiet_now()
                message_id = self.messenger.send_message(
                    self.config.owner_telegram_id, self._render(row), self._keyboard(row), silent
                )
                with self.db.connect() as conn:
                    conn.execute(
                        """UPDATE transactions SET notified = 1, telegram_message_id = ?
                           WHERE id = ?""",
                        (message_id, tx_id),
                    )
            # Also on a retry after the message went out: an alert that failed to send comes now.
            if category := _spending_category(row):
                self.budgets.spending_went_up(category, _at(row))

    @staticmethod
    def _label(row: sqlite3.Row) -> str:
        kind = Kind(row["kind"])
        if kind is Kind.SPENDING:
            return str(row["category"])
        if kind is Kind.REFUND:
            return f"{KIND_LABELS[kind]} · {row['refund_category']}"
        return KIND_LABELS[kind]

    def _day_suffix(self, row: sqlite3.Row) -> str:
        """' · dd/mm' when the entry is not from today (Vietnam time)."""
        day = _vn(row["occurred_at"]).date()
        today = self.clock().astimezone(VIETNAM).date()
        return "" if day == today else f" · {day:%d/%m}"

    def _render(self, row: sqlite3.Row) -> str:
        label = self._label(row)
        lines = [f"{format_signed(int(row['amount_vnd']), row['direction'])} · {label}"]
        if row["content"]:
            lines.append(shorten(mask_digits(str(row["content"]))))
        if row["balance_vnd"]:
            lines.append(f"Số dư: {format_vnd(int(row['balance_vnd']))}")
        if row["asking_salary"]:
            lines.append("Đây có phải lương không?")
        if manual := self._manual_duplicate(row):
            lines.append(_duplicate_note(manual, row))
        return self._with_prefix("\n".join(lines))

    def _keyboard(self, row: sqlite3.Row) -> Keyboard:
        tx_id = int(row["id"])
        if row["direction"] == "out":
            rows = [
                [Button("Đổi danh mục", f"cat:{tx_id}"), Button("Chuyển nội bộ", f"int:{tx_id}")]
            ]
        else:
            rows = [
                [
                    Button("Đổi danh mục", f"cat:{tx_id}"),
                    Button("Chuyển nội bộ", f"int:{tx_id}"),
                    Button("Hoàn tiền", f"ref:{tx_id}"),
                ]
            ]
        if row["asking_salary"]:
            rows.append(
                [Button("Đúng, là lương", f"sal:{tx_id}:1"), Button("Không", f"sal:{tx_id}:0")]
            )
        if manual := self._manual_duplicate(row):
            rows[0].append(Button("Xoá khoản nhập tay", f"del:{manual['id']}"))
        return rows

    def _quiet_now(self) -> bool:
        hour = self.clock().astimezone(VIETNAM).hour
        start, end = self.config.quiet_start_hour, self.config.quiet_end_hour
        return hour >= start or hour < end

    def _alert(self, text: str) -> None:
        """System alerts to Son are never silent."""
        self.messenger.send_message(self.config.owner_telegram_id, self._with_prefix(f"⚠️ {text}"))

    def _with_prefix(self, text: str) -> str:
        """Mark everything from the SePay test-mode instance so it is never mistaken for real."""
        return f"{self.config.label_prefix}\n{text}" if self.config.label_prefix else text


def _iso(value: datetime) -> str:
    return value.isoformat()


def _spending_category(row: sqlite3.Row) -> str | None:
    """The category a transaction adds Chi tiêu to (money out of kind spending), else None."""
    if row["direction"] == "out" and row["kind"] == Kind.SPENDING.value and row["category"]:
        return str(row["category"])
    return None


def _at(row: sqlite3.Row) -> datetime:
    return datetime.fromisoformat(row["occurred_at"])


def _vn(stored: str) -> datetime:
    return datetime.fromisoformat(stored).astimezone(VIETNAM)


def _signed(row: sqlite3.Row) -> str:
    return format_signed(int(row["amount_vnd"]), row["direction"])


def _memo(row: sqlite3.Row, limit: int = 80) -> str:
    return shorten(mask_digits(str(row["content"])), limit)


def _is_list(rows: list[sqlite3.Row]) -> bool:
    """A reply that listed several entries stays a numbered list after Xoá leaves one."""
    return len(rows) > 1 or any(r["in_list"] for r in rows)


def _nearest(candidates: list[sqlite3.Row], occurred_at: str) -> sqlite3.Row | None:
    """The candidate closest in time to ``occurred_at``, if within the duplicate window."""
    at = datetime.fromisoformat(occurred_at)
    best = min(
        candidates,
        key=lambda c: abs(datetime.fromisoformat(c["occurred_at"]) - at),
        default=None,
    )
    if best is None or abs(datetime.fromisoformat(best["occurred_at"]) - at) > DUPLICATE_WINDOW:
        return None
    return best


def _duplicate_note(other: sqlite3.Row, row: sqlite3.Row) -> str:
    """The possible-duplicate line, naming the other side of the pair."""
    if other["source"] == MANUAL:
        return f"Có thể trùng với khoản nhập tay '{_memo(other, 40)}' lúc {_when(other, row)}"
    return f"Có thể trùng với giao dịch {other['bank']} lúc {_when(other, row)}"


def _when(other: sqlite3.Row, row: sqlite3.Row) -> str:
    """HH:MM of the other transaction, with dd/mm when it is on a different day."""
    theirs, ours = _vn(other["occurred_at"]), _vn(row["occurred_at"])
    return f"{theirs:%H:%M}" if theirs.date() == ours.date() else f"{theirs:%d/%m %H:%M}"
