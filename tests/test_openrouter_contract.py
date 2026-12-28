"""OpenRouter adapter contract: the request we send and how each documented response maps.

Responses follow OpenRouter's chat completions format (docs read 2026-12-21). The coach's normal
answers are also checked with recorded responses (fixtures/openrouter); errors and unusable
answers are written by hand.
"""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from financial_advisor.adapters.openrouter import (
    DEFAULT_COACH_MODELS,
    DEFAULT_MODELS,
    OpenRouterClassifier,
    OpenRouterCoachModel,
    OpenRouterEntryParser,
    OpenRouterMessageReader,
)
from financial_advisor.app.lookups import BUDGET, COMPARE, GOALS, INCOME, JARS, TRANSACTIONS
from financial_advisor.app.lookups import SPENDING as SPENDING_LOOKUP
from financial_advisor.ports import (
    ChatLine,
    ClassificationRequest,
    ClassifierUnavailable,
    CoachModelUnavailable,
    CoachRequest,
    CoachStep,
    EntryParserUnavailable,
    Lookup,
    LookupRequest,
    LookupResult,
    MessageKind,
    MessageReaderUnavailable,
    ParsedEntry,
)

CATEGORIES = ("Ăn uống", "Đi lại", "Khác")
REQUEST = ClassificationRequest(
    memo="NGUYEN VAN A chuyen tien an trua 0123456789",
    amount_text="45.000đ",
    direction="out",
    categories=CATEGORIES,
)


PAID = "anthropic/claude-haiku-5.5"
FREE = "z-ai/glm-5.3:free"
# Opt-in via OPENROUTER_MODELS: a free model first, Haiku when it fails.
FALLBACK = (FREE, PAID)


