# Chip Crisis Sandbox

Chip Crisis Sandbox is a six-round negotiation simulation with four
stakeholders: Government, Corporation, Activist, and Supply-chain Manager.
M1 implements the deterministic engine; M2 adds Gemini agents and a resumable
LangGraph runner. The engine remains authoritative for game state, resource
allocation, shocks, promises, claims, payoffs, and trace output.


https://github.com/user-attachments/assets/da59fa5a-22a8-49b5-97da-dce2808ff580


## Project status

M1 and the minimal M2 integration are implemented. Approved mechanics and M2
defaults are documented in [docs/M1_RULES.md](docs/M1_RULES.md) and
[docs/M2_NOTES.md](docs/M2_NOTES.md). The engine and bots remain independent
of LLM SDKs and LangGraph; the replay viewer and trust calculation remain
future work.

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
output path.

Set `GEMINI_API_KEY` before starting one LLM game:

```powershell
.\.venv\Scripts\python.exe -m orchestration.run_llm_game
```

Reuse the same graph `thread_id` in code to resume a game. `REPLAY_ONLY=1`
disables live calls and requires cache hits.

## Project layout

```text
engine/          deterministic schemas, state, and game rules
bots/            scripted agent strategies and complete game runner
scenarios/       versioned scenario configuration
traces/          versioned JSON traces and exported trace schema
docs/            approved M1 game mechanics
tests/           automated engine, bot, and trace contract tests
agents/          Gemini adapter, response cache, prompts, and private memory
orchestration/   six-phase-ordered game workflow and resumable runner
viewer/          static pixel-art trace replay and live game viewer
```

## Run the live viewer locally

Open two PowerShell windows from the project root. The API keeps the Gemini
credential on the backend, reads stakeholder models from
`scenarios/models.json`, and bypasses cached responses for each new game.

Backend window:

```powershell
$env:GEMINI_API_KEY = "your-key"
.\.venv\Scripts\python.exe -m orchestration.api
```

Frontend window:

```powershell
.\.venv\Scripts\python.exe -m http.server 8000 --bind 127.0.0.1
```

Open `http://127.0.0.1:8000/viewer/` and select **NEW GAME**. Each completed
run writes a separate `traces/llm_game_seed_<seed>_<run-id>.json` file. The
backend listens on `http://127.0.0.1:8765` and only binds to loopback.
