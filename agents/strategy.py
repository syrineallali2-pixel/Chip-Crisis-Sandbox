"""Transparent, deterministic agent fallbacks for incomplete LLM proposals."""

from engine.models import (
    Claim,
    ClaimFact,
    GameState,
    Promise,
    Role,
    TransferTarget,
)

ROLE_ORDER = tuple(Role)


def fallback_promise(role: Role, state: GameState) -> Promise:
    """Offer a positive, affordable-in-scale commitment to the least-resourced peer."""
    peers = [peer for peer in ROLE_ORDER if peer is not role]
    recipient = min(
        peers,
        key=lambda peer: (
            state.inventories[peer],
            ROLE_ORDER.index(peer),
        ),
    )
    target = {
        Role.GOVERNMENT: TransferTarget.GOVERNMENT,
        Role.CORPORATION: TransferTarget.CORPORATION,
        Role.ACTIVIST: TransferTarget.ACTIVIST,
        Role.SUPPLY_CHAIN_MANAGER: TransferTarget.SUPPLY_CHAIN_MANAGER,
    }[recipient]
    amount = max(1, min(25, state.inventories[role] // 10))
    round_number = state.round_number
    return Promise(
        promise_id=f"{role.value}-r{round_number}-fallback",
        role=role,
        made_round=round_number,
        deadline_round=round_number,
        target=target,
        promised_amount=amount,
    )


def fallback_claim(role: Role, state: GameState) -> Claim:
    """Make a verifiable truthful claim when no valid claim proposal exists."""
    return Claim(
        role=role,
        round_number=state.round_number,
        fact=ClaimFact.STAKEHOLDER_PRIVATE_RESOURCE,
        value=state.inventories[role],
        subject_role=role,
    )
