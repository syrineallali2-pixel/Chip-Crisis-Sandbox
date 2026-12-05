import random

import pytest

from engine.allocation import allocate_pro_rata, credit_allocations
from engine.models import GameState, InitialState, Role
from engine.state import assert_chip_conservation, create_game_state


def all_requests(amount: int) -> dict[Role, int]:
    return dict.fromkeys(Role, amount)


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


def test_zero_supply_allocates_nothing() -> None:
    allocations = allocate_pro_rata(all_requests(20), 0, random.Random(42))

    assert allocations == all_requests(0)


def test_demand_below_supply_is_fully_fulfilled() -> None:
    requests = {
        Role.GOVERNMENT: 10,
        Role.CORPORATION: 20,
        Role.ACTIVIST: 0,
        Role.SUPPLY_CHAIN_MANAGER: 30,
    }
    allocations = allocate_pro_rata(requests, 100, random.Random(42))

    assert allocations == requests


def test_tied_largest_remainders_use_seeded_rng() -> None:
    requests = all_requests(1)
    first = allocate_pro_rata(requests, 2, random.Random(42))
    repeated = allocate_pro_rata(requests, 2, random.Random(42))

    assert first == repeated
    assert sum(first.values()) == 2
    assert sorted(first.values()) == [0, 0, 1, 1]


def test_largest_remainder_allocation_respects_requests() -> None:
    requests = {
        Role.GOVERNMENT: 1,
        Role.CORPORATION: 1,
        Role.ACTIVIST: 1,
        Role.SUPPLY_CHAIN_MANAGER: 1,
    }
    allocations = allocate_pro_rata(requests, 3, random.Random(7))

    assert sum(allocations.values()) == 3
    assert sorted(allocations.values()) == [0, 1, 1, 1]


def test_crediting_allocations_preserves_total_and_updates_round(
    game_state: GameState,
) -> None:
    requests = all_requests(200)
    allocations = allocate_pro_rata(requests, 400, random.Random(42))
    credit_allocations(game_state, requests, allocations)

    assert allocations == all_requests(100)
    assert game_state.central_supply == 0
    assert game_state.inventories[Role.GOVERNMENT] == 220
    assert game_state.requests == requests
    assert game_state.allocations == allocations
    assert_chip_conservation(game_state)


def test_rejects_malformed_demand() -> None:
    with pytest.raises(ValueError, match="every role"):
        allocate_pro_rata({Role.GOVERNMENT: 1}, 10, random.Random(1))
    with pytest.raises(ValueError, match="integers"):
        allocate_pro_rata(
            {**all_requests(0), Role.GOVERNMENT: -1}, 10, random.Random(1)
        )
