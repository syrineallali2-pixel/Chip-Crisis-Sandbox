"""Seeded shock scheduling and conservative shock application."""

import random

from engine.models import GameState, ScenarioConfig, ShockDefinition, ShockResult
from engine.state import get_bucket_balance, move_chips


def seeded_shock_schedule(
    scenario: ScenarioConfig,
    seed: int,
) -> list[ShockDefinition]:
    """Return one seeded shuffle of the six-shock pool, without replacement."""
    schedule = list(scenario.shock_pool)
    random.Random(seed).shuffle(schedule)
    return schedule


def apply_shock(
    state: GameState,
    shock: ShockDefinition,
    round_number: int,
) -> ShockResult:
    """Apply the available portion of a shock and record actual movement."""
    if round_number != state.round_number or not 1 <= round_number <= 6:
        raise ValueError("shock round must match the active game round")
    actual_amount = min(
        shock.amount,
        get_bucket_balance(state, shock.source),
    )
    move_chips(state, shock.source, shock.destination, actual_amount)
    return ShockResult(
        name=shock.name,
        round_number=round_number,
        source=shock.source,
        destination=shock.destination,
        configured_amount=shock.amount,
        actual_amount=actual_amount,
    )
