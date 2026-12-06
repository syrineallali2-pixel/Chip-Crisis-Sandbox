# Architecture

## 1. Architecture overview

Chip Crisis Sandbox is a six-round, four-agent negotiation simulation. The Government, Corporation, Activist, and Supply-chain Manager negotiate over a seeded chip-shortage scenario. Gemini-powered agents propose messages, promises, and actions, while a deterministic Python engine owns the authoritative game state and decides allocations, payoffs, promise outcomes, and claim-verification outcomes.

LangGraph coordinates the five phases of each round: `shock`, `negotiate`, `commit`, `act`, and `resolve`. It checkpoints execution in SQLite so a run can resume after a failure. All Gemini calls pass through one adapter and a SQLite response cache. A completed game is exported as a versioned JSON trace. The static HTML/CSS/JavaScript viewer reads that trace and displays the negotiation, claims against engine-known values, the public commitment ledger, private reflections after the game is complete, and trust-related summaries.

The dependency direction is intentional: orchestration and agent code may depend on the engine, but the engine must not depend on an LLM provider or orchestration framework. The viewer depends on the trace format, not on Python, SQLite, Gemini, or LangGraph.

### Current implementation status

The current implementation includes M1's deterministic engine and M2's minimal
Gemini adapter, SQLite response cache/checkpointer, and six-round LangGraph
workflow. See [docs/M1_RULES.md](docs/M1_RULES.md) and
[docs/M2_NOTES.md](docs/M2_NOTES.md) for mechanics and defaults. The M1 engine
and bots remain independent of provider SDKs and LangGraph; the replay viewer
is future work.

## 2. Stack

| Layer | Technology | Responsibility |
|---|---|---|
| Application language | Python | Implements the game engine, scripted bots, agent integration, and orchestration. |
| Domain schemas and validation | Pydantic | Defines and validates game state, agent outputs, promises, actions, ledger entries, and versioned trace events. |
| Game rules | Pure Python in `engine/` | Owns seeded shocks, resource allocation, payoff calculations, promise-versus-action comparisons, claim-versus-truth comparisons, and authoritative state transitions. |
| Scripted agent baselines | Python | Provides deterministic or rule-based bots such as always-cooperate, always-defect, and tit-for-tat. |
| Agent orchestration | LangGraph | Runs the five game phases, manages typed graph state, checkpoints execution, and supports resume and cache-only replay. |
| LLM provider | Gemini through Google AI Studio | Generates role-specific negotiation messages, structured promises, actions, and private post-round reflections. Exact model IDs are selected through configuration rather than hard-coded in the architecture. |
| LLM integration | One Python Gemini adapter | Centralizes provider calls, role-to-model selection, structured-output handling, bounded retries, deterministic fallbacks, and response-cache access. |
| Persistent execution state | SQLite | Stores LangGraph checkpoints, including the in-progress game state and agents' private reflection notes. |
| LLM response cache | SQLite | Stores model responses keyed by a hash of the model, prompt, and generation parameters. The cache is disposable and is not a source of game state. |
| Game trace format | Versioned JSON | Stores the completed, replayable event record for each game, including public game events and private reflection events marked with visibility metadata. |
| Scenario configuration | YAML or JSON | Defines the scripted shock pool, payoff parameters, and configurable role-to-model mapping. |
| Replay viewer | Vanilla HTML, CSS, and JavaScript | Loads versioned JSON traces and renders the round scrubber, negotiation feed, claims-versus-truth panel, commitment ledger, trust chart, and summary metrics. No frontend build system or charting library is required. |
| Trust chart rendering | Inline SVG | Draws the viewer's trust curves without adding a charting dependency. |
| Tests | pytest | Tests schemas, game rules, edge cases, information boundaries, cache behavior, resume/replay behavior, and deterministic trace generation. |
| Secrets configuration | Environment variable loaded from local `.env` | Supplies the Gemini API key to the Python process. The `.env` file is excluded from version control and is never included in traces or viewer assets. |
| Static hosting | GitHub Pages or an equivalent static host | Serves the read-only viewer and selected completed sample traces. The exact hosting provider is not fixed. |

## 3. System boundaries

The repository is organized around the following responsibilities:

