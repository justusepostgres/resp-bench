# resp-bench

**Engine-neutral, durability-aware open-source benchmark suite and leaderboard for RESP-compatible in-memory databases.**

Most cache benchmarks compare every engine with persistence disabled, which hides the real-world cost of durability (AOF fsyncs, snapshots, WAL write-behind). `resp-bench` separates results into explicit **durability tracks**, runs pinned containerized engines one at a time, checks every reply, and verifies data integrity across restarts.

## Durability Tracks

| Track | Contract | Engines |
| --- | --- | --- |
| `ephemeral` | In-memory only (all persistence disabled) | Redis, Valkey, Dragonfly, Garnet, pg_flaro (`memory-server`) |
| `durable-async` | Asynchronous persistence (~1 s loss window + explicit durability barrier + restart verification) | Redis (AOF `everysec`), Valkey (AOF `everysec`), Dragonfly (snapshot + `SAVE`), Garnet (AOF 1000 ms), pg_flaro (PostgreSQL WAL journal) |
| `durable-sync` | Synchronous commit per write | Redis (AOF `always`), Valkey (AOF `always`), Garnet (AOF 0 ms) |

## Quick Start

```bash
# Install in a virtual environment (Python 3.11+)
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"

# List available engines and workloads
resp-bench list

# Run the pinned upstream 1M-key mixed string workload on Valkey (durable-async)
resp-bench run \
  --engine valkey \
  --track durable-async \
  --workload strings-mixed-32b \
  --output-dir results/my-host/$(date +%Y-%m-%d)

# Run a collection workload (Hash HSET/HGET)
resp-bench run \
  --engine redis \
  --track ephemeral \
  --workload collections-hash \
  --output-dir results/my-host/$(date +%Y-%m-%d)

# Validate result files against the JSON Schema and integrity rules
resp-bench validate results/

# Generate the static interactive HTML leaderboard in site/
resp-bench build-site
```

## Submitting Results via Pull Request

1. Run `resp-bench run` for the engine(s) and track(s) on your hardware (full duration and at least 3 rounds; do not cherry-pick a single best round).
2. Commit the generated JSON file(s) under `results/<host-profile>/<YYYY-MM-DD>/`.
3. Run `resp-bench validate results/` locally to confirm schema and integrity checks pass.
4. Open a Pull Request — CI automatically validates all submitted JSON files and rebuilds the static leaderboard.

## Repository Layout

- `engines/` — Pinned engine adapters (`redis`, `valkey`, `dragonfly`, `garnet`, `pg-flaro`).
- `workloads/` — Pinned `memtier_benchmark` and collection workload specs.
- `schemas/result.schema.json` — Strict JSON Schema (Draft 2020-12) for published results.
- `results/` — Committed benchmark result JSON files.
- `src/resp_bench/web/` — Leaderboard page source (template, styles, scripts, self-hosted fonts).
- `site/` — Generated static HTML leaderboard (`resp-bench build-site`).

## License

Apache-2.0
