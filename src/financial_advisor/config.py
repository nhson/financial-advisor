"""Settings from environment variables, and linked accounts from a TOML file."""

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import pyrage

from financial_advisor.adapters.openrouter import DEFAULT_COACH_MODELS, DEFAULT_MODELS
from financial_advisor.app.service import AppConfig, LinkedAccountConfig


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class BackupSettings:
    """Sao lưu to Cloudflare R2. ``problems`` names what is missing or wrong, never a value;
    empty and not ``complete`` means it was not set up."""

    endpoint: str = ""
    bucket: str = ""
    access_key_id: str = field(default="", repr=False)
    secret_access_key: str = field(default="", repr=False)
    public_key: str = ""
    problems: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        return bool(self.endpoint)


@dataclass(frozen=True)
class Settings:
    app: AppConfig
    sepay_webhook_secret: str
    telegram_bot_token: str
    telegram_webhook_path: str
    public_base_url: str
    sepay_api_token: str
    openrouter_api_key: str
    openrouter_models: tuple[str, ...]
    openrouter_coach_models: tuple[str, ...]
    database_path: Path
    sepay_test_webhook_secret: str | None
    test_database_path: Path
    host: str
    port: int
    backup: BackupSettings


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ConfigError(f"missing environment variable {name}")
    return value


def load_linked_accounts(path: Path) -> list[LinkedAccountConfig]:
    """``[[linked_accounts]]`` entries with ``bank``, ``account_number`` and ``label``."""
    if not path.exists():
        raise ConfigError(f"linked-account config not found: {path}")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    accounts = [
        LinkedAccountConfig(
            bank=str(item["bank"]),
            account_number=str(item["account_number"]),
            label=str(item.get("label", item["bank"])),
        )
        for item in data.get("linked_accounts", [])
    ]
    if not accounts:
        raise ConfigError(f"no [[linked_accounts]] in {path}")
    return accounts


def _model_list(value: str) -> tuple[str, ...]:
    """``OPENROUTER_MODELS`` and ``OPENROUTER_COACH_MODELS``: comma-separated, tried in order."""
    return tuple(m.strip() for m in value.split(",") if m.strip())


def load_backup_settings(env: Mapping[str, str]) -> BackupSettings:
    """All five or it stays off: a wrong setting must not stop the bot."""
    names = (
        "BACKUP_R2_ENDPOINT",
        "BACKUP_R2_BUCKET",
        "BACKUP_R2_ACCESS_KEY_ID",
        "BACKUP_R2_SECRET_ACCESS_KEY",
        "BACKUP_AGE_PUBLIC_KEY",
    )
    endpoint, bucket, key_id, secret, public_key = values = [
        env.get(name, "").strip() for name in names
    ]
    if not any(values):
        return BackupSettings()
    problems = {name for name, value in zip(names, values, strict=True) if not value}
    if endpoint:
        url = urlsplit(endpoint)
        # Cloudflare also shows the address with the bucket behind it.
        if url.scheme != "https" or not url.netloc or url.path.strip("/") not in ("", bucket):
            problems.add("BACKUP_R2_ENDPOINT")
        endpoint = f"https://{url.netloc}"
    if public_key:
        try:
            pyrage.x25519.Recipient.from_str(public_key)
        except pyrage.RecipientError:  # a private key too
            problems.add("BACKUP_AGE_PUBLIC_KEY")
    if problems:
        return BackupSettings(problems=tuple(n for n in names if n in problems))
    return BackupSettings(endpoint, bucket, key_id, secret, public_key)


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    app = AppConfig(
        owner_telegram_id=int(_required(env, "TELEGRAM_OWNER_ID")),
        telegram_webhook_secret=_required(env, "TELEGRAM_WEBHOOK_SECRET"),
        linked_accounts=load_linked_accounts(
            Path(env.get("LINKED_ACCOUNTS_FILE", "config/linked_accounts.toml"))
        ),
        salary_threshold_vnd=int(env.get("SALARY_THRESHOLD_VND", "5000000")),
        llm_monthly_limit_vnd=int(env.get("LLM_MONTHLY_LIMIT_VND", "100000")),
        web_base_url=env.get("PUBLIC_BASE_URL", "").rstrip("/"),
    )
    return Settings(
        app=app,
        sepay_webhook_secret=_required(env, "SEPAY_WEBHOOK_SECRET"),
        telegram_bot_token=_required(env, "TELEGRAM_BOT_TOKEN"),
        telegram_webhook_path=env.get("TELEGRAM_WEBHOOK_PATH", "/webhooks/telegram"),
        public_base_url=env.get("PUBLIC_BASE_URL", "").rstrip("/"),
        sepay_api_token=_required(env, "SEPAY_API_TOKEN"),
        openrouter_api_key=_required(env, "OPENROUTER_API_KEY"),
        openrouter_models=_model_list(env.get("OPENROUTER_MODELS", "")) or DEFAULT_MODELS,
        openrouter_coach_models=_model_list(env.get("OPENROUTER_COACH_MODELS", ""))
        or DEFAULT_COACH_MODELS,
        database_path=Path(env.get("DATABASE_PATH", "data/financial-advisor.db")),
        sepay_test_webhook_secret=env.get("SEPAY_TEST_WEBHOOK_SECRET") or None,
        test_database_path=Path(env.get("TEST_DATABASE_PATH", "data/test-mode.db")),
        host=env.get("HOST", "127.0.0.1"),
        port=int(env.get("PORT", "8000")),
        backup=load_backup_settings(env),
    )
