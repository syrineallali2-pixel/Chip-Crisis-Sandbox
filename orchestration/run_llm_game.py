"""Run, explicitly resume, and isolate six-round Gemini experiments."""

import argparse
import re
import secrets
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver

from agents.cache import CacheMode, using_cache_mode
from agents.llm import call_stats, model_configuration, reset_call_stats
from engine.models import (
    GamePhase,
    GameState,
    GameTrace,
    InitialState,
    ResourceBucket,
    ShockDefinition,
    ShockResult,
    ShockType,
    TraceEvent,
)
from engine.scenario import load_scenario
from engine.traces import serialize_trace
from orchestration.graph import (
    GameGraphState,
    build_game_graph,
    game_trace_from_state,
    initial_graph_state,
)
from orchestration.progress import log_progress

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT_PATH = ROOT / "data" / "checkpoints.sqlite"
_RUN_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_CHECKPOINT_MSGPACK_TYPES = (
    InitialState,
    GameState,
    ShockType,
    ResourceBucket,
    ShockDefinition,
    ShockResult,
    GamePhase,
    TraceEvent,
)


def _checkpoint_serializer() -> JsonPlusSerializer:
    """Allow only the project model types used in its persisted graph state."""
    return JsonPlusSerializer(
        allowed_msgpack_modules=list(_CHECKPOINT_MSGPACK_TYPES),
    )


def _validate_run_id(run_id: str) -> str:
    if not _RUN_ID_PATTERN.fullmatch(run_id):
        raise ValueError(
            "run_id must start with a letter or digit and contain only "
            "letters, digits, hyphens, or underscores (max 64 characters)"
        )
    return run_id


def thread_id_for_run(run_id: str) -> str:
    """Derive a stable, namespaced LangGraph thread ID from an experiment ID."""
    return f"chip-crisis-experiment-{_validate_run_id(run_id)}"


def trace_path_for_run(seed: int, run_id: str) -> Path:
    """Return the unique trace path assigned to an experiment."""
    return (
        ROOT
        / "traces"
        / f"llm_game_seed_{seed}_{_validate_run_id(run_id)}.json"
    )


def _checkpoint_round(values: dict[str, object]) -> int:
    game_state = values.get("game_state")
    if isinstance(game_state, GameState):
        return game_state.round_number
    if isinstance(game_state, dict):
        round_number = game_state.get("round_number")
        if isinstance(round_number, int) and not isinstance(round_number, bool):
            return round_number
    raise ValueError("existing checkpoint does not contain a valid game state")


def _write_trace_exclusively(trace: GameTrace, path: Path) -> Path:
    """Write a valid trace without replacing any existing experiment output."""
    contents = serialize_trace(trace)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as trace_file:
        trace_file.write(contents)
    return path


def _add_experiment_metadata(
    trace: GameTrace,
    seed: int,
    run_id: str,
) -> GameTrace:
    event = TraceEvent(
        event_id=f"event-{len(trace.events) + 1:06d}",
        round_number=6,
        phase=GamePhase.RESOLVE,
        event_type="experiment_metadata",
        payload={
            "run_id": run_id,
            "seed": seed,
            "scenario_id": trace.scenario_id,
            "models": model_configuration(),
        },
    )
    return trace.model_copy(update={"events": [*trace.events, event]})