```text
chip-crisis-sandbox/
├── engine/          # Pure Python game rules and authoritative state transitions
├── bots/            # Scripted agents that interact with the engine
├── agents/          # Gemini adapter, role prompts, memory views, and output validation
├── orchestration/   # LangGraph phases, checkpointing, resume, and replay
├── scenarios/       # Shock pools, payoff parameters, and role-to-model configuration
├── traces/          # Versioned JSON game traces
├── viewer/          # Static HTML, CSS, and JavaScript replay viewer
├── data/            # Local SQLite database; excluded from version control
└── tests/           # Unit, schema, boundary, determinism, and replay tests
```

| Folder | Owns | Must not own |
|---|---|---|
| `engine/` | Pydantic domain models where appropriate; canonical game state; seeded shock selection; pro-rata allocation; payoff functions; promise/action diffing; claim/truth comparison; discrepancy recording; ledger updates; deterministic state transitions. | Gemini calls, prompts, LangGraph nodes, database access, or viewer code. The engine must remain independently testable as pure game logic. |
| `bots/` | Scripted strategies, including always-cooperate, always-defect, and tit-for-tat; conversion of engine-visible observations into proposed bot messages, promises, and actions. | Direct mutation of authoritative state or LLM-provider integration. |
| `agents/` | The single Gemini adapter; role-specific prompts; role-to-model configuration access; Pydantic validation of model responses; bounded retries and fallback proposals; construction of role-filtered prompt views; private reflection generation. | Authoritative payoff calculations, allocation decisions, or claim-verification outcomes. |
| `orchestration/` | LangGraph graph state and phase nodes for shock, negotiate, commit, act, and resolve; graph execution; SQLite checkpoint integration; interruption recovery; cache-only replay coordination; trace assembly/export. | Duplicating game rules that belong in `engine/`, or bypassing the Gemini adapter for model calls. |
| `scenarios/` | Version-controlled scenario inputs: scripted shock pool, payoff parameters, and role-to-model map. | Runtime secrets such as the Gemini API key or mutable game checkpoints. |
| `traces/` | Versioned JSON records for completed games, suitable for replay and sharing. | API keys, database files, or unversioned trace formats. |
| `viewer/` | Static trace loading and presentation; round and phase navigation; message feed; claims-versus-truth display; ledger display; completed-game reflection display; trust chart and summary metrics. | Game execution, model calls, authentication, database access, or decisions that change game outcomes. |
| `data/` | Local SQLite database containing LangGraph checkpoints and the LLM response cache. | Shareable trace artifacts, scenario configuration, or secrets committed to the repository. The directory is gitignored. |
| `tests/` | Tests for each layer and tests that enforce the boundaries between layers. | Production game rules or runtime application behavior. |

### Dependency rules

- `engine/` imports neither `agents/` nor `orchestration/`, and does not import LangGraph or any LLM SDK.
- `orchestration/` and `agents/` may import and use `engine/` models and rules.
- `bots/` uses engine-defined observations and action contracts; it does not bypass the engine to modify state.
- Every Gemini request is routed through the one adapter in `agents/`.
- `viewer/` consumes the versioned trace contract only. It does not connect to the Python process or SQLite.

## 4. Storage model

| Data | Location | Persistence and purpose |
|---|---|---|
| In-progress LangGraph state | SQLite in `data/` | Checkpointed graph state used to resume an interrupted game at the correct point. This includes the current round and phase state required by the graph. |
| Private agent reflection notes during execution | LangGraph state, checkpointed in SQLite | Reflections are game state, not cache entries. Keeping them in graph state means they are restored with the matching checkpoint when a game resumes. Each agent's prompt receives only that agent's own reflection notes. |
| LLM response cache | SQLite in `data/` | Caches provider responses using a hash of the model, prompt, and generation parameters. It avoids repeat provider calls and enables cache-only replay. It is disposable and safe to delete without deleting game state. Reflections must never be stored in this cache. |
| Completed game record | One versioned JSON trace per game in `traces/` | Permanent, portable record read by the replay viewer and usable by replay/evaluation tooling without querying SQLite. The trace includes the events needed to reconstruct the game, including claims, engine-known values, actions, ledger outcomes, and reflection events. |
| Reflection events in the trace | Versioned JSON trace in `traces/` | Each reflection is emitted as a trace event with `visibility: "private"`, its author role, and its round. The viewer reveals these reflections only for a completed game; an agent prompt receives only the author's own reflections. |
| Scenario definitions | YAML or JSON files in `scenarios/` | Holds the shock pool, payoff parameters, and role-to-model mapping. These are configuration inputs, not mutable execution state. |
| Gemini credentials | Environment variable, loaded locally from `.env` | Secret used by the Python process for provider access. `.env` is gitignored. Credentials are not copied into SQLite cache records, traces, logs intended for sharing, or viewer files. |

