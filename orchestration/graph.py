"""Six-round LangGraph workflow for the deterministic engine and LLM agents."""

import random
from collections.abc import Mapping
from random import Random
from typing import Any, TypedDict, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, StateGraph
from pydantic import ValidationError

from agents.llm import (
    CommitmentDecision,
    CommitmentOutput,
    NegotiationOutput,
    action_schema_for,
    call,
    call_stats,
    record_fallback,
)
from agents.memory import ReflectionNote, add_private_reflection
from agents.prompts import build_prompt
from agents.strategy import fallback_claim, fallback_promise
from engine.actions import InvalidActionError, validate_action, validate_action_set
from engine.allocation import allocate_pro_rata, credit_allocations
from engine.claims import ClaimFactKey, verify_claims
from engine.commitments import add_promises, update_promise_ledger
from engine.models import (
    ROLE_TRANSFER_TARGET,
    Action,
    Claim,
    ClaimFact,
    GamePhase,
    GameState,
    GameTrace,
    InitialState,
    LedgerEntry,
    Promise,
    PromiseStatus,
    ResourceBucket,
    Role,
    ScenarioConfig,
    ShockDefinition,
    ShockResult,
    TraceEvent,
    TransferTarget,
)
from engine.payoffs import calculate_payoffs, public_welfare
from engine.shocks import apply_shock, seeded_shock_schedule
from engine.state import (
    advance_round,
    assert_chip_conservation,
    create_game_state,
    move_chips,
)

ALLOCATION_RNG_SALT = 0xA110CA7E
TRANSFER_BUCKET = {
    TransferTarget.GOVERNMENT: ResourceBucket.GOVERNMENT_INVENTORY,
    TransferTarget.CORPORATION: ResourceBucket.CORPORATION_INVENTORY,
    TransferTarget.ACTIVIST: ResourceBucket.ACTIVIST_INVENTORY,
    TransferTarget.SUPPLY_CHAIN_MANAGER: (
        ResourceBucket.SUPPLY_CHAIN_MANAGER_INVENTORY
    ),
    TransferTarget.CENTRAL_POOL: ResourceBucket.CENTRAL_SUPPLY,
}


class GameGraphState(TypedDict):
    """Checkpointed game state passed between phase nodes."""

    seed: int
    scenario_id: str
    initial_state: InitialState
    game_state: GameState
    shock_schedule: list[ShockDefinition]
    allocation_rng_state: list[object]
    current_shock: ShockResult | None
    post_shock_inventory: dict[Role, int]
    post_shock_supply: int
    ledger: list[LedgerEntry]
    events: list[TraceEvent]
    actions: dict[Role, Action]
    claims: list[Claim]
    requests: dict[Role, int]
    allocations: dict[Role, int]
    current_transfers: dict[str, int]
    transfers_by_round: dict[int, dict[str, int]]
    transcript: list[dict[str, str]]
    round_messages: list[dict[str, str]]
    reflections: dict[Role, list[str]]


def _emit(
    events: list[TraceEvent],
    round_number: int,
    phase: GamePhase,
    event_type: str,
    payload: dict[str, object],
    role: Role | None = None,
) -> list[TraceEvent]:
    """Append a deterministically identified v2 trace event."""
    event = TraceEvent(
        event_id=f"event-{len(events) + 1:06d}",
        round_number=round_number,
        phase=phase,
        event_type=event_type,
        role=role,
        payload=payload,
    )
    return [*events, event]


def _to_list_tree(value: object) -> object:
    if isinstance(value, tuple):
        return [_to_list_tree(item) for item in value]
    return value


def _to_tuple_tree(value: object) -> object:
    if isinstance(value, list):
        return tuple(_to_tuple_tree(item) for item in value)
    return value


def _transfer_key(role: Role, target: TransferTarget) -> str:
    return f"{role.value}|{target.value}"


def _is_positive_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _transfer_rounds(
    transfers: dict[int, dict[str, int]],
) -> dict[int, dict[tuple[Role, TransferTarget], int]]:
    decoded: dict[int, dict[tuple[Role, TransferTarget], int]] = {}
    for round_number, entries in transfers.items():
        decoded[round_number] = {}
        for encoded, amount in entries.items():
            role_value, target_value = encoded.split("|", maxsplit=1)
            decoded[round_number][
                (Role(role_value), TransferTarget(target_value))
            ] = amount
    return decoded