def completion(
    content: str, finish_reason: str = "stop", cost: float = 0.000012, model: str = PAID
) -> dict[str, Any]:
    return {
        "id": "gen-1",
        "object": "chat.completion",
        "model": model,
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
    """Answers each call with the next scripted (status, body); the last one repeats."""

    def __init__(self, *script: tuple[int, dict[str, Any]]) -> None:
        self.requests: list[httpx.Request] = []
        self.usage: list[tuple[str, int, int, float]] = []
        self.script = list(script)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status, body = self.script[min(len(self.requests), len(self.script)) - 1]
        return httpx.Response(status, json=body)

    def classifier(self, models: tuple[str, ...] = (PAID,)) -> OpenRouterClassifier:
        return OpenRouterClassifier(
            "sk-or-test",
            lambda *args: self.usage.append(args),
            models=models,
            http=httpx.Client(transport=httpx.MockTransport(self.handler)),
        )

    def parser(self, models: tuple[str, ...] = (PAID,)) -> OpenRouterEntryParser:
        return OpenRouterEntryParser(
            "sk-or-test",
            lambda *args: self.usage.append(args),
            models=models,
            http=httpx.Client(transport=httpx.MockTransport(self.handler)),
        )

    def reader(self) -> OpenRouterMessageReader:
        return OpenRouterMessageReader(
            "sk-or-test",
            lambda *args: self.usage.append(args),
            models=(PAID,),
            http=httpx.Client(transport=httpx.MockTransport(self.handler)),
        )

    def coach(self, models: tuple[str, ...] = (PAID,)) -> OpenRouterCoachModel:
        return OpenRouterCoachModel(
            "sk-or-test",
            lambda *args: self.usage.append(args),
            models=models,
            http=httpx.Client(transport=httpx.MockTransport(self.handler)),
        )

    def sent(self, index: int = 0) -> dict[str, Any]:
        result: dict[str, Any] = json.loads(self.requests[index].content)
        return result

    def models_tried(self) -> list[str]:
        return [self.sent(i)["model"] for i in range(len(self.requests))]


def ok(content: str = '{"category": "Ăn uống"}', **kwargs: Any) -> tuple[int, dict[str, Any]]:
    return 200, completion(content, **kwargs)


def err(status: int) -> tuple[int, dict[str, Any]]:
    return status, error_body(status)


def test_returns_the_category_and_records_usage_in_vnd() -> None:
    h = Harness(ok())

    assert h.classifier().classify(REQUEST) == "Ăn uống"
    # cost is in USD credits: 0.000012 USD * 26,000 VND/USD = 0.312đ, kept fractional so a
    # month of sub-1đ calls still adds up for the cost alert
    assert h.usage == [(PAID, 120, 8, 0.312)]


def test_request_shape() -> None:
    h = Harness(ok())
    h.classifier().classify(REQUEST)

    request = h.requests[0]
    assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer sk-or-test"
    body = h.sent()
    assert body["model"] == PAID
    assert "models" not in body  # fallback is ours, see test_falls_back_*
    # max_tokens, not max_completion_tokens: the free endpoint only supports the former, and
    # require_parameters would silently rule it out.
    assert body["max_tokens"] == 2048 and "max_completion_tokens" not in body
    # Only providers that keep no prompts for training, and only ones that honour the schema.
    assert body["provider"] == {"data_collection": "deny", "require_parameters": True}
    schema = body["response_format"]["json_schema"]
    assert body["response_format"]["type"] == "json_schema"
    assert schema["strict"] is True
    assert schema["schema"]["properties"]["category"]["enum"] == list(CATEGORIES)
    assert [m["role"] for m in body["messages"]] == ["system", "user"]


def test_no_long_digit_run_leaves_the_process() -> None:
    h = Harness(ok())
    h.classifier().classify(REQUEST)

    user = h.sent()["messages"][1]["content"]
    assert "0123456789" not in user
    assert "45.000đ" in user and "tiền ra" in user


def test_default_is_claude_haiku_only_and_sonnet_for_the_coach() -> None:
    assert DEFAULT_MODELS == (PAID,)
    assert DEFAULT_COACH_MODELS == ("anthropic/claude-sonnet-5.6",)


def test_free_model_answers_first() -> None:
    h = Harness(ok(model=FREE, cost=0))

    assert h.classifier(FALLBACK).classify(REQUEST) == "Ăn uống"
    assert h.models_tried() == [FREE]
    assert h.usage == [(FREE, 120, 8, 0.0)]


@pytest.mark.parametrize("status", [400, 404, 408, 413, 422, 429, 500, 502, 503, 524, 529])
def test_falls_back_when_the_free_model_fails(status: int) -> None:
    # 404: no provider meets the privacy rule; 429: free daily limit; 5xx: free provider down.
    h = Harness(err(status), ok())

    assert h.classifier(FALLBACK).classify(REQUEST) == "Ăn uống"
    assert h.models_tried() == [FREE, PAID]


@pytest.mark.parametrize(
    "free_answer",
    [
        ok('{"category": "Không có"}', model=FREE),
        ok('{"category": "Ăn', finish_reason="length", model=FREE),
    ],
)
def test_falls_back_when_the_free_answer_is_unusable(free_answer: tuple[int, Any]) -> None:
    h = Harness(free_answer, ok())

    assert h.classifier(FALLBACK).classify(REQUEST) == "Ăn uống"
    assert h.models_tried() == [FREE, PAID]
    assert [u[0] for u in h.usage] == [FREE, PAID]


def test_falls_back_after_a_connection_failure() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        if len(calls) == 1:
            raise httpx.ConnectTimeout("slow", request=request)
        return httpx.Response(200, json=completion('{"category": "Khác"}'))

    classifier = OpenRouterClassifier(
        "sk-or-test",
        lambda *args: None,
        models=FALLBACK,
        http=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    assert classifier.classify(REQUEST) == "Khác"
    assert calls == [FREE, PAID]


@pytest.mark.parametrize("status", [401, 403])
def test_account_errors_do_not_fall_back(status: int) -> None:
    h = Harness(err(status), ok())

    assert h.classifier(FALLBACK).classify(REQUEST) is None
    assert h.models_tried() == [FREE]


def test_out_of_credit_retries_later_without_falling_back() -> None:
    h = Harness(err(402), ok())

    with pytest.raises(ClassifierUnavailable):
        h.classifier(FALLBACK).classify(REQUEST)
    assert h.models_tried() == [FREE]


def test_all_models_down_retries_later() -> None:
    h = Harness(err(429), err(503))

    with pytest.raises(ClassifierUnavailable):
        h.classifier(FALLBACK).classify(REQUEST)
    assert h.models_tried() == [FREE, PAID]


def test_all_models_reject_gives_up() -> None:
    h = Harness(err(400), err(422))

    assert h.classifier(FALLBACK).classify(REQUEST) is None


def test_usage_records_the_model_that_answered() -> None:
    # OpenRouter may serve a different variant; it reports the one it billed in "model".
    h = Harness(ok(model="anthropic/claude-haiku-5.5-20261007"))
    h.classifier().classify(REQUEST)

    assert h.usage[0][0] == "anthropic/claude-haiku-5.5-20261007"


@pytest.mark.parametrize(
    "content",
    ['{"category": "Không có"}', "not json", '["Ăn uống"]', ""],
)
def test_unusable_answer_is_none(content: str) -> None:
    assert Harness(ok(content)).classifier().classify(REQUEST) is None


def test_cut_off_answer_is_none() -> None:
    h = Harness(ok('{"category": "Ăn', finish_reason="length"))
    assert h.classifier().classify(REQUEST) is None


@pytest.mark.parametrize("status", [402, 408, 429, 500, 502, 503, 524, 529])
def test_transient_errors_retry_later(status: int) -> None:
    # 402 (out of credits) also retries: filing under "Khác" would be wrong, and the job
    # worker alerts Son after repeated failures.
    with pytest.raises(ClassifierUnavailable):
        Harness(err(status)).classifier().classify(REQUEST)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 413, 422])
