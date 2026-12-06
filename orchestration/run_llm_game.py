"""Run or resume one six-round Gemini-powered game."""

from pathlib import Path
from typing import cast

from langgraph.checkpoint.sqlite import SqliteSaver

from agents.llm import call_stats, reset_call_stats
from engine.scenario import load_scenario
from engine.traces import write_trace
from orchestration.graph import (
    GameGraphState,
    build_game_graph,
    game_trace_from_state,
    initial_graph_state,
)

ROOT = Path(__file__).resolve().parents[1]
CHECKPOINT_PATH = ROOT / "data" / "checkpoints.sqlite"


def run_llm_game(seed: int, thread_id: str) -> Path:
    """Run or resume a graph thread and write its completed v2 trace."""
    if not thread_id.strip():
        raise ValueError("thread_id must not be empty")
    scenario = load_scenario()
    initial = initial_graph_state(seed, scenario)
    CHECKPOINT_PATH.parent.mkdir(parents=True, exist_ok=True)
    reset_call_stats()
    config = {"configurable": {"thread_id": thread_id}}

    with SqliteSaver.from_conn_string(str(CHECKPOINT_PATH)) as checkpointer:
        graph = build_game_graph(scenario, checkpointer)
        snapshot = graph.get_state(config)
        if snapshot.values:
            if snapshot.values.get("seed") != seed:
                raise ValueError("thread_id is already associated with another seed")
            final_state = graph.invoke(None, config)
        else:
            final_state = graph.invoke(initial, config)

    state = cast(GameGraphState, final_state)
    trace = game_trace_from_state(state)
    trace_path = ROOT / "traces" / f"llm_game_seed_{seed}.json"
    write_trace(trace, trace_path)
    return trace_path


if __name__ == "__main__":
    path = run_llm_game(seed=42, thread_id="m2-seed-42")
    stats = call_stats()
    print(f"Trace: {path}")
    print(f"LLM calls: {stats['api_calls']}")
    print(f"Cache hits: {stats['cache_hits']}")
    print(f"Fallbacks: {stats['fallbacks']}")