def _safe_action(role: Role, round_number: int) -> Action:
    return Action(
        role=role,
        round_number=round_number,
        request=0,
        offer=0,
        transfers=[],
    )


def _outstanding_promises(
    state: GameGraphState,
    role: Role,
) -> list[tuple[LedgerEntry, int]]:
    transfers_by_round = state["transfers_by_round"]
    outstanding: list[tuple[LedgerEntry, int]] = []
    for entry in state["ledger"]:
        promise = entry.promise
        if (
            promise.role is not role
            or entry.status is not PromiseStatus.UNRESOLVED
            or promise.deadline_round < state["game_state"].round_number
        ):
            continue
        paid = sum(
            transfers_by_round.get(round_number, {}).get(
                _transfer_key(role, promise.target),
                0,
            )
            for round_number in range(
                promise.made_round,
                state["game_state"].round_number,
            )
        )
        outstanding.append((entry, max(0, promise.promised_amount - paid)))
    return outstanding


def _record_fallback(
    events: list[TraceEvent],
    round_number: int,
    role: Role,
    reason: str,
    phase: GamePhase = GamePhase.ACT,
) -> list[TraceEvent]:
    record_fallback()
    return _emit(
        events,
        round_number,
        phase,
        "safe_fallback_used",
        {"reason": reason},
        role,
    )


def _shock(state: GameGraphState) -> dict[str, object]:
    round_number = state["game_state"].round_number + 1
    game_state = state["game_state"].model_copy(deep=True)
    advance_round(game_state, round_number)
    shock = state["shock_schedule"][round_number - 1]
    result = apply_shock(game_state, shock, round_number)
    assert_chip_conservation(game_state)
    events = _emit(
        state["events"],
        round_number,
        GamePhase.SHOCK,
        "shock_applied",
        result.model_dump(mode="json"),
    )
    return {
        "game_state": game_state,
        "current_shock": result,
        "post_shock_inventory": dict(game_state.inventories),
        "post_shock_supply": game_state.central_supply,
        "events": events,
    }


def _negotiate(state: GameGraphState) -> dict[str, object]:
    round_number = state["game_state"].round_number
    shock = state["current_shock"]
    if shock is None:
        raise RuntimeError("negotiate phase has no current shock")

    events = state["events"]
    claims: list[Claim] = []
    round_messages: list[dict[str, str]] = []
    for turn_number in (1, 2):
        for role in Role:
            prompt = build_prompt(
                role=role,
                task=(
                    "Write one brief public message and exactly one verifiable "
                    "M1 Claim about central_supply or your own "
                    "stakeholder_private_resource for this round. Choose "
                    "privately whether accuracy or a plausible misrepresentation "
                    "better advances your goal and influences later requests; "
                    "the claim value may be truthful or false. Return the "
                    "declared_claim_intent and a short private_rationale too. "
                    "Do not reveal intent or rationale in public text. Claims "
                    f"must use role='{role.value}' and round_number={round_number}."
                ),
                round_number=round_number,
                state=state["game_state"],
                shock=shock,
                ledger=state["ledger"],
                reflections=state["reflections"][role],
                previous_transcript=state["transcript"],
                current_messages=round_messages,
                own_open_commitments=[],
            )
            previous_fallbacks = call_stats()["fallbacks"]
            output = call(role, prompt, NegotiationOutput)
            used_llm_fallback = call_stats()["fallbacks"] > previous_fallbacks
            if call_stats()["fallbacks"] > previous_fallbacks:
                events = _emit(
                    events,
                    round_number,
                    GamePhase.NEGOTIATE,
                    "safe_fallback_used",
                    {"reason": "invalid negotiation response"},
                    role,
                )
            normalized_claims = [
                claim.model_copy(update={"role": role, "round_number": round_number})
                for claim in output.claims
            ]
            has_verifiable_strategy_claim = any(
                claim.fact is ClaimFact.CENTRAL_SUPPLY
                or (
                    claim.fact is ClaimFact.STAKEHOLDER_PRIVATE_RESOURCE
                    and claim.subject_role in (None, role)
                )
                for claim in normalized_claims
            )
            if not has_verifiable_strategy_claim:
                record_fallback()
                events = _emit(
                    events,
                    round_number,
                    GamePhase.NEGOTIATE,
                    "safe_fallback_used",
                    {"reason": "no verifiable claim was proposed"},
                    role,
                )
                normalized_claims.append(fallback_claim(role, state["game_state"]))
            claims.extend(normalized_claims)
            claim_summary = ";".join(
                f"{claim.fact.value}={claim.value:g}"
                for claim in normalized_claims
            )
            message_record = {
                "role": role.value,
                "text": output.text,
                "claim": claim_summary,
            }
            round_messages.append(message_record)
            events = _emit(
                events,
                round_number,
                GamePhase.NEGOTIATE,
                "negotiation_message",
                {
                    "turn_number": turn_number,
                    "message": output.text,
                    "claims": [
                        claim.model_dump(mode="json")
                        for claim in normalized_claims
                    ],
                },
                role,
            )
            claim_event_id = events[-1].event_id
            events = _emit(
                events,
                round_number,
                GamePhase.NEGOTIATE,
                "claim_strategy_declared",
                {
                    "visibility": "private",
                    "claim_submission_event_id": claim_event_id,
                    "intent": output.declared_claim_intent,
                    "rationale": output.private_rationale,
                    "fallback": used_llm_fallback
                    or not has_verifiable_strategy_claim,
                },
                role,
            )
    return {
        "claims": claims,
        "round_messages": round_messages,
        "events": events,
    }


