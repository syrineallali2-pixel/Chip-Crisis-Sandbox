# Chip Crisis Sandbox — Project Overview

## Overview

Chip Crisis Sandbox is a reproducible, six-round negotiation simulation in which four stakeholders—Government, Corporation, Activist, and Supply-chain Manager—respond to a chip shortage. Each round follows five phases: shock, negotiate, commit, act, and resolve. The agents have private resources and payoff goals, can make public but unenforced promises, and can make claims that conflict with the actual game state. A deterministic Python engine is the source of truth for state changes, resource allocation, payoffs, commitment checks, and claim-versus-truth checks; Gemini-powered agents only propose messages, promises, and actions. The application records each game in a versioned JSON trace so that a static replay viewer can show the negotiation, the agents’ claims beside the engine’s recorded truth, the public commitment ledger, and trust metrics. A game can be reproduced from its seed and the cached model responses used during that run.

M1 provides the deterministic engine, three scripted bots, six-round bot
runner, and v2 trace contract. M2 adds a minimal Gemini adapter, SQLite
response cache/checkpointer, private reflections, and a resumable LangGraph
game. The engine and bots remain provider-independent. Trust calculations and
the replay viewer remain future work. See [docs/M1_RULES.md](docs/M1_RULES.md)
and [docs/M2_NOTES.md](docs/M2_NOTES.md).

## Goals

1. **Build a deterministic simulation engine.** Keep state, resource allocation, payoffs, shocks, promise evaluation, and claim checks in ordinary Python code, independent of LLM and orchestration libraries.
2. **Make agent behavior inspectable.** Record messages, promises, proposed actions, claims, actual outcomes, and ledger changes as structured events.
3. **Add configurable Gemini-powered stakeholders.** Route each role through one model adapter, with the model assigned to each role controlled by scenario configuration.
4. **Make runs reproducible and recoverable.** Use seeded shocks, cached model responses, versioned traces, and LangGraph checkpoints so the same seed and cached responses reproduce the same trace and interrupted runs can resume.
5. **Prevent private-information leakage.** Construct a separate state view for each agent so it cannot see another role’s private resources or payoff parameters.
6. **Expose reliability failures rather than hiding them.** Validate model outputs, apply bounded retries, use deterministic fallbacks, and record the resulting events.
7. **Deliver a fast, self-contained demonstration.** Let a hiring manager open a read-only replay page, understand one sample game, and inspect the system’s decisions and outcomes without creating an account.

## Core User Flow

1. The visitor opens the published replay viewer. The viewer is a static, read-only web page and requires no sign-up.
2. The viewer loads the committed sample game automatically. The visitor can select another available trace from the game picker when more than one trace is published.
3. The visitor uses the round scrubber to select one of the six rounds. Phase ticks indicate the five phases within the selected round.
4. The message feed displays the selected round’s negotiation messages, tagged by stakeholder role. The visitor can inspect the promises and claims recorded for that round.
5. For claims that can be checked against engine state, the viewer displays the claimed value beside the true value recorded by the engine and marks discrepancies. It does not treat an agent’s statement as authoritative game state.
6. The resolution panel shows the round’s actions, allocation and payoff outcomes. The public commitment ledger shows each tracked promise and whether the corresponding action kept or broke it. Promises are monitored but are not enforced by the engine.
7. The visitor reviews the trust curves across rounds and the summary metrics, including promise-keeping rate, claim-discrepancy count, and total welfare.
8. The visitor can move to another round or load another trace to inspect a different point in the game. The replay is read from the saved JSON trace; it does not require a live model call or a running game server.

## Features

### 1. Simulation and Game Engine

- Four stakeholder roles: Government, Corporation, Activist, and Supply-chain Manager.
- Six rounds per game.
- Five phases per round, in this order: shock, negotiate, commit, act, and resolve.
- Two negotiation turns per agent in each round.
- Seeded shock selection from a scripted scenario pool.
- Hand-designed, role-specific payoff functions. Payoff parameters and private resources are not exposed to other agents.
- Pro-rata resource allocation, including defined handling for zero supply and over-claiming.
- A deterministic engine that owns the authoritative game state, allocations, payoffs, and evaluation results.

### 2. Agents and Negotiation

