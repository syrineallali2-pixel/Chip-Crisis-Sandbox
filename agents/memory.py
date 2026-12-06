"""Private per-role reflection notes for the LangGraph state."""

from pydantic import Field, model_validator

from engine.models import GamePhase, Role, StrictModel, TraceEvent


class ReflectionNote(StrictModel):
    """One short private reflection."""

    note: str = Field(default="", max_length=600)

    @model_validator(mode="after")
    def limit_words(self) -> "ReflectionNote":
        if len(self.note.split()) > 60:
            raise ValueError("reflection notes must contain at most 60 words")
        return self


def add_private_reflection(
    events: list[TraceEvent],
    note: ReflectionNote,
    role: Role,
    round_number: int,
) -> list[TraceEvent]:
    """Append a private-visibility reflection event to the trace."""
    event = TraceEvent(
        event_id=f"event-{len(events) + 1:06d}",
        round_number=round_number,
        phase=GamePhase.RESOLVE,
        event_type="private_reflection",
        role=role,
        payload={"visibility": "private", "note": note.note},
    )
    return [*events, event]
