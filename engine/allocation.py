"""Deterministic integer pro-rata allocation and inventory crediting."""

import random
from collections.abc import Mapping

from engine.models import TOTAL_CHIPS, GameState, ResourceBucket, Role
from engine.state import assert_chip_conservation, move_chips


def _validate_role_amounts(amounts: Mapping[Role, int], label: str) -> None:
    if set(amounts) != set(Role):
        raise ValueError(f"{label} must define every role exactly")
    if any(
        isinstance(amount, bool)
        or not isinstance(amount, int)
        or not 0 <= amount <= TOTAL_CHIPS
        for amount in amounts.values()
    ):
        raise ValueError(f"{label} values must be integers from 0 to 1,000")


def allocate_pro_rata(
    requests: Mapping[Role, int],
    supply: int,
    tie_break_rng: random.Random,
) -> dict[Role, int]:
    """Allocate available chips by request, using seeded largest remainders."""
    _validate_role_amounts(requests, "requests")
    if (
        isinstance(supply, bool)
        or not isinstance(supply, int)
        or not 0 <= supply <= TOTAL_CHIPS
    ):
        raise ValueError("supply must be an integer from 0 to 1,000")

    total_demand = sum(requests.values())
    if total_demand <= supply:
        return {role: requests[role] for role in Role}
    if supply == 0:
        return dict.fromkeys(Role, 0)

    allocations = {
        role: requests[role] * supply // total_demand for role in Role
    }
    remainders = {
        role: requests[role] * supply % total_demand for role in Role
    }
    chips_left = supply - sum(allocations.values())
    ordered_roles: list[Role] = []
    for remainder in sorted(set(remainders.values()), reverse=True):
        tied_roles = [
            role for role in Role if remainders[role] == remainder and requests[role]
        ]
        tie_break_rng.shuffle(tied_roles)
        ordered_roles.extend(tied_roles)

    for role in ordered_roles[:chips_left]:
        allocations[role] += 1
    return allocations


def credit_allocations(
    state: GameState,
    requests: Mapping[Role, int],
    allocations: Mapping[Role, int],
) -> None:
    """Move resolved allocations from central supply into role inventories."""
    _validate_role_amounts(requests, "requests")
    _validate_role_amounts(allocations, "allocations")
    if sum(allocations.values()) > state.central_supply:
        raise ValueError("allocations exceed current central supply")
    if any(allocations[role] > requests[role] for role in Role):
        raise ValueError("an allocation cannot exceed its request")

    for role in Role:
        move_chips(
            state,
            ResourceBucket.CENTRAL_SUPPLY,
            ResourceBucket(f"{role.value}_inventory"),
            allocations[role],
        )
    state.requests = dict(requests)
    state.allocations = dict(allocations)
    assert_chip_conservation(state)
