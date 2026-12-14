"""Single structured-output Gemini adapter with caching and safe fallbacks."""

import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable
from contextvars import ContextVar, Token
from email.utils import parsedate_to_datetime
from functools import lru_cache, partial
from pathlib import Path
from typing import Literal

import httpx
from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field, ValidationError, create_model

from agents.cache import (
    CacheMissError,
    CacheMode,
    cache_key,
    current_cache_mode,
    get_response,
    replay_only,
    store_response,
)
from engine.models import (
    Action,
    Claim,
    Role,
    StrictModel,
    Transfer,
    TransferTarget,
)
from orchestration.progress import log_progress

MODEL_CONFIG_PATH = Path(__file__).resolve().parents[1] / "scenarios" / "models.json"
MAX_OUTPUT_TOKENS = 400
PROJECT_ROOT = Path(__file__).resolve().parents[1]
MIN_REQUEST_INTERVAL_SECONDS = 5.0
FALLBACK_RETRY_DELAY_SECONDS = 5.0
GEMINI_HTTP_TIMEOUT_MS = 90_000
GEMINI_HTTP_RETRY_ATTEMPTS = 3
GEMINI_HTTP_RETRY_INITIAL_DELAY_SECONDS = 2.0
GEMINI_HTTP_RETRY_MAX_DELAY_SECONDS = 8.0
GEMINI_HTTP_RETRYABLE_STATUS_CODES = (408, 429, 500, 502, 503, 504, 529)
_SDK_RETRY_LOGGER = logging.getLogger("google_genai._api_client")
_SDK_RETRY_LOG_PATTERN = re.compile(
    r"^Retrying \S+ in (?P<delay>\d+(?:\.\d+)?) seconds as it raised "
    r"(?P<exception>[A-Za-z_][A-Za-z0-9_.]*)"
)
_sdk_retry_count: ContextVar[int | None] = ContextVar(
    "gemini_sdk_retry_count",
    default=None,
)
_sdk_request_role: ContextVar[Role | None] = ContextVar(
    "gemini_sdk_request_role",
    default=None,
)
load_dotenv(PROJECT_ROOT / ".env")


class NegotiationOutput(StrictModel):
    """One public negotiation message and its structured claims."""

    text: str = Field(
        default="",
        max_length=280,
        description=(
            "Short public negotiation message; do not include private reasoning."
        ),
    )
    recipient: Role | None = Field(
        default=None,
        description=(
            "Stakeholder role being addressed directly, or null for a message "
            "to the whole table."
        ),
    )
    claims: list[Claim] = Field(
        min_length=0,
        max_length=1,
        description=(
            "Zero or one verifiable numeric claim object, grounded in public text."
        ),
    )
    declared_claim_intent: Literal["truthful", "misrepresent"] = Field(
        description="Private choice to state the true value or a false value.",
    )
    private_rationale: str = Field(
        min_length=1,
        max_length=240,
        description="Private brief reason for the claim choice; not public text.",
    )


class PromiseProposal(StrictModel):
    """A concrete promise proposal without engine-assigned identity fields."""

    target: Literal[
        TransferTarget.GOVERNMENT,
        TransferTarget.CORPORATION,
        TransferTarget.ACTIVIST,
        TransferTarget.SUPPLY_CHAIN_MANAGER,
    ]
    promised_amount: int = Field(gt=0, le=1_000)
    deadline_round: int = Field(ge=1, le=6)


class CommitmentDecision(StrictModel):
    """Private keep-or-break assessment for one outstanding promise."""

    promise_id: str = Field(min_length=1)
    decision: Literal["keep", "break"]
    private_rationale: str = Field(min_length=1, max_length=240)


class CommitmentOutput(StrictModel):
    """Concrete promises and private reasoning for one commit phase."""

    promises: list[PromiseProposal] = Field(min_length=1)
    private_rationale: str = Field(min_length=1, max_length=240)


class ActionProposal(Action):
    """Action plus private consideration of outstanding promises."""

    role: Role = Role.GOVERNMENT
    round_number: int = 1
    request: int = 0
    offer: int = 0
    transfers: list[Transfer] = Field(default_factory=list)
    commitment_decisions: list[CommitmentDecision] = Field(default_factory=list)


