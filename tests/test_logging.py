"""Secrets in request URLs (the Telegram bot token) must never reach the logs."""

import logging

import httpx
import pytest

from financial_advisor.adapters.telegram import TelegramMessenger
from financial_advisor.main import configure_logging

TOKEN = "123456:SECRET-bot-token"


def test_bot_token_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    configure_logging()
    messenger = TelegramMessenger(
        TOKEN,
        http=httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})
            )
        ),
    )

    messenger.send_message(1, "xin chào")

    assert TOKEN not in caplog.text
    assert all(TOKEN not in r.getMessage() for r in caplog.records)


def test_app_info_logs_still_shown() -> None:
    configure_logging()
    assert logging.getLogger("financial_advisor").isEnabledFor(logging.INFO)
    assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
