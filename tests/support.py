"""Test harness for seam 1: the app driven through its inbound edges, with fake outbound ports."""

import hashlib
import hmac
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from starlette.testclient import TestClient

from financial_advisor.adapters.sepay import SepaySource
from financial_advisor.app.backup import BackupSetup
from financial_advisor.app.service import App, AppConfig, LinkedAccountConfig
from financial_advisor.app.web import build_asgi
from financial_advisor.db import MIGRATIONS, Database
from financial_advisor.domain.categorise import STARTER_CATEGORIES
from financial_advisor.domain.ledger import BankTransaction
from financial_advisor.ports import (
    ClassificationRequest,
    ClassifierUnavailable,
    CoachModelUnavailable,
    CoachRequest,
    CoachStep,
    EntryParserUnavailable,
    Keyboard,
    MessageKind,
    MessageReaderUnavailable,
    ParsedEntry,
)

OWNER_ID = 111
COACH_ANSWER = "Mình trả lời đây."
STRANGER_ID = 999
ACCOUNT = "0123456789"
SEPAY_SECRET = "sepay-secret"
TELEGRAM_SECRET = "telegram-secret"
TEST_MODE_SECRET = "sepay-test-secret"
WEB_BASE_URL = "https://testserver"


@dataclass
class Sent:
    chat_id: int
    message_id: int
    text: str
    keyboard: Keyboard | None
    silent: bool


@dataclass
class Document:
    chat_id: int
    filename: str
    content: bytes
    caption: str


class FakeMessenger:
    """Records everything the bot sends, as Son would see it."""

    def __init__(self) -> None:
        self.sent: list[Sent] = []
        self.edits: list[Sent] = []
        self.documents: list[Document] = []
        self.answered: list[str] = []
        self.typing: list[int] = []
        self.fail_next = 0
        self.fail_once_containing: str | None = None  # fail the next send whose text has this
        self.refuse_edits = False  # Telegram will not edit (e.g. the message is gone)
        self._next_id = 1000

    def send_message(
        self, chat_id: int, text: str, keyboard: Keyboard | None = None, silent: bool = False
    ) -> int:
        if self.fail_next:
            self.fail_next -= 1
            raise ConnectionError("telegram unreachable")
        if self.fail_once_containing and self.fail_once_containing in text:
            self.fail_once_containing = None
            raise ConnectionError("telegram unreachable")
        self._next_id += 1
        self.sent.append(Sent(chat_id, self._next_id, text, keyboard, silent))
        return self._next_id

    def edit_message(
        self, chat_id: int, message_id: int, text: str, keyboard: Keyboard | None = None
    ) -> None:
        if self.refuse_edits:
            raise RuntimeError("Bad Request: message can't be edited")
        self.edits.append(Sent(chat_id, message_id, text, keyboard, False))

    def send_document(self, chat_id: int, filename: str, content: bytes, caption: str) -> None:
        self.documents.append(Document(chat_id, filename, content, caption))

    def answer_callback(self, callback_id: str, text: str | None = None) -> None:
        self.answered.append(callback_id)

    def send_typing(self, chat_id: int) -> None:
        self.typing.append(chat_id)

    # helpers -------------------------------------------------------------------------------
    def last(self) -> Sent:
        return self.sent[-1]

    def last_edit(self) -> Sent:
        return self.edits[-1]

    def texts(self) -> list[str]:
        return [s.text for s in self.sent]


class FakeSepayApi:
    """Serves the transactions SePay's API would return for a time window."""

    def __init__(self) -> None:
        self.transactions: list[BankTransaction] = []
        self.calls: list[tuple[datetime, datetime]] = []

    def list_transactions(self, since: datetime, until: datetime) -> list[BankTransaction]:
        self.calls.append((since, until))
        return [t for t in self.transactions if since <= t.occurred_at <= until]


