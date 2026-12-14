import json

from bots import run_bot_game
from engine.models import (
    ClaimStatus,
    GamePhase,
    GameTrace,
    PromiseStatus,
    Role,
    ShockType,
)
from engine.traces import serialize_trace


def test_bot_runner_writes_a_complete_six_round_trace(tmp_path) -> None:
    trace_path = tmp_path / "bot-game.json"

    trace = run_bot_game(seed=42, trace_path=trace_path)
    restored = GameTrace.model_validate_json(trace_path.read_text(encoding="utf-8"))

    assert trace == restored
    assert trace.completed
    assert trace.rounds_completed == 6
    assert len(
        [
            event
            for event in trace.events
            if event.event_type == "round_resolved"
        ]
    ) == 6
    assert all(
        event.payload["chip_total"] == 1_000
        for event in trace.events
        if event.event_type == "round_resolved"
    )
    assert len(
        [
            event
            for event in trace.events
            if event.event_type == "negotiation_message"
        ]
    ) == 48
    assert trace_path.read_bytes() == serialize_trace(trace)


def test_each_round_records_all_shocks_bots_promises_and_claims(
    tmp_path,
) -> None:
    trace = run_bot_game(seed=31, trace_path=tmp_path / "trace.json")
    shock_names = {
        event.payload["name"]
        for event in trace.events
        if event.event_type == "shock_applied"
    }
    promise_results = [
        event
        for event in trace.events
        if event.event_type == "promise_resolved"
    ]
    claim_results = [
        event
        for event in trace.events
        if event.event_type == "claim_checked"
    ]

    assert shock_names == {shock.value for shock in ShockType}
    assert len(
        [
            event
            for event in trace.events
            if event.event_type == "promise_submitted"
        ]
    ) == 24
    assert len(promise_results) == 24
    assert sum(
        event.payload["status"] == PromiseStatus.BROKEN.value
        for event in promise_results
    ) == 6
    for event in promise_results:
        promised = event.payload["promise"]["promised_amount"]
        delivered = event.payload["delivered_amount"]
        shortfall = event.payload["shortfall_amount"]
        assert isinstance(delivered, int) and delivered >= 0
        assert isinstance(shortfall, int) and shortfall >= 0
        if event.payload["status"] == PromiseStatus.KEPT.value:
            assert shortfall == 0
            assert delivered >= promised
        else:
            assert shortfall == promised - delivered
            assert shortfall > 0
    assert len(claim_results) == 24
    assert sum(
        event.payload["status"] == ClaimStatus.DISCREPANCY.value
        for event in claim_results
    ) == 6
    assert all(event.phase is GamePhase.RESOLVE for event in claim_results)
    assert set(trace.final_state.payoffs) == set(Role)


def test_runner_writes_v2_trace_schema_version(tmp_path) -> None:
    trace = run_bot_game(seed=7, trace_path=tmp_path / "complete.json")

    assert json.loads((tmp_path / "complete.json").read_text(encoding="utf-8"))[
        "schema_version"
    ] == "v2"
    assert trace.completed