def test_permanent_errors_give_up(status: int) -> None:
    assert Harness(err(status)).classifier().classify(REQUEST) is None


def test_error_inside_a_200_response() -> None:
    with pytest.raises(ClassifierUnavailable):
        Harness((200, error_body(502))).classifier().classify(REQUEST)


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


# --- the Nhập tay parser (feat-005): same transport, routing and error rules -------------------

TODAY = date(2026, 12, 22)
TYPED = "cafe 45k bánh mì 20k hôm qua"


def entries(*items: dict[str, Any]) -> str:
    return json.dumps({"entries": list(items)})


def test_parser_request_shape() -> None:
    h = Harness(ok(entries()))
    h.parser().parse(TYPED, TODAY)

    body = h.sent()
    assert body["model"] == PAID
    assert body["provider"] == {"data_collection": "deny", "require_parameters": True}
    assert body["response_format"]["type"] == "json_schema"
    schema = body["response_format"]["json_schema"]
    assert schema["strict"] is True
    item = schema["schema"]["properties"]["entries"]["items"]
    assert set(item["required"]) == {"direction", "amount_vnd", "memo", "date"}
    user = body["messages"][1]["content"]
    assert "2026-12-22" in user and TYPED in user


def test_parser_maps_entries_and_dates() -> None:
    h = Harness(
        ok(
            entries(
                {"direction": "out", "amount_vnd": 45000, "memo": "cafe", "date": "2026-12-21"},
                {"direction": "out", "amount_vnd": 20000, "memo": "bánh mì", "date": None},
            )
        )
    )
    assert h.parser().parse(TYPED, TODAY) == [
        ParsedEntry("out", 45_000, "cafe", date(2026, 12, 21)),
        ParsedEntry("out", 20_000, "bánh mì", None),
    ]
    assert h.usage[0][0] == PAID


@pytest.mark.parametrize(
    "content",
    [
        entries(),
        "not json",
        entries({"direction": "sideways", "amount_vnd": 1, "memo": "x", "date": None}),
        entries({"direction": "out", "amount_vnd": "45k", "memo": "x", "date": None}),
        entries({"direction": "out", "amount_vnd": 1, "memo": "x", "date": "21/12"}),
    ],
)
def test_parser_unusable_answer_is_none(content: str) -> None:
    assert Harness(ok(content)).parser().parse(TYPED, TODAY) is None


@pytest.mark.parametrize("status", [402, 429, 503])
def test_parser_transient_errors_are_unavailable(status: int) -> None:
    with pytest.raises(EntryParserUnavailable):
        Harness(err(status)).parser().parse(TYPED, TODAY)


def test_parser_falls_back_like_the_classifier() -> None:
    h = Harness(
        err(429), ok(entries({"direction": "in", "amount_vnd": 5, "memo": "a", "date": None}))
    )
    assert h.parser(FALLBACK).parse(TYPED, TODAY) == [ParsedEntry("in", 5, "a", None)]
    assert h.models_tried() == [FREE, PAID]


# --- the question check (F1.1) ----------------------------------------------------------------


def test_reader_request_shape() -> None:
    h = Harness(ok('{"kind": "question"}'))
    assert h.reader().read("chuyển 0123456789 5tr chưa?") is MessageKind.QUESTION

    body = h.sent()
    assert body["model"] == PAID
    assert body["provider"] == {"data_collection": "deny", "require_parameters": True}
    schema = body["response_format"]["json_schema"]
    assert schema["strict"] is True
    assert schema["schema"]["properties"]["kind"]["enum"] == ["entry", "question", "unsure"]
    assert body["messages"][1]["content"] == "Tin nhắn: chuyển ****6789 5tr chưa?"
    assert h.usage[0][0] == PAID


