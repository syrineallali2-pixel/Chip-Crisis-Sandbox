# Code Standards

## 1. Scope and Project Conventions

These standards apply to v1 of Chip Crisis Sandbox. The application is a Python 3.12+ project with a static, read-only browser viewer. It does not use TypeScript, a frontend framework, a frontend build step, or application API routes.

The repository must preserve the architecture documented in `architecture.md`:

- The Python engine is the sole authority for game state, allocation, payoffs, promise outcomes, and claim-verification results.
- Agents propose messages, promises, and actions; they do not directly modify authoritative state.
- LangGraph coordinates execution and checkpoints recoverable game state.
- The viewer renders completed, versioned JSON traces. It does not run games or adjudicate behavior.

When a convention is not specified here, prefer the simplest implementation that preserves these boundaries. Do not add a framework, service, database, or dependency merely for convenience.

## 2. General Rules

- Keep modules small and single-purpose. Each module should have one clear reason to change.
- Fix root causes rather than adding workarounds or duplicate sources of truth.
- Keep domain rules separate from provider integration, orchestration, persistence, and presentation.
- Make dependencies explicit. Avoid hidden global state, import-time I/O, and mutable module-level game state.
- Use descriptive names that reflect the domain: `promise`, `claim`, `allocation`, `ledger_entry`, and `trace_event` are preferable to generic names such as `item` or `data`.
- Validate external or persisted data at the boundary where it enters the application. Do not repeatedly re-validate already typed internal values without a reason.
- Handle errors explicitly. Do not silently swallow exceptions or turn unexpected failures into apparently successful game outcomes.
- Keep configuration separate from code. Scenario parameters and role-to-model mappings belong in `scenarios/`; credentials belong in environment variables.
- Do not commit runtime data, credentials, local databases, checkpoints, or generated temporary files.
- Prefer deterministic behavior wherever the game rules or trace output are concerned. Randomness must be seeded and passed explicitly; do not use unseeded global randomness in game logic.

## 3. Python

### Version and style

- Python **3.12 or newer** is required.
- Use `snake_case` for modules, functions, and variables; `PascalCase` for classes and Pydantic models; and `UPPER_SNAKE_CASE` for module-level constants.
- Add parameter and return type annotations to application functions. Public classes and non-obvious functions should have concise docstrings describing their responsibility and important constraints.
- Prefer small typed functions over long procedures with several unrelated responsibilities.
- Use `pathlib.Path` for filesystem paths.
- Do not use `Any` as a shortcut. Restrict it to narrow integration boundaries where a third-party SDK or untyped payload requires it, then convert the value to a typed application model immediately.
- Avoid broad `except Exception` blocks. Catch the specific provider, parsing, filesystem, or persistence errors that can be handled. When a broad catch is required at a process boundary, log the failure and preserve a clear failure or fallback status in the trace.
- Do not use `print()` as application logging. Use the standard `logging` module for runtime diagnostics, and never log API keys or private prompt contents unnecessarily.

### Formatting, linting, and type checking

Use the following toolchain; configure it in `pyproject.toml` so the rules are reproducible:

| Tool | Role | Standard |
|---|---|---|
| Ruff | Python linting and formatting | Use Ruff as the single formatter and linter. Do not add separate Black, isort, or flake8 configurations. |
| mypy | Static type checking | Type-check application code. Start with `engine/`, then cover `bots/`, `agents/`, and `orchestration/`. Keep any necessary third-party typing exceptions narrow and documented. |
| pytest | Automated tests | All Python tests must run with pytest. Name test files `test_*.py` and test functions `test_*`. |
| `jsonschema` (test dependency) | Trace-contract validation | Validate committed trace JSON files against the JSON Schema exported from the Pydantic trace models. Keep it out of runtime dependencies unless runtime validation is later required. |

Do not disable a lint or type-checking rule globally to silence one local problem. Use a narrow suppression with an explanation only when no typed alternative is practical.