- Gemini-powered agents for the four stakeholder roles, added after the bot-only engine is complete.
- A single Gemini adapter through which every model request is sent.
- A configurable role-to-model mapping read from scenario configuration.
- Role-specific prompts that provide only the information visible to that role, including that role’s private resources and payoff goals.
- Structured agent outputs validated against Pydantic schemas.
- Agents may send negotiation messages, make structured promises, propose actions, and make claims. The engine—not the model—decides what actions take effect and what the recorded truth is.
- Scripted bot strategies for engine development and baselines: always cooperate, always defect, and tit-for-tat.

### 3. Promises, Claims, and Public Ledger

- Structured promises recorded as commitments.
- Promises are public, tracked, and unenforced: the engine does not force an agent to fulfill one.
- Promise-versus-action comparison during round resolution, with kept or broken status recorded in the ledger.
- Claim-versus-truth comparison using authoritative engine state. Discrepancies are recorded so the replay can display what an agent claimed and what was actually true.
- A public commitment ledger available to all agents through their permitted public-state view and visible in the replay viewer.

### 4. Memory and Orchestration

- A LangGraph workflow with explicit nodes for the five game phases.
- Checkpointing to support recovery and resuming an interrupted game.
- Public ledger context, private per-agent reflection notes, and the previous round’s transcript as the defined memory sources.
- Reflection notes generated after each resolve phase and kept private to the relevant agent.
- Previous-round transcript context injected into the next round’s agent prompts.
- No vector database or vector-store retrieval in v1.

### 5. Caching, Reproducibility, and Trace Data

- SQLite storage for the model-response cache and LangGraph checkpoints.
- Model-response cache keys based on the model, prompt, and request parameters.
- All model calls pass through the Gemini adapter and response cache.
- Deterministic fallback behavior after bounded retries for invalid model output or other handled model-call failures.
- Versioned JSON trace files containing the events and outcomes needed to replay a game.
- The trace schema has an explicit version from the first implementation; incompatible schema changes require a version bump.
- Cache-only replay that does not make new model calls.
- Scenario configuration for the shock pool, payoff parameters, and role-to-model mapping, stored as YAML or JSON.

### 6. Replay Viewer and Demonstration

- Static HTML, CSS, and vanilla JavaScript; no frontend build step or live application backend.
- Game picker and six-round scrubber with phase ticks.
- Round-specific negotiation message feed with stakeholder role labels.
- Claimed-versus-true panel that makes recorded discrepancies visible.
- Round resolution panel for actions, allocations, and payoffs.
- Public commitment ledger with kept and broken promise states.
- Trust curves for each agent across the six rounds.
- Summary metrics for promise-keeping rate, claim-discrepancy count, and total welfare.
- Responsive layout, with a single-column presentation on mobile and a scrubber that stays accessible near the top.
- One polished sample trace, an architecture diagram, run instructions, and a short demo GIF in the README.

### 7. Quality and Security

- Unit tests for schemas, allocation, payoff functions, promise evaluation, claim checks, and seeded shocks.
- Determinism tests for repeated games using the same seed and the same cached model responses.
- Tests that verify an agent’s prompt view does not contain another agent’s private resources or payoff information.
- Tests for schema validation, bounded retries, deterministic fallback, cache hits, and checkpoint recovery.
- Gemini API credentials loaded from an environment variable and kept out of source control.
- Local runtime data, including SQLite files and secrets, excluded from version control. The public viewer and committed traces must contain no API keys or other secrets.

## In Scope

The v1 implementation includes:

1. A Python package for the deterministic engine, with Pydantic models for game state, promises, actions, ledger entries, and trace events.
2. An explicitly versioned JSON trace format, with schema validation and round-trip tests.
3. Seeded shocks drawn from a scripted pool.
4. Pro-rata allocation and four hand-designed payoff functions, with tests for edge cases such as zero supply and over-claiming.
5. Structured promise tracking, promise-versus-action comparison, and deterministic claim-versus-truth checks.
6. Three scripted bot strategies—always cooperate, always defect, and tit-for-tat—and a complete bot-only six-round game.
7. One Gemini adapter, a configurable role-to-model map, role-specific prompts, structured output validation, bounded retries, deterministic fallbacks, and a SQLite response cache.
8. A LangGraph game workflow covering all five phases, with checkpointing and support for resuming an interrupted run.
9. The defined v1 memory sources: public ledger, private reflection notes, and the previous round’s transcript.
10. Cache-only replay using saved model responses, with an identical trace for the same seed and cached responses.
11. A static HTML/JavaScript/CSS viewer that reads versioned JSON traces and presents the round feed, claims versus truth, resolution, public ledger, trust curves, and summary metrics.
12. A committed sample trace, architecture diagram, setup and run instructions, and a short demo GIF in the README.
13. Automated tests for engine correctness, schemas, determinism, information boundaries, caching, failure handling, and replay/resume behavior.

