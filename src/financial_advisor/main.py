"""Wire the real adapters and run: web server, job worker, the summary tick and the hourly
reconciliation."""

import logging
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime

import uvicorn

from financial_advisor.adapters.openrouter import (
    OpenRouterClassifier,
    OpenRouterCoachModel,
    OpenRouterEntryParser,
    OpenRouterMessageReader,
)
from financial_advisor.adapters.sepay import SepayApi, SepaySource
from financial_advisor.adapters.telegram import BOT_COMMANDS, TelegramMessenger
from financial_advisor.app.service import App
from financial_advisor.app.web import build_asgi
from financial_advisor.config import Settings, load_settings
from financial_advisor.db import Database

log = logging.getLogger("financial_advisor")

WORKER_INTERVAL_SECONDS = 2
RECONCILE_INTERVAL_SECONDS = 3600
SUMMARY_INTERVAL_SECONDS = 60


def _now() -> datetime:
    return datetime.now(UTC)


def build_apps(settings: Settings) -> tuple[App, App | None, TelegramMessenger]:
    messenger = TelegramMessenger(settings.telegram_bot_token)
    api = SepayApi(settings.sepay_api_token)
    usage_sink: list[App] = []

    def record_usage(model: str, i: int, o: int, cost: float) -> None:
        usage_sink[0].record_llm_usage(model, i, o, cost)

    classifier = OpenRouterClassifier(
        settings.openrouter_api_key, record_usage, models=settings.openrouter_models
    )
    entry_parser = OpenRouterEntryParser(
        settings.openrouter_api_key, record_usage, models=settings.openrouter_models
    )
    reader = OpenRouterMessageReader(
        settings.openrouter_api_key, record_usage, models=settings.openrouter_models
    )
    coach_model = OpenRouterCoachModel(
        settings.openrouter_api_key, record_usage, models=settings.openrouter_coach_models
    )
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    source = SepaySource(settings.sepay_webhook_secret, api)
    # One thread: redraws reach Telegram in the order of the changes, never an older text last.
    aside = ThreadPoolExecutor(max_workers=1, thread_name_prefix="telegram-redraw").submit
    app = App(
        Database(settings.database_path),
        settings.app,
        messenger,
        source,
        classifier,
        _now,
        entry_parser,
        reader,
        coach_model,
        aside,
    )
    usage_sink.append(app)
    test_app = None
    if settings.sepay_test_webhook_secret:
        settings.test_database_path.parent.mkdir(parents=True, exist_ok=True)
        test_config = replace(settings.app, label_prefix="🧪 THỬ NGHIỆM")
        test_source = SepaySource(settings.sepay_test_webhook_secret, api)
        test_app = App(
            Database(settings.test_database_path),
            test_config,
            messenger,
            test_source,
            classifier,
            _now,
            entry_parser,
            reader,
            coach_model,
            aside,
        )
    return app, test_app, messenger


def _background(app: App, test_app: App | None) -> None:
    """Job worker every few seconds; the Tóm tắt tick, the payday message, the investment
    questions and the LLM cost check every minute (main instance only); reconciliation
    (backfill on first run) and clean-up every hour."""
    next_reconcile = next_summary = 0.0
    while True:
        for target in (app, test_app):
            if target is None:
                continue
            try:
                target.run_jobs()
            except Exception:  # noqa: BLE001 - keep the loop alive; jobs retry themselves
                log.exception("job worker error")
        if time.monotonic() >= next_summary:
            next_summary = time.monotonic() + SUMMARY_INTERVAL_SECONDS
            try:
                app.run_summary()
            except Exception:  # noqa: BLE001 - retried at the next tick inside the window
                log.exception("summary failed")
            try:
                app.run_paydays()
            except Exception:  # noqa: BLE001 - retried next minute
                log.exception("payday message failed")
            try:
                app.run_investments()
            except Exception:  # noqa: BLE001 - retried next minute
                log.exception("investment question failed")
            try:
                app.check_llm_cost()
            except Exception:  # noqa: BLE001 - retried next minute
                log.exception("LLM cost check failed")
        if time.monotonic() >= next_reconcile:
            next_reconcile = time.monotonic() + RECONCILE_INTERVAL_SECONDS
            try:
                app.clean_up()
            except Exception:  # noqa: BLE001 - retried next hour
                log.exception("clean-up failed")
            try:
                app.reconcile()
            except Exception:  # noqa: BLE001 - retried next hour
                log.exception("reconciliation failed")
        time.sleep(WORKER_INTERVAL_SECONDS)


def configure_logging() -> None:
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger().setLevel(logging.INFO)
    # httpx logs each request URL at INFO, and Telegram URLs carry the bot token.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def main() -> None:
    configure_logging()
    settings = load_settings()
    app, test_app, messenger = build_apps(settings)
    command = sys.argv[1] if len(sys.argv) > 1 else "serve"

    if command == "set-telegram-webhook":
        if not settings.public_base_url:
            raise SystemExit("PUBLIC_BASE_URL is required to register the Telegram webhook")
        messenger.set_webhook(
            settings.public_base_url + settings.telegram_webhook_path,
            settings.app.telegram_webhook_secret,
        )
        messenger.set_commands(BOT_COMMANDS)
        print("Telegram webhook and command menu registered.")
        return
    if command != "serve":
        raise SystemExit("usage: financial-advisor [serve | set-telegram-webhook]")

    app.setup()
    if test_app is not None:
        test_app.setup()
    threading.Thread(target=_background, args=(app, test_app), daemon=True).start()
    asgi = build_asgi(app, test_app=test_app, telegram_path=settings.telegram_webhook_path)
    uvicorn.run(asgi, host=settings.host, port=settings.port, proxy_headers=True)