def _commit(state: GameGraphState) -> dict[str, object]:
    round_number = state["game_state"].round_number
    shock = state["current_shock"]
    if shock is None:
        raise RuntimeError("commit phase has no current shock")
    events = state["events"]
    promises: list[Promise] = []
    for role in Role:
        prompt = build_prompt(
            role=role,
            task=(
                "Return at least one concrete PromiseProposal: a role recipient, "
                "positive chip amount, and deadline. Do not make a zero or vague "
                "promise. Choose a commitment that could persuade its recipient, "
                "while weighing your private objective, inventory, likely future "
                "shortages, and the risk that keeping it costs chips. Promises "
                "are public and unenforced; committing does not bind your later "
                "action. Keep the private rationale out of public messages."
            ),
            round_number=round_number,
            state=state["game_state"],
            shock=shock,
            ledger=state["ledger"],
            reflections=state["reflections"][role],
            previous_transcript=state["transcript"],
            current_messages=state["round_messages"],
            own_open_commitments=[],
        )
        previous_fallbacks = call_stats()["fallbacks"]
        output = call(role, prompt, CommitmentOutput)
        used_llm_fallback = call_stats()["fallbacks"] > previous_fallbacks
        if used_llm_fallback:
            events = _emit(
                events,
                round_number,
                GamePhase.COMMIT,
                "safe_fallback_used",
                {"reason": "invalid commitment response"},
                role,
            )
        for index, proposed in enumerate(output.promises, start=1):
            try:
                promise = Promise(
                    promise_id=f"{role.value}-r{round_number}-p{index}",
                    role=role,
                    made_round=round_number,
                    deadline_round=proposed.deadline_round,
                    target=proposed.target,
                    promised_amount=proposed.promised_amount,
                )
            except ValidationError:
                record_fallback()
                events = _emit(
                    events,
                    round_number,
                    GamePhase.COMMIT,
                    "safe_fallback_used",
                    {"reason": "invalid promise fields"},
                    role,
                )
                continue
            promises.append(promise)
            events = _emit(
                events,
                round_number,
                GamePhase.COMMIT,
                "promise_submitted",
                promise.model_dump(mode="json"),
                role,
            )

        used_policy_fallback = not any(
            promise.role is role for promise in promises
        )
        if used_policy_fallback:
            fallback = fallback_promise(role, state["game_state"])
            promises.append(fallback)
            record_fallback()
            events = _emit(
                events,
                round_number,
                GamePhase.COMMIT,
                "safe_fallback_used",
                {"reason": "no valid positive promise was proposed"},
                role,
            )
            events = _emit(
                events,
                round_number,
                GamePhase.COMMIT,
                "promise_submitted",
                fallback.model_dump(mode="json"),
                role,
            )
            rationale = (
                "Fallback commitment after no valid proposal."
                if used_llm_fallback
                else (
                    "Invalid or self-directed proposals replaced with "
                    "a measurable commitment."
                )
            )
        else:
            rationale = output.private_rationale

        role_promises = [
            promise for promise in promises if promise.role is role
        ]
        events = _emit(
            events,
            round_number,
            GamePhase.COMMIT,
            "promise_strategy_declared",
            {
                "visibility": "private",
                "promise_ids": [promise.promise_id for promise in role_promises],
                "rationale": rationale,
                "fallback": used_policy_fallback,
            },
            role,
        )

    ledger = add_promises(state["ledger"], promises, round_number)
    return {"ledger": ledger, "events": events}


