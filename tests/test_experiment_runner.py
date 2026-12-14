from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from pydantic import BaseModel

import agents.llm as llm
import orchestration.run_llm_game as runner
from agents.cache import using_cache_mode
from engine.models import GameTrace, Role
from engine.scenario import load_scenario
from engine.state import create_game_state
from orchestration.graph import GameGraphState


class Output(BaseModel):
    value: int


class FakeGraph:
    def __init__(self, checkpoints: dict[str, dict[str, object]]) -> None:
        self.checkpoints = checkpoints
        self.invocations: list[tuple[str, GameGraphState | None]] = []

    @staticmethod
    def _thread_id(config: dict[str, object]) -> str:
        configurable = cast(dict[str, object], config["configurable"])
        return cast(str, configurable["thread_id"])

    def get_state(self, config: dict[str, object]) -> SimpleNamespace:
        values = self.checkpoints.get(self._thread_id(config), {})
        return SimpleNamespace(
            values=values,
            next=("negotiate",) if values else (),
        )

    def invoke(
        self,
        state: GameGraphState | None,
        config: dict[str, object],
    ) -> GameGraphState:
        thread_id = self._thread_id(config)
        self.invocations.append((thread_id, state))
        if state is not None:
            checkpoint: dict[str, object] = {
                "seed": state["seed"],
                "scenario_id": state["scenario_id"],
                "game_state": state["game_state"],
            }
            self.checkpoints[thread_id] = checkpoint
            return state
        return cast(GameGraphState, self.checkpoints[thread_id])


class FakeSaver:
    @staticmethod
    def from_conn_string(_: str) -> object:
        return nullcontext(SimpleNamespace(serde=None))


def _trace(seed: int) -> GameTrace:
    scenario = load_scenario()
    final_state = create_game_state(scenario.initial_state)
    final_state.round_number = 6
    return GameTrace(
        schema_version="v2",
        seed=seed,
        scenario_id=scenario.scenario_id,
        completed=True,
        rounds_completed=6,
        initial_state=scenario.initial_state,
        final_state=final_state,
        events=[],
    )


def _configure_runner(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    graph: FakeGraph,
) -> None:
    root = tmp_path
    monkeypatch.setattr(runner, "ROOT", root)
    monkeypatch.setattr(
        runner,
        "CHECKPOINT_PATH",
        root / "data" / "checkpoints.sqlite",
    )
    monkeypatch.setattr(runner, "SqliteSaver", FakeSaver)
    monkeypatch.setattr(runner, "build_game_graph", lambda *_: graph)
    monkeypatch.setattr(
        runner,
        "game_trace_from_state",
        lambda state: _trace(state["seed"]),
    )
    monkeypatch.setattr(
        runner,
        "model_configuration",
        lambda: {role.value: "test-model" for role in Role},
    )


def test_fresh_run_uses_unique_thread_and_initial_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    checkpoints: dict[str, dict[str, object]] = {}
    graph = FakeGraph(checkpoints)
    _configure_runner(monkeypatch, tmp_path, graph)

    first_trace = runner.run_llm_game(42, "m3-run-01", cache_mode="bypass")
    second_trace = runner.run_llm_game(42, "m3-run-02", cache_mode="bypass")

    assert [thread for thread, _ in graph.invocations] == [
        "chip-crisis-experiment-m3-run-01",
        "chip-crisis-experiment-m3-run-02",
    ]
    assert all(state is not None for _, state in graph.invocations)
    first_state = graph.invocations[0][1]
    assert first_state is not None
    assert first_state["game_state"].round_number == 0
    assert first_trace != second_trace
    assert first_trace.exists()
    assert second_trace.exists()
    trace = GameTrace.model_validate_json(first_trace.read_text(encoding="utf-8"))
    metadata = trace.events[-1]
    assert metadata.event_type == "experiment_metadata"
    assert metadata.payload["run_id"] == "m3-run-01"
    assert metadata.payload["models"] == {
        role.value: "test-model" for role in Role
    }
    output = capsys.readouterr().out
    assert "experiment starting run_id=m3-run-01 seed=42" in output
    assert "checkpoint loading started" in output
    assert "checkpoint loading completed status=not found" in output
    assert "starting fresh experiment" in output
    assert "game completed rounds=6" in output
    assert "trace written path=" in output
    assert all(line[:4].isdigit() and "T" in line for line in output.splitlines())


def test_completed_checkpoint_is_not_restarted_or_resumed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    scenario = load_scenario()
    completed_state = create_game_state(scenario.initial_state)
    completed_state.round_number = 6
    checkpoints = {
        "chip-crisis-experiment-done": {
            "seed": 42,
            "scenario_id": scenario.scenario_id,
            "game_state": completed_state,
        }
    }
    graph = FakeGraph(checkpoints)
    _configure_runner(monkeypatch, tmp_path, graph)

    with pytest.raises(ValueError, match="complete"):
        runner.run_llm_game(42, "done")
    with pytest.raises(ValueError, match="complete"):
        runner.run_llm_game(42, "done", resume=True)

    assert graph.invocations == []


