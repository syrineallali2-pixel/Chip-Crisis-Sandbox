"""Timestamped, flushed progress output for long-running game executions."""

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from datetime import datetime

_context: ContextVar[tuple[int, str] | None] = ContextVar(
    "chip_crisis_progress_context",
    default=None,
)


@contextmanager
def progress_context(round_number: int, phase: str) -> Iterator[None]:
    """Attach round and phase metadata to progress emitted by nested calls."""
    token: Token[tuple[int, str] | None] = _context.set((round_number, phase))
    try:
        yield
    finally:
        _context.reset(token)


def log_progress(
    message: str,
    *,
    round_number: int | None = None,
    phase: str | None = None,
    role: str | None = None,
) -> None:
    """Print a timestamped progress line and flush it for interactive runs."""
    context = _context.get()
    if context is not None:
        round_number = context[0] if round_number is None else round_number
        phase = context[1] if phase is None else phase
    fields = [datetime.now().astimezone().isoformat(timespec="seconds")]
    if round_number is not None:
        fields.append(f"round={round_number}")
    if phase is not None:
        fields.append(f"phase={phase}")
    if role is not None:
        fields.append(f"agent={role}")
    fields.append(message)
    print(" | ".join(fields), file=sys.stdout, flush=True)
