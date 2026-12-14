import json
from pathlib import Path

from engine.models import GamePhase, Role, TraceEvent
from orchestration import api
from orchestration.run_llm_game import new_run_identity


def test_new_run_identity_is_fresh_and_runner_safe() -> None:
    first = new_run_identity()
    second = new_run_identity()

    assert first[0] != second[0]
    assert first[1] != second[1]
    assert first[1].startswith("web-")


def test_api_events_strip_private_rationale_but_keep_actual_decisions() -> None:
    event = TraceEvent(
        event_id="event-1",
        round_number=1,
        phase=GamePhase.ACT,
        event_type="commitment_decision_declared",
        role=Role.GOVERNMENT,
        payload={
            "visibility": "private",
            "promise_id": "g-r1-p1",
            "choice": "break",
            "rationale": "private thought",
        },
    )

    result = api._client_event(event)

    assert result is not None
    assert result["payload"] == {"promise_id": "g-r1-p1", "choice": "break"}


def test_api_preserves_exact_public_dialogue_and_turn_metadata() -> None:
    message = (
        "As an activist, my private resources currently stand at 60 units, and "
        "I am closely monitoring the central supply and fairness of distribution "
        "across all stakeholders."
    )
    event = TraceEvent(
        event_id="event-2",
        round_number=3,
        phase=GamePhase.NEGOTIATE,
        event_type="negotiation_message",
        role=Role.GOVERNMENT,
        payload={
            "message": message,
            "turn_number": 2,
            "recipient": None,
            "claims": [],
            "private_rationale": "must not escape",
        },
    )

    result = api._client_event(event)

    assert result is not None
    assert result["role"] == Role.GOVERNMENT.value
    assert result["round_number"] == 3
    assert result["payload"]["message"] == message
    assert result["payload"]["turn_number"] == 2
    assert result["payload"]["recipient"] is None
    assert "private_rationale" not in result["payload"]


def test_api_strips_nested_private_action_decisions() -> None:
    event = TraceEvent(
        event_id="event-3",
        round_number=2,
        phase=GamePhase.ACT,
        event_type="action_proposed",
        role=Role.CORPORATION,
        payload={
            "request": 10,
            "commitment_decisions": [
                {
                    "promise_id": "c-r1-p1",
                    "decision": "break",
                    "private_rationale": "secret",
                }
            ],
        },
    )

    result = api._client_event(event)

    assert result is not None
    assert result["payload"] == {"request": 10}


def test_api_preserves_public_verdict_payloads() -> None:
    claim_event = TraceEvent(
        event_id="event-4",
        round_number=1,
        phase=GamePhase.RESOLVE,
        event_type="claim_checked",
        role=Role.CORPORATION,
        payload={
            "claim": {
                "role": "corporation",
                "round_number": 1,
                "fact": "central_supply",
                "value": 399,
                "subject_role": None,
                "target": None,
            },
            "status": "discrepancy",
            "engine_value": 400,
            "false_claim_intent": "intentional",
            "claim_submission_event_id": "event-2",
        },
    )
    promise_event = TraceEvent(
        event_id="event-5",
        round_number=1,
        phase=GamePhase.RESOLVE,
        event_type="promise_resolved",
        role=Role.GOVERNMENT,
        payload={
            "promise": {
                "promise_id": "government-r1-p1",
                "role": "government",
                "made_round": 1,
                "deadline_round": 1,
                "target": "Activist",
                "promised_amount": 120,
            },
            "status": "broken",
            "resolved_round": 1,
            "resolution_reason": "unfulfilled_by_deadline",
            "delivered_amount": 60,
            "shortfall_amount": 60,
        },
    )

    claim_result = api._client_event(claim_event)
    promise_result = api._client_event(promise_event)

    assert claim_result is not None
    assert claim_result["payload"]["engine_value"] == 400
    assert claim_result["payload"]["claim_submission_event_id"] == "event-2"
    assert promise_result is not None
    assert promise_result["payload"]["delivered_amount"] == 60
    assert promise_result["payload"]["shortfall_amount"] == 60


def test_event_append_reports_real_round_phase_and_agent_progress() -> None:
    run_id = "web-progress-test"
    api._games[run_id] = {"events": [], "updated_at": 0}
    event = TraceEvent(
        event_id="event-1",
        round_number=2,
        phase=GamePhase.NEGOTIATE,
        event_type="negotiation_message",
        role=Role.ACTIVIST,
        payload={"message": "Actual public message"},
    )

    api._append_events(run_id, [event])

    assert api._games[run_id]["progress"] == {
        "round": 2,
        "phase": "negotiate",
        "role": "activist",
        "label": "Round 2 · Negotiate · Activist",
        "event_count": 1,
    }
    del api._games[run_id]


def test_worker_runs_uncached_and_records_completed_trace(
    monkeypatch, tmp_path: Path
) -> None:
    run_id = "web-test-run"
    trace_path = tmp_path / "trace.json"
    trace_path.write_text(
        json.dumps({"final_state": {"round_number": 6}}), encoding="utf-8"
    )
    api._games[run_id] = {
        "run_id": run_id,
        "seed": 123,
        "status": "starting",
        "events": [],
    }
    seen = {}

    def fake_runner(*, seed, run_id, cache_mode, event_callback):
        seen.update(seed=seed, run_id=run_id, cache_mode=cache_mode)
        event_callback(
            [
                TraceEvent(
                    event_id="event-1",
                    round_number=1,
                    phase=GamePhase.SHOCK,
                    event_type="shock_applied",
                    payload={"actual_amount": 2},
                )
            ]
        )
        return trace_path

    monkeypatch.setattr(api, "run_llm_game", fake_runner)
    api._run_worker(run_id, 123)

    assert seen == {"seed": 123, "run_id": run_id, "cache_mode": "bypass"}
    assert api._games[run_id]["status"] == "completed"
    assert api._games[run_id]["events"][0]["event_type"] == "shock_applied"
    assert api._games[run_id]["final_state"]["round_number"] == 6
    del api._games[run_id]
