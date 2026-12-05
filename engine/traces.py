"""Stable serialization and file writing for completed game traces."""

import json
from pathlib import Path

from engine.models import GameTrace


def serialize_trace(trace: GameTrace) -> bytes:
    """Serialize a completed trace with stable UTF-8 bytes and a final newline."""
    validated_trace = GameTrace.model_validate_json(trace.model_dump_json())
    if not validated_trace.completed:
        raise ValueError("only completed games may be written as replay traces")
    return (
        json.dumps(
            validated_trace.model_dump(mode="json"),
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")


def write_trace(trace: GameTrace, path: Path) -> Path:
    """Write a completed, validated trace to the requested path."""
    contents = serialize_trace(trace)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(contents)
    return path


def write_trace_schema(path: Path) -> Path:
    """Export the Pydantic v2 trace model as stable JSON Schema bytes."""
    contents = (
        json.dumps(
            GameTrace.model_json_schema(),
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(contents)
    return path