class FakeClassifier:
    """Returns a fixed category and records exactly what reached the LLM."""

    def __init__(self, answer: str | None = "Mua sắm") -> None:
        self.answer = answer
        self.requests: list[ClassificationRequest] = []
        self.fail_next = 0

    def classify(self, request: ClassificationRequest) -> str | None:
        self.requests.append(request)
        if self.fail_next:
            self.fail_next -= 1
            raise ClassifierUnavailable("claude unreachable")
        return self.answer


class FakeEntryParser:
    """The LLM fallback for Nhập tay: returns scripted entries and records what reached it."""

    def __init__(self) -> None:
        self.answer: list[ParsedEntry] | None = None
        self.requests: list[tuple[str, date]] = []
        self.fail_next = 0

    def parse(self, text: str, today: date) -> list[ParsedEntry] | None:
        self.requests.append((text, today))
        if self.fail_next:
            self.fail_next -= 1
            raise EntryParserUnavailable("llm unreachable")
        return self.answer


class FakeMessageReader:
    """The LLM check for a typed text that looks like a question: a scripted answer."""

    def __init__(self) -> None:
        self.answer = MessageKind.UNSURE
        self.requests: list[str] = []
        self.fail_next = 0

    def read(self, text: str) -> MessageKind:
        self.requests.append(text)
        if self.fail_next:
            self.fail_next -= 1
            raise MessageReaderUnavailable("llm unreachable")
        return self.answer


class FakeCoachModel:
    """The coach's LLM: plays a script of steps (the last one repeats) and records its input."""

    def __init__(self) -> None:
        self.script: list[CoachStep | None | Callable[[], CoachStep | None]] = [
            CoachStep(answer=COACH_ANSWER)
        ]
        self.requests: list[CoachRequest] = []
        self.fail_next = 0

    def next_step(self, request: CoachRequest, timeout: float) -> CoachStep | None:
        self.requests.append(request)
        if self.fail_next:
            self.fail_next -= 1
            raise CoachModelUnavailable("llm unreachable")
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        return step() if callable(step) else step


@dataclass
class Clock:
    now: datetime = field(default_factory=lambda: datetime(2026, 12, 19, 3, 0, tzinfo=UTC))

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now = self.now + timedelta(**kwargs)


