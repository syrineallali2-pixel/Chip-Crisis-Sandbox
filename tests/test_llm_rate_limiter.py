import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import ClassVar

import httpx
import pytest
from google import genai
from google.genai import types
from google.genai.errors import ClientError, ServerError
from pydantic import BaseModel

import agents.llm as llm
from engine.models import Role


class Output(BaseModel):
    value: int


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


class FakeModels:
    def __init__(self, respond: Callable[[], object]) -> None:
        self.respond = respond

    def generate_content(self, **_: object) -> object:
        return self.respond()


class FakeClient:
    def __init__(self, respond: Callable[[], object]) -> None:
        self.models = FakeModels(respond)


def test_client_uses_native_transient_http_retry_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    received: dict[str, object] = {}

    def fake_client(*, api_key: str, http_options: types.HttpOptions) -> object:
        received["api_key"] = api_key
        received["http_options"] = http_options
        return object()

    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setattr(llm, "_client_key", None)
    monkeypatch.setattr(genai, "Client", fake_client)

    llm._get_client("test-key")

    assert received["api_key"] == "test-key"
    options = received["http_options"]
    assert isinstance(options, types.HttpOptions)
    retry = options.retry_options
    assert isinstance(retry, types.HttpRetryOptions)
    assert retry.model_dump(exclude_none=True) == {
        "attempts": 3,
        "initial_delay": 2.0,
        "max_delay": 8.0,
        "exp_base": 2.0,
        "jitter": 1.0,
        "http_status_codes": [408, 429, 500, 502, 503, 504, 529],
    }
    assert options.timeout == 90_000


def _rate_limited_error(delay: str) -> ClientError:
    return ClientError(
        429,
        {
            "error": {
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.RetryInfo",
                        "retryDelay": delay,
                    }
                ],
            }
        },
    )


def _prepare_adapter(monkeypatch: pytest.MonkeyPatch, client: FakeClient) -> None:
    monkeypatch.setattr(llm, "get_response", lambda _: None)
    monkeypatch.setattr(llm, "store_response", lambda *_: None)
    monkeypatch.setattr(llm, "replay_only", lambda: False)
    monkeypatch.setattr(llm, "_get_client", lambda _: client)
    monkeypatch.setattr(
        llm,
        "_role_models",
        lambda: dict.fromkeys(Role, "configured-model"),
    )
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    llm.reset_call_stats()


def test_concurrent_roles_share_spacing_and_serialize_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm, "log_progress", lambda *_args, **_kwargs: None)
    interval = 0.04
    clock = FakeClock()
    limiter = llm._GeminiRateLimiter(
        interval_seconds=interval,
        clock=clock.monotonic,
        sleep=clock.sleep,
    )
    monkeypatch.setattr(llm, "_rate_limiter", limiter)
    starts: list[float] = []
    active = 0
    max_active = 0
    lock = threading.Lock()

    class Response:
        text: ClassVar[str] = '{"value":1}'

    def respond() -> Response:
        nonlocal active, max_active
        with lock:
            starts.append(clock.monotonic())
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.005)
        with lock:
            active -= 1
        return Response()

    _prepare_adapter(monkeypatch, FakeClient(respond))
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(
            executor.map(
                lambda role: llm.call(role, role.value, Output),
                Role,
            )
        )

    assert results == [Output(value=1)] * len(Role)
    assert len(starts) == len(Role)
    assert max_active == 1
    assert [
        later - earlier
        for earlier, later in zip(starts[:-1], starts[1:], strict=True)
    ] == pytest.approx([interval] * (len(Role) - 1))
    assert clock.sleeps == pytest.approx([interval] * (len(Role) - 1))


def test_rate_limiter_enforces_configured_interval() -> None:
    clock = FakeClock()
    limiter = llm._GeminiRateLimiter(
        interval_seconds=5,
        clock=clock.monotonic,
        sleep=clock.sleep,
    )

    starts = [
        limiter.request(clock.monotonic),
        limiter.request(clock.monotonic),
    ]

    assert starts == [0, 5]
    assert clock.sleeps == [5]


def test_cache_hit_skips_live_rate_limiter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm, "_rate_limiter", object())
    monkeypatch.setattr(llm, "get_response", lambda _: '{"value":1}')
    monkeypatch.setattr(
        llm,
        "_role_models",
        lambda: dict.fromkeys(Role, "configured-model"),
    )
    llm.reset_call_stats()

    assert llm.call(Role.ACTIVIST, "cached prompt", Output) == Output(value=1)
    assert llm.call_stats() == {"api_calls": 0, "cache_hits": 1, "fallbacks": 0}


def test_429_cooldown_respects_server_retry_delay() -> None:
    clock = FakeClock()
    limiter = llm._GeminiRateLimiter(
        interval_seconds=5,
        clock=clock.monotonic,
        sleep=clock.sleep,
    )
    starts: list[float] = []

    def reject() -> None:
        starts.append(clock.monotonic())
        raise _rate_limited_error("7.5s")

    with pytest.raises(ClientError):
        limiter.request(reject)
    assert limiter.request(clock.monotonic) == 7.5
    assert starts == [0]
    assert clock.sleeps == [7.5]