### Storage rules

1. SQLite is the persistence layer for active execution state and model-response caching; these are separate kinds of data even if they share one database file.
2. Reflection notes live in LangGraph state and therefore in its SQLite checkpoints. They are not stored in the disposable response cache.
3. Reflection notes are also emitted into the completed trace as private events so the viewer and offline replay/evaluation tools can inspect them after the game ends.
4. The JSON trace is the portable record for sharing and replay. The SQLite database is not required by the static viewer.
5. The viewer must not expose private reflection events from an in-progress game. The intended public demo flow loads completed traces.
6. `data/` and `.env` are excluded from version control. Only intentionally selected, sanitized trace artifacts and scenario files are committed.

## 5. Authentication and access model

### Users and ownership

- The application has no user accounts, sign-up, login, or user-session system.
- The replay viewer is public and read-only. Anyone with the viewer link can open the sample game or another trace made available by the deployment.
- There is no application-level per-user ownership model or multi-tenant isolation. Local files and the environment in which a game is run are controlled by the person operating that environment.
- The viewer cannot start, modify, or control a game. It only reads trace files.

### Gemini credentials

- The Gemini API key is supplied to the Python runtime through an environment variable, typically loaded from a local `.env` file.
- `.env` is gitignored and must never be committed.
- The key is used by the Python Gemini adapter only. It is never embedded in frontend JavaScript, static assets, trace JSON, or public configuration.
- The browser viewer does not call Gemini and does not need the API key.

### Trace visibility

- Negotiation events and the commitment ledger are part of the public game record as defined by the game design.
- Reflection events are tagged `visibility: "private"` and include an author role and round.
- During a game, an agent receives only its own reflection notes. The replay viewer reveals the complete set of reflections only after the game is finished.
- Because completed traces are shareable artifacts, private reflection contents are intentionally disclosed to viewers after completion. No API credentials or other runtime secrets may appear in those traces.

## 6. Agent, AI, and execution model

### Agents

The simulation contains four stakeholder agents:

| Role | Model assignment |
|---|---|
| Government | Selected through the role-to-model configuration. |
| Corporation | Selected through the role-to-model configuration. |
| Activist | Selected through the role-to-model configuration. |
| Supply-chain Manager | Selected through the role-to-model configuration. |

The role-to-model map is configuration-driven. Model identifiers are not hard-coded into role logic, so models can be changed or rotated across roles without changing the engine.

### Agent information boundaries

Each agent's prompt is constructed from a role-filtered view. An agent may receive:

- Public game information and the public commitment ledger.
- Its own private resources and payoff information.
- Its own private reflection notes from prior rounds.
- The previous round's transcript, limited to information that the agent is allowed to see.

An agent must not receive another role's private resources, payoff parameters, or private reflection notes. Prompt construction is responsible for enforcing these visibility boundaries before data is sent to Gemini.

### Model output handling

1. The orchestration layer requests a proposal from an agent through the single Gemini adapter.
2. The adapter selects the model using the configured role-to-model mapping and checks the SQLite response cache.
3. On a cache miss, the adapter calls Gemini and stores the response in the cache.
4. Model output is parsed and validated against the relevant Pydantic schema.
5. Invalid output receives only a bounded number of retries. If validation still fails, the system uses a deterministic fallback rather than allowing malformed output into the engine.
6. The agent can propose messages, promises, and actions. It cannot directly mutate authoritative game state or decide its own payoff or claim-verification outcome.

### Round execution

Each game runs for six rounds. Each round follows this phase order:

1. **Shock:** the engine draws the round's shock from the scripted pool using the game's seed.
2. **Negotiate:** the four agents exchange messages. Each agent receives two negotiation turns per round.
3. **Commit:** agents submit structured promises. Promises are recorded in the ledger but are not enforced by the engine.
4. **Act:** agents submit structured actions for the round.
5. **Resolve:** the engine applies the game rules, computes allocation and payoffs, compares promises with actions, compares claims with ground truth without inferring intent, updates the ledger, and records the round outcome.

After each resolve phase, private reflection notes are generated for the agents and added to LangGraph state. Each note is checkpointed with the game state and emitted as a private trace event with its author role and round.

### Deterministic engine and LLM responsibilities