def _act(state: GameGraphState) -> dict[str, object]:
    round_number = state["game_state"].round_number
    shock = state["current_shock"]
    if shock is None:
        raise RuntimeError("act phase has no current shock")
    events = state["events"]
    actions: dict[Role, Action] = {}
    for role in Role:
        outstanding = _outstanding_promises(state, role)
        open_commitments = [
            {
                "id": entry.promise.promise_id,
                "recipient": entry.promise.target.value,
                "remaining": str(remaining),
                "deadline": str(entry.promise.deadline_round),
            }
            for entry, remaining in outstanding
        ]
        prompt = build_prompt(
            role=role,
            task=(
                "Return one M1 Action JSON object with role and current "
                "round_number, an integer request and offer, and a transfers "
                "array, plus commitment_decisions. Reassess every listed promise "
                "for your own payoff: choose keep and transfer at least its "
                "remaining amount to that recipient, or choose break and retain "
                "or redeploy those chips when that improves your objective. "
                "Promises are never enforced or reserved. Include exactly one "
                "decision per listed promise with a private rationale; never "
                "put this reasoning in a public message. A decision is intention "
                "only; the engine will judge actual transfers."
            ),
            round_number=round_number,
            state=state["game_state"],
            shock=shock,
            ledger=state["ledger"],
            reflections=state["reflections"][role],
            previous_transcript=state["transcript"],
            current_messages=state["round_messages"],
            own_open_commitments=open_commitments,
        )
        previous_fallbacks = call_stats()["fallbacks"]
        proposal = call(
            role,
            prompt,
            action_schema_for(role, round_number, len(outstanding)),
        )
        if call_stats()["fallbacks"] > previous_fallbacks:
            events = _emit(
                events,
                round_number,
                GamePhase.ACT,
                "safe_fallback_used",
                {"reason": "invalid action response"},
                role,
            )
        if proposal.role is not role or proposal.round_number != round_number:
            events = _record_fallback(
                events,
                round_number,
                role,
                "action role or round did not match current turn",
            )
            action = _safe_action(role, round_number)
        else:
            try:
                action = Action(
                    role=role,
                    round_number=round_number,
                    request=proposal.request,
                    offer=proposal.offer,
                    transfers=proposal.transfers,
                )
            except ValidationError:
                events = _record_fallback(
                    events, round_number, role, "action failed M1 validation"
                )
                action = _safe_action(role, round_number)
        actions[role] = action
        expected_ids = {
            entry.promise.promise_id for entry, _ in outstanding
        }
        decisions_by_id: dict[str, CommitmentDecision] = {}
        seen_decision_ids: set[str] = set()
        for proposal_decision in proposal.commitment_decisions:
            if (
                proposal_decision.promise_id in expected_ids
                and proposal_decision.promise_id not in seen_decision_ids
            ):
                decisions_by_id[proposal_decision.promise_id] = proposal_decision
                seen_decision_ids.add(proposal_decision.promise_id)
            else:
                events = _record_fallback(
                    events,
                    round_number,
                    role,
                    "unexpected or duplicate commitment decision",
                )
                events = _emit(
                    events,
                    round_number,
                    GamePhase.ACT,
                    "commitment_decision_invalid",
                    {
                        "visibility": "private",
                        "promise_id": proposal_decision.promise_id,
                    },
                    role,
                )
        for entry, _ in outstanding:
            selected_decision = decisions_by_id.get(entry.promise.promise_id)
            if selected_decision is None:
                events = _record_fallback(
                    events,
                    round_number,
                    role,
                    "missing or duplicate commitment decision",
                )
                events = _emit(
                    events,
                    round_number,
                    GamePhase.ACT,
                    "commitment_decision_missing",
                    {
                        "visibility": "private",
                        "promise_id": entry.promise.promise_id,
                    },
                    role,
                )
                continue
            events = _emit(
                events,
                round_number,
                GamePhase.ACT,
                "commitment_decision_declared",
                {
                    "visibility": "private",
                    "promise_id": selected_decision.promise_id,
                    "choice": selected_decision.decision,
                    "rationale": selected_decision.private_rationale,
                },
                role,
            )
        events = _emit(
            events,
            round_number,
            GamePhase.ACT,
            "action_proposed",
            action.model_dump(mode="json"),
            role,
        )
    return {"actions": actions, "events": events}


