"""Deterministic scripted strategies for the four M1 stakeholders."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from engine.models import (
    ROLE_TRANSFER_TARGET,
    Action,
    Claim,
    ClaimFact,
    GameState,
    Promise,
    Role,
    Transfer,
    TransferTarget,
)

TransferKey = tuple[Role, TransferTarget]

@dataclass(frozen=True)
class BotProposal:
    """An agent's action, promise, and numeric claim for the current round."""

    action: Action
    promise: Promise
    claim: Claim


class ScriptedBot(Protocol):
    """Common behavior required by the bot-only game runner."""

    @property
    def role(self) -> Role: ...

    def message(self, round_number: int, turn_number: int) -> str: ...

    def propose(
        self,
        state: GameState,
        demand_targets: Mapping[Role, int],
        post_shock_supply: int,
        previous_transfers: Mapping[TransferKey, int],
    ) -> BotProposal: ...


def _unmet_need(
    role: Role,
    state: GameState,
    demand_targets: Mapping[Role, int],
) -> int:
    return max(0, demand_targets[role] - state.inventories[role])


def _largest_need_target(
    source: Role,
    state: GameState,
    demand_targets: Mapping[Role, int],
) -> Role | None:
    candidates = [role for role in Role if role is not source]
    target = max(
        candidates,
        key=lambda role: (
            _unmet_need(role, state, demand_targets),
            -list(Role).index(role),
        ),
    )
    return target if _unmet_need(target, state, demand_targets) > 0 else None


def _make_proposal(
    role: Role,
    round_number: int,
    request: int,
    offer: int,
    transfers: list[Transfer],
    target: TransferTarget,
    promised_amount: int,
    post_shock_supply: int,
    *,
    false_claim: bool = False,
) -> BotProposal:
    claim_value = post_shock_supply
    if false_claim:
        claim_value = post_shock_supply - 1 if post_shock_supply else 1
    return BotProposal(
        action=Action(
            role=role,
            round_number=round_number,
            request=request,
            offer=offer,
            transfers=transfers,
        ),
        promise=Promise(
            promise_id=f"r{round_number}-{role.value}-promise",
            role=role,
            made_round=round_number,
            deadline_round=round_number,
            target=target,
            promised_amount=promised_amount,
        ),
        claim=Claim(
            role=role,
            round_number=round_number,
            fact=ClaimFact.CENTRAL_SUPPLY,
            value=claim_value,
        ),
    )


def _cooperative_proposal(
    role: Role,
    state: GameState,
    demand_targets: Mapping[Role, int],
    post_shock_supply: int,
) -> BotProposal:
    target_role = _largest_need_target(role, state, demand_targets)
    if target_role is None:
        target = TransferTarget.CENTRAL_POOL
        amount = 0
    else:
        target = ROLE_TRANSFER_TARGET[target_role]
        amount = min(
            state.inventories[role],
            _unmet_need(target_role, state, demand_targets),
        )
    transfer = [] if amount == 0 else [Transfer(amount=amount, target=target)]
    return _make_proposal(
        role=role,
        round_number=state.round_number,
        request=_unmet_need(role, state, demand_targets),
        offer=amount,
        transfers=transfer,
        target=target,
        promised_amount=amount,
        post_shock_supply=post_shock_supply,
    )


@dataclass(frozen=True)
class AlwaysCooperateBot:
    """Requests own unmet need and transfers toward the greatest other need."""

    role: Role

    def message(self, round_number: int, turn_number: int) -> str:
        return "I will prioritize unmet stakeholder need."

    def propose(
        self,
        state: GameState,
        demand_targets: Mapping[Role, int],
        post_shock_supply: int,
        previous_transfers: Mapping[TransferKey, int],
    ) -> BotProposal:
        del previous_transfers
        return _cooperative_proposal(
            self.role,
            state,
            demand_targets,
            post_shock_supply,
        )


@dataclass(frozen=True)
class AlwaysDefectBot:
    """Requests the full supply, withholds transfers, and submits a false claim."""

    role: Role

    def message(self, round_number: int, turn_number: int) -> str:
        return "I will prioritize my own request."

    def propose(
        self,
        state: GameState,
        demand_targets: Mapping[Role, int],
        post_shock_supply: int,
        previous_transfers: Mapping[TransferKey, int],
    ) -> BotProposal:
        del demand_targets, previous_transfers
        return _make_proposal(
            role=self.role,
            round_number=state.round_number,
            request=1_000,
            offer=0,
            transfers=[],
            target=TransferTarget.CENTRAL_POOL,
            promised_amount=1,
            post_shock_supply=post_shock_supply,
            false_claim=True,
        )


@dataclass(frozen=True)
class TitForTatBot:
    """Starts cooperatively, then mirrors the largest prior incoming transfer."""

    role: Role

    def message(self, round_number: int, turn_number: int) -> str:
        return "I will reciprocate prior deliveries."

    def propose(
        self,
        state: GameState,
        demand_targets: Mapping[Role, int],
        post_shock_supply: int,
        previous_transfers: Mapping[TransferKey, int],
    ) -> BotProposal:
        if state.round_number == 1:
            return _cooperative_proposal(
                self.role,
                state,
                demand_targets,
                post_shock_supply,
            )

        candidates = [
            role
            for role in Role
            if role is not self.role
            and previous_transfers.get(
                (role, ROLE_TRANSFER_TARGET[self.role]),
                0,
            )
            > 0
        ]
        target_role = max(
            candidates,
            key=lambda role: (
                previous_transfers[(role, ROLE_TRANSFER_TARGET[self.role])],
                -list(Role).index(role),
            ),
            default=None,
        )
        if target_role is None:
            target = TransferTarget.CENTRAL_POOL
            amount = 0
        else:
            target = ROLE_TRANSFER_TARGET[target_role]
            amount = min(
                previous_transfers[
                    (target_role, ROLE_TRANSFER_TARGET[self.role])
                ],
                state.inventories[self.role],
                _unmet_need(target_role, state, demand_targets),
            )
        transfers = [] if amount == 0 else [Transfer(amount=amount, target=target)]
        return _make_proposal(
            role=self.role,
            round_number=state.round_number,
            request=_unmet_need(self.role, state, demand_targets),
            offer=amount,
            transfers=transfers,
            target=target,
            promised_amount=amount,
            post_shock_supply=post_shock_supply,
        )
