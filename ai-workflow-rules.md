# AI Workflow Rules

These rules govern how an AI coding agent must work on Chip Crisis Sandbox. Follow them for every planning, implementation, debugging, testing, and documentation task.

## 1. Follow the Specifications

1. Read `project-overview.md`, `architecture.md`, `code-standards.md`, and this file before starting implementation work.
2. Inspect the current repository, relevant source files, tests, and configuration before proposing or changing code. Do not assume that the repository matches an earlier description.
3. Treat `project-overview.md` as the authority for product behavior and v1 scope. Treat `architecture.md` as the authority for system boundaries, data ownership, storage, and architectural invariants. Treat `code-standards.md` as the authority for implementation conventions and tooling.
4. Apply the user's latest explicit decisions when they clearly revise an earlier decision. Update the affected specification documents as part of that approved change.
5. Stop and ask the user when two specifications conflict and no later explicit decision resolves the conflict. Do not silently choose one document over another.
6. Implement the documented requirements. Do not add product behavior, hidden features, extra abstractions, dependencies, services, or infrastructure that the specifications do not require.
7. Preserve the one-way dependency boundaries: `orchestration/` and `agents/` may use `engine/`; `engine/` must remain independent of LLM SDKs, LangGraph, provider adapters, and database clients; `viewer/` must consume versioned traces rather than runtime game state.

## 2. Work Incrementally

1. Work on one approved implementation unit at a time.
2. Use the project build order unless the user explicitly changes it:
   1. Pydantic domain schemas and versioned trace format.
   2. Allocation and payoff functions.
   3. Promise ledger, promise-versus-action comparison, and claim-versus-truth checks.
   4. Seeded shock generation.
   5. Scripted bots and a complete deterministic six-round game.
   6. Gemini adapter, role-to-model configuration, structured output validation, retries, fallbacks, and SQLite response cache.
   7. LangGraph workflow for the five phases and checkpointing.
   8. Private reflections, previous-round transcript context, and role-filtered memory views.
   9. Failure recovery, resume, and cache-only replay.
   10. Static replay viewer.
   11. README, architecture diagram, and polished sample demonstration.
3. Do not start a later unit merely because its implementation seems convenient while the current unit is incomplete.
4. Before coding, state the unit being implemented, its boundaries, and its acceptance criteria. Use the acceptance criteria already recorded in the specifications; do not invent new product criteria.
5. Make the smallest code change that completes the current unit. Avoid unrelated cleanup, renaming, formatting churn, and broad refactoring.
6. Keep each change within the folders that own the affected responsibility. When a change genuinely crosses boundaries, split it into ordered substeps and verify each substep before continuing.
7. Do not combine an implementation task with speculative future improvements. Record a useful out-of-scope idea separately and leave the code unchanged.
8. Do not mark a unit complete until its acceptance criteria pass and its documentation is current.

## 3. Control Scope and Avoid Speculation

1. Implement only the feature or correction requested in the current task and the requirements necessary to complete it.
2. Do not add a live backend, application API routes, user accounts, authentication, human players, vector-store memory, a private-ledger mode, side channels, an LLM narrator, tracing infrastructure, CI pipelines, or a background worker queue to v1.
3. Do not add Playwright, Cypress, a frontend framework, a frontend build system, a UI component library, or a charting dependency to v1.
4. Keep the viewer static, read-only, and limited to rendering completed versioned JSON traces. Use vanilla HTML, CSS, and JavaScript modules.
5. Keep the trust chart as inline SVG. Do not reproduce engine payoff, allocation, promise-evaluation, trust, or lie-detection rules in JavaScript.
6. Keep the four roles, six rounds, five ordered phases, and two negotiation turns per agent per round unless the user explicitly approves a change.
7. Keep the public ledger and seeded scripted shock pool as specified. Do not introduce a private-ledger mode or a different shock-generation design.
8. Do not implement the deferred M4 role-rotation experiment as part of v1. Keep the role-to-model mapping configurable, but do not build the comparative rotation experiment unless explicitly requested.
9. Do not assume Docker is required. Do not add container files or deployment infrastructure until the user resolves and approves that requirement.
10. Do not select or hard-code Gemini model identifiers from memory or an outdated example. Verify the current official model identifier when model selection is requested, and ask the user to approve the intended role-to-model mapping when it has not been specified.
11. Do not add a new runtime or development dependency without explaining why the current stack cannot meet the approved requirement and obtaining the user's approval. Add only dependencies that the user has approved.
12. Do not replace a missing requirement with a convenient default and present it as an agreed decision.