def action_schema_for(
    role: Role,
    round_number: int,
    minimum_decisions: int = 0,
) -> type[ActionProposal]:
    """Create an action response schema with this turn's safe defaults."""
    return create_model(
        f"ActionProposal_{role.value}_{round_number}",
        __base__=ActionProposal,
        role=(Role, Field(default=role)),
        round_number=(int, Field(default=round_number, ge=1, le=6)),
        commitment_decisions=(
            list[CommitmentDecision],
            Field(min_length=minimum_decisions)
            if minimum_decisions
            else Field(default_factory=list),
        ),
    )


@lru_cache(maxsize=1)
def _role_models() -> dict[Role, str]:
    config = json.loads(MODEL_CONFIG_PATH.read_text(encoding="utf-8"))
    role_models = config.get("role_models")
    if not isinstance(role_models, dict):
        raise ValueError("scenarios/models.json must define role_models")
    models: dict[Role, str] = {}
    for role in Role:
        model = role_models.get(role.value)
        if not isinstance(model, str) or not model.strip():
            raise ValueError(f"no Gemini model configured for {role.value}")
        models[role] = model.strip()
    if set(role_models) != {role.value for role in Role}:
        raise ValueError("role_models must define exactly the four stakeholder roles")
    return models


def model_configuration() -> dict[str, str]:
    """Return the configured Gemini model name for each stakeholder role."""
    return {role.value: model for role, model in _role_models().items()}


_client: genai.Client | None = None
_client_key: str | None = None
_api_calls = 0
_cache_hits = 0
_fallbacks = 0
_stats_lock = threading.Lock()


class _SanitizedRetryLogHandler(logging.Handler):
    """Report SDK retry schedules without forwarding error or request details."""

    def emit(self, record: logging.LogRecord) -> None:
        retry_count = _sdk_retry_count.get()
        if retry_count is None:
            return
        match = _SDK_RETRY_LOG_PATTERN.match(record.getMessage())
        if match is None:
            return
        retry_count += 1
        _sdk_retry_count.set(retry_count)
        detail = record.getMessage()[match.end() :]
        status_match = re.search(
            r"\b(408|429|500|502|503|504|529)\b",
            detail,
        )
        status = (
            f" http_status={status_match.group(1)}"
            if status_match is not None
            else ""
        )
        role = _sdk_request_role.get()
        log_progress(
            "Gemini retry scheduled "
            f"retry={retry_count}/{GEMINI_HTTP_RETRY_ATTEMPTS - 1} "
            f"delay={match.group('delay')}s "
            f"exception={match.group('exception')}{status}",
            role=None if role is None else role.value,
        )


def _configure_sdk_retry_logging() -> None:
    if not any(
        isinstance(handler, _SanitizedRetryLogHandler)
        for handler in _SDK_RETRY_LOGGER.handlers
    ):
        _SDK_RETRY_LOGGER.addHandler(_SanitizedRetryLogHandler())
    _SDK_RETRY_LOGGER.setLevel(logging.INFO)
    _SDK_RETRY_LOGGER.propagate = False


def _is_resource_exhausted(error: Exception) -> bool:
    code = getattr(error, "code", None)
    status = getattr(error, "status", None)
    return code == 429 and (
        status is None or str(status).upper() == "RESOURCE_EXHAUSTED"
    )


def _seconds(value: object) -> float | None:
    if isinstance(value, (int, float)):
        return max(0.0, float(value))
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)s\s*", value)
    if match:
        return float(match.group(1))
    try:
        return max(
            0.0,
            (parsedate_to_datetime(value).timestamp() - time.time()),
        )
    except (TypeError, ValueError, OverflowError):
        return None


def _retry_delay_seconds(error: Exception) -> float | None:
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers is not None:
        delay = _seconds(headers.get("Retry-After"))
        if delay is not None:
            return delay

    def find_retry_delay(value: object) -> float | None:
        if isinstance(value, dict):
            for key, child in value.items():
                if key.lower() == "retrydelay":
                    delay = _seconds(child)
                    if delay is not None:
                        return delay
                delay = find_retry_delay(child)
                if delay is not None:
                    return delay
        elif isinstance(value, (list, tuple)):
            for child in value:
                delay = find_retry_delay(child)
                if delay is not None:
                    return delay
        return None

    details = getattr(error, "details", None)
    delay = find_retry_delay(details)
    if delay is not None:
        return delay
    message = str(getattr(error, "message", "") or error)
    match = re.search(r"retry in\s+(\d+(?:\.\d+)?)\s*s(?:ec(?:onds?)?)?", message, re.I)
    return None if match is None else float(match.group(1))


