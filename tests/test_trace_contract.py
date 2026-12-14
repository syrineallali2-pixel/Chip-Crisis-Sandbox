import json
from pathlib import Path

from jsonschema import Draft202012Validator

from bots import run_bot_game
from engine.models import GameTrace
from engine.traces import serialize_trace, write_trace_schema

ROOT = Path(__file__).resolve().parents[1]
TRACE_DIR = ROOT / "traces"
SCHEMA_PATH = TRACE_DIR / "trace-schema-v2.json"
SAMPLE_PATH = TRACE_DIR / "bot_game_seed_42.json"


def test_exported_schema_matches_pydantic_trace_model(tmp_path: Path) -> None:
    generated_path = write_trace_schema(tmp_path / "schema.json")
    generated = json.loads(generated_path.read_text(encoding="utf-8"))
    committed = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

    assert generated == GameTrace.model_json_schema()
    assert committed == generated
    Draft202012Validator.check_schema(committed)


def test_every_committed_sample_trace_validates_against_exported_schema() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    samples = sorted(TRACE_DIR.glob("bot_game_seed_*.json"))

    assert SAMPLE_PATH in samples
    for path in samples:
        instance = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator(schema).validate(instance)
        GameTrace.model_validate_json(path.read_text(encoding="utf-8"))


def test_fixed_seed_trace_is_deterministic_and_preserves_committed_sample(
    tmp_path: Path,
) -> None:
    sample_before = SAMPLE_PATH.read_bytes()
    first_path = tmp_path / "first.json"
    second_path = tmp_path / "second.json"
    first = run_bot_game(seed=42, trace_path=first_path)
    second = run_bot_game(seed=42, trace_path=second_path)

    assert serialize_trace(first) == serialize_trace(second)
    assert first_path.read_bytes() == second_path.read_bytes()
    assert SAMPLE_PATH.read_bytes() == sample_before