## 4. Split Work into Smaller Steps When Required

Split the task before implementation when any of these conditions applies:

- The task changes more than one independently testable responsibility or more than one major architectural layer.
- A schema or trace-format change affects producers, persistence, fixtures, and the viewer.
- A change affects private-information boundaries, checkpoint recovery, cache behavior, determinism, or another non-negotiable invariant.
- A task contains multiple acceptance criteria that can be implemented and verified independently.
- A single change would require a large rewrite, a broad dependency update, or unrelated file modifications.
- The requirements cannot be tested meaningfully until an intermediate component exists.

For a split task:

1. List the ordered substeps and identify the dependency between them.
2. Complete and verify the earliest independently useful substep first.
3. Keep intermediate code coherent and testable. Do not leave the repository in a knowingly broken state while moving to an unrelated task.
4. Stop at the requested boundary. Do not continue into the next substep unless the user requested the complete sequence or has already authorized it.

## 5. Handle Missing, Ambiguous, or Conflicting Requirements

1. Search the four project documents, relevant code, tests, scenario files, and existing trace examples before asking the user a question.
2. Distinguish a genuinely specified behavior from an implementation detail. Existing code is evidence of current behavior; it is not automatically approval to preserve a bug or expand scope.
3. If an unresolved choice affects product behavior, game rules, payoff mathematics, allocation semantics, trust calculation, privacy, trace structure, persistence, model selection, dependencies, deployment, or compatibility, stop the affected work and ask the user.
4. Ask one focused question at a time. State the exact decision needed, why it matters, and concise alternatives when alternatives are known.
5. Do not guess formulas, thresholds, resource values, shock probabilities, trust-weighting rules, retry counts, fallback outcomes, cache-expiration rules, model IDs, or trace compatibility behavior.
6. Do not invent unspecified behavior merely to make a test pass. Do not weaken or rewrite an acceptance criterion to fit an implementation.
7. If one part is blocked by an unresolved decision, continue only with independent work whose requirements are already clear. Do not implement the blocked behavior behind an assumed default.
8. Record the user's answer in the relevant specification before relying on it in later units.
9. If the repository contains a behavior that conflicts with an approved specification, report the conflict and propose the smallest correction. Do not silently treat the existing implementation as the new specification.

## 6. Protect Sensitive and Controlled Files

Do not modify, delete, overwrite, or regenerate the following without explicit user instruction or as a necessary, clearly scoped part of an approved unit:

- `project-overview.md`, `architecture.md`, `code-standards.md`, and `ai-workflow-rules.md`. Change these only to record an approved decision or to keep documentation accurate after an approved implementation change.
- Existing committed files in `traces/`, especially the golden trace and polished demo trace. Regenerate or replace them only when the task includes the relevant trace/schema change; preserve a reviewable explanation of why the fixture changed.
- Runtime contents of `data/`, including SQLite databases, response caches, and LangGraph checkpoints. Never delete them as routine cleanup or to make a test pass.
- `.env` files, credentials, API keys, local secrets, and user-specific configuration. Never read secrets into logs, copy them into source files, or modify them as part of an unrelated task.
- Dependency declarations and lockfiles, including `pyproject.toml` and any lockfile. Change dependencies only as part of an approved dependency decision; do not perform broad upgrades opportunistically.
- Generated artifacts. Edit their source definition and regenerate them through the documented process rather than hand-editing generated output. Do not overwrite generated output unless the task requires regeneration.

