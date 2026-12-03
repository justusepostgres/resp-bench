# Submitted Benchmark Results

Results are organized as:

```text
results/<host-profile>/<YYYY-MM-DD>/<run_id>.json
```

Every submitted file is validated in CI by `resp-bench validate results/` against `schemas/result.schema.json` plus integrity rules:

- All rounds (`1..N`) must be present — no cherry-picking the fastest run.
- `summary.median_ops_per_sec` and `summary.median_p99_ms` must match the computed medians across rounds.
- Passing runs must report zero connection errors and zero unexpected misses.
- Non-qualification runs on durable tracks (`durable-async`, `durable-sync`) must pass post-restart dataset verification (`verification.restart_verified: true`).
