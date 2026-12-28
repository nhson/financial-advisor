"""Telegram Bot API adapter (Messenger port) over plain HTTPS."""

import logging
from typing import Any

import httpx

from financial_advisor.ports import Keyboard

log = logging.getLogger(__name__)


# The "/" menu in Telegram (setMyCommands): commands without the slash, Vietnamese descriptions.
BOT_COMMANDS: tuple[tuple[str, str], ...] = (
    ("start", "Giới thiệu và hướng dẫn"),
    ("chi", "Chi tiêu tháng này theo danh mục"),
    ("ngansach", "Xem và đặt ngân sách"),
    ("hu", "Xem 6 hũ còn bao nhiêu"),
    ("muctieu", "Xem các mục tiêu tiết kiệm"),
    ("tomtat", "Tóm tắt hàng ngày hoặc hàng tuần"),
    ("web", "Mở ứng dụng web"),
    ("dangxuat", "Đăng xuất ứng dụng web trên mọi thiết bị"),
    ("export", "Tải file CSV toàn bộ giao dịch"),
    ("xoadulieu", "Xoá toàn bộ dữ liệu"),
)


class TelegramError(RuntimeError):
    pass


class TelegramMessenger:
    def __init__(self, token: str, *, http: httpx.Client | None = None) -> None:
        self._base = f"https://api.telegram.org/bot{token}"
        self._http = http or httpx.Client(timeout=30)

    def _call(self, method: str, **kwargs: Any) -> Any:
        response = self._http.post(f"{self._base}/{method}", **kwargs)
        data = response.json()
        if not data.get("ok"):
            # Never log the URL: it contains the bot token.
            raise TelegramError(f"{method} failed: {data.get('description', response.status_code)}")
        return data["result"]

    def send_typing(self, chat_id: int) -> None:
        # Short timeout: it must not hold up the answer it announces.
        self._call("sendChatAction", json={"chat_id": chat_id, "action": "typing"}, timeout=3)

    def send_message(
        self, chat_id: int, text: str, keyboard: Keyboard | None = None, silent: bool = False
    ) -> int:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "disable_notification": silent,
            # Never preview links: a preview fetch must not touch a one-time /web link.
            "link_preview_options": {"is_disabled": True},
        }
        if keyboard:
            payload["reply_markup"] = _markup(keyboard)
        result = self._call("sendMessage", json=payload)
        return int(result["message_id"])

    def edit_message(
        self, chat_id: int, message_id: int, text: str, keyboard: Keyboard | None = None
    ) -> None:
        payload: dict[str, Any] = {"chat_id": chat_id, "message_id": message_id, "text": text}
        if keyboard:
            payload["reply_markup"] = _markup(keyboard)
        try:
            self._call("editMessageText", json=payload)
        except TelegramError as exc:
            if "message is not modified" not in str(exc):
                raise

    def send_document(self, chat_id: int, filename: str, content: bytes, caption: str) -> None:
        self._call(
            "sendDocument",
            data={"chat_id": str(chat_id), "caption": caption},
            files={"document": (filename, content, "text/csv")},
        )

    def answer_callback(self, callback_id: str, text: str | None = None) -> None:
        payload: dict[str, Any] = {"callback_query_id": callback_id}
        if text:
            payload["text"] = text
        try:
            self._call("answerCallbackQuery", json=payload)
        except TelegramError as exc:  # an expired query must not block the actual change
            log.warning("answerCallbackQuery: %s", exc)

    def set_commands(self, commands: tuple[tuple[str, str], ...]) -> None:
        self._call(
            "setMyCommands",
            json={"commands": [{"command": c, "description": d} for c, d in commands]},
        )

    def set_webhook(self, url: str, secret_token: str) -> None:
        self._call(
            "setWebhook",
            json={
                "url": url,
                "secret_token": secret_token,
                "allowed_updates": ["message", "callback_query"],
            },
        )


def _markup(keyboard: Keyboard) -> dict[str, Any]:
    return {
        "inline_keyboard": [
            [
                {"text": b.text, "url": b.url}
                if b.url
                else {"text": b.text, "callback_data": b.data}
                for b in row
            ]
            for row in keyboard
        ]
    }
