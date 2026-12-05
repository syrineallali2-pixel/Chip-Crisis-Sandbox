from pathlib import Path

from engine.models import (
    GameState,
    ResourceBucket,
    Role,
    ShockType,
)
from engine.scenario import load_scenario
from engine.shocks import apply_shock, seeded_shock_schedule
from engine.state import (
    advance_round,
    assert_chip_conservation,
    create_game_state,
    move_chips,
)


def test_default_scenario_loads_approved_values() -> None:
    scenario = load_scenario()

    assert scenario.scenario_id == "default-v1"
    assert scenario.demand_targets[Role.GOVERNMENT] == 250
    assert scenario.initial_state.central_supply == 400
    assert len(scenario.shock_pool) == 6


def test_shock_schedule_is_seeded_without_replacement() -> None:
    scenario = load_scenario()

    first = seeded_shock_schedule(scenario, 42)
    repeated = seeded_shock_schedule(scenario, 42)
    another_seed = seeded_shock_schedule(scenario, 43)

    assert first == repeated
    assert first != another_seed
    assert {shock.name for shock in first} == set(ShockType)
    assert len(first) == 6


def test_shock_moves_only_available_chips_and_conserves_total() -> None:
    scenario = load_scenario()
    state = create_game_state(scenario.initial_state)
    move_chips(
        state,
        ResourceBucket.CENTRAL_SUPPLY,
        ResourceBucket.CORPORATION_INVENTORY,
        360,
    )
    advance_round(state, 1)
    port_closure = next(
        shock
        for shock in scenario.shock_pool
        if shock.name is ShockType.PORT_CLOSURE
    )

    result = apply_shock(state, port_closure, 1)

    assert result.configured_amount == 120
    assert result.actual_amount == 40
    assert state.central_supply == 0
    assert state.restricted_supply == 40
    assert_chip_conservation(state)


def test_all_scheduled_shocks_preserve_chip_total() -> None:
    scenario = load_scenario()
    state: GameState = create_game_state(scenario.initial_state)
    schedule = seeded_shock_schedule(scenario, 42)

    for round_number, shock in enumerate(schedule, start=1):
        advance_round(state, round_number)
        result = apply_shock(state, shock, round_number)
        assert 0 <= result.actual_amount <= result.configured_amount
        assert_chip_conservation(state)


def test_scenario_loader_accepts_explicit_path() -> None:
    scenario_path = Path(__file__).resolve().parents[1] / "scenarios" / "default.json"

    assert load_scenario(scenario_path).scenario_id == "default-v1"