@dataclass
class Harness:
    app: App
    client: TestClient
    messenger: FakeMessenger
    api: FakeSepayApi
    classifier: FakeClassifier
    clock: Clock
    test_app: App
    parser: FakeEntryParser
    reader: FakeMessageReader
    coach: FakeCoachModel
    _update_id: int = 0
    _webhook_id: int = 5000

    # --- SePay edge ---------------------------------------------------------------------------
    def sepay_payload(self, **overrides: Any) -> dict[str, Any]:
        self._webhook_id += 1
        local = self.clock.now.astimezone(VIETNAM_TZ).strftime("%Y-%m-%d %H:%M:%S")
        payload: dict[str, Any] = {
            "id": self._webhook_id,
            "gateway": "TPBank",
            "transactionDate": local,
            "accountNumber": ACCOUNT,
            "subAccount": "",
            "code": None,
            "content": "HIGHLANDS COFFEE LE LOI",
            "transferType": "out",
            "description": "",
            "transferAmount": 45_000,
            "accumulated": 12_455_000,
            "referenceCode": f"FT{self._webhook_id}",
        }
        payload.update(overrides)
        return payload

    def post_sepay(
        self,
        payload: dict[str, Any],
        *,
        secret: str = SEPAY_SECRET,
        path: str = "/webhooks/sepay",
        timestamp: int | None = None,
    ) -> Any:
        body = json.dumps(payload).encode()
        ts = int(self.clock.now.timestamp()) if timestamp is None else timestamp
        digest = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
        return self.client.post(
            path,
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-SePay-Signature": f"sha256={digest}",
                "X-SePay-Timestamp": str(ts),
            },
        )

    def bank(self, **overrides: Any) -> Sent:
        """A signed webhook arrives and the worker runs; return the transaction message."""
        before = len(self.messenger.sent)
        response = self.post_sepay(self.sepay_payload(**overrides))
        assert response.status_code == 200, response.text
        self.app.run_jobs()
        assert len(self.messenger.sent) == before + 1, self.messenger.texts()[before:]
        return self.messenger.last()

    # --- Telegram edge ------------------------------------------------------------------------
    def _post_update(self, update: dict[str, Any], secret: str = TELEGRAM_SECRET) -> Any:
        """One update; returns once the coach has answered whatever it was asked."""
        self._update_id += 1
        response = self.client.post(
            "/webhooks/telegram",
            json={"update_id": self._update_id, **update},
            headers={"X-Telegram-Bot-Api-Secret-Token": secret},
        )
        self.app.coach.wait()
        return response

    def say(self, text: str, *, from_id: int = OWNER_ID, secret: str = TELEGRAM_SECRET) -> Any:
        return self._post_update(
            {
                "message": {
                    "message_id": self._update_id + 1,
                    "from": {"id": from_id, "is_bot": False, "first_name": "Son"},
                    "chat": {"id": from_id, "type": "private"},
                    "date": int(self.clock.now.timestamp()),
                    "text": text,
                }
            },
            secret,
        )

    def tap(self, message: Sent, label: str, *, from_id: int = OWNER_ID) -> Any:
        """Tap the button with this label on a message (or on its latest edit)."""
        current = next(
            (e for e in reversed(self.messenger.edits) if e.message_id == message.message_id),
            message,
        )
        assert current.keyboard, f"no buttons on: {current.text}"
        data = next((b.data for row in current.keyboard for b in row if b.text == label), None)
        assert data is not None, f"no button {label!r} in {current.keyboard}"
        return self._post_update(
            {
                "callback_query": {
                    "id": f"cb{self._update_id}",
                    "from": {"id": from_id, "is_bot": False, "first_name": "Son"},
                    "message": {
                        "message_id": message.message_id,
                        "chat": {"id": message.chat_id, "type": "private"},
                    },
                    "data": data,
                }
            }
        )

    # --- browser edge (F11 web app) --------------------------------------------------------------
    def web_link(self) -> str:
        """Son types /web; the path of the one-time link in the reply's button."""
        assert self.say("/web").status_code == 200
        (button,) = self.messenger.last().keyboard[0]  # type: ignore[index]
        assert button.url and button.url.startswith(WEB_BASE_URL + "/login?t=")
        return button.url.removeprefix(WEB_BASE_URL)

    def web_login(self) -> None:
        """Open the link and tap [Vào ứng dụng]: the client now holds a session cookie."""
        token = self.web_link().split("t=", 1)[1]
        response = self.client.post("/login", data={"t": token}, follow_redirects=False)
        assert response.status_code == 303, response.text

    def page(self, path: str = "/", **params: str) -> Any:
        return self.client.get(path, params=params)

    def csrf(self) -> str:
        """The session's CSRF token, as every write form on the pages carries it."""
        import re

        found = re.search(r'name="csrf" value="([^"]+)"', self.page("/", tab="settings").text)
        assert found, "no CSRF token: not signed in?"
        return found.group(1)

    def web_post(self, path: str, data: dict[str, str], *, csrf: str | None = None) -> Any:
        """Submit a form on the web app (with the session's CSRF token unless one is given)."""
        token = self.csrf() if csrf is None else csrf
        return self.client.post(path, data={"csrf": token, **data}, follow_redirects=False)

    def export_rows(self) -> list[dict[str, str]]:
        import csv
        import io

        self.say("/export")
        content = self.messenger.documents[-1].content
        assert content.startswith("\ufeff".encode())
        return list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))


VIETNAM_TZ = __import__("zoneinfo").ZoneInfo("Asia/Ho_Chi_Minh")


def labels(sent: Sent) -> list[str]:
    return [b.text for row in sent.keyboard or [] for b in row]


