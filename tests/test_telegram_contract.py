"""Telegram adapter: the command menu request (F4), against Telegram's documented format."""

import json

import httpx

from financial_advisor.adapters.telegram import BOT_COMMANDS, TelegramMessenger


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
        "tomtat",
        "export",
        "xoadulieu",
    ]
    assert all(c["description"] for c in commands)