@pytest.mark.parametrize("kind", list(MessageKind))
def test_reader_maps_each_kind(kind: MessageKind) -> None:
    assert Harness(ok(f'{{"kind": "{kind.value}"}}')).reader().read("x 1?") is kind


@pytest.mark.parametrize("content", ["", "not json", "[]", "{}", '{"kind": "poem"}'])
def test_reader_unusable_answer_is_unsure(content: str) -> None:
    assert Harness(ok(content)).reader().read("x 1?") is MessageKind.UNSURE


@pytest.mark.parametrize("status", [402, 429, 503])
def test_reader_transient_errors_are_unavailable(status: int) -> None:
    with pytest.raises(MessageReaderUnavailable):
        Harness(err(status)).reader().read("x 1?")


# --- the coach (F1.2) -------------------------------------------------------------------------

SPENDING = Lookup(
    "chi_tieu",
    "Chi tiêu trong một khoảng thời gian.",
    {
        "type": "object",
        "properties": {"first": {"type": "string"}},
        "required": ["first"],
        "additionalProperties": False,
    },
)
QUESTION = CoachRequest("chuyển 0123456789 bao nhiêu?", date(2026, 12, 19), (SPENDING,))
WANTED = LookupRequest("chi_tieu", {"first": "2026-12-01"})
WANTS_LOOKUP = json.dumps({"lookups": [{"name": WANTED.name, "args": WANTED.args}], "answer": None})


def recorded(name: str) -> tuple[int, dict[str, Any]]:
    """What OpenRouter really sent back (Sonnet, 2026-12-24, made-up data)."""
    path = Path(__file__).parent / "fixtures" / "openrouter" / f"{name}.json"
    body: dict[str, Any] = json.loads(path.read_text("utf-8"))
    return 200, body


def test_coach_recorded_responses() -> None:
    h = Harness(recorded("coach_lookup"), recorded("coach_answer"))
    args = {"first": "2026-12-01", "last": "2026-12-19", "category": ""}
    wanted = LookupRequest("chi_tieu", args)
    assert h.coach().next_step(QUESTION, 20) == CoachStep(lookups=(wanted,))
    answer = h.coach().next_step(QUESTION, 20)
    assert answer is not None and answer.lookups == ()
    assert answer.answer and answer.answer.startswith("Từ 1/12 đến 19/12, bạn chi cà phê 215 nghìn")
    model, tokens_in, tokens_out, cost_vnd = h.usage[0]
    assert (model, tokens_in, tokens_out) == ("anthropic/claude-sonnet-5.6", 4047, 57)
    assert cost_vnd == pytest.approx(225.3, abs=0.1)


def test_coach_request_shape() -> None:
    h = Harness(ok(WANTS_LOOKUP))
    assert h.coach().next_step(QUESTION, 20) == CoachStep(lookups=(WANTED,))

    body = h.sent()
    assert body["model"] == PAID
    assert body["provider"] == {"data_collection": "deny", "require_parameters": True}
    schema = body["response_format"]["json_schema"]
    assert schema["strict"] is True
    assert schema["schema"]["required"] == ["lookups", "answer"]
    (kind,) = schema["schema"]["properties"]["lookups"]["items"]["anyOf"]
    assert kind["properties"]["name"]["enum"] == ["chi_tieu"]
    assert kind["properties"]["args"] == SPENDING.parameters
    system, user = (m["content"] for m in body["messages"])
    assert SPENDING.description in system
    assert "2026-12-19" in user and "****6789" in user and "0123456789" not in user
    assert h.requests[0].extensions["timeout"]["read"] == 20
    assert len(h.usage) == 1


def test_coach_sees_results_and_the_correction_and_must_answer_without_lookups() -> None:
    h = Harness(ok('{"answer": " Bạn tiêu 45k. "}'))
    request = CoachRequest(
        "bao nhiêu?",
        date(2026, 12, 19),
        (),
        (LookupResult(WANTED, "Chi tiêu: 45.000đ"),),
        "Số tiền sai: 50k",
    )
    assert h.coach().next_step(request, 20) == CoachStep(answer="Bạn tiêu 45k.")

    schema = h.sent()["response_format"]["json_schema"]["schema"]
    assert schema["required"] == ["answer"] and set(schema["properties"]) == {"answer"}
    user = h.sent()["messages"][1]["content"]
    assert "2026-12-01" in user and "Chi tiêu: 45.000đ" in user and "Số tiền sai: 50k" in user


