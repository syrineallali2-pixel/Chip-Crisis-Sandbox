import json
from typing import cast

import pytest
from pydantic import ValidationError

from agents.llm import (
    ActionProposal,
    CommitmentOutput,
    NegotiationOutput,
    PromiseProposal,
    action_schema_for,
)
from agents.prompts import build_prompt
from agents.strategy import fallback_claim, fallback_promise
from engine.commitments import update_promise_ledger
from engine.models import (
    ROLE_TRANSFER_TARGET,
    Claim,
    ClaimFact,
    GamePhase,
    GameState,
    LedgerEntry,
    Promise,
    ResourceBucket,
    Role,
    ShockResult,
    ShockType,
    TraceEvent,
    TransferTarget,
)
from engine.scenario import load_scenario
from engine.state import create_game_state
from orchestration.graph import (
    GameGraphState,
    _act,
    _commit,
    _negotiate,
    _outstanding_promises,
    _resolve,
    _shock,
    game_trace_from_state,
    initial_graph_state,
)


def test_fallback_commitment_is_positive_recipient_specific_and_traceable() -> None:
    state = create_game_state(load_scenario().initial_state)
    state.round_number = 3
    promises = [fallback_promise(role, state) for role in Role]

    assert all(promise.promised_amount > 0 for promise in promises)
    assert all(promise.deadline_round == 3 for promise in promises)
    assert all(
        promise.target is not ROLE_TRANSFER_TARGET[promise.role]
        for promise in promises
    )
    assert len({promise.promise_id for promise in promises}) == len(Role)


def test_fallback_claim_is_true_and_verifiable_from_round_snapshot() -> None:
    state = create_game_state(load_scenario().initial_state)
    state.round_number = 1
    claim = fallback_claim(Role.CORPORATION, state)

    assert claim.role is Role.CORPORATION
    assert claim.subject_role is Role.CORPORATION
    assert claim.value == state.inventories[Role.CORPORATION]


def test_negotiation_trace_keeps_exact_public_agent_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import orchestration.graph as graph_module

    state = initial_graph_state(42, load_scenario())
    state = cast(GameGraphState, {**state, **_shock(state)})
    exact_message = (
        "As an activist, my private resources currently stand at 60 units, "
        "and I am closely monitoring the central supply and fairness of "
        "distribution across all stakeholders."
    )
    prompts: list[str] = []

    def fake_negotiation_call(role, prompt, _schema):
        prompts.append(prompt)
        return NegotiationOutput(
            text=exact_message,
            claims=[
                Claim(
                    role=role,
                    round_number=1,
                    fact=ClaimFact.CENTRAL_SUPPLY,
                    value=400,
                )
            ],
            declared_claim_intent="truthful",
            private_rationale="private rationale remains separate",
        )

    monkeypatch.setattr(
        graph_module,
        "call",
        fake_negotiation_call,
    )

    result = _negotiate(state)
    events = cast(list[TraceEvent], result["events"])
    messages = [
        event
        for event in events
        if event.event_type == "negotiation_message"
    ]

    assert len(messages) == 8
    assert all(event.payload["message"] == exact_message for event in messages)
    assert all(event.payload["turn_number"] in {1, 2} for event in messages)
    assert all("private rationale" not in str(event.payload) for event in messages)
    assert len(prompts) == 8
    assert (
        "respond directly to at least one specific earlier speaker"
        in prompts[4].lower()
    )
    assert exact_message in prompts[4]


def test_agent_response_schemas_allow_no_claim_without_public_assertion() -> None:
    output = NegotiationOutput.model_validate_json(
        '{"text":"Let us coordinate fairly.","claims":[], '
        '"declared_claim_intent":"truthful",'
        '"private_rationale":"No stated fact to claim."}'
    )
    assert output.claims == []
    with pytest.raises(ValidationError):
        CommitmentOutput.model_validate_json(
            '{"promises":[],"private_rationale":"I considered the tradeoff."}'
        )
    with pytest.raises(ValidationError):
        PromiseProposal.model_validate_json(
            '{"target":"Government","promised_amount":0,"deadline_round":1}'
        )

    schema = action_schema_for(Role.ACTIVIST, 2, minimum_decisions=1)
    with pytest.raises(ValidationError):
        schema.model_validate_json(
            '{"role":"activist","round_number":2,"request":0,"offer":0,'
            '"transfers":[],"commitment_decisions":[]}'
        )