def test_resume_rejects_a_mismatched_seed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    scenario = load_scenario()
    checkpoints = {
        "chip-crisis-experiment-resumable": {
            "seed": 7,
            "scenario_id": scenario.scenario_id,
            "game_state": create_game_state(scenario.initial_state),
        }
    }
    graph = FakeGraph(checkpoints)
    _configure_runner(monkeypatch, tmp_path, graph)

    with pytest.raises(ValueError, match="different seed"):
        runner.run_llm_game(42, "resumable", resume=True)

    assert graph.invocations == []


def test_incomplete_checkpoint_resumes_only_when_requested(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    scenario = load_scenario()
    game_state = create_game_state(scenario.initial_state)
    game_state.round_number = 2
    checkpoints = {
        "chip-crisis-experiment-resumable": {
            "seed": 42,
            "scenario_id": scenario.scenario_id,
            "game_state": game_state,
        }
    }
    graph = FakeGraph(checkpoints)
    _configure_runner(monkeypatch, tmp_path, graph)

    with pytest.raises(ValueError, match="pass --resume"):
        runner.run_llm_game(42, "resumable")

    trace_path = runner.run_llm_game(42, "resumable", resume=True)

    assert graph.invocations == [
        ("chip-crisis-experiment-resumable", None)
    ]
    assert trace_path.exists()


def test_trace_paths_are_unique_and_existing_trace_is_preserved(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    first = runner.trace_path_for_run(42, "first")
    second = runner.trace_path_for_run(42, "second")
    first.parent.mkdir(parents=True)
    first.write_bytes(b"existing experiment")

    assert first != second
    with pytest.raises(FileExistsError):
        runner._write_trace_exclusively(_trace(42), first)
    assert first.read_bytes() == b"existing experiment"


def test_checkpoint_serializer_restores_explicit_project_model_types(
    caplog: pytest.LogCaptureFixture,
) -> None:
    serializer = runner._checkpoint_serializer()
    initial_state = load_scenario().initial_state
    serialized = serializer.dumps_typed(initial_state)

    with caplog.at_level("WARNING"):
        restored = serializer.loads_typed(serialized)

    assert restored == initial_state
    assert type(restored) is type(initial_state)
    assert "unregistered type" not in caplog.text


def test_bypass_ignores_and_does_not_replace_cached_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeModels:
        @staticmethod
        def generate_content(**_: object) -> SimpleNamespace:
            return SimpleNamespace(text='{"value":2}')

    class ImmediateLimiter:
        @staticmethod
        def request[T](
            operation: Callable[[], T],
            retry_index: int = 0,
        ) -> T:
            del retry_index
            return operation()

    cache_reads: list[str] = []

    def get_cached(key: str) -> str:
        cache_reads.append(key)
        return '{"value":1}'

    stored: list[tuple[str, str]] = []
    monkeypatch.setattr(llm, "get_response", get_cached)
    monkeypatch.setattr(
        llm,
        "store_response",
        lambda key, response: stored.append((key, response)),
    )
    monkeypatch.setattr(llm, "replay_only", lambda: False)
    monkeypatch.setattr(
        llm,
        "_get_client",
        lambda _: SimpleNamespace(models=FakeModels()),
    )
    monkeypatch.setattr(llm, "_rate_limiter", ImmediateLimiter())
    monkeypatch.setattr(
        llm,
        "_role_models",
        lambda: dict.fromkeys(Role, "test-model"),
    )
    monkeypatch.setenv("GEMINI_API_KEY", "mock-key")
    llm.reset_call_stats()

    with using_cache_mode("bypass"):
        result = llm.call(Role.GOVERNMENT, "prompt", Output)

    assert result == Output(value=2)
    assert llm.call_stats() == {"api_calls": 1, "cache_hits": 0, "fallbacks": 0}
    assert cache_reads == []
    assert stored == []


def test_reuse_mode_returns_matching_cached_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm, "get_response", lambda _: '{"value":1}')
    monkeypatch.setattr(
        llm,
        "_role_models",
        lambda: dict.fromkeys(Role, "test-model"),
    )
    monkeypatch.setattr(llm, "_rate_limiter", object())
    llm.reset_call_stats()

    with using_cache_mode("reuse"):
        result = llm.call(Role.ACTIVIST, "prompt", Output)

    assert result == Output(value=1)
    assert llm.call_stats() == {"api_calls": 0, "cache_hits": 1, "fallbacks": 0}