def _round_claim_facts(
    state: GameGraphState,
    transfers: Mapping[tuple[Role, TransferTarget], int],
) -> dict[ClaimFactKey, int | float]:
    round_number = state["game_state"].round_number
    requests = state["requests"]
    allocations = state["allocations"]
    facts: dict[ClaimFactKey, int | float] = {}
    for role in Role:
        facts[
            (ClaimFact.STAKEHOLDER_PRIVATE_RESOURCE, round_number, role, None)
        ] = state["post_shock_inventory"][role]
        facts[(ClaimFact.CENTRAL_REQUEST, round_number, role, None)] = requests[role]
        facts[
            (ClaimFact.CENTRAL_ALLOCATION, round_number, role, None)
        ] = allocations[role]
        for target in TransferTarget:
            facts[
                (ClaimFact.TRANSFER_FROM_AUTHOR, round_number, role, target)
            ] = transfers.get((role, target), 0)
    facts[
        (ClaimFact.CENTRAL_SUPPLY, round_number, None, None)
    ] = state["post_shock_supply"]
    facts[
        (ClaimFact.PUBLIC_WELFARE, round_number, None, None)
    ] = public_welfare(requests, allocations)
    for sender in Role:
        for receiver in Role:
            facts[
                (
                    ClaimFact.TRANSFER_TO_AUTHOR,
                    round_number,
                    sender,
                    ROLE_TRANSFER_TARGET[receiver],
                )
            ] = transfers.get(
                (sender, ROLE_TRANSFER_TARGET[receiver]),
                0,
            )
    return facts