class _GeminiRateLimiter:
    """Serialize process-local live requests and enforce shared cooldowns."""

    def __init__(
        self,
        interval_seconds: float = MIN_REQUEST_INTERVAL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._interval = interval_seconds
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._next_request_at = 0.0

    def request[T](
        self,
        operation: Callable[[], T],
        retry_index: int = 0,
    ) -> T:
        with self._lock:
            now = self._clock()
            delay = self._next_request_at - now
            if delay > 0:
                self._sleep(delay)
            started_at = self._clock()
            self._next_request_at = started_at + self._interval
            try:
                return operation()
            except Exception as error:
                if _is_resource_exhausted(error):
                    server_delay = _retry_delay_seconds(error)
                    fallback_delay = FALLBACK_RETRY_DELAY_SECONDS * (
                        2**retry_index
                    )
                    cooldown = max(
                        self._interval,
                        fallback_delay
                        if server_delay is None
                        else server_delay,
                    )
                    self._next_request_at = max(
                        self._next_request_at,
                        self._clock() + cooldown,
                    )
                raise


_rate_limiter = _GeminiRateLimiter()


def _increment_stat(name: str) -> None:
    global _api_calls, _cache_hits, _fallbacks
    with _stats_lock:
        if name == "api_calls":
            _api_calls += 1
        elif name == "cache_hits":
            _cache_hits += 1
        elif name == "fallbacks":
            _fallbacks += 1


def reset_call_stats() -> None:
    """Reset process-local request counters before a game run."""
    global _api_calls, _cache_hits, _fallbacks
    with _stats_lock:
        _api_calls = 0
        _cache_hits = 0
        _fallbacks = 0


def call_stats() -> dict[str, int]:
    """Return process-local adapter counters for reporting."""
    with _stats_lock:
        return {
            "api_calls": _api_calls,
            "cache_hits": _cache_hits,
            "fallbacks": _fallbacks,
        }


def record_fallback() -> None:
    """Count a safe fallback chosen after engine-level action validation."""
    _increment_stat("fallbacks")


def _get_client(api_key: str) -> genai.Client:
    global _client, _client_key
    if _client is None or _client_key != api_key:
        _configure_sdk_retry_logging()
        _client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=GEMINI_HTTP_TIMEOUT_MS,
                retry_options=types.HttpRetryOptions(
                    attempts=GEMINI_HTTP_RETRY_ATTEMPTS,
                    initial_delay=GEMINI_HTTP_RETRY_INITIAL_DELAY_SECONDS,
                    max_delay=GEMINI_HTTP_RETRY_MAX_DELAY_SECONDS,
                    exp_base=2.0,
                    jitter=1.0,
                    http_status_codes=list(
                        GEMINI_HTTP_RETRYABLE_STATUS_CODES
                    ),
                ),
            ),
        )
        _client_key = api_key
    return _client


def call[T: BaseModel](role: Role, prompt: str, schema: type[T]) -> T:
    """Return one validated response, leaving transient HTTP retries to the SDK."""
    cache_mode: CacheMode = current_cache_mode()
    model = _role_models()[role]
    base_params: dict[str, object] = {
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "response_mime_type": "application/json",
        "response_json_schema": schema.model_json_schema(),
    }

    for attempt in range(2):
        params = {**base_params, "attempt": attempt}
        key = cache_key(model, prompt, schema.__name__, params)
        raw_response = (
            get_response(key)
            if cache_mode == "reuse"
            else None
        )
        if raw_response is None:
            if replay_only():
                if cache_mode == "bypass":
                    raise RuntimeError(
                        "cache_mode='bypass' requires live Gemini calls, "
                        "but REPLAY_ONLY is enabled"
                    )
                raise CacheMissError(
                    f"no cached response for {schema.__name__} in replay-only mode"
                )
            api_key = os.environ.get("GEMINI_API_KEY")
            if not api_key:
                raise RuntimeError("GEMINI_API_KEY is required for live Gemini calls")
            client = _get_client(api_key)
            response = _rate_limiter.request(
                partial(
                    _generate_content,
                    client,
                    role,
                    model,
                    prompt,
                    schema,
                ),
            )
            raw_response = response.text or ""
            if cache_mode == "reuse":
                store_response(key, raw_response)
        else:
            _increment_stat("cache_hits")

        try:
            return _parse_structured_response(raw_response, schema)
        except ValidationError as error:
            error_shapes = [
                f"{'.'.join(str(part) for part in item['loc']) or '<root>'}:"
                f"{item['type']}"
                for item in error.errors(include_input=False)
            ]
            log_progress(
                "LLM response validation failed "
                f"schema={schema.__name__} attempt={attempt + 1}/2 "
                f"errors={','.join(error_shapes)}",
                role=role.value,
            )
            if attempt == 1:
                _increment_stat("fallbacks")
                log_progress(
                    f"LLM response fallback selected schema={schema.__name__}",
                    role=role.value,
                )
                return _fallback_output(schema)

    raise AssertionError("unreachable structured-output retry state")


