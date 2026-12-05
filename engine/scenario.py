"""Loading and validating the versioned M1 scenario configuration."""

from pathlib import Path

from engine.models import ScenarioConfig

DEFAULT_SCENARIO_PATH = (
    Path(__file__).resolve().parents[1] / "scenarios" / "default.json"
)


def load_scenario(path: Path = DEFAULT_SCENARIO_PATH) -> ScenarioConfig:
    """Load a scenario JSON file and validate all of its game parameters."""
    scenario_json = path.read_text(encoding="utf-8")
    return ScenarioConfig.model_validate_json(scenario_json)
