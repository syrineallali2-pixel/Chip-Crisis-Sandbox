# M2 defaults

- Role model IDs come from `scenarios/models.json`; default: `gemini-3.8-flash`.
- Retry means one additional request; both attempts have separate cache keys.
- Invalid structured output falls back to empty text/lists, zero-request action, or empty reflection.
- Engine-invalid actions are replaced with a zero-request action before resolution.
- Prompts include the full public ledger, last three private notes, and clipped transcript text.
- REPLAY_ONLY accepts `1`, `true`, or `yes`; cache miss is an error.
- Reflection events use `visibility: private` in the v2 event payload.
- Thread IDs must be reused to resume; a thread cannot change its seed.
- `GEMINI_API_KEY` is required for cache misses; no `.env` loading is added.
- Commit and negotiation schemas require concrete promises and at least one claim; a traced agent-policy fallback covers invalid/empty output.
- Private claim/commitment intentions are distinct from engine-verified discrepancies and promise outcomes; coverage reports missing breaches or discrepancies without fabricating them.
