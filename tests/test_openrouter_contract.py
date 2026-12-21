"""OpenRouter adapter contract: the request we send and how each documented response maps.

Responses follow OpenRouter's chat completions format (docs read 2026-12-21). Replace them with
recorded live responses after the first real call, as with the SePay fixtures.
"""

import json
from typing import Any

import httpx
import pytest

from financial_advisor.adapters.openrouter import DEFAULT_MODEL, OpenRouterClassifier
from financial_advisor.ports import ClassificationRequest, ClassifierUnavailable

CATEGORIES = ("Ăn uống", "Đi lại", "Khác")
REQUEST = ClassificationRequest(
    memo="NGUYEN VAN A chuyen tien an trua 0123456789",
    amount_text="45.000đ",
    direction="out",
    categories=CATEGORIES,
)


def completion(content: str, finish_reason: str = "stop", cost: float = 0.000012) -> dict[str, Any]:
    return {
        "id": "gen-1",
        "object": "chat.completion",
        "model": DEFAULT_MODEL,
        "choices": [
            {
                "index": 0,
                "finish_reason": finish_reason,
                "message": {"role": "assistant", "content": content},
            }
        ],
        "usage": {"prompt_tokens": 120, "completion_tokens": 8, "total_tokens": 128, "cost": cost},
    }


def error_body(code: int, message: str = "boom") -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


class Harness:
    def __init__(self, status: int, body: dict[str, Any] | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.usage: list[tuple[str, int, int, float]] = []
        self.status = status
        self.body = body or {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(self.status, json=self.body)

    def classifier(self, model: str = DEFAULT_MODEL) -> OpenRouterClassifier:
        return OpenRouterClassifier(
            "sk-or-test",
            lambda *args: self.usage.append(args),
            model=model,
            http=httpx.Client(transport=httpx.MockTransport(self.handler)),
        )

    def sent(self) -> dict[str, Any]:
        result: dict[str, Any] = json.loads(self.requests[0].content)
        return result


def test_returns_the_category_and_records_usage_in_vnd() -> None:
    h = Harness(200, completion('{"category": "Ăn uống"}'))

    assert h.classifier().classify(REQUEST) == "Ăn uống"
    # cost is in USD credits: 0.000012 USD * 26,000 VND/USD = 0.312đ, kept fractional so a
    # month of sub-1đ calls still adds up for the cost alert
    assert h.usage == [(DEFAULT_MODEL, 120, 8, 0.312)]


def test_request_shape() -> None:
    h = Harness(200, completion('{"category": "Khác"}'))
    h.classifier().classify(REQUEST)

    request = h.requests[0]
    assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer sk-or-test"
    body = h.sent()
    assert body["model"] == "anthropic/claude-haiku-5.5"
    # Only providers that keep no prompts for training, and only ones that honour the schema.
    assert body["provider"] == {"data_collection": "deny", "require_parameters": True}
    schema = body["response_format"]["json_schema"]
    assert body["response_format"]["type"] == "json_schema"
    assert schema["strict"] is True
    assert schema["schema"]["properties"]["category"]["enum"] == list(CATEGORIES)
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


def test_no_long_digit_run_leaves_the_process() -> None:
    h = Harness(200, completion('{"category": "Khác"}'))
    h.classifier().classify(REQUEST)

    user = h.sent()["messages"][1]["content"]
    assert "0123456789" not in user
    assert "45.000đ" in user and "tiền ra" in user


def test_model_comes_from_config() -> None:
    h = Harness(200, completion('{"category": "Khác"}'))
    h.classifier(model="google/gemini-flash").classify(REQUEST)

    assert h.sent()["model"] == "google/gemini-flash"
    assert h.usage[0][0] == "google/gemini-flash"


@pytest.mark.parametrize(
    "content",
    ['{"category": "Không có"}', "not json", '["Ăn uống"]', ""],
)
def test_unusable_answer_is_none(content: str) -> None:
    assert Harness(200, completion(content)).classifier().classify(REQUEST) is None


def test_cut_off_answer_is_none() -> None:
    h = Harness(200, completion('{"category": "Ăn', finish_reason="length"))
    assert h.classifier().classify(REQUEST) is None


@pytest.mark.parametrize("status", [402, 408, 429, 500, 502, 503, 524, 529])
def test_transient_errors_retry_later(status: int) -> None:
    # 402 (out of credits) also retries: filing under "Khác" would be wrong, and the job
    # worker alerts Son after repeated failures.
    with pytest.raises(ClassifierUnavailable):
        Harness(status, error_body(status)).classifier().classify(REQUEST)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 413, 422])
def test_permanent_errors_give_up(status: int) -> None:
    assert Harness(status, error_body(status)).classifier().classify(REQUEST) is None


def test_error_inside_a_200_response() -> None:
    with pytest.raises(ClassifierUnavailable):
        Harness(200, error_body(502)).classifier().classify(REQUEST)


def test_connection_failure_retries_later() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    classifier = OpenRouterClassifier(
        "sk-or-test",
        lambda *args: None,
        http=httpx.Client(transport=httpx.MockTransport(refuse)),
    )
    with pytest.raises(ClassifierUnavailable):
        classifier.classify(REQUEST)
