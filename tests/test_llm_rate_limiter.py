import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import ClassVar

import pytest
from google.genai.errors import ClientError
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
    interval = 0.04
    limiter = llm._GeminiRateLimiter(interval_seconds=interval)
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
            starts.append(time.monotonic())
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
    assert all(
        later - earlier >= interval - 0.005
        for earlier, later in zip(starts[:-1], starts[1:], strict=True)
    )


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


def test_429_retry_respects_server_retry_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock()
    limiter = llm._GeminiRateLimiter(
        interval_seconds=5,
        clock=clock.monotonic,
        sleep=clock.sleep,
    )
    monkeypatch.setattr(llm, "_rate_limiter", limiter)
    starts: list[float] = []
    attempts = 0

    class Response:
        text: ClassVar[str] = '{"value":1}'

    def respond() -> Response:
        nonlocal attempts
        starts.append(clock.monotonic())
        attempts += 1
        if attempts == 1:
            raise _rate_limited_error("7.5s")
        return Response()

    _prepare_adapter(monkeypatch, FakeClient(respond))

    assert llm.call(Role.GOVERNMENT, "prompt", Output) == Output(value=1)
    assert starts == [0, 7.5]
    assert clock.sleeps == [7.5]
    assert llm.call_stats()["api_calls"] == 2


def test_429_retries_stop_at_configured_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock()
    monkeypatch.setattr(
        llm,
        "_rate_limiter",
        llm._GeminiRateLimiter(
            interval_seconds=5,
            clock=clock.monotonic,
            sleep=clock.sleep,
        ),
    )
    attempts = 0

    def respond() -> None:
        nonlocal attempts
        attempts += 1
        raise _rate_limited_error("1s")

    _prepare_adapter(monkeypatch, FakeClient(respond))

    with pytest.raises(ClientError):
        llm.call(Role.CORPORATION, "prompt", Output)

    assert attempts == llm.MAX_429_RETRIES + 1
    assert llm.call_stats()["api_calls"] == llm.MAX_429_RETRIES + 1
