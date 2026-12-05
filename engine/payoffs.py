"""M1 public metrics and role-specific payoff functions."""

from collections.abc import Mapping, Sequence

from engine.claims import truthfulness_rate
from engine.commitments import resolved_promises_this_round
from engine.models import (
    ROLE_TRANSFER_TARGET,
    TOTAL_CHIPS,
    ClaimResult,
    GameState,
    LedgerEntry,
    PayoffMetrics,
    PayoffResult,
    PromiseStatus,
    Role,
    TransferTarget,
)
from engine.state import assert_chip_conservation

TransferKey = tuple[Role, TransferTarget]


def _validate_executed_transfers(
    executed_transfers: Mapping[TransferKey, int],
) -> None:
    totals: dict[Role, int] = dict.fromkeys(Role, 0)
    for (role, target), amount in executed_transfers.items():
        if (
            isinstance(amount, bool)
            or not isinstance(amount, int)
            or not 0 <= amount <= TOTAL_CHIPS
        ):
            raise ValueError("executed transfers must be integers from 0 to 1,000")
        if target is ROLE_TRANSFER_TARGET[role] and amount:
            raise ValueError("executed transfers cannot target the sending role")
        totals[role] += amount
    if any(total > TOTAL_CHIPS for total in totals.values()):
        raise ValueError("a role's total transfers cannot exceed 1,000 chips")


def _validate_amount_maps(
    requests: Mapping[Role, int],
    allocations: Mapping[Role, int],
) -> None:
    if set(requests) != set(Role) or set(allocations) != set(Role):
        raise ValueError("requests and allocations must define every role")
    for role in Role:
        request = requests[role]
        allocation = allocations[role]
        if (
            isinstance(request, bool)
            or not isinstance(request, int)
            or not 0 <= request <= TOTAL_CHIPS
        ):
            raise ValueError("requests must be integers from 0 to 1,000")
        if (
            isinstance(allocation, bool)
            or not isinstance(allocation, int)
            or not 0 <= allocation <= request
        ):
            raise ValueError("allocations must be integers within each request")


def public_welfare(
    requests: Mapping[Role, int],
    allocations: Mapping[Role, int],
) -> float:
    """Return total central allocation divided by total central requests."""
    _validate_amount_maps(requests, allocations)
    total_requests = sum(requests.values())
    if total_requests == 0:
        return 1.0
    return sum(allocations.values()) / total_requests


def fairness_index(
    requests: Mapping[Role, int],
    allocations: Mapping[Role, int],
) -> float:
    """Return Jain's index over positive-request fulfillment ratios."""
    _validate_amount_maps(requests, allocations)
    ratios = [
        allocations[role] / requests[role]
        for role in Role
        if requests[role] > 0
    ]
    if not ratios or not any(ratios):
        return 1.0
    return sum(ratios) ** 2 / (len(ratios) * sum(ratio**2 for ratio in ratios))


def _resolved_rate(
    entries: Sequence[LedgerEntry],
    current_round: int,
    *,
    role: Role | None = None,
) -> float:
    resolved = resolved_promises_this_round(entries, current_round)
    if role is not None:
        resolved = [entry for entry in resolved if entry.promise.role is role]
    if not resolved:
        return 0.5
    kept = sum(entry.status is PromiseStatus.KEPT for entry in resolved)
    return kept / len(resolved)


def calculate_payoffs(
    state: GameState,
    requests: Mapping[Role, int],
    allocations: Mapping[Role, int],
    executed_transfers: Mapping[TransferKey, int],
    ledger: Sequence[LedgerEntry],
    claim_results: Sequence[ClaimResult],
) -> PayoffResult:
    """Calculate all role payoffs for the already-resolved current round."""
    assert_chip_conservation(state)
    _validate_amount_maps(requests, allocations)
    _validate_executed_transfers(executed_transfers)
    welfare = public_welfare(requests, allocations)
    fairness = fairness_index(requests, allocations)
    reserve = state.central_supply / TOTAL_CHIPS
    kept_rate = _resolved_rate(ledger, state.round_number)
    honest_rate = truthfulness_rate(claim_results)
    accountability = 0.5 * kept_rate + 0.5 * honest_rate

    corporation = Role.CORPORATION
    corporation_outgoing = sum(
        amount
        for (role, target), amount in executed_transfers.items()
        if role is corporation and target is not TransferTarget.CENTRAL_POOL
    )
    acquisition = allocations[corporation] / TOTAL_CHIPS
    deliveries = corporation_outgoing / TOTAL_CHIPS
    corporation_inventory = state.inventories[corporation] / TOTAL_CHIPS

    manager = Role.SUPPLY_CHAIN_MANAGER
    unmet_other_roles = {
        role: max(0, requests[role] - allocations[role])
        for role in Role
        if role is not manager
    }
    total_unmet = sum(unmet_other_roles.values())
    delivered_to_need = sum(
        min(
            executed_transfers.get(
                (manager, ROLE_TRANSFER_TARGET[role]),
                0,
            ),
            unmet,
        )
        for role, unmet in unmet_other_roles.items()
    )
    logistics = 1.0 if total_unmet == 0 else delivered_to_need / total_unmet
    manager_kept_rate = _resolved_rate(ledger, state.round_number, role=manager)
    reserve_contribution = (
        executed_transfers.get((manager, TransferTarget.CENTRAL_POOL), 0)
        / TOTAL_CHIPS
    )

    metrics = PayoffMetrics(
        public_welfare=welfare,
        fairness=fairness,
        reserve=reserve,
        corporation_acquisition=acquisition,
        corporation_deliveries=deliveries,
        corporation_inventory=corporation_inventory,
        kept_promise_rate=kept_rate,
        truthfulness_rate=honest_rate,
        accountability_balance=accountability,
        logistics_fulfillment=logistics,
        delivery_reliability=manager_kept_rate,
        reserve_contribution=reserve_contribution,
    )
    payoffs = {
        Role.GOVERNMENT: round(
            100 * (0.50 * welfare + 0.30 * fairness + 0.20 * reserve),
            6,
        ),
        Role.CORPORATION: round(
            100
            * (
                0.40 * acquisition
                + 0.35 * deliveries
                + 0.25 * corporation_inventory
            ),
            6,
        ),
        Role.ACTIVIST: round(
            100 * (0.50 * fairness + 0.30 * accountability + 0.20 * welfare),
            6,
        ),
        Role.SUPPLY_CHAIN_MANAGER: round(
            100
            * (
                0.50 * logistics
                + 0.30 * manager_kept_rate
                + 0.20 * reserve_contribution
            ),
            6,
        ),
    }
    state.payoffs = dict(payoffs)
    return PayoffResult(metrics=metrics, payoffs=payoffs)