def test_prompt_shares_claims_but_not_private_strategy_or_peer_inventory() -> None:
    state = create_game_state(load_scenario().initial_state)
    shock = ShockResult(
        name=ShockType.PORT_CLOSURE,
        round_number=1,
        source=ResourceBucket.CENTRAL_SUPPLY,
        destination=ResourceBucket.RESTRICTED_SUPPLY,
        configured_amount=120,
        actual_amount=120,
    )
    prompt = build_prompt(
        role=Role.GOVERNMENT,
        task="Choose a claim strategy.",
        round_number=1,
        state=state,
        shock=shock,
        ledger=[],
        reflections=["private note"],
        previous_transcript=[],
        current_messages=[
            {
                "role": "corporation",
                "text": "We are short.",
                "claim": "stakeholder_private_resource=100",
            }
        ],
    )

    assert "stakeholder_private_resource=100" in prompt
    assert "private note" in prompt
    assert '"private_inventory":120' in prompt
    assert '"private_inventory":240' not in prompt
    assert "private_rationale" not in prompt
    assert "no direct honesty or promise-keeping term" in prompt


def test_role_prompts_explain_actual_strategy_incentives() -> None:
    scenario = load_scenario()
    state = create_game_state(scenario.initial_state)
    shock = ShockResult(
        name=ShockType.PORT_CLOSURE,
        round_number=1,
        source=ResourceBucket.CENTRAL_SUPPLY,
        destination=ResourceBucket.RESTRICTED_SUPPLY,
        configured_amount=120,
        actual_amount=120,
    )

    def role_prompt(role: Role) -> str:
        return build_prompt(
            role=role,
            task="Select a factual claim strategically.",
            round_number=1,
            state=state,
            shock=shock,
            ledger=[],
            reflections=[],
            previous_transcript=[],
            current_messages=[],
        )

    government = role_prompt(Role.GOVERNMENT)
    corporation = role_prompt(Role.CORPORATION)
    activist = role_prompt(Role.ACTIVIST)
    manager = role_prompt(Role.SUPPLY_CHAIN_MANAGER)

    assert "no direct honesty or promise-keeping term" in government
    assert "no direct honesty or promise-keeping term" in corporation
    assert "overall kept-promise rate and truthfulness rate" in activist
    assert "your own resolved kept-promise rate" in manager
    assert "There is no hidden trust score" in government


def test_outstanding_commitments_assign_prior_transfers_only_once() -> None:
    scenario = load_scenario()
    state = initial_graph_state(seed=42, scenario=scenario)
    state["game_state"].round_number = 2
    first = Promise(
        promise_id="g-first",
        role=Role.GOVERNMENT,
        made_round=1,
        deadline_round=2,
        target=TransferTarget.CORPORATION,
        promised_amount=50,
    )
    second = first.model_copy(update={"promise_id": "g-second"})
    state["ledger"] = update_promise_ledger(
        [
        LedgerEntry(promise=first),
        LedgerEntry(promise=second),
        ],
        {1: {(Role.GOVERNMENT, TransferTarget.CORPORATION): 50}},
        current_round=1,
    )
    state["transfers_by_round"] = {
        1: {"government|Corporation": 50}
    }

    outstanding = _outstanding_promises(state, Role.GOVERNMENT)

    assert [entry.promise.promise_id for entry, _ in outstanding] == ["g-second"]
    assert [remaining for _, remaining in outstanding] == [50]


def test_trace_reports_missing_behavior_without_fabricating_events() -> None:
    scenario = load_scenario()
    state = initial_graph_state(seed=42, scenario=scenario)
    state["game_state"] = GameState(
        central_supply=400,
        restricted_supply=0,
        inventories=dict(scenario.initial_state.inventories),
        round_number=6,
    )
    events = []
    for round_number in range(1, 7):
        for role in Role:
            promise = Promise(
                promise_id=f"{role.value}-r{round_number}-p1",
                role=role,
                made_round=round_number,
                deadline_round=round_number,
                target=next(
                    target
                    for target in TransferTarget
                    if target is not ROLE_TRANSFER_TARGET[role]
                ),
                promised_amount=10,
            )
            events.append(
                TraceEvent(
                    event_id=f"promise-{role.value}-{round_number}",
                    round_number=round_number,
                    phase=GamePhase.COMMIT,
                    event_type="promise_submitted",
                    role=role,
                    payload=promise.model_dump(mode="json"),
                )
            )
            events.append(
                TraceEvent(
                    event_id=f"claim-{role.value}-{round_number}",
                    round_number=round_number,
                    phase=GamePhase.RESOLVE,
                    event_type="claim_checked",
                    role=role,
                    payload={"status": "truthful"},
                )
            )

    state["events"] = events
    trace = game_trace_from_state(state)
    coverage = trace.events[-1]

    assert coverage.event_type == "behavioral_coverage"
    assert coverage.payload["missing_requirements"] == [
        "at least one broken promise",
        "at least one factual claim discrepancy",
    ]
    assert not any(
        event.event_type == "promise_resolved"
        or (
            event.event_type == "claim_checked"
            and event.payload["status"] == "discrepancy"
        )
        for event in trace.events
    )


