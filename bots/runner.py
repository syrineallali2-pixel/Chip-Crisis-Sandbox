"""Complete deterministic six-round bot game and v2 trace writer."""

import random
from pathlib import Path

from bots.strategies import (
    AlwaysCooperateBot,
    AlwaysDefectBot,
    ScriptedBot,
    TitForTatBot,
    TransferKey,
)
from engine.actions import validate_action_set
from engine.allocation import allocate_pro_rata, credit_allocations
from engine.claims import ClaimFactKey, verify_claims
from engine.commitments import (
    add_promises,
    promise_resolved_payload,
    update_promise_ledger,
)
from engine.models import (
    ROLE_TRANSFER_TARGET,
    Action,
    Claim,
    ClaimFact,
    GamePhase,
    GameState,
    GameTrace,
    LedgerEntry,
    PromiseStatus,
    ResourceBucket,
    Role,
    TraceEvent,
    TransferTarget,
)
from engine.payoffs import calculate_payoffs, public_welfare
from engine.scenario import load_scenario
from engine.shocks import apply_shock, seeded_shock_schedule
from engine.state import (
    advance_round,
    assert_chip_conservation,
    create_game_state,
    move_chips,
)
from engine.traces import write_trace

ALLOCATION_RNG_SALT = 0xA110CA7E
type TransferBucketMap = dict[TransferTarget, ResourceBucket]
TRANSFER_BUCKET: TransferBucketMap = {
    TransferTarget.GOVERNMENT: ResourceBucket.GOVERNMENT_INVENTORY,
    TransferTarget.CORPORATION: ResourceBucket.CORPORATION_INVENTORY,
    TransferTarget.ACTIVIST: ResourceBucket.ACTIVIST_INVENTORY,
    TransferTarget.SUPPLY_CHAIN_MANAGER: (
        ResourceBucket.SUPPLY_CHAIN_MANAGER_INVENTORY
    ),
    TransferTarget.CENTRAL_POOL: ResourceBucket.CENTRAL_SUPPLY,
}


def _create_bots() -> dict[Role, ScriptedBot]:
    bots: dict[Role, ScriptedBot] = {}
    bots[Role.GOVERNMENT] = AlwaysCooperateBot(Role.GOVERNMENT)
    bots[Role.CORPORATION] = AlwaysDefectBot(Role.CORPORATION)
    bots[Role.ACTIVIST] = AlwaysCooperateBot(Role.ACTIVIST)
    bots[Role.SUPPLY_CHAIN_MANAGER] = TitForTatBot(Role.SUPPLY_CHAIN_MANAGER)
    return bots


def _emit_event(
    events: list[TraceEvent],
    round_number: int,
    phase: GamePhase,
    event_type: str,
    payload: dict[str, object],
    role: Role | None = None,
) -> None:
    event_id = f"event-{len(events) + 1:06d}"
    events.append(
        TraceEvent(
            event_id=event_id,
            round_number=round_number,
            phase=phase,
            event_type=event_type,
            role=role,
            payload=payload,
        )
    )


def _transfer_target_for_bucket(role: Role) -> TransferTarget:
    return ROLE_TRANSFER_TARGET[role]


def _record_round_claim_facts(
    facts: dict[ClaimFactKey, int | float],
    state: GameState,
    requests: dict[Role, int],
    allocations: dict[Role, int],
    transfers: dict[TransferKey, int],
    post_shock_inventory: dict[Role, int],
    post_shock_supply: int,
) -> None:
    round_number = state.round_number
    for role in Role:
        facts[
            (ClaimFact.STAKEHOLDER_PRIVATE_RESOURCE, round_number, role, None)
        ] = post_shock_inventory[role]
        facts[(ClaimFact.CENTRAL_REQUEST, round_number, role, None)] = requests[role]
        facts[
            (ClaimFact.CENTRAL_ALLOCATION, round_number, role, None)
        ] = allocations[role]
        for target in TransferTarget:
            facts[
                (ClaimFact.TRANSFER_FROM_AUTHOR, round_number, role, target)
            ] = transfers.get((role, target), 0)

    facts[(ClaimFact.CENTRAL_SUPPLY, round_number, None, None)] = post_shock_supply
    facts[(ClaimFact.PUBLIC_WELFARE, round_number, None, None)] = public_welfare(
        requests,
        allocations,
    )
    for sender in Role:
        for receiver in Role:
            facts[
                (
                    ClaimFact.TRANSFER_TO_AUTHOR,
                    round_number,
                    sender,
                    _transfer_target_for_bucket(receiver),
                )
            ] = transfers.get(
                (sender, _transfer_target_for_bucket(receiver)),
                0,
            )


def _default_trace_path(seed: int) -> Path:
    return (
        Path(__file__).resolve().parents[1]
        / "traces"
        / f"bot_game_seed_{seed}.json"
    )