The v1 project does not define or use a generated UI component library. Do not introduce one. If generated UI components or a generated component library are added in a later, approved scope change, treat the generated files as read-only and modify their source templates or configuration instead.

When an approved task requires changing a protected file, change only the relevant portion, preserve unrelated content, and report the change explicitly.

## 7. Preserve AI, Memory, and Data Boundaries

1. Keep `engine/` deterministic and independent of Gemini, LangGraph, database clients, and provider-specific code.
2. Route every Gemini request through the single adapter in `agents/`. Do not instantiate or call the Gemini SDK from prompts, graph nodes, bots, the engine, or the viewer.
3. Validate every model response with its Pydantic schema before using it. Apply the configured bounded retry policy and the specified deterministic fallback; never retry indefinitely or silently accept malformed output.
4. Treat agent messages, promises, claims, and actions as proposals. Let the engine determine accepted state changes, allocations, payoffs, promise verdicts, and claim-versus-truth verdicts.
5. Build a separate role-filtered prompt view for each agent. Include public information and only that agent's own private resources, payoff information, and reflection notes.
6. Keep the v1 memory inputs limited to the public ledger, each agent's own private reflection notes, and the previous round's transcript. Do not add vector retrieval or unrelated history.
7. Store reflections in LangGraph state so SQLite checkpoints preserve them across crashes and resumes. Emit corresponding trace events with `visibility: "private"`, the author role, and the round.
8. Never store reflection notes in the disposable model-response cache. Keep response-cache data logically separate from durable checkpointed game state.
9. Show all private reflection events in the viewer only after the game has finished. Do not expose one agent's reflections in another agent's prompt during a game.
10. Treat `visibility: "private"` as an application-level visibility label, not encryption or access control. Do not claim that a published JSON trace keeps its private-labelled contents secret from someone who can read the file.
11. In cache-only replay, do not make live Gemini calls. Fail clearly when a required cached response is missing; do not silently switch to live mode.
12. Keep the trace sufficient to replay and inspect a completed game without access to SQLite, checkpoints, or the Gemini provider.

## 8. Maintain Determinism and Trace Compatibility

1. Pass seeded randomness explicitly. Never use unseeded global randomness in game logic.
2. Keep event ordering, serialization, and identifier generation stable. Do not put wall-clock timestamps, random UUIDs, or other nondeterministic values into fields that affect the golden trace.
3. Preserve the reproducibility contract: the same seed and the same cached model responses must produce a byte-identical trace.
4. Keep the trace schema explicitly versioned from the first implementation. Do not make an incompatible schema change without incrementing the schema version.
5. When changing the trace contract, update the Pydantic models, exported JSON Schema, schema-contract tests, affected fixtures, and viewer compatibility in the same approved unit or in explicitly ordered substeps.
6. Validate every committed sample trace against the JSON Schema exported from the Pydantic trace models.
7. Never change a golden trace merely to silence a failing test. First identify whether the implementation, schema, scenario, or expected fixture is wrong; then follow the approved correction path.
8. Keep the viewer a consumer of trace data. Do not let it infer authoritative facts that are absent from the trace or independently adjudicate the game.

## 9. Keep Documentation in Sync

1. Update documentation in the same task whenever an approved implementation change alters documented behavior, interfaces, storage, dependencies, commands, folder ownership, security boundaries, or verification steps.
2. Update `project-overview.md` when an approved decision changes v1 goals, user flow, features, scope, or success criteria.
3. Update `architecture.md` when an approved change affects component responsibilities, dependency direction, state ownership, storage, orchestration, authentication/access, or architectural invariants.
4. Update `code-standards.md` when an approved change affects languages, tools, formatting, typing, testing, file organization, or implementation conventions.
5. Update this file only when the user changes the coding-agent workflow or explicitly asks to revise these rules.
6. Update `README.md` when implementation changes alter setup, configuration, run commands, replay instructions, or release procedures.
7. Keep documentation factual. Do not document planned behavior as implemented behavior. Mark incomplete or deferred work as such.
8. When a trace schema changes, update the schema version and all contract documentation and fixtures affected by that change.
9. Do not make unrelated editorial rewrites while updating documentation. Preserve the existing structure and change only what the implementation requires.

