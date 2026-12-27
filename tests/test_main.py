"""The real wiring (main.build_apps): what the fakes of seam 1 cannot show."""

import threading
from pathlib import Path

from financial_advisor.config import load_settings
from financial_advisor.main import build_apps


def test_telegram_redraws_run_aside_one_at_a_time_in_order(tmp_path: Path) -> None:
    """A slow Telegram must not hold up the web page, nor let an older text land last."""
    accounts = tmp_path / "accounts.toml"
    accounts.write_text(
        '[[linked_accounts]]\nbank = "TPBank"\naccount_number = "1"\nlabel = "Demo"\n'
    )
    names = ("TELEGRAM_WEBHOOK_SECRET", "SEPAY_WEBHOOK_SECRET", "SEPAY_API_TOKEN")
    env = dict.fromkeys((*names, "TELEGRAM_BOT_TOKEN", "OPENROUTER_API_KEY"), "made-up")
    env |= {
        "TELEGRAM_OWNER_ID": "1",
        "LINKED_ACCOUNTS_FILE": str(accounts),
        "DATABASE_PATH": str(tmp_path / "app.db"),
    }
    app, _, _ = build_apps(load_settings(env))
    telegram_answers, finished = threading.Event(), threading.Event()
    done: list[str] = []

    def slow() -> None:
        telegram_answers.wait(5)
        done.append("first")

    def quick() -> None:
        done.append("second")
        finished.set()

    app.aside(slow)
    app.aside(quick)
    assert done == []  # the caller went on without waiting

    telegram_answers.set()
    assert finished.wait(5)
    assert done == ["first", "second"]
