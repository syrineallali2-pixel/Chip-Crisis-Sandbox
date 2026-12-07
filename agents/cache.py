"""SQLite-backed cache for validated Gemini response text."""

import hashlib
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from pathlib import Path
from typing import Literal

CACHE_PATH = Path(__file__).resolve().parents[1] / "data" / "cache.sqlite"
CacheMode = Literal["reuse", "bypass"]
_cache_mode: ContextVar[CacheMode] = ContextVar(
    "response_cache_mode",
    default="reuse",
)


class CacheMissError(RuntimeError):
    """Raised when replay-only mode cannot find a cached response."""


@contextmanager
def using_cache_mode(mode: CacheMode) -> Iterator[None]:
    """Set the response-cache policy for calls in the current execution context."""
    if mode not in {"reuse", "bypass"}:
        raise ValueError(f"unsupported response cache mode: {mode}")
    token: Token[CacheMode] = _cache_mode.set(mode)
    try:
        yield
    finally:
        _cache_mode.reset(token)


def current_cache_mode() -> CacheMode:
    """Return the response-cache policy for the current execution context."""
    return _cache_mode.get()


def cache_key(
    model: str,
    prompt: str,
    schema_name: str,
    params: dict[str, object],
) -> str:
    """Build a stable response key from every generation input."""
    payload = json.dumps(
        [model, prompt, schema_name, params],
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def get_response(key: str) -> str | None:
    """Return one cached provider response, if present."""
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(CACHE_PATH, timeout=30) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS responses "
            "(cache_key TEXT PRIMARY KEY, response TEXT NOT NULL)"
        )
        row = connection.execute(
            "SELECT response FROM responses WHERE cache_key = ?",
            (key,),
        ).fetchone()
    return None if row is None else str(row[0])


def store_response(key: str, response: str) -> None:
    """Persist raw response text for deterministic replay."""
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(CACHE_PATH, timeout=30) as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS responses "
            "(cache_key TEXT PRIMARY KEY, response TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT OR REPLACE INTO responses (cache_key, response) VALUES (?, ?)",
            (key, response),
        )


def replay_only() -> bool:
    """Whether live provider calls are disabled by the environment."""
    return os.environ.get("REPLAY_ONLY", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }
