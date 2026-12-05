# Chip Crisis Sandbox

Chip Crisis Sandbox is a six-round negotiation simulation with four
stakeholders: Government, Corporation, Activist, and Supply-chain Manager. M1
implements a deterministic, bot-only Python engine. The engine is authoritative
for game state, resource allocation, shocks, promises, claims, payoffs, and
trace output.

## Project status

M1 is implemented. Its approved mechanics and explicit defaults are documented
in [docs/M1_RULES.md](docs/M1_RULES.md). The engine and bots use no LLMs,
LangGraph, databases, external services, or trust formula. Later Gemini,
orchestration, and viewer components described in the architecture documents
are not part of M1.

The engine exports a versioned v2 trace and JSON Schema. A reproducible
six-round sample is available at [traces/bot_game_seed_42.json](traces/bot_game_seed_42.json).

## Development setup

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

Run the checks:

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m mypy engine bots
```

To run a deterministic bot game and write the default seed-42 trace:

```powershell
.\.venv\Scripts\python.exe -c "from bots import run_bot_game; run_bot_game(seed=42)"
```

Pass `trace_path` to `run_bot_game(seed=..., trace_path=...)` to choose another
output path. This is a Python API; M1 does not add a CLI.

## Project layout

```text
engine/          deterministic schemas, state, and game rules
bots/            scripted agent strategies and complete game runner
scenarios/       versioned scenario configuration
traces/          versioned JSON traces and exported trace schema
docs/            approved M1 game mechanics
tests/           automated engine, bot, and trace contract tests
agents/          reserved for future agent integrations
orchestration/   reserved for future workflow orchestration
viewer/          reserved for a future trace replay viewer
```