## 10. Verify Before Moving to the Next Unit

Complete this checklist for every implementation unit:

1. **Scope:** Confirm that the diff contains only files needed for the current unit. Remove unrelated edits and temporary debug code.
2. **Boundaries:** Confirm that imports and data flow preserve the ownership rules in `architecture.md`. In particular, verify that `engine/` remains free of LLM, LangGraph, and database dependencies.
3. **Types and validation:** Confirm that public Python functions have type annotations and that external or persisted inputs are validated at their boundaries with the applicable Pydantic models.
4. **Targeted tests:** Run the tests for the changed behavior, including relevant edge cases and failure paths.
5. **Full Python suite:** Run the complete pytest suite before declaring the unit complete.
6. **Lint and format:** Run the configured Ruff lint and format checks. Do not leave new lint or formatting failures.
7. **Static typing:** Run the configured mypy checks for the areas covered by the project configuration. Do not hide new errors with broad suppressions.
8. **Trace contract:** When trace models, serialization, or committed traces change, export the JSON Schema and run the trace-contract test against every committed sample trace.
9. **Determinism:** When engine rules, seeded shocks, bots, or trace output change, run the fixed-seed golden-trace test and confirm byte-identical output where required.
10. **Privacy:** When prompts, role views, or memory change, run tests proving that agents cannot see other roles' private resources, payoff information, or reflections.
11. **Recovery and cache:** When orchestration, checkpoints, or the adapter change, test bounded retries, fallback behavior, cache hits, cache-only replay, and crash-resume behavior as applicable.
12. **Viewer:** Before a viewer release, complete every item in `viewer/CHECKLIST.md`: load the sample without console errors; scrub rounds 1–6 and phases; verify the known claimed-versus-true discrepancy; compare ledger totals with the trace; and inspect the narrow mobile layout.
13. **Secrets:** Check the diff and any trace being committed for API keys, credentials, environment values, local paths that expose secrets, or other private material.
14. **Documentation:** Confirm that all affected documentation describes the implementation that now exists.
15. **Final diff:** Inspect the final diff and changed-file list. Confirm that no protected file, runtime database, checkpoint, or unrelated fixture was changed unexpectedly.

Do not claim a check passed unless you ran it and observed a passing result. If a check cannot run, state the exact command, the blocker, and which verification remains incomplete. Do not move to the next unit while a required check is failing or an unresolved issue affects the unit's acceptance criteria.

## 11. Viewer Testing Rules for v1

1. Use automated Python tests for engine, schemas, trace contracts, deterministic behavior, information boundaries, cache behavior, and checkpoint recovery.
2. Use the trace-contract test to validate committed sample JSON against the JSON Schema exported from the Pydantic trace models.
3. Use the fixed-seed golden-trace test to check byte-identical bot-only output.
4. Use the manual checklist in `viewer/CHECKLIST.md` for browser rendering and responsive behavior.
5. Do not introduce Playwright, Cypress, or another browser-automation framework in v1.
6. Add a dependency-free Node built-in test only when pure JavaScript data or metric functions are separated from DOM code and the test provides clear value. Treat this as optional, not a release requirement.
7. Reconsider browser automation only after a later approved scope change adds interactions such as live trace loading, filtering, or more complex game selection.

## 12. Report Completion Clearly

At the end of each task, report:

- The implementation unit completed and its acceptance criteria.
- The files created or changed, with a brief reason for each.
- The tests, lint checks, type checks, and manual checks actually run, with their results.
- Any specification or documentation updated.
- Any remaining ambiguity, blocked check, known limitation, or deferred work.

Do not claim that a feature is complete because its files exist. Claim completion only when the relevant behavior is implemented, verified, and documented.