def old_database(path: Path) -> None:
    """The live database as the release before S4 leaves it (schema 5)."""
    db = Database(path)
    with db.connect() as conn:
        conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
        for version, sql in enumerate(MIGRATIONS[:5], start=1):
            conn.executescript(sql)
            conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
        conn.execute("INSERT INTO users (id, telegram_id) VALUES (1, ?)", (OWNER_ID,))
        conn.execute(
            "INSERT INTO linked_accounts (id, user_id, bank, account_number, label)"
            " VALUES (1, 1, 'TPBank', ?, 'TPBank cá nhân')",
            (ACCOUNT,),
        )
        for position, name in enumerate(STARTER_CATEGORIES):
            conn.execute(
                "INSERT INTO categories (user_id, name_vi, position) VALUES (1, ?, ?)",
                (name, position),
            )
        conn.executemany(
            """INSERT INTO transactions (id, user_id, linked_account_id, source, direction,
                   amount_vnd, content, occurred_at, category, kind, refund_category, notified,
                   telegram_message_id, created_at)
               VALUES (?, 1, 1, 'sepay', ?, ?, ?, '2026-12-18T03:00:00+00:00', ?, ?, ?, 1, ?,
                   '2026-12-18T03:00:00+00:00')""",
            [
                (1, "out", 45_000, "HIGHLANDS", "Cà phê", "spending", None, 501),
                (2, "in", 20_000, "BAN TRA", None, "refund", "Cà phê", 502),
            ],
        )
        conn.execute(
            """INSERT INTO categorisation_rules (user_id, match_type, match_value, outcome,
                   category, updated_at)
               VALUES (1, 'memo_keyword', 'quan ba ghien', 'category', 'Giải trí', '2026-12-18')"""
        )
        conn.execute("INSERT INTO budgets VALUES (1, 'Cà phê', '2026-11', 500000)")
        conn.execute(
            """INSERT INTO suggestions (user_id, source, text, month, category, threshold,
                   created_at)
               VALUES (1, 'budget_alert', 'Cà phê: đã chi 400.000đ', '2026-12', 'Cà phê', 80,
                   '2026-12-18T03:00:00+00:00')"""
        )


def make_harness(
    tmp_path: Path,
    backup: BackupSetup | None = None,
    clock: Clock | None = None,
    messenger: FakeMessenger | None = None,
) -> Harness:
    messenger = messenger or FakeMessenger()
    api = FakeSepayApi()
    classifier = FakeClassifier()
    parser = FakeEntryParser()
    reader = FakeMessageReader()
    coach = FakeCoachModel()
    clock = clock or Clock()
    config = AppConfig(
        owner_telegram_id=OWNER_ID,
        telegram_webhook_secret=TELEGRAM_SECRET,
        linked_accounts=[LinkedAccountConfig("TPBank", ACCOUNT, "TPBank cá nhân")],
        web_base_url=WEB_BASE_URL,
    )
    source = SepaySource(SEPAY_SECRET, api)
    app = App(
        Database(tmp_path / "app.db"),
        config,
        messenger,
        source,
        classifier,
        clock,
        parser,
        reader,
        coach,
        backup=backup,
    )
    test_config = AppConfig(
        owner_telegram_id=OWNER_ID,
        telegram_webhook_secret=TELEGRAM_SECRET,
        linked_accounts=config.linked_accounts,
        label_prefix="🧪 THỬ NGHIỆM",
    )
    test_source = SepaySource(TEST_MODE_SECRET, api)
    test_app = App(
        Database(tmp_path / "test.db"),
        test_config,
        messenger,
        test_source,
        classifier,
        clock,
        parser,
        reader,
        coach,
    )
    app.setup()
    test_app.setup()
    client = TestClient(build_asgi(app, test_app=test_app), base_url="https://testserver")
    return Harness(app, client, messenger, api, classifier, clock, test_app, parser, reader, coach)
