import pytest

from engine.models import (
    GameState,
    InitialState,
    ResourceBucket,
    Role,
)
from engine.state import (
    InvariantViolation,
    advance_round,
    assert_chip_conservation,
    create_game_state,
    move_chips,
)


@pytest.fixture
def game_state() -> GameState:
    return create_game_state(
        InitialState(
            central_supply=400,
            restricted_supply=0,
            inventories={
                Role.GOVERNMENT: 120,
                Role.CORPORATION: 240,
                Role.ACTIVIST: 60,
                Role.SUPPLY_CHAIN_MANAGER: 180,
            },
        )
    )


def test_bucket_movements_preserve_total(game_state: GameState) -> None:
    move_chips(
        game_state,
        ResourceBucket.CENTRAL_SUPPLY,
        ResourceBucket.RESTRICTED_SUPPLY,
        120,
    )
    move_chips(
        game_state,
        ResourceBucket.CORPORATION_INVENTORY,
        ResourceBucket.CENTRAL_SUPPLY,
        80,
    )
    move_chips(
        game_state,
        ResourceBucket.GOVERNMENT_INVENTORY,
        ResourceBucket.ACTIVIST_INVENTORY,
        20,
    )

    assert_chip_conservation(game_state)
    assert game_state.central_supply == 360
    assert game_state.restricted_supply == 120


def test_invalid_movement_does_not_change_state(game_state: GameState) -> None:
    before = game_state.model_dump()

    with pytest.raises(ValueError):
        move_chips(
            game_state,
            ResourceBucket.CENTRAL_SUPPLY,
            ResourceBucket.ACTIVIST_INVENTORY,
            401,
        )
    with pytest.raises(ValueError):
        move_chips(
            game_state,
            ResourceBucket.CENTRAL_SUPPLY,
            ResourceBucket.CENTRAL_SUPPLY,
            1,
        )

    assert game_state.model_dump() == before


def test_round_advance_preserves_total_and_is_sequential(
    game_state: GameState,
) -> None:
    game_state.requests[Role.GOVERNMENT] = 100
    advance_round(game_state, 1)

    assert game_state.round_number == 1
    assert game_state.requests == {}
    assert_chip_conservation(game_state)
    with pytest.raises(ValueError):
        advance_round(game_state, 3)


def test_conservation_guard_detects_corrupted_mutable_balance(
    game_state: GameState,
) -> None:
    game_state.inventories[Role.GOVERNMENT] += 1

    with pytest.raises(InvariantViolation, match="expected 1000"):
        assert_chip_conservation(game_state)