### Domain models and validation

- Use Pydantic models for structured agent outputs, game records, promises, actions, ledger entries, and versioned trace events.
- Treat Gemini output as untrusted input. Parse and validate it into the relevant Pydantic model before orchestration passes it to the engine.
- Do not pass raw provider dictionaries into the engine or store unvalidated provider output as an authoritative action.
- Keep validation and normalization at system boundaries. Engine functions should receive typed, validated inputs.
- Keep the trace schema explicit and versioned from the first implementation. An incompatible trace-format change requires a schema-version bump and updated contract fixtures.
- Do not silently accept an unknown trace schema version. Report a clear unsupported-version error.

### Deterministic engine code

- `engine/` contains deterministic domain logic only. It must not import LangGraph, Gemini SDKs, provider adapters, or database clients.
- Pass a seeded random generator or seeded shock schedule into the relevant engine operation. Do not call an unseeded global random function.
- Given the same initial scenario, seed, and validated actions, engine state transitions and outcomes must be identical.
- Keep payoff calculations, pro-rata allocation, ledger comparisons, and claim-versus-truth checks in the engine. Do not duplicate those rules in prompts or JavaScript.
- LLM-produced messages, promises, and actions are proposals. Only engine functions may accept them into state and determine their consequences.
- Do not use wall-clock time, random UUIDs, unordered iteration, or other nondeterministic values in fields that participate in the golden trace. Any identifier needed in a deterministic trace must be derived from stable game/round/event ordering or another deterministic input.

## 4. AI Agents and Orchestration

- Every Gemini request must pass through the single adapter in `agents/`. No other module may instantiate or call the Gemini SDK directly.
- The adapter owns provider-specific request construction, role-to-model selection, response parsing, bounded retries, failure reporting, and response-cache access.
- Load the role-to-model mapping from scenario configuration. Do not hard-code model IDs in role prompts or graph nodes.
- Validate every structured model response with Pydantic before using it. After the configured retry limit, use the deterministic fallback defined for that operation; do not retry indefinitely.
- Keep prompts role-specific and construct them from an explicit role-filtered view. An agent may receive public information and its own private resources, payoff information, and reflection notes, but must not receive another agent's private information or reflections.
- The defined v1 memory inputs are the public ledger, the agent's own private reflection notes, and the previous round's transcript. Do not introduce vector-store retrieval or unrelated conversation history in v1.
- Reflection notes are game state. Store them in LangGraph state so they are included in SQLite checkpoints, and emit corresponding trace events with `visibility: "private"`, the author role, and the round.
- Never store reflection notes in the disposable LLM response cache. Cache entries contain provider responses only and must be independently purgeable from game checkpoints.
- On resume, restore reflection notes from the matching graph checkpoint. Do not reconstruct game memory from a separate per-agent JSON file.
- Replay mode must use cached responses and must not make new Gemini requests. If a required cached response is missing, fail clearly rather than silently making a live call.
- The deterministic engine remains the adjudicator. Do not add an LLM-based payoff calculator, promise judge, or claim checker.
- LangGraph owns phase sequencing and checkpoint orchestration; it must not become a second implementation of game rules.
- V1 does not require a separate worker queue or background-task service. Do not add Celery, RQ, or another task system unless the project scope is explicitly revised.

## 5. Trace Format and Serialization

- Every trace must declare its schema version.
- Represent trace records as typed Pydantic models before serialization.
- Export the JSON Schema from the Pydantic trace models. A trace-contract test must validate every committed sample trace against that exported schema. Keep the schema-generation and validation path reproducible in the test suite.
- Serialize traces deterministically: use a stable event order, stable object-key ordering, consistent UTF-8 encoding, and consistent newline/indentation rules. Do not include nondeterministic timestamps or identifiers in the golden-trace output.
- A fixed-seed bot-only game must produce a byte-identical golden trace when run with the same code and scenario configuration.
- A game trace is the permanent, portable replay record. It must contain the engine outcomes and events needed by the viewer without requiring SQLite access.
- Write or publish a trace only after the game has completed and the trace has passed schema validation. Do not commit partial or invalid traces as replay fixtures.
- Trace files must not contain API keys, environment variables, local filesystem secrets, or other credentials.
- Treat `visibility: "private"` as an in-game agent visibility label, not as encryption or access control. Once a completed trace is published, anyone who can read that JSON file can inspect its contents. Do not publish an unfinished game trace.