def test_server_error_propagates_without_adapter_retry_or_fallback(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    attempts = 0

    class ImmediateLimiter:
        @staticmethod
        def request[T](
            operation: Callable[[], T],
            retry_index: int = 0,
        ) -> T:
            del retry_index
            return operation()

    monkeypatch.setattr(llm, "_rate_limiter", ImmediateLimiter())

    def respond() -> None:
        nonlocal attempts
        attempts += 1
        raise ServerError(
            503,
            {"error": {"status": "UNAVAILABLE", "message": "temporary"}},
        )

    _prepare_adapter(monkeypatch, FakeClient(respond))

    with pytest.raises(ServerError, match="UNAVAILABLE"):
        llm.call(Role.CORPORATION, "prompt", Output)

    assert attempts == 1
    assert llm.call_stats() == {"api_calls": 1, "cache_hits": 0, "fallbacks": 0}
    output = capsys.readouterr().out
    assert "LLM request started" in output
    assert "LLM request failed" in output
    assert "http_status=503" in output
    assert "exception=ServerError" in output
    assert "prompt" not in output


def test_timeout_propagates_and_is_logged_without_fallback(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class ImmediateLimiter:
        @staticmethod
        def request[T](
            operation: Callable[[], T],
            retry_index: int = 0,
        ) -> T:
            del retry_index
            return operation()

    monkeypatch.setattr(llm, "_rate_limiter", ImmediateLimiter())

    def timeout() -> None:
        raise httpx.ReadTimeout("request read timed out")

    _prepare_adapter(monkeypatch, FakeClient(timeout))

    with pytest.raises(httpx.ReadTimeout):
        llm.call(Role.GOVERNMENT, "private prompt", Output)

    assert llm.call_stats() == {"api_calls": 1, "cache_hits": 0, "fallbacks": 0}
    output = capsys.readouterr().out
    assert "LLM request timed out" in output
    assert "exception=ReadTimeout" in output
    assert "private prompt" not in output


def test_negotiation_parser_recovers_fenced_json_and_single_claim_object() -> None:
    raw = """```json
    {
      "text": "We may need support.",
      "claims": {
        "role": "corporation",
        "round_number": 1,
        "fact": "stakeholder_private_resource",
        "value": 100,
        "subject_role": "corporation",
        "target": null
      },
      "claim_intent": "misrepresent",
      "private_rationale": "A lower claimed inventory may attract support."
    }
    ```"""

    parsed = llm._parse_structured_response(raw, llm.NegotiationOutput)

    assert parsed.claims[0].role is Role.CORPORATION
    assert parsed.claims[0].subject_role is Role.CORPORATION
    assert parsed.claims[0].value == 100
    assert parsed.declared_claim_intent == "misrepresent"


def test_empty_negotiation_claims_are_valid_without_public_assertion(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    class Response:
        text = (
            '{"text":"claim","claims":[],"declared_claim_intent":"truthful",'
            '"private_rationale":"insufficient"}'
        )

    class ImmediateLimiter:
        @staticmethod
        def request[T](
            operation: Callable[[], T],
            retry_index: int = 0,
        ) -> T:
            del retry_index
            return operation()

    monkeypatch.setattr(llm, "_rate_limiter", ImmediateLimiter())
    _prepare_adapter(monkeypatch, FakeClient(lambda: Response()))

    result = llm.call(
        Role.ACTIVIST,
        "private prompt must not be logged",
        llm.NegotiationOutput,
    )

    assert result.claims == []
    assert llm.call_stats() == {"api_calls": 1, "cache_hits": 0, "fallbacks": 0}
    output = capsys.readouterr().out
    assert "LLM response validation failed" not in output
    assert "private prompt" not in output


def test_sdk_retry_logs_are_timestamped_and_sanitized(
    capsys: pytest.CaptureFixture[str],
) -> None:
    llm._configure_sdk_retry_logging()
    retry_token = llm._sdk_retry_count.set(0)
    role_token = llm._sdk_request_role.set(Role.CORPORATION)
    try:
        llm._SDK_RETRY_LOGGER.info(
            "Retrying _request_once in 2.5 seconds as it raised "
            "ServerError: 503 UNAVAILABLE sensitive-request-details"
        )
    finally:
        llm._sdk_retry_count.reset(retry_token)
        llm._sdk_request_role.reset(role_token)

    output = capsys.readouterr().out
    assert "Gemini retry scheduled retry=1/2" in output
    assert "delay=2.5s" in output
    assert "exception=ServerError" in output
    assert "http_status=503" in output
    assert "sensitive-request-details" not in output
    assert output[:4].isdigit() and "T" in output