The deterministic engine is authoritative for:

- Game state and state transitions.
- Seeded shock selection.
- Resource allocation, including pro-rata allocation.
- Payoff calculations.
- Promise-versus-action comparisons and commitment outcomes.
- Claim-versus-truth comparisons and factual discrepancy results, without attributing intent.
- Ledger updates and other game outcomes.

The LLM is responsible only for proposing agent messages, structured promises, structured actions, and private reflections. It does not calculate or overwrite authoritative game outcomes.

### Replay and recovery

- LangGraph checkpoints allow an interrupted game to resume with its saved state, including reflection notes.
- The response cache stores model responses independently from game state.
- Cache-only replay uses the same seed and cached model responses without making new provider calls.
- With the same seed and the same cached responses, trace generation must be deterministic and produce a byte-identical trace.
- Scripted bots provide non-LLM baselines for engine testing and later behavioral comparisons.

There is no separate background-worker or scheduled-task system in the v1 architecture. Game progression is coordinated by the LangGraph workflow.

## 7. Invariants

The following are mandatory architectural rules. Tests should enforce them wherever practical.

1. **The engine is the sole source of truth.** No LLM response may directly change authoritative game state, resource allocation, payoff values, promise outcomes, or claim-verification outcomes.
2. **The engine stays independent.** Code in `engine/` must never import LangGraph, an LLM SDK, the Gemini adapter, or orchestration code.
3. **Every model call uses the single adapter and cache.** No agent, graph node, or other module may call the Gemini SDK directly or bypass the response cache.
4. **Every model output is schema-validated.** Invalid output must trigger bounded retries and then a deterministic fallback; malformed model output must never be applied as an action, promise, or message record that violates its schema.
5. **Private information is role-isolated.** An agent must never receive another agent's private resources, payoff information, or reflection notes. Prompt views must be filtered by author role before model invocation.
6. **Reflections are game state, not cache data.** Reflection notes must be stored in LangGraph state and checkpointed in SQLite. They must never be stored only in the disposable response cache.
7. **Reflection trace events carry visibility metadata.** Every reflection event must include `visibility: "private"`, its author role, and its round. The viewer must reveal all agents' reflections only from a completed game, while each agent's prompt receives only its own notes.
8. **Promise tracking does not enforce promises.** The engine records promises and compares them with subsequent actions, but it does not force an agent to fulfill a promise.
9. **Seeded execution is reproducible.** The same seed and the same cached LLM responses must produce a byte-identical serialized trace. Serialization must not introduce run-dependent values that break this guarantee.
10. **The trace format is versioned.** Every trace declares its schema version. A breaking trace-schema change requires a version bump, and the viewer must handle the version it reads explicitly.
11. **The role-to-model map is configurable.** Role/model assignments must come from scenario configuration, not from model IDs embedded in agent or engine logic.
12. **Secrets never enter shareable artifacts.** Gemini credentials must not appear in source control, scenario files, response-cache keys or values, trace JSON, frontend code, or static viewer assets.
13. **The viewer is read-only.** Viewer code may display trace contents but must not execute game logic, call Gemini, mutate a game, or require access to SQLite.

## 8. Explicitly deferred or not specified

The following details are not fixed by the current architecture decisions and must not be silently assumed during implementation:

- **Trust calculation:** trust scoring is deferred and is not implemented in M1. Any future formula must be explicitly specified; claim discrepancies must not be treated as proof of intent.
- **Container deployment:** Docker was mentioned in the planning notes, but the container layout, build configuration, Compose setup, and persistent-volume mounts have not been specified here. The storage paths above describe the application-level locations, not a finalized Docker deployment.
- **Game-launch interface:** the architecture defines the game workflow and output artifacts, but does not yet select a CLI, notebook, or other interface for starting a run.
- **Static hosting provider:** GitHub Pages is the intended option, but an alternative static host may be used; no backend service is part of the v1 viewer design.
- **Exact Gemini model IDs:** select valid model IDs from the provider's available model list when configuring the roles. The architecture deliberately does not freeze model names.
- **Trace publication mechanics:** completed traces are the viewer's inputs. The exact file-writing or publication mechanism for ensuring a trace is not exposed as completed before finalization remains an implementation detail.

These open details do not change the core boundary: the Python engine owns game truth, LangGraph owns resumable execution, SQLite stores checkpoints and disposable response cache entries, versioned JSON traces are the shareable records, and the static viewer reads completed traces only.
