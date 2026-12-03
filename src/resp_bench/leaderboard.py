"""Build a static, filterable HTML leaderboard from validated result JSON files."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from resp_bench.schema import validate_result


def collect_results(results_dir: Path, root: Path | None = None) -> list[dict[str, Any]]:
    """Load and validate all passed result JSON files under results_dir."""
    entries: list[dict[str, Any]] = []
    if not results_dir.exists():
        return entries
    for path in sorted(results_dir.rglob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema_version") != "1.0":
            continue
        errs = validate_result(data, root=root)
        if errs:
            raise ValueError(f"Invalid result file {path}:\n  " + "\n  ".join(errs))
        rel = path.relative_to(results_dir).as_posix()
        entries.append(
            {
                "file": rel,
                "run_id": data["run_id"],
                "timestamp_utc": data["timestamp_utc"],
                "qualification_only": bool(data.get("qualification_only", False)),
                "engine": data["engine"]["name"],
                "engine_display": data["engine"].get("display_name", data["engine"]["name"]),
                "engine_version": data["engine"]["version"],
                "durability_mechanism": data["engine"].get("durability_mechanism", ""),
                "track": data["track"],
                "workload": data["workload"]["name"],
                "workload_kind": data["workload"]["kind"],
                "pipeline": data["workload"]["pipeline"],
                "host_profile": data["host"]["profile"],
                "arch": data["host"]["arch"],
                "cpu_count": data["host"]["cpu_count"],
                "memory_gib": data["host"]["memory_gib"],
                "rounds": data["execution"]["rounds"],
                "duration_seconds": data["execution"]["duration_seconds"],
                "median_ops_per_sec": data["summary"]["median_ops_per_sec"],
                "median_p50_ms": data["summary"]["median_p50_ms"],
                "median_p99_ms": data["summary"]["median_p99_ms"],
                "median_p999_ms": data["summary"]["median_p999_ms"],
                "median_barrier_ms": data["summary"].get("median_barrier_ms"),
                "median_cpu_cores": data["summary"].get("median_cpu_cores"),
                "median_memory_rss_mib": data["summary"].get("median_memory_rss_mib"),
                "restart_verified": data["verification"]["restart_verified"],
                "passed": data["passed"],
            }
        )
    entries.sort(key=lambda e: e["median_ops_per_sec"], reverse=True)
    return entries


HTML_TEMPLATE = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>resp-bench — Durability-Aware RESP Cache Leaderboard</title>
  <style>
    :root {
      --bg: #0b0f17;
      --panel: #121826;
      --border: #243047;
      --text: #e6edf7;
      --muted: #8fa1bf;
      --accent: #f04f47;
      --accent-soft: rgba(240, 79, 71, 0.16);
      --green: #34d399;
      --amber: #fbbf24;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    .wrap { max-width: 1180px; margin: 0 auto; padding: 32px 20px 64px; }
    header { margin-bottom: 24px; }
    h1 { margin: 0 0 6px; font-size: 28px; letter-spacing: -0.02em; }
    .subtitle { color: var(--muted); margin: 0; font-size: 15px; }
    .tabs { display: flex; gap: 8px; flex-wrap: wrap; margin: 22px 0 16px; }
    .tab {
      background: var(--panel);
      border: 1px solid var(--border);
      color: var(--muted);
      padding: 8px 14px;
      border-radius: 8px;
      cursor: pointer;
      font-weight: 600;
      font-size: 13px;
    }
    .tab.active {
      background: var(--accent-soft);
      border-color: var(--accent);
      color: var(--text);
    }
    .filters {
      display: flex;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 18px;
      align-items: center;
    }
    label { font-size: 12px; color: var(--muted); display: flex; flex-direction: column; gap: 4px; }
    select {
      background: var(--panel);
      color: var(--text);
      border: 1px solid var(--border);
      border-radius: 6px;
      padding: 6px 10px;
      font-size: 13px;
    }
    .card {
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow-x: auto;
    }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { padding: 12px 14px; text-align: left; border-bottom: 1px solid var(--border); }
    th {
      color: var(--muted);
      font-weight: 600;
      font-size: 12px;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      white-space: nowrap;
    }
    td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
    tr:last-child td { border-bottom: none; }
    .bar-wrap { display: flex; align-items: center; justify-content: flex-end; gap: 10px; }
    .bar-bg { width: 120px; height: 8px; background: #1e293b; border-radius: 4px; overflow: hidden; }
    .bar-fill { height: 100%; background: var(--accent); border-radius: 4px; }
    .badge {
      display: inline-block;
      padding: 2px 7px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
    }
    .badge-ok { background: rgba(52, 211, 153, 0.14); color: var(--green); }
    .badge-warn { background: rgba(251, 191, 36, 0.14); color: var(--amber); }
    .mech { color: var(--muted); font-size: 12px; max-width: 260px; }
    .empty { padding: 36px; text-align: center; color: var(--muted); }
    footer { margin-top: 24px; color: var(--muted); font-size: 12px; }
    a { color: #93c5fd; text-decoration: none; }
    a:hover { text-decoration: underline; }
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>resp-bench Leaderboard</h1>
      <p class="subtitle">Engine-neutral, durability-aware benchmarks for RESP-compatible in-memory databases. Results are separated by persistence track so ephemeral and durable engines are never mixed.</p>
    </header>

    <div class="tabs" id="track-tabs"></div>

    <div class="filters">
      <label>Workload
        <select id="workload-filter"></select>
      </label>
      <label>Pipeline
        <select id="pipeline-filter"></select>
      </label>
      <label>Host Profile
        <select id="host-filter"></select>
      </label>
    </div>

    <div class="card">
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>Engine</th>
            <th>Durability Mechanism</th>
            <th class="num">Median ops/s</th>
            <th class="num">p99 (ms)</th>
            <th class="num">p99.9 (ms)</th>
            <th class="num">Barrier (ms)</th>
            <th class="num">CPU cores</th>
            <th>Verified</th>
            <th>Host</th>
          </tr>
        </thead>
        <tbody id="rows"></tbody>
      </table>
      <div class="empty" id="empty" style="display:none;">No published runs match the current filters.</div>
    </div>

    <footer>
      Generated by <code>resp-bench build-site</code>. Submit results via Pull Request to <code>results/&lt;host&gt;/&lt;date&gt;/</code>.
    </footer>
  </div>

  <script>
    const DATA = __DATA_JSON__;
    const TRACKS = [
      { id: "durable-async", label: "Durable Async (~1s window)" },
      { id: "ephemeral", label: "Ephemeral (In-Memory Only)" },
      { id: "durable-sync", label: "Durable Sync (Per-Write)" }
    ];
    let activeTrack = "durable-async";

    function uniq(arr) { return [...new Set(arr)].sort(); }
    function fmt(n, d = 0) {
      if (n === null || n === undefined) return "—";
      return Number(n).toLocaleString(undefined, { minimumFractionDigits: d, maximumFractionDigits: d });
    }

    function populateSelect(el, values, allLabel) {
      const prev = el.value;
      el.innerHTML = `<option value="__all__">${allLabel}</option>` +
        values.map(v => `<option value="${v}">${v}</option>`).join("");
      if (values.map(String).includes(prev)) el.value = prev;
    }

    function renderTabs() {
      const container = document.getElementById("track-tabs");
      container.innerHTML = TRACKS.map(t => {
        const count = DATA.filter(r => r.track === t.id).length;
        const cls = t.id === activeTrack ? "tab active" : "tab";
        return `<button class="${cls}" data-track="${t.id}">${t.label} (${count})</button>`;
      }).join("");
      container.querySelectorAll("button").forEach(btn => {
        btn.onclick = () => { activeTrack = btn.dataset.track; updateFiltersAndRender(); };
      });
    }

    function updateFiltersAndRender() {
      renderTabs();
      const inTrack = DATA.filter(r => r.track === activeTrack);
      populateSelect(document.getElementById("workload-filter"), uniq(inTrack.map(r => r.workload)), "All workloads");
      populateSelect(document.getElementById("pipeline-filter"), uniq(inTrack.map(r => r.pipeline)), "All pipelines");
      populateSelect(document.getElementById("host-filter"), uniq(inTrack.map(r => r.host_profile)), "All hosts");
      renderTable();
    }

    function renderTable() {
      const wl = document.getElementById("workload-filter").value;
      const pl = document.getElementById("pipeline-filter").value;
      const host = document.getElementById("host-filter").value;
      const filtered = DATA.filter(r =>
        r.track === activeTrack &&
        (wl === "__all__" || r.workload === wl) &&
        (pl === "__all__" || String(r.pipeline) === pl) &&
        (host === "__all__" || r.host_profile === host)
      ).sort((a, b) => b.median_ops_per_sec - a.median_ops_per_sec);

      const tbody = document.getElementById("rows");
      const empty = document.getElementById("empty");
      if (!filtered.length) {
        tbody.innerHTML = "";
        empty.style.display = "block";
        return;
      }
      empty.style.display = "none";
      const maxOps = Math.max(...filtered.map(r => r.median_ops_per_sec), 1);
      tbody.innerHTML = filtered.map((r, idx) => {
        const pct = Math.max(2, Math.round((r.median_ops_per_sec / maxOps) * 100));
        const badge = r.restart_verified
          ? `<span class="badge badge-ok">Restart OK</span>`
          : (r.track === "ephemeral"
              ? `<span class="badge badge-ok">Preload OK</span>`
              : `<span class="badge badge-warn">Qual only</span>`);
        return `<tr>
          <td>${idx + 1}</td>
          <td><strong>${r.engine_display}</strong> <span style="color:var(--muted)">${r.engine_version}</span><div class="mech">${r.workload} · p${r.pipeline}</div></td>
          <td class="mech">${r.durability_mechanism}</td>
          <td class="num"><div class="bar-wrap"><span><strong>${fmt(r.median_ops_per_sec, 0)}</strong></span><div class="bar-bg"><div class="bar-fill" style="width:${pct}%"></div></div></div></td>
          <td class="num">${fmt(r.median_p99_ms, 3)}</td>
          <td class="num">${fmt(r.median_p999_ms, 3)}</td>
          <td class="num">${fmt(r.median_barrier_ms, 1)}</td>
          <td class="num">${fmt(r.median_cpu_cores, 2)}</td>
          <td>${badge}</td>
          <td class="mech">${r.host_profile}</td>
        </tr>`;
      }).join("");
    }

    ["workload-filter", "pipeline-filter", "host-filter"].forEach(id => {
      document.getElementById(id).onchange = renderTable;
    });

    if (!DATA.some(r => r.track === activeTrack) && DATA.length) {
      activeTrack = DATA[0].track;
    }
    updateFiltersAndRender();
  </script>
</body>
</html>
"""


def build_site(results_dir: Path, out_dir: Path, root: Path | None = None) -> int:
    """Generate site/data.json and site/index.html. Returns number of published entries."""
    entries = collect_results(results_dir, root=root)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "data.json").write_text(json.dumps(entries, indent=2) + "\n", encoding="utf-8")
    html = HTML_TEMPLATE.replace("__DATA_JSON__", json.dumps(entries))
    (out_dir / "index.html").write_text(html, encoding="utf-8")
    return len(entries)