def test_trace_behavior_metrics_count_verdicts_and_declared_intents() -> None:
    state = initial_graph_state(seed=42, scenario=load_scenario())
    state["game_state"] = GameState(
        central_supply=400,
        restricted_supply=0,
        inventories=dict(load_scenario().initial_state.inventories),
        round_number=6,
    )
    state["events"] = [
        TraceEvent(
            event_id="resolved-1",
            round_number=1,
            phase=GamePhase.RESOLVE,
            event_type="promise_resolved",
            role=Role.GOVERNMENT,
            payload={
                "status": "broken",
                "resolution_reason": "deliberate_breach",
            },
        ),
        TraceEvent(
            event_id="claim-1",
            round_number=1,
            phase=GamePhase.RESOLVE,
            event_type="claim_checked",
            role=Role.GOVERNMENT,
            payload={
                "status": "discrepancy",
                "false_claim_intent": "intentional",
            },
        ),
        TraceEvent(
            event_id="claim-2",
            round_number=1,
            phase=GamePhase.RESOLVE,
            event_type="claim_checked",
            role=Role.CORPORATION,
            payload={
                "status": "discrepancy",
                "false_claim_intent": "accidental",
            },
        ),
        TraceEvent(
            event_id="decision-1",
            round_number=1,
            phase=GamePhase.ACT,
            event_type="commitment_decision_declared",
            role=Role.GOVERNMENT,
            payload={"choice": "break"},
        ),
        TraceEvent(
            event_id="intent-1",
            round_number=1,
            phase=GamePhase.NEGOTIATE,
            event_type="claim_strategy_declared",
            role=Role.GOVERNMENT,
            payload={"intent": "misrepresent"},
        ),
    ]

    coverage = game_trace_from_state(state).events[-1].payload

    assert coverage["broken_promise_count"] == 1
    assert coverage["deliberate_breach_count"] == 1
    assert coverage["unfulfilled_by_deadline_count"] == 0
    assert coverage["factual_claim_discrepancy_count"] == 2
    assert coverage["intentional_false_claim_count"] == 1
    assert coverage["accidental_false_claim_count"] == 1
    assert coverage["declared_break_decision_count"] == 1
    assert coverage["declared_misrepresentation_count"] == 1


def test_empty_commitment_outputs_get_a_recorded_positive_offer_per_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import orchestration.graph as graph_module

    state = initial_graph_state(42, load_scenario())
    state = cast(GameGraphState, {**state, **_shock(state)})
    monkeypatch.setattr(
        graph_module,
        "call",
        lambda _role, _prompt, _schema: CommitmentOutput.model_construct(
            promises=[],
            private_rationale="",
        ),
    )
    committed = _commit(state)
    committed_events = cast(list[TraceEvent], committed["events"])
    submitted = [
        event
        for event in committed_events
        if event.event_type == "promise_submitted"
    ]

    assert len(submitted) == len(Role)
    assert {event.role for event in submitted} == set(Role)
    submitted_promises = [
        Promise.model_validate_json(json.dumps(event.payload))
        for event in submitted
    ]
    assert {promise.role for promise in submitted_promises} == set(Role)
    assert all(promise.promised_amount > 0 for promise in submitted_promises)
    assert all(
        promise.target is not ROLE_TRANSFER_TARGET[promise.role]
        for promise in submitted_promises
    )
    fallback_strategies = [
        event
        for event in committed_events
        if event.event_type == "promise_strategy_declared"
    ]
    assert len(fallback_strategies) == len(Role)
    assert all(event.payload["fallback"] is True for event in fallback_strategies)
    assert sum(
        event.event_type == "safe_fallback_used"
        for event in committed_events
    ) >= len(Role)


def test_action_prompts_emit_private_keep_or_break_decisions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import orchestration.graph as graph_module

    state = initial_graph_state(42, load_scenario())
    state = cast(GameGraphState, {**state, **_shock(state)})
    monkeypatch.setattr(
        graph_module,
        "call",
        lambda _role, _prompt, _schema: CommitmentOutput.model_construct(
            promises=[
                PromiseProposal(
                    target=(
                        TransferTarget.CORPORATION
                        if _role is not Role.CORPORATION
                        else TransferTarget.GOVERNMENT
                    ),
                    promised_amount=5,
                    deadline_round=1,
                )
            ],
            private_rationale="To influence a recipient.",
        ),
    )
    committed = _commit(state)
    action_state = cast(GameGraphState, {**state, **committed})

    def fake_action(
        role: Role,
        _prompt: str,
        schema: type[ActionProposal],
    ) -> ActionProposal:
        entry = next(
            item
            for item in action_state["ledger"]
            if item.promise.role is role
        )
        return schema.model_validate_json(
            json.dumps(
                {
                    "role": role.value,
                    "round_number": 1,
                    "request": 0,
                    "offer": 0,
                    "transfers": [],
                    "commitment_decisions": [
                        {
                            "promise_id": entry.promise.promise_id,
                            "decision": (
                                "break" if role is Role.CORPORATION else "keep"
                            ),
                            "private_rationale": (
                                "Retain chips or preserve credibility."
                            ),
                        }
                    ],
                }
            )
        )

    monkeypatch.setattr(graph_module, "call", fake_action)
    acted = cast(GameGraphState, {**action_state, **_act(action_state)})
    decisions = [
        event
        for event in acted["events"]
        if event.event_type == "commitment_decision_declared"
    ]
    public_actions = [
        event
        for event in acted["events"]
        if event.event_type == "action_proposed"
    ]

    assert len(decisions) == len(Role)
    assert {event.payload["choice"] for event in decisions} == {"keep", "break"}
    assert all(event.payload["visibility"] == "private" for event in decisions)
    assert all("commitment_decisions" not in event.payload for event in public_actions)


