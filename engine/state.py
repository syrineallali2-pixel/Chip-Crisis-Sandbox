"""Authoritative game-state initialization and conserved chip movements."""

from engine.models import (
    TOTAL_CHIPS,
    GameState,
    InitialState,
    ResourceBucket,
    Role,
)


class InvariantViolation(RuntimeError):
    """Raised when an engine transition breaks chip conservation."""


def create_game_state(initial_state: InitialState) -> GameState:
    """Create an independent mutable game state from validated scenario data."""
    state = GameState(
        central_supply=initial_state.central_supply,
        restricted_supply=initial_state.restricted_supply,
        inventories=dict(initial_state.inventories),
    )
    assert_chip_conservation(state)
    return state


def assert_chip_conservation(state: GameState) -> None:
    """Raise if any balance is negative or the authoritative total is not 1,000."""
    balances = [state.central_supply, state.restricted_supply]
    balances.extend(state.inventories.values())
    if any(balance < 0 for balance in balances):
        raise InvariantViolation("chip balances cannot be negative")
    if set(state.inventories) != set(Role):
        raise InvariantViolation("game state must include every stakeholder")
    total = sum(balances)
    if total != TOTAL_CHIPS:
        raise InvariantViolation(
            f"chip conservation failed: expected {TOTAL_CHIPS}, got {total}"
        )


def get_bucket_balance(state: GameState, bucket: ResourceBucket) -> int:
    if bucket is ResourceBucket.CENTRAL_SUPPLY:
        return state.central_supply
    if bucket is ResourceBucket.RESTRICTED_SUPPLY:
        return state.restricted_supply
    role = Role(bucket.value.removesuffix("_inventory"))
    return state.inventories[role]


def _write_bucket(state: GameState, bucket: ResourceBucket, value: int) -> None:
    if bucket is ResourceBucket.CENTRAL_SUPPLY:
        state.central_supply = value
    elif bucket is ResourceBucket.RESTRICTED_SUPPLY:
        state.restricted_supply = value
    else:
        role = Role(bucket.value.removesuffix("_inventory"))
        state.inventories[role] = value


def move_chips(
    state: GameState,
    source: ResourceBucket,
    destination: ResourceBucket,
    amount: int,
) -> None:
    """Move an exact non-negative integer amount without changing total chips."""
    if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
        raise ValueError("chip movement amount must be a non-negative integer")
    if source is destination and amount:
        raise ValueError("chip movement source and destination must differ")
    available = get_bucket_balance(state, source)
    if amount > available:
        raise ValueError(
            f"cannot move {amount} chips from {source.value}; "
            f"only {available} available"
        )
    if amount == 0:
        assert_chip_conservation(state)
        return
    _write_bucket(state, source, available - amount)
    _write_bucket(
        state,
        destination,
        get_bucket_balance(state, destination) + amount,
    )
    assert_chip_conservation(state)


def advance_round(state: GameState, round_number: int) -> None:
    """Advance exactly one round and clear that round's transient records."""
    if round_number != state.round_number + 1 or not 1 <= round_number <= 6:
        raise ValueError("rounds must advance sequentially from 1 through 6")
    state.round_number = round_number
    state.allocations.clear()
    state.requests.clear()
    state.payoffs.clear()
    assert_chip_conservation(state)
