# M3 experiment runner

Every experiment requires a unique `--run-id`. It identifies both the LangGraph
checkpoint thread and the trace filename. The runner refuses an existing trace
or checkpoint instead of silently replacing or restarting it.

- **Replay cached responses:** use `--cache-mode reuse`. Matching responses are
  read from `data/cache.sqlite`; missing entries call Gemini and are cached.
  Set `REPLAY_ONLY=1` to prohibit live calls and fail on any cache miss.
- **Fresh uncached run:** use `--cache-mode bypass`. Gemini is called without
  reading or writing response-cache entries; existing cached responses remain
  untouched.
- **Resume an interrupted run:** pass `--resume` with its original run ID and
  seed. Only an incomplete matching checkpoint can resume. A completed
  checkpoint cannot be rerun or resumed under that ID.

Examples:

```powershell
python -m orchestration.run_llm_game --seed 42 --run-id m3-run-01 --cache-mode bypass
python -m orchestration.run_llm_game --seed 42 --run-id m3-replay-01 --cache-mode reuse
python -m orchestration.run_llm_game --seed 42 --run-id m3-run-01 --resume
```

Traces are written as `traces/llm_game_seed_<seed>_<run-id>.json`. Each v2
trace includes an `experiment_metadata` event with the run ID and configured
role-to-model mapping; the existing top-level trace fields retain the seed and
scenario ID.
