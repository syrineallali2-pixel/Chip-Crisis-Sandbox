import pytest
from pydantic import ValidationError

from engine.actions import InvalidActionError, validate_action, validate_action_set
from engine.models import (
    Action,
    GameState,
    InitialState,
    Role,
    Transfer,
    TransferTarget,
)
from engine.state import advance_round, create_game_state


@pytest.fixture
def round_one_state() -> GameState:
    state = create_game_state(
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
    advance_round(state, 1)
    return state


def make_action(
    role: Role,
    *,
    request: int = 0,
    transfers: list[Transfer] | None = None,
) -> Action:
    return Action(
        role=role,
        round_number=1,
        request=request,
        offer=0,
        transfers=[] if transfers is None else transfers,
    )


def test_rejects_negative_amounts_bad_target_and_self_transfer() -> None:
    with pytest.raises(ValidationError):
        make_action(Role.GOVERNMENT, request=-1)
    with pytest.raises(ValidationError):
        Transfer(amount=-1, target=TransferTarget.CENTRAL_POOL)
    with pytest.raises(ValidationError):
        Transfer(amount=1, target=100)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        make_action(
            Role.GOVERNMENT,
            transfers=[
                Transfer(amount=1, target=TransferTarget.GOVERNMENT)
            ],
        )


def test_rejects_aggregate_transfer_above_available_post_allocation(
    round_one_state: GameState,
) -> None:
    action = make_action(
        Role.GOVERNMENT,
        request=1,
        transfers=[
            Transfer(amount=60, target=TransferTarget.CORPORATION),
            Transfer(amount=61, target=TransferTarget.CENTRAL_POOL),
        ],
    )

    with pytest.raises(InvalidActionError, match="only 120"):
        validate_action(action, round_one_state)
    validate_action(action, round_one_state, allocated_chips=1)


def test_action_set_requires_all_roles_and_current_round(
    round_one_state: GameState,
) -> None:
    actions = [make_action(role) for role in Role]
    validate_action_set(actions, round_one_state)

    with pytest.raises(InvalidActionError, match="every role"):
        validate_action_set(actions[:3], round_one_state)

    wrong_round = Action(
        role=Role.GOVERNMENT,
        round_number=2,
        request=0,
        offer=0,
        transfers=[],
    )
    with pytest.raises(InvalidActionError, match="does not match"):
        validate_action(wrong_round, round_one_state)