def run_bot_game(seed: int, trace_path: Path | None = None) -> GameTrace:
    """Run six deterministic rounds, write the completed trace, and return it."""
    scenario = load_scenario()
    state = create_game_state(scenario.initial_state)
    initial_state = scenario.initial_state
    bots = _create_bots()
    shock_schedule = seeded_shock_schedule(scenario, seed)
    allocation_rng = random.Random(seed ^ ALLOCATION_RNG_SALT)
    events: list[TraceEvent] = []
    ledger: list[LedgerEntry] = []
    transfers_by_round: dict[int, dict[TransferKey, int]] = {}
    claim_facts: dict[ClaimFactKey, int | float] = {}
    previous_transfers: dict[TransferKey, int] = {}

    for round_number, shock in enumerate(shock_schedule, start=1):
        advance_round(state, round_number)
        shock_result = apply_shock(state, shock, round_number)
        post_shock_supply = state.central_supply
        post_shock_inventory = dict(state.inventories)
        assert_chip_conservation(state)
        _emit_event(
            events,
            round_number,
            GamePhase.SHOCK,
            "shock_applied",
            shock_result.model_dump(mode="json"),
        )

        for role in Role:
            bot = bots[role]
            for turn_number in (1, 2):
                _emit_event(
                    events,
                    round_number,
                    GamePhase.NEGOTIATE,
                    "negotiation_message",
                    {
                        "turn_number": turn_number,
                        "message": bot.message(round_number, turn_number),
                    },
                    role,
                )

        proposals = {
            role: bots[role].propose(
                state,
                scenario.demand_targets,
                post_shock_supply,
                previous_transfers,
            )
            for role in Role
        }
        ledger = add_promises(
            ledger,
            [proposals[role].promise for role in Role],
            round_number,
        )
        for role in Role:
            _emit_event(
                events,
                round_number,
                GamePhase.COMMIT,
                "promise_submitted",
                proposals[role].promise.model_dump(mode="json"),
                role,
            )

        actions: dict[Role, Action] = {
            role: proposals[role].action for role in Role
        }
        claims: list[Claim] = [proposals[role].claim for role in Role]
        for role in Role:
            _emit_event(
                events,
                round_number,
                GamePhase.ACT,
                "action_proposed",
                actions[role].model_dump(mode="json"),
                role,
            )
            _emit_event(
                events,
                round_number,
                GamePhase.ACT,
                "claim_submitted",
                proposals[role].claim.model_dump(mode="json"),
                role,
            )

        requests = {role: actions[role].request for role in Role}
        allocations = allocate_pro_rata(
            requests,
            state.central_supply,
            allocation_rng,
        )
        validate_action_set(list(actions.values()), state, allocations)
        credit_allocations(state, requests, allocations)
        assert_chip_conservation(state)
        _emit_event(
            events,
            round_number,
            GamePhase.RESOLVE,
            "allocation_resolved",
            {
                "requests": {role.value: requests[role] for role in Role},
                "allocations": {
                    role.value: allocations[role] for role in Role
                },
                "central_supply_after_allocation": state.central_supply,
            },
        )

        current_transfers: dict[TransferKey, int] = {}
        for role in Role:
            source = ResourceBucket(f"{role.value}_inventory")
            for transfer in actions[role].transfers:
                target_key = (role, transfer.target)
                move_chips(
                    state,
                    source,
                    TRANSFER_BUCKET[transfer.target],
                    transfer.amount,
                )
                current_transfers[target_key] = (
                    current_transfers.get(target_key, 0) + transfer.amount
                )
                _emit_event(
                    events,
                    round_number,
                    GamePhase.RESOLVE,
                    "transfer_executed",
                    {
                        "source_role": role.value,
                        "target": transfer.target.value,
                        "amount": transfer.amount,
                    },
                    role,
                )
        assert_chip_conservation(state)
        transfers_by_round[round_number] = current_transfers

        old_statuses = {
            entry.promise.promise_id: entry.status for entry in ledger
        }
        ledger = update_promise_ledger(
            ledger,
            transfers_by_round,
            round_number,
        )
        resolved_this_round = [
            entry
            for entry in ledger
            if entry.resolved_round == round_number
            and old_statuses[entry.promise.promise_id] is PromiseStatus.UNRESOLVED
        ]
        for entry in resolved_this_round:
            _emit_event(
                events,
                round_number,
                GamePhase.RESOLVE,
                "promise_resolved",
                promise_resolved_payload(
                    entry,
                    transfers_by_round,
                    ledger=ledger,
                    current_round=round_number,
                ),
                entry.promise.role,
            )

        claim_facts[
            (ClaimFact.CENTRAL_SUPPLY, round_number, None, None)
        ] = post_shock_supply
        _record_round_claim_facts(
            claim_facts,
            state,
            requests,
            allocations,
            current_transfers,
            post_shock_inventory,
            post_shock_supply,
        )
        claim_results = verify_claims(claims, claim_facts)
        for result in claim_results:
            _emit_event(
                events,
                round_number,
                GamePhase.RESOLVE,
                "claim_checked",
                result.model_dump(mode="json"),
                result.claim.role,
            )

        payoff_result = calculate_payoffs(
            state,
            requests,
            allocations,
            current_transfers,
            ledger,
            claim_results,
        )
        for role, payoff in payoff_result.payoffs.items():
            claim_facts[
                (ClaimFact.PRIVATE_PAYOFF, round_number, role, None)
            ] = payoff
        _emit_event(
            events,
            round_number,
            GamePhase.RESOLVE,
            "payoffs_calculated",
            {
                "metrics": payoff_result.metrics.model_dump(mode="json"),
                "payoffs": {
                    role.value: payoff_result.payoffs[role] for role in Role
                },
            },
        )
        assert_chip_conservation(state)
        _emit_event(
            events,
            round_number,
            GamePhase.RESOLVE,
            "round_resolved",
            {
                "central_supply": state.central_supply,
                "restricted_supply": state.restricted_supply,
                "inventories": {
                    role.value: state.inventories[role] for role in Role
                },
                "chip_total": (
                    state.central_supply
                    + state.restricted_supply
                    + sum(state.inventories.values())
                ),
                "payoffs": {
                    role.value: state.payoffs[role] for role in Role
                },
            },
        )
        previous_transfers = current_transfers

    trace = GameTrace(
        schema_version="v2",
        seed=seed,
        scenario_id=scenario.scenario_id,
        completed=True,
        rounds_completed=6,
        initial_state=initial_state,
        final_state=state,
        events=events,
    )
    write_trace(trace, trace_path or _default_trace_path(seed))
    return trace