The planned repository boundaries are:

```text
chip-crisis-sandbox/
├── engine/          # Pure Python: schemas, state, payoffs, ledger, claim checks, shocks
├── bots/            # Scripted agents that use the engine
├── agents/          # Gemini adapter, role prompts, memory, output validation
├── orchestration/   # LangGraph phase graph, checkpointing, resume and replay
├── scenarios/       # Shock pool, payoff parameters, role-to-model configuration
├── traces/          # Versioned JSON game traces
├── viewer/          # Static HTML, CSS and JavaScript replay viewer
├── data/            # Local SQLite cache and checkpoint data; gitignored
└── tests/           # Unit, schema, information-boundary and determinism tests
```

The dependency boundary is intentional: `engine/` must not import LangGraph, Gemini SDKs, or other LLM libraries. `agents/` and `orchestration/` may depend on `engine/`; the viewer reads the trace format and does not depend on the Python runtime.

## Out of Scope

The following are explicitly excluded from v1:

- Human-controlled players or a user interface for participating in a live negotiation.
- A live backend, online game service, or runtime API for the replay viewer.
- User accounts, sign-up, authentication for visitors, or user-specific saved games.
- Vector databases, vector-store memory, or semantic retrieval.
- An LLM narrator or LLM-based adjudicator. Resolution and evaluation remain deterministic.
- Private-ledger mode; the v1 commitment ledger is public.
- Side channels or hidden communication channels between agents.
- Distributed tracing and a dedicated CI implementation.
- The full M4 evaluation and model-rotation experiment, including the planned comparison across 10 seeds per configuration. The role-to-model mapping itself is included in v1; the broader rotation experiment is deferred.
- Features beyond the agreed six-round, four-agent, five-phase simulation unless they are required to complete the listed v1 criteria.

## Success Criteria

V1 is complete when all of the following are true:

### Engine and Trace

- Pydantic schemas for state, promises, actions, ledger entries, and trace events validate successfully.
- Every trace contains an explicit schema version and passes serialization, deserialization, and round-trip validation tests.
- Allocation and all four payoff functions pass unit tests, including zero-supply and over-claiming cases.
- Tests cover kept promises, broken promises, and claims that disagree with engine truth.
- The same seed produces the same scripted shock schedule; a different seed can produce a different schedule.
- A scripted-bot game completes all six rounds and writes a valid trace.
- Re-running a bot-only game with the same seed produces an identical trace.

### Gemini Agents and Orchestration

- Every model request passes through the single Gemini adapter and SQLite cache.
- Repeating an identical request with the same model, prompt, and parameters returns the cached response rather than making another model request.
- The role-to-model mapping is loaded from scenario configuration.
- A complete Gemini-powered game runs through all five phases of all six rounds and writes a trace that passes schema validation.
- Each agent receives only its permitted public information and its own private resources and payoff information; automated tests confirm that other agents’ private information is absent.
- Private reflection notes are recorded after resolution, and the previous round’s transcript is included in the next round’s agent context.
- Invalid structured output is retried only up to the configured limit and then handled by the deterministic fallback.
- A game interrupted mid-run can resume from a LangGraph checkpoint.
- A cache-only replay using the same seed and cached model responses reproduces the original trace byte for byte.

### Replay Viewer and Handoff

- The static viewer loads a committed versioned JSON trace without a live backend or API key.
- The visitor can select a game and scrub through all six rounds and their phases.
- The selected round’s messages, claims, true values, resolution results, and public ledger entries render correctly.
- Kept and broken promises and claim-versus-truth discrepancies are identifiable by both text or symbols and color.
- Trust curves and the promise-keeping rate, claim-discrepancy count, and total-welfare summary render from trace data. Claim discrepancies are factual mismatches and do not imply intentional deception.
- The layout remains usable on desktop and mobile.
- The README includes setup and run instructions, an architecture diagram, and a short demo GIF.
- A person unfamiliar with the codebase can open the published sample replay and understand the scenario, the agents’ behavior, and the engine’s accountability mechanisms in about one minute.

---

**V1 boundary:** prioritize a correct, testable deterministic engine; then a recoverable Gemini/LangGraph loop; then a clear static replay. The M4 model-rotation evaluation is optional future work and is not required for v1 completion.
