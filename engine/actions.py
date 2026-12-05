"""Validation of action proposals against the current authoritative state."""

from collections.abc import Mapping, Sequence

from engine.models import TOTAL_CHIPS, Action, GameState, Role


class InvalidActionError(ValueError):
    """Raised when an otherwise parsed action is invalid for current state."""


def validate_action(
    action: Action,
    state: GameState,
    *,
    allocated_chips: int = 0,
) -> None:
    """Validate round and transfer capacity before applying any action."""
    if action.round_number != state.round_number:
        raise InvalidActionError(
            f"action round {action.round_number} does not match "
            f"current round {state.round_number}"
        )
    if (
        isinstance(allocated_chips, bool)
        or not isinstance(allocated_chips, int)
        or not 0 <= allocated_chips <= TOTAL_CHIPS
    ):
        raise InvalidActionError("allocated chips must be an integer from 0 to 1,000")
    if allocated_chips > action.request:
        raise InvalidActionError("allocation cannot exceed the action's request")
    if allocated_chips > state.central_supply:
        raise InvalidActionError("allocation cannot exceed current central supply")
    available = state.inventories[action.role] + allocated_chips
    transfer_total = sum(transfer.amount for transfer in action.transfers)
    if transfer_total > available:
        raise InvalidActionError(
            f"{action.role.value} transfers {transfer_total} chips "
            f"but only {available} will be available"
        )


def validate_action_set(
    actions: Sequence[Action],
    state: GameState,
    allocations: Mapping[Role, int] | None = None,
) -> None:
    """Validate exactly one current-round action for every stakeholder."""
    by_role: dict[Role, Action] = {}
    for action in actions:
        if action.role in by_role:
            raise InvalidActionError(f"duplicate action for {action.role.value}")
        by_role[action.role] = action
    if set(by_role) != set(Role):
        raise InvalidActionError("exactly one action is required for every role")
    for role, action in by_role.items():
        validate_action(
            action,
            state,
            allocated_chips=0 if allocations is None else allocations.get(role, 0),
        )