@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "[]",
        "{}",
        '{"lookups": [], "answer": null}',
        '{"lookups": [], "answer": "  "}',
        '{"lookups": [{"name": "chi_tieu"}], "answer": null}',
        '{"lookups": [{"name": "chi_tieu", "args": 5}], "answer": null}',
        '{"lookups": 5, "answer": "x"}',
    ],
)
def test_coach_unusable_answer_is_none(content: str) -> None:
    assert Harness(ok(content)).coach().next_step(QUESTION, 20) is None


def test_coach_cut_off_answer_is_none() -> None:
    cut = ok('{"lookups": [], "answer": "Bạn"}', finish_reason="length")
    assert Harness(cut).coach().next_step(QUESTION, 20) is None


@pytest.mark.parametrize("status", [402, 429, 503])
def test_coach_errors_are_unavailable(status: int) -> None:
    with pytest.raises(CoachModelUnavailable):
        Harness(err(status)).coach().next_step(QUESTION, 20)


def test_coach_rejected_account_is_none() -> None:
    assert Harness(err(401)).coach().next_step(QUESTION, 20) is None


def test_coach_sees_the_chat_before_with_numbers_masked() -> None:
    h = Harness(ok(WANTS_LOOKUP))
    chat = (ChatLine("question", "tháng này? 0123456789"), ChatLine("answer", "Bạn tiêu 45k."))
    h.coach().next_step(replace(QUESTION, history=chat), 20)
    user = h.sent()["messages"][1]["content"]
    assert user.index("Thứ Bảy, 2026-12-19") < user.index("****6789") < user.index("Bạn tiêu 45k.")
    assert user.index("Bạn tiêu 45k.") < user.index("Câu hỏi:") and "0123456789" not in user


def test_the_real_lookups_fit_what_claude_accepts() -> None:
    """Structured outputs on Claude 5.5 (docs read 2026-12-24): at most 16 fields with a union
    type, every object closed with every field required, no keywords beyond these."""
    h = Harness(ok(WANTS_LOOKUP))
    real = (SPENDING_LOOKUP, COMPARE, INCOME, BUDGET, TRANSACTIONS, JARS, GOALS)
    h.coach().next_step(replace(QUESTION, lookups=real), 20)
    unions = 0

    def walk(schema: dict[str, Any]) -> None:
        nonlocal unions
        known = {"type", "properties", "required", "additionalProperties", "items", "anyOf"}
        assert set(schema) <= known | {"enum", "description"}
        unions += "anyOf" in schema or isinstance(schema.get("type"), list)
        if schema.get("type") == "object":
            assert schema["additionalProperties"] is False
            assert schema["required"] == list(schema["properties"])
        for inner in [
            *schema.get("properties", {}).values(),
            *schema.get("anyOf", []),
            *([schema["items"]] if "items" in schema else []),
        ]:
            walk(inner)

    walk(h.sent()["response_format"]["json_schema"]["schema"])
    assert unions <= 4


def test_coach_can_ask_for_the_jars_and_the_goals() -> None:
    wanted = (LookupRequest("hu", {"jar": "", "planned": 0}), LookupRequest("muc_tieu", {}))
    asked = [{"name": w.name, "args": w.args} for w in wanted]
    h = Harness(ok(json.dumps({"lookups": asked, "answer": None})))
    request = replace(QUESTION, lookups=(JARS, GOALS))
    assert h.coach().next_step(request, 20) == CoachStep(lookups=wanted)

    schema = h.sent()["response_format"]["json_schema"]["schema"]
    kinds = schema["properties"]["lookups"]["items"]["anyOf"]
    assert [k["properties"]["name"]["enum"] for k in kinds] == [["hu"], ["muc_tieu"]]
    assert kinds[0]["properties"]["args"]["required"] == ["jar", "planned"]
    assert kinds[1]["properties"]["args"]["properties"] == {}
    system = h.sent()["messages"][0]["content"]
    assert JARS.description in system and GOALS.description in system
    assert "không bao giờ gọi là số dư" in system and "trang Hũ, mở bằng /hu" in system
    for change in ("bắt đầu 6 hũ", "chuyển tiền giữa các mục tiêu", "khoản đầu tư chưa tính"):
        assert change in system
    cannot = next(part for part in system.split(".") if "chưa làm được" in part)
    assert "Mục tiêu" not in cannot and "số dư ngân hàng" in cannot