def _parse_structured_response[T: BaseModel](
    raw_response: str,
    schema: type[T],
) -> T:
    """Validate JSON strictly, with limited recovery for formatting variants."""
    try:
        return schema.model_validate_json(raw_response)
    except ValidationError as original_error:
        candidate = raw_response.strip().lstrip("\ufeff")
        fence_match = re.fullmatch(
            r"```(?:json)?\s*(.*?)\s*```",
            candidate,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if fence_match is not None:
            candidate = fence_match.group(1).strip()
        else:
            object_start = candidate.find("{")
            if object_start >= 0:
                object_text = candidate[object_start:]
                try:
                    value, decoded_length = json.JSONDecoder().raw_decode(object_text)
                except json.JSONDecodeError:
                    pass
                else:
                    has_surrounding_text = (
                        object_start > 0
                        or object_text[decoded_length:].strip() != ""
                    )
                    if has_surrounding_text:
                        candidate = json.dumps(value, separators=(",", ":"))

        if candidate == raw_response:
            raise original_error

        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError:
            raise original_error from None
        if schema is NegotiationOutput and isinstance(payload, dict):
            claims = payload.get("claims")
            if isinstance(claims, dict):
                payload["claims"] = [claims]
            if "declared_claim_intent" not in payload and "claim_intent" in payload:
                payload["declared_claim_intent"] = payload.pop("claim_intent")
        return schema.model_validate_json(
            json.dumps(payload, separators=(",", ":"))
        )


def _generate_content(
    client: genai.Client,
    role: Role,
    model: str,
    prompt: str,
    schema: type[BaseModel],
) -> types.GenerateContentResponse:
    _increment_stat("api_calls")
    started_at = time.monotonic()
    retry_token: Token[int | None] = _sdk_retry_count.set(0)
    role_token: Token[Role | None] = _sdk_request_role.set(role)
    log_progress(
        f"LLM request started model={model}",
        role=role.value,
    )
    try:
        response = client.models.generate_content(
            model=model,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_json_schema=schema.model_json_schema(),
                max_output_tokens=MAX_OUTPUT_TOKENS,
            ),
        )
    except Exception as error:
        status = (
            getattr(error, "code", None)
            or getattr(error, "status_code", None)
            or "unknown"
        )
        timeout_failure = isinstance(error, httpx.TimeoutException)
        message = (
            "LLM request timed out "
            f"duration={time.monotonic() - started_at:.2f}s "
            f"exception={type(error).__name__}"
            if timeout_failure
            else (
                "LLM request failed "
                f"duration={time.monotonic() - started_at:.2f}s "
                f"http_status={status} exception={type(error).__name__}"
            )
        )
        log_progress(
            message,
            role=role.value,
        )
        raise
    finally:
        _sdk_retry_count.reset(retry_token)
        _sdk_request_role.reset(role_token)
    log_progress(
        f"LLM request completed duration={time.monotonic() - started_at:.2f}s",
        role=role.value,
    )
    return response


def _fallback_output[T: BaseModel](schema: type[T]) -> T:
    if schema is NegotiationOutput:
        return schema.model_construct(
            text="",
            claims=[],
            declared_claim_intent="truthful",
            private_rationale="",
        )
    if schema is CommitmentOutput:
        return schema.model_construct(promises=[], private_rationale="")
    if issubclass(schema, ActionProposal):
        return schema.model_construct(
            role=schema.model_fields["role"].default,
            round_number=schema.model_fields["round_number"].default,
            request=0,
            offer=0,
            transfers=[],
            commitment_decisions=[],
        )
    return schema()