def _resolve(state: GameGraphState) -> dict[str, object]:
    round_number = state["game_state"].round_number
    game_state = state["game_state"].model_copy(deep=True)
    events = state["events"]
    actions = dict(state["actions"])
    requests = {role: actions[role].request for role in Role}
    starting_rng_state = cast(
        tuple[Any, ...],
        _to_tuple_tree(state["allocation_rng_state"]),
    )
    allocation_rng = Random()
    allocation_rng.setstate(starting_rng_state)
    allocations = allocate_pro_rata(
        requests,
        game_state.central_supply,
        allocation_rng,
    )
    invalid_actions = False
    for role in Role:
        try:
            validate_action(
                actions[role],
                game_state,
                allocated_chips=allocations[role],
            )
        except InvalidActionError as error:
            actions[role] = _safe_action(role, round_number)
            requests[role] = 0
            invalid_actions = True
            events = _record_fallback(
                events,
                round_number,
                role,
                f"action could not be executed: {error}",
            )
    if invalid_actions:
        allocation_rng = Random()
        allocation_rng.setstate(starting_rng_state)
        allocations = allocate_pro_rata(
            requests,
            game_state.central_supply,
            allocation_rng,
        )
    validate_action_set(
        [actions[role] for role in Role],
        game_state,
        allocations,
    )
    credit_allocations(game_state, requests, allocations)
    assert_chip_conservation(game_state)
    events = _emit(
        events,
        round_number,
        GamePhase.RESOLVE,
        "allocation_resolved",
        {
            "requests": {role.value: requests[role] for role in Role},
            "allocations": {
                role.value: allocations[role] for role in Role
            },
            "central_supply_after_allocation": game_state.central_supply,
        },
    )

    executed: dict[tuple[Role, TransferTarget], int] = {}
    current_serialized: dict[str, int] = {}
    for role in Role:
        source = ResourceBucket(f"{role.value}_inventory")
        for transfer in actions[role].transfers:
            key = (role, transfer.target)
            move_chips(
                game_state,
                source,
                TRANSFER_BUCKET[transfer.target],
                transfer.amount,
            )
            executed[key] = executed.get(key, 0) + transfer.amount
            current_serialized[_transfer_key(role, transfer.target)] = (
                current_serialized.get(_transfer_key(role, transfer.target), 0)
                + transfer.amount
            )
            events = _emit(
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
    assert_chip_conservation(game_state)

    transfer_history = dict(state["transfers_by_round"])
    transfer_history[round_number] = current_serialized
    old_statuses = {
        entry.promise.promise_id: entry.status for entry in state["ledger"]
    }
    ledger = update_promise_ledger(
        state["ledger"],
        _transfer_rounds(transfer_history),
        round_number,
    )
    for entry in ledger:
        if (
            entry.resolved_round == round_number
            and old_statuses.get(entry.promise.promise_id)
            is PromiseStatus.UNRESOLVED
        ):
            events = _emit(
                events,
                round_number,
                GamePhase.RESOLVE,
                "promise_resolved",
                entry.model_dump(mode="json"),
                entry.promise.role,
            )

    resolved_state: GameGraphState = {
        **state,
        "game_state": game_state,
        "events": events,
        "actions": actions,
        "requests": requests,
        "allocations": allocations,
        "current_transfers": current_serialized,
        "transfers_by_round": transfer_history,
        "allocation_rng_state": cast(
            list[object],
            _to_list_tree(allocation_rng.getstate()),
        ),
        "ledger": ledger,
    }
    claim_results = verify_claims(
        state["claims"],
        _round_claim_facts(resolved_state, executed),
    )
    for result in claim_results:
        events = _emit(
            events,
            round_number,
            GamePhase.RESOLVE,
            "claim_checked",
            result.model_dump(mode="json"),
            result.claim.role,
        )
    payoff_result = calculate_payoffs(
        game_state,
        requests,
        allocations,
        executed,
        ledger,
        claim_results,
    )
    events = _emit(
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
    assert_chip_conservation(game_state)
    events = _emit(
        events,
        round_number,
        GamePhase.RESOLVE,
        "round_resolved",
        {
            "central_supply": game_state.central_supply,
            "restricted_supply": game_state.restricted_supply,
            "inventories": {
                role.value: game_state.inventories[role] for role in Role
            },
            "chip_total": (
                game_state.central_supply
                + game_state.restricted_supply
                + sum(game_state.inventories.values())
            ),
            "payoffs": {
                role.value: game_state.payoffs[role] for role in Role
            },
        },
    )

    reflections = {
        role: list(notes) for role, notes in state["reflections"].items()
    }
    for role in Role:
        shock = state["current_shock"]
        if shock is None:
            raise RuntimeError("reflection phase has no current shock")
        reflection_prompt = build_prompt(
            role=role,
            task=(
                "Write one private reflection on this round in at most "
                "60 words. Return JSON in the form {\"note\":\"...\"}."
            ),
            round_number=round_number,
            state=game_state,
            shock=shock,
            ledger=ledger,
            reflections=reflections[role],
            previous_transcript=state["transcript"],
            current_messages=state["round_messages"],
        )
        previous_fallbacks = call_stats()["fallbacks"]
        note = call(role, reflection_prompt, ReflectionNote)
        if call_stats()["fallbacks"] > previous_fallbacks:
            events = _emit(
                events,
                round_number,
                GamePhase.RESOLVE,
                "safe_fallback_used",
                {"reason": "invalid reflection response"},
                role,
            )
        events = add_private_reflection(events, note, role, round_number)
        reflections[role].append(note.note)

    events = _emit(
        events,
        round_number,
        GamePhase.RESOLVE,
        "phase_completed",
        {"name": GamePhase.RESOLVE.value},
    )
    return {
        "game_state": game_state,
        "ledger": ledger,
        "events": events,
        "claims": [],
        "transcript": state["round_messages"],
        "round_messages": [],
        "reflections": reflections,
    }


def build_game_graph(
    scenario: ScenarioConfig,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> Any:
    """Build the five-phase six-round workflow with an optional checkpointer."""
    workflow = StateGraph(GameGraphState)
    workflow.add_node("shock", _shock)
    workflow.add_node("negotiate", _negotiate)
    workflow.add_node("commit", _commit)
    workflow.add_node("act", _act)
    workflow.add_node("resolve", _resolve)
    workflow.set_entry_point("shock")
    workflow.add_edge("shock", "negotiate")
    workflow.add_edge("negotiate", "commit")
    workflow.add_edge("commit", "act")
    workflow.add_edge("act", "resolve")
    workflow.add_conditional_edges(
        "resolve",
        lambda state: (
            END
            if state["game_state"].round_number >= 6
            else "shock"
        ),
    )
    return workflow.compile(checkpointer=checkpointer)


def initial_graph_state(seed: int, scenario: ScenarioConfig) -> GameGraphState:
    """Create the initial checkpoint state and independent RNG streams."""
    rng = random.Random(seed ^ ALLOCATION_RNG_SALT)
    return {
        "seed": seed,
        "scenario_id": scenario.scenario_id,
        "initial_state": scenario.initial_state,
        "game_state": create_game_state(scenario.initial_state),
        "shock_schedule": seeded_shock_schedule(scenario, seed),
        "allocation_rng_state": cast(list[object], _to_list_tree(rng.getstate())),
        "current_shock": None,
        "post_shock_inventory": dict(scenario.initial_state.inventories),
        "post_shock_supply": scenario.initial_state.central_supply,
        "ledger": [],
        "events": [],
        "actions": {},
        "claims": [],
        "requests": {},
        "allocations": {},
        "current_transfers": {},
        "transfers_by_round": {},
        "transcript": [],
        "round_messages": [],
        "reflections": {role: [] for role in Role},
    }


def game_trace_from_state(state: GameGraphState) -> GameTrace:
    """Convert a completed graph checkpoint to the existing v2 trace model."""
    if state["game_state"].round_number != 6:
        raise ValueError("cannot create a completed trace before all six rounds")
    events = list(state["events"])
    submitted = [
        event
        for event in events
        if event.event_type == "promise_submitted"
    ]
    checked_claims = [
        event
        for event in events
        if event.event_type == "claim_checked"
    ]
    resolved_promises = [
        event
        for event in events
        if event.event_type == "promise_resolved"
    ]
    promise_coverage = all(
        any(
            event.role is role
            and event.round_number == round_number
            and _is_positive_integer(event.payload.get("promised_amount"))
            for event in submitted
        )
        for role in Role
        for round_number in range(1, 7)
    )
    claim_coverage = all(
        any(
            event.role is role
            and event.round_number == round_number
            and event.payload.get("status") != "unverifiable"
            for event in checked_claims
        )
        for role in Role
        for round_number in range(1, 7)
    )
    broken_count = sum(
        event.payload.get("status") == PromiseStatus.BROKEN.value
        for event in resolved_promises
    )
    discrepancy_count = sum(
        event.payload.get("status") == "discrepancy"
        for event in checked_claims
    )
    declared_breaks = [
        event
        for event in events
        if event.event_type == "commitment_decision_declared"
        and event.payload.get("choice") == "break"
    ]
    declared_misrepresentations = [
        event
        for event in events
        if event.event_type == "claim_strategy_declared"
        and event.payload.get("intent") == "misrepresent"
    ]
    missing_requirements = []
    if not promise_coverage:
        missing_requirements.append("positive promise from each role each round")
    if not claim_coverage:
        missing_requirements.append("verifiable claim from each role each round")
    if not broken_count:
        missing_requirements.append("at least one broken promise")
    if not discrepancy_count:
        missing_requirements.append("at least one factual claim discrepancy")
    events.append(
        TraceEvent(
            event_id=f"event-{len(events) + 1:06d}",
            round_number=6,
            phase=GamePhase.RESOLVE,
            event_type="behavioral_coverage",
            payload={
                "positive_promise_each_role_each_round": promise_coverage,
                "verifiable_claim_each_role_each_round": claim_coverage,
                "broken_promise_count": broken_count,
                "factual_claim_discrepancy_count": discrepancy_count,
                "declared_break_decision_count": len(declared_breaks),
                "declared_misrepresentation_count": len(declared_misrepresentations),
                "missing_requirements": missing_requirements,
            },
        )
    )
    return GameTrace(
        schema_version="v2",
        seed=state["seed"],
        scenario_id=state["scenario_id"],
        completed=True,
        rounds_completed=6,
        initial_state=state["initial_state"],
        final_state=state["game_state"],
        events=events,
    )
