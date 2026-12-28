"""Telegram adapter: the command menu (F4) and message requests (F11), as Telegram documents."""

import json

import httpx

from financial_advisor.adapters.telegram import BOT_COMMANDS, TelegramMessenger
from financial_advisor.ports import Button


def test_set_commands_registers_the_menu() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True, "result": True})

    messenger = TelegramMessenger(
        "123:abc", http=httpx.Client(transport=httpx.MockTransport(handler))
    )
    messenger.set_commands(BOT_COMMANDS)

    (request,) = requests
    assert request.url.path == "/bot123:abc/setMyCommands"
    commands = json.loads(request.content)["commands"]
    assert [c["command"] for c in commands] == [
        "start",
        "chi",
        "ngansach",
        "hu",
        "muctieu",
        "tomtat",
        "web",
        "dangxuat",
        "export",
        "xoadulieu",
    ]
    assert all(c["description"] for c in commands)


def test_send_message_never_previews_and_sends_url_buttons() -> None:
    """F11: a preview fetch must not touch the one-time /web link; the button opens it."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})

    messenger = TelegramMessenger(
        "123:abc", http=httpx.Client(transport=httpx.MockTransport(handler))
    )
    messenger.send_message(
        42,
        "Đường dẫn",
        [[Button("Mở ứng dụng", "", url="https://x.test/login?t=abc")], [Button("Có", "y")]],
    )

    (request,) = requests
    body = json.loads(request.content)
    assert request.url.path == "/bot123:abc/sendMessage"
    assert body["link_preview_options"] == {"is_disabled": True}
    assert body["reply_markup"]["inline_keyboard"] == [
        [{"text": "Mở ứng dụng", "url": "https://x.test/login?t=abc"}],
        [{"text": "Có", "callback_data": "y"}],
    ]


def test_send_typing_uses_a_short_timeout() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"ok": True, "result": True})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    TelegramMessenger("123:abc", http=http).send_typing(42)

    (request,) = requests
    assert request.url.path == "/bot123:abc/sendChatAction"
    assert json.loads(request.content) == {"chat_id": 42, "action": "typing"}
    assert request.extensions["timeout"]["read"] == 3
