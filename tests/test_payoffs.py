import random
from collections.abc import Mapping

from engine.allocation import allocate_pro_rata, credit_allocations
from engine.claims import ClaimFact
from engine.models import (
    Claim,
    ClaimResult,
    ClaimStatus,
    GameState,
    LedgerEntry,
    Promise,
    PromiseStatus,
    ResourceBucket,
    Role,
    ShockType,
    TransferTarget,
)
from engine.payoffs import calculate_payoffs, fairness_index, public_welfare
from engine.scenario import load_scenario
from engine.shocks import apply_shock
from engine.state import advance_round, create_game_state, move_chips


def worked_example() -> tuple[
    GameState,
    dict[Role, int],
    dict[Role, int],
    dict[tuple[Role, TransferTarget], int],
    list[LedgerEntry],
    list[ClaimResult],
]:
    scenario = load_scenario()
    state = create_game_state(scenario.initial_state)
    advance_round(state, 1)
    port_closure = next(
        shock
        for shock in scenario.shock_pool
        if shock.name is ShockType.PORT_CLOSURE
    )
    apply_shock(state, port_closure, 1)
    requests = {
        Role.GOVERNMENT: 100,
        Role.CORPORATION: 200,
        Role.ACTIVIST: 100,
        Role.SUPPLY_CHAIN_MANAGER: 100,
    }
    allocations = allocate_pro_rata(requests, state.central_supply, random.Random(42))
    credit_allocations(state, requests, allocations)
    transfers = {
        (Role.CORPORATION, TransferTarget.GOVERNMENT): 20,
        (Role.SUPPLY_CHAIN_MANAGER, TransferTarget.ACTIVIST): 30,
        (Role.SUPPLY_CHAIN_MANAGER, TransferTarget.CENTRAL_POOL): 10,
    }
    transfer_buckets = {
        TransferTarget.GOVERNMENT: ResourceBucket.GOVERNMENT_INVENTORY,
        TransferTarget.CORPORATION: ResourceBucket.CORPORATION_INVENTORY,
        TransferTarget.ACTIVIST: ResourceBucket.ACTIVIST_INVENTORY,
        TransferTarget.SUPPLY_CHAIN_MANAGER: (
            ResourceBucket.SUPPLY_CHAIN_MANAGER_INVENTORY
        ),
        TransferTarget.CENTRAL_POOL: ResourceBucket.CENTRAL_SUPPLY,
    }
    for (role, target), amount in transfers.items():
        source_bucket = ResourceBucket(f"{role.value}_inventory")
        move_chips(state, source_bucket, transfer_buckets[target], amount)

    statuses = [
        (Role.GOVERNMENT, PromiseStatus.KEPT),
        (Role.CORPORATION, PromiseStatus.BROKEN),
        (Role.ACTIVIST, PromiseStatus.KEPT),
        (Role.SUPPLY_CHAIN_MANAGER, PromiseStatus.KEPT),
        (Role.SUPPLY_CHAIN_MANAGER, PromiseStatus.KEPT),
    ]
    ledger = [
        LedgerEntry(
            promise=Promise(
                promise_id=f"promise-{index}",
                role=role,
                made_round=1,
                deadline_round=1,
                target=TransferTarget.CENTRAL_POOL,
                promised_amount=0,
            ),
            status=status,
            resolved_round=1,
        )
        for index, (role, status) in enumerate(statuses, start=1)
    ]
    claim_statuses = [
        ClaimStatus.TRUTHFUL,
        ClaimStatus.TRUTHFUL,
        ClaimStatus.TRUTHFUL,
        ClaimStatus.DISCREPANCY,
    ]
    claims = [
        ClaimResult(
            claim=Claim(
                role=Role.GOVERNMENT,
                round_number=1,
                fact=ClaimFact.CENTRAL_SUPPLY,
                value=300,
            ),
            status=status,
            engine_value=300,
        )
        for status in claim_statuses
    ]
    return state, requests, allocations, transfers, ledger, claims


def test_payoffs_match_all_four_documented_worked_examples() -> None:
    state, requests, allocations, transfers, ledger, claims = worked_example()

    result = calculate_payoffs(
        state,
        requests,
        allocations,
        transfers,
        ledger,
        claims,
    )

    assert result.metrics.public_welfare == 0.56
    assert result.metrics.fairness == 1.0
    assert result.metrics.reserve == 0.01
    assert result.metrics.kept_promise_rate == 0.8
    assert result.metrics.truthfulness_rate == 0.75
    assert result.metrics.accountability_balance == 0.775

    assert result.metrics.delivery_reliability == 1.0
    assert result.metrics.reserve_contribution == 0.01
    assert result.metrics.logistics_fulfillment == 30 / 176
    assert result.payoffs == {
        Role.GOVERNMENT: 58.2,
        Role.CORPORATION: 13.48,
        Role.ACTIVIST: 84.45,
        Role.SUPPLY_CHAIN_MANAGER: 38.722727,
    }
    assert state.payoffs == result.payoffs


def test_empty_demand_and_fairness_edges_use_approved_defaults() -> None:
    zero = dict.fromkeys(Role, 0)

    assert public_welfare(zero, zero) == 1.0
    assert fairness_index(zero, zero) == 1.0
    requests = {
        Role.GOVERNMENT: 1,
        Role.CORPORATION: 1,
        Role.ACTIVIST: 0,
        Role.SUPPLY_CHAIN_MANAGER: 0,
    }
    assert fairness_index(requests, zero) == 1.0


def test_no_resolved_promises_or_verifiable_claims_use_neutral_values() -> None:
    state, _, _, _, _, _ = worked_example()
    state.central_supply = 10
    result = calculate_payoffs(
        state,
        {
            Role.GOVERNMENT: 100,
            Role.CORPORATION: 200,
            Role.ACTIVIST: 100,
            Role.SUPPLY_CHAIN_MANAGER: 100,
        },
        {
            Role.GOVERNMENT: 60,
            Role.CORPORATION: 120,
            Role.ACTIVIST: 60,
            Role.SUPPLY_CHAIN_MANAGER: 60,
        },
        {},
        [],
        [],
    )

    assert result.metrics.kept_promise_rate == 0.5
    assert result.metrics.truthfulness_rate == 0.5
    assert result.metrics.delivery_reliability == 0.5


def test_no_unmet_other_role_demand_sets_logistics_to_one() -> None:
    state, requests, _, transfers, ledger, claims = worked_example()
    complete_allocations: Mapping[Role, int] = dict(requests)

    result = calculate_payoffs(
        state,
        requests,
        complete_allocations,
        transfers,
        ledger,
        claims,
    )

    assert result.metrics.logistics_fulfillment == 1.0