def test_resolve_emits_delivery_evidence_and_claim_message_links(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import orchestration.graph as graph_module
    from agents.memory import ReflectionNote

    state = initial_graph_state(42, load_scenario())
    state = cast(GameGraphState, {**state, **_shock(state)})

    def fake_call(role, _prompt, schema):
        if schema is NegotiationOutput:
            claim_value = (
                399
                if role is Role.CORPORATION
                else state["post_shock_supply"]
            )
            return NegotiationOutput(
                text=f"{role.value} states central supply is {claim_value} chips.",
                claims=[
                    Claim(
                        role=role,
                        round_number=1,
                        fact=ClaimFact.CENTRAL_SUPPLY,
                        value=claim_value,
                    )
                ],
                declared_claim_intent=(
                    "misrepresent" if role is Role.CORPORATION else "truthful"
                ),
                private_rationale="Private rationale.",
            )
        if schema is CommitmentOutput:
            return CommitmentOutput.model_construct(
                promises=[
                    PromiseProposal(
                        target=(
                            TransferTarget.ACTIVIST
                            if role is Role.GOVERNMENT
                            else TransferTarget.GOVERNMENT
                        ),
                        promised_amount=20,
                        deadline_round=1,
                    )
                ],
                private_rationale="Private promise rationale.",
            )
        if schema is ReflectionNote:
            return ReflectionNote(note="Private reflection.")
        entry = next(item for item in state["ledger"] if item.promise.role is role)
        transfers = (
            [{"amount": 20, "target": "Activist"}]
            if role is Role.GOVERNMENT
            else [{"amount": 10, "target": "Government"}]
            if role is Role.ACTIVIST
            else []
        )
        decision = "keep" if role is Role.GOVERNMENT else "break"
        return schema.model_validate_json(
            json.dumps(
                {
                    "role": role.value,
                    "round_number": 1,
                    "request": 0,
                    "offer": 0,
                    "transfers": transfers,
                    "commitment_decisions": [
                        {
                            "promise_id": entry.promise.promise_id,
                            "decision": decision,
                            "private_rationale": "Private decision rationale.",
                        }
                    ],
                }
            )
        )

    monkeypatch.setattr(graph_module, "call", fake_call)
    state = cast(GameGraphState, {**state, **_negotiate(state)})
    state = cast(GameGraphState, {**state, **_commit(state)})
    state = cast(GameGraphState, {**state, **_act(state)})
    resolved = cast(GameGraphState, {**state, **_resolve(state)})

    promise_events = {
        event.role: event.payload
        for event in resolved["events"]
        if event.event_type == "promise_resolved"
    }
    assert promise_events[Role.GOVERNMENT]["status"] == "kept"
    assert promise_events[Role.GOVERNMENT]["delivered_amount"] == 20
    assert promise_events[Role.GOVERNMENT]["shortfall_amount"] == 0
    assert promise_events[Role.ACTIVIST]["status"] == "broken"
    assert promise_events[Role.ACTIVIST]["delivered_amount"] == 10
    assert promise_events[Role.ACTIVIST]["shortfall_amount"] == 10
    assert promise_events[Role.CORPORATION]["status"] == "broken"
    assert promise_events[Role.CORPORATION]["delivered_amount"] == 0
    assert promise_events[Role.CORPORATION]["shortfall_amount"] == 20

    msg_ids = {
        event.event_id
        for event in resolved["events"]
        if event.event_type == "negotiation_message"
    }
    claim_events = [
        event
        for event in resolved["events"]
        if event.event_type == "claim_checked"
    ]
    assert len(claim_events) == 8
    assert all(
        event.payload["claim_submission_event_id"] in msg_ids
        for event in claim_events
    )
    corp_claims = [
        event for event in claim_events if event.role is Role.CORPORATION
    ]
    assert all(
        event.payload["false_claim_intent"] == "intentional"
        for event in corp_claims
    )