## 6. JavaScript and Replay Viewer

### Technology and module organization

- Use browser-native JavaScript ES modules. Load the entry point with `<script type="module">`.
- Do not introduce TypeScript, React, Vue, a bundler, a transpiler, or a package manager solely for the viewer in v1.
- Keep trace handling and calculations separate from DOM updates. Prefer the following small module responsibilities:

  | File | Responsibility |
  |---|---|
  | `viewer/js/main.js` | Initialize the page, load the selected trace, and connect the viewer modules. |
  | `viewer/js/trace-data.js` | Load a trace, check its declared version and required fields, and expose normalized trace data to the viewer. |
  | `viewer/js/metrics.js` | Pure calculations over already validated trace events, such as display aggregates. Do not invent or independently adjudicate game outcomes. |
  | `viewer/js/render.js` | Render the message feed, resolution panel, ledger, summaries, and inline SVG chart from trace data. |
  | `viewer/js/controls.js` | Handle the round scrubber, phase selection, and game picker interactions. |

- Keep browser-specific code out of pure data and metric functions so those functions can be tested without a browser.
- Use relative asset and trace paths that work when the repository is served from a static host subpath as well as locally.
- During local development, serve the viewer over HTTP (for example, with Python's built-in static server). Do not rely on opening `index.html` through `file://` when testing module imports or JSON fetches.

### Viewer behavior and safety

- The viewer is read-only. It must not change game state, submit agent actions, call Gemini, or connect to SQLite.
- Render the engine's recorded claim-check results and promise outcomes. JavaScript may format or summarize recorded events, but it must not independently assess a claim or decide whether a promise was kept.
- Do not display private reflection events until the trace represents a completed game. Show only the author's reflections in that author's prompt during execution; the viewer may display all reflections after completion.
- Render trace-provided text safely. Prefer `textContent` and DOM element creation over inserting trace content with `innerHTML`. Never treat agent-generated messages as trusted HTML.
- Show a clear error when a trace cannot be loaded, fails validation, or uses an unsupported schema version. Do not silently render partial data as if it were complete.
- Make status understandable without color alone. Pair claim-discrepancy, broken-promise, and kept-promise colors with text labels or icons.
- Keep calculations that can be tested independently in pure functions. If a calculation's canonical formula is part of game semantics, define it in Python and record the result or required inputs in the trace rather than creating a competing JavaScript implementation.

## 7. Styling

- Use hand-written CSS with one primary stylesheet: `viewer/css/viewer.css`.
- Organize the stylesheet into clearly labeled sections: design tokens, base/reset, page layout, header and controls, message feed, resolution and ledger, charts, and responsive rules. Do not split a small number of styles into many files.
- Define colors, typography, spacing, borders, and layout values as CSS custom properties near the top of the stylesheet. Use tokens throughout component rules; do not scatter hard-coded color values.
- Preserve the approved visual system:

  | Token purpose | Value |
  |---|---|
  | Page background | `#FAF8F4` |
  | Card background | `#FFFFFF` |
  | Hairline border | `#E4DFD6` |
  | Main text | `#1F1D1A` |
  | Secondary text | `#6B665E` |
  | Government accent | `#4A6A8A` |
  | Corporation accent | `#B8862F` |
  | Activist accent | `#5F8A6B` |
  | Supply-chain Manager accent | `#B5654A` |
  | Claim-discrepancy or broken-promise status | `#A63D40` |
  | Kept-promise status | `#4F7A5A` |

- Use Source Serif 4 with Georgia fallback for editorial headings; use a system UI sans-serif stack for body text; use a monospace stack for numeric and ledger values.
- Use an 8px spacing base (8, 16, 24, 32, and 48px as the main scale). Avoid arbitrary one-off spacing values when a token fits.
- Keep the content width near 1100px, use generous body line-height, and preserve the defined single-column mobile layout.
- Use inline SVG for the trust chart. Do not add a charting library for v1.
- Preserve visible keyboard focus, readable contrast, and usable controls at narrow mobile widths.

## 8. API Routes, Authentication, and Access

- There are no application API routes in v1. Do not create REST endpoints, route handlers, or a live backend for the static replay viewer.
- The viewer loads static trace JSON files and static assets only. It does not authenticate visitors or mutate server-side data.
- There are no user accounts, sign-up flows, or per-user ownership records in v1.
- The Gemini API key is available only to the Python runtime through an environment variable, normally loaded from local `.env`. Never place it in JavaScript, HTML, CSS, a committed scenario file, a trace, or any public static asset.
- Keep `.env`, SQLite databases, checkpoints, and other local runtime data in `.gitignore`. Commit `.env.example` only with placeholder variable names and no real credentials.
- Treat published sample traces and the static viewer as public. Inspect a trace for secrets before committing or publishing it.

## 9. Data and Storage

| Data | Required location | Rules |
|---|---|---|
| In-progress graph/game state | LangGraph state checkpointed in SQLite under `data/` | Must contain enough state to resume at the correct round and phase, including private reflection notes. |
| Private reflection notes | LangGraph state/checkpoints in SQLite; also emitted as private-visibility events in the completed trace | Do not create separate per-agent JSON files. Do not put reflections in the response cache. |
| Gemini response cache | SQLite under `data/` | Key entries by the model, prompt, and generation parameters. Keep cache entries logically separate from checkpoints so the cache can be deleted without destroying resumable game state. |
| Completed game record | One versioned JSON file per game in `traces/` | Must be schema-valid, deterministic where required, portable, and sufficient for viewer replay. |
| Scenario settings | YAML or JSON files in `scenarios/` | Store the shock pool, payoff parameters, and role-to-model mapping. Do not store secrets here. |
| Credentials | Environment variables / local `.env` | Never commit or serialize credentials. |
| Viewer presentation state | Browser memory for the current page session | The viewer is read-only; it does not persist authoritative game state. |

Do not treat the response cache as durable game storage. Clearing the cache must not erase LangGraph checkpoints or reflection notes. Conversely, deleting checkpoints must not be required to refresh or clear cached provider responses.

## 10. Testing and Release Checks

### Automated Python tests

- Use pytest for unit, integration, schema, and deterministic replay tests.
- Test engine edge cases, including zero supply, over-claiming, kept and broken promises, and claims that disagree with engine truth.
- Test seeded shock reproducibility and full bot-only six-round execution.
- Test role-view filtering so an agent cannot see another agent's private resources, payoff information, or reflection notes.
- Test structured-output validation, bounded retries, deterministic fallbacks, cache hits, checkpoint recovery, and cache-only replay.
- Include a trace-contract test that exports the JSON Schema from the Pydantic trace models and validates every committed sample trace against it.
- Include a golden-trace test: the bot-only game with the fixed fixture seed must produce a byte-identical trace on repeated runs.

### Viewer verification for v1

Do not add Playwright, Cypress, or another browser-automation framework for v1. The viewer is a static, read-only trace renderer; Python contract and golden-trace tests cover its most important input and reproducibility risks. Keep a manual release checklist at `viewer/CHECKLIST.md` and run it before each release:

1. The sample trace loads with no browser-console errors.
2. The scrubber reaches rounds 1 through 6 and the appropriate phase views.
3. A factual claim discrepancy in the sample displays the recorded claimed value, true value, and discrepancy label correctly; it does not assert intent.
4. Ledger entries and displayed totals agree with the trace.
5. The layout remains usable at a narrow mobile width.

A dependency-free Node test using the built-in test runner may be added for pure JavaScript data or metric functions if those functions remain separate from the DOM. This is optional, not a v1 release requirement. Add browser automation only if a later version introduces interactions whose regressions are difficult to catch with contract tests and the manual checklist.

## 11. File Organization

Keep the top-level architecture stable. Add files inside the folder that owns the relevant responsibility; do not create parallel folders for the same concern.

| Path | Responsibility |
|---|---|
| `engine/` | Pure Python domain models and deterministic M1 game rules: state transitions, shocks, allocation, payoffs, promise evaluation, claim checks, and trace serialization. |
| `bots/` | Scripted strategies, negotiation proposals, and the complete deterministic M1 game runner. |
| `agents/` | Gemini adapter, role prompts, role-filtered views, structured-output validation, fallbacks, and reflection generation. |
| `orchestration/` | LangGraph graph, five phase nodes, checkpoints, resume, cache-only replay, and trace export coordination. |
| `scenarios/` | Versioned scenario inputs, including the M1 initial state, demand targets, and shock pool. |
| `traces/` | Versioned JSON game traces, exported trace schema, and committed replay fixtures. |
| `docs/M1_RULES.md` | Canonical M1 mechanics, payoff formulas, examples, and defaults. |
| `viewer/index.html` | Static viewer document and semantic page structure. |
| `viewer/css/viewer.css` | Viewer design tokens, layout, component styling, and responsive rules. |
| `viewer/js/` | Browser-native ES modules for trace loading, pure metrics, rendering, and controls. |
| `viewer/CHECKLIST.md` | Manual viewer release-verification checklist. |
| `data/` | Local SQLite response cache and LangGraph checkpoints; always gitignored. |
| `tests/` | pytest unit, integration, schema-contract, information-boundary, determinism, and replay tests. |
| `pyproject.toml` | Python project metadata, dependencies, and Ruff/mypy/pytest configuration. |
| `.env.example` | Placeholder names for required environment variables; never real credentials. |

## 12. Non-Negotiable Invariants

The codebase must never violate these rules:

1. **The engine owns truth.** The LLM and viewer must never set or change authoritative game state, payoffs, allocations, promise verdicts, or claim-check results.
2. **The engine stays independent.** `engine/` must not import LangGraph, Gemini SDKs, provider adapters, or database clients.
3. **All model calls use one path.** Every Gemini request must go through the single adapter and its response cache.
4. **Untrusted output is validated.** Every model response must pass the relevant Pydantic schema before use; retries are bounded and failure ends in an explicit deterministic fallback or a clear game failure.
5. **Private information is role-filtered.** An agent may see its own private information and reflections, but never another agent's private resources, payoff information, or reflections.
6. **Reflections are game state, not cache data.** They are checkpointed in LangGraph state, copied to private-visibility events in completed traces, and never stored in the disposable response cache.
7. **Trace versions are explicit.** Every trace has a schema version; incompatible changes require a version bump and updated schema-contract tests.
8. **Reproducibility is testable.** The same seed and same cached model responses must reproduce a byte-identical trace; deterministic fixtures must not contain uncontrolled time- or randomness-based values.
9. **Replay does not call the provider.** Cache-only replay must not make live Gemini requests or silently fall back to them when cache data is missing.
10. **The viewer is read-only.** It renders completed traces and recorded engine decisions; it does not run the game, adjudicate agents, or access SQLite or Gemini.
11. **Secrets never enter public artifacts.** API keys and credentials must never appear in source control, scenario files, traces, or viewer assets.
12. **A private trace label is not access control.** `visibility: "private"` controls in-game agent access and viewer presentation timing; it does not protect the contents of a published JSON file from someone who can read that file.