def run_llm_game(
    seed: int,
    run_id: str,
    cache_mode: CacheMode = "reuse",
    resume: bool = False,
    event_callback: Callable[[list[TraceEvent]], None] | None = None,
) -> Path:
    """Run a fresh experiment or explicitly resume its incomplete checkpoint.

    ``reuse`` checks and populates the response cache. ``bypass`` makes live
    requests without reading or writing cache entries.
    """
    _validate_run_id(run_id)
    if cache_mode not in {"reuse", "bypass"}:
        raise ValueError(f"unsupported response cache mode: {cache_mode}")

    log_progress(
        f"experiment starting run_id={run_id} seed={seed} cache_mode={cache_mode}"
    )
    trace_path = trace_path_for_run(seed, run_id)
    if trace_path.exists():
        raise FileExistsError(f"experiment trace already exists: {trace_path}")

    scenario = load_scenario()
    thread_id = thread_id_for_run(run_id)
    config = {"configurable": {"thread_id": thread_id}}
    CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
    reset_call_stats()

    with SqliteSaver.from_conn_string(str(CHECKPOINT_PATH)) as checkpointer:
        checkpointer.serde = _checkpoint_serializer()
        graph = build_game_graph(scenario, checkpointer)
        log_progress(f"checkpoint loading started thread_id={thread_id}")
        try:
            snapshot = graph.get_state(config)
        except Exception as error:
            log_progress(
                "checkpoint loading failed "
                f"exception={type(error).__name__}"
            )
            raise
        checkpoint_values = dict(snapshot.values)
        checkpoint_status = (
            "found"
            if checkpoint_values
            else "not found; new checkpoint will be created"
        )
        log_progress(
            f"checkpoint loading completed status={checkpoint_status}"
        )

        if checkpoint_values:
            checkpoint_seed = checkpoint_values.get("seed")
            if checkpoint_seed != seed:
                raise ValueError(
                    "run_id checkpoint is associated with a different seed"
                )
            if checkpoint_values.get("scenario_id") != scenario.scenario_id:
                raise ValueError(
                    "run_id checkpoint is associated with a different scenario"
                )
            completed = _checkpoint_round(checkpoint_values) >= 6
            if completed:
                raise ValueError(
                    "experiment checkpoint is complete and cannot be resumed"
                )
            if not resume:
                raise ValueError(
                    "run_id already has an incomplete checkpoint; "
                    "pass --resume to continue it"
                )
            initial_or_none: GameGraphState | None = None
            log_progress(
                f"resuming incomplete experiment round="
                f"{_checkpoint_round(checkpoint_values)} "
                f"next={','.join(snapshot.next)}"
            )
        else:
            if resume:
                raise ValueError(
                    "cannot resume: no checkpoint exists for this run_id"
                )
            initial_or_none = initial_graph_state(seed, scenario)
            log_progress("starting fresh experiment")

        with using_cache_mode(cache_mode):
            if event_callback is None:
                final_state = graph.invoke(initial_or_none, config)
            else:
                final_state = None
                seen_event_count = 0
                for value in graph.stream(
                    initial_or_none,
                    config,
                    stream_mode="values",
                ):
                    final_state = value
                    current_events = cast(list[TraceEvent], value.get("events", []))
                    if len(current_events) > seen_event_count:
                        event_callback(current_events[seen_event_count:])
                        seen_event_count = len(current_events)
                if final_state is None:
                    raise RuntimeError("game graph ended without a final state")

    state = cast(GameGraphState, final_state)
    log_progress("game completed rounds=6")
    trace = _add_experiment_metadata(
        game_trace_from_state(state),
        seed,
        run_id,
    )
    written_trace = _write_trace_exclusively(trace, trace_path)
    log_progress(f"trace written path={written_trace}")
    return written_trace


def new_run_identity() -> tuple[int, str]:
    """Return a fresh seed and collision-resistant run ID for an API launch."""
    seed = secrets.randbits(63)
    run_id = f"web-{secrets.token_hex(12)}"
    return seed, run_id


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Run or resume an isolated six-round Gemini experiment."
    )
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument(
        "--cache-mode",
        choices=("reuse", "bypass"),
        default="reuse",
        help=(
            "reuse cached responses (default), or bypass reads and writes "
            "for fresh uncached Gemini calls"
        ),
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="resume this run ID only if it has an incomplete checkpoint",
    )
    args = parser.parse_args(argv)

    trace_path = run_llm_game(
        seed=args.seed,
        run_id=args.run_id,
        cache_mode=args.cache_mode,
        resume=args.resume,
    )
    stats = call_stats()
    print(f"Trace: {trace_path}")
    print(f"LLM calls: {stats['api_calls']}")
    print(f"Cache hits: {stats['cache_hits']}")
    print(f"Fallbacks: {stats['fallbacks']}")


if __name__ == "__main__":
    main()
