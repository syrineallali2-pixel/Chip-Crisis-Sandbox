import pytest
from pydantic import ValidationError

from engine.models import (
    Action,
    GamePhase,
    GameState,
    GameTrace,
    InitialState,
    Role,
    TraceEvent,
    Transfer,
    TransferTarget,
)


@pytest.fixture
def initial_state() -> InitialState:
    return InitialState(
        central_supply=400,
        restricted_supply=0,
        inventories={
            Role.GOVERNMENT: 120,
            Role.CORPORATION: 240,
            Role.ACTIVIST: 60,
            Role.SUPPLY_CHAIN_MANAGER: 180,
        },
    )


def test_action_has_enum_target_and_strict_v2_fields() -> None:
    action = Action(
        role=Role.GOVERNMENT,
        round_number=1,
        request=100,
        offer=0,
        transfers=[Transfer(amount=10, target=TransferTarget.CENTRAL_POOL)],
    )

    assert action.transfers[0].target is TransferTarget.CENTRAL_POOL
    target_values = Action.model_json_schema()["$defs"]["TransferTarget"]["enum"]
    assert set(target_values) == {
        "Government",
        "Corporation",
        "Activist",
        "Supply-chain Manager",
        "central_pool",
    }
    with pytest.raises(ValidationError):
        Action(
            role=Role.GOVERNMENT,
            round_number=1,
            request=-1,
            offer=0,
            transfers=[],
        )
    with pytest.raises(ValidationError):
        Transfer(amount=-1, target=TransferTarget.CENTRAL_POOL)
    with pytest.raises(ValidationError):
        Transfer(amount=10, target=100)  # type: ignore[arg-type]


def test_initial_and_game_state_models_validate_chip_total(
    initial_state: InitialState,
) -> None:
    state = GameState(
        central_supply=initial_state.central_supply,
        restricted_supply=initial_state.restricted_supply,
        inventories=initial_state.inventories,
    )
    assert sum(state.inventories.values()) + state.central_supply == 1_000

    with pytest.raises(ValidationError):
        InitialState(
            central_supply=401,
            restricted_supply=0,
            inventories=initial_state.inventories,
        )


def test_v2_trace_round_trips_and_exports_schema(
    initial_state: InitialState,
) -> None:
    trace = GameTrace(
        schema_version="v2",
        seed=42,
        scenario_id="default-v1",
        completed=False,
        rounds_completed=0,
        initial_state=initial_state,
        final_state=GameState(
            central_supply=400,
            restricted_supply=0,
            inventories=initial_state.inventories,
        ),
        events=[
            TraceEvent(
                event_id="event-0001",
                round_number=1,
                phase=GamePhase.SHOCK,
                event_type="shock_applied",
                payload={"shock": "port_closure"},
            )
        ],
    )
    restored = GameTrace.model_validate_json(trace.model_dump_json())
    schema = GameTrace.model_json_schema()
    action_schema = Action.model_json_schema()

    assert restored == trace
    assert schema["properties"]["schema_version"]["const"] == "v2"
    assert TransferTarget.CENTRAL_POOL.value in str(action_schema)
