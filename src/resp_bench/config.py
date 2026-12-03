"""Load and validate engine and workload YAML definitions."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

VALID_TRACKS = ("ephemeral", "durable-async", "durable-sync")


def default_repo_root() -> Path:
    """Locate the repository root containing engines/, workloads/, and schemas/."""
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        if (parent / "engines").is_dir() and (parent / "workloads").is_dir():
            return parent
    return Path.cwd()


@dataclass(frozen=True)
class TrackConfig:
    name: str
    supported: bool
    image: str | None = None
    durability_mechanism: str = ""
    command: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    post_start_resp: list[list[str]] = field(default_factory=list)
    barrier: str = "none"
    reason: str | None = None


@dataclass(frozen=True)
class EngineConfig:
    name: str
    display_name: str
    version: str
    license: str
    architecture: str
    port: int
    data_dir: str
    docker_extra_args: list[str]
    readiness_command: list[str]
    readiness_expect: str
    readiness_timeout_seconds: int
    supported_arches: list[str] | None
    tracks: dict[str, TrackConfig]
    source_path: Path

    def track(self, track_name: str) -> TrackConfig:
        if track_name not in self.tracks:
            raise KeyError(f"Engine '{self.name}' does not define track '{track_name}'")
        cfg = self.tracks[track_name]
        if not cfg.supported:
            reason = cfg.reason or "unsupported"
            raise ValueError(f"Engine '{self.name}' does not support track '{track_name}': {reason}")
        return cfg


@dataclass(frozen=True)
class WorkloadConfig:
    name: str
    description: str
    kind: str  # "memtier" | "collection"
    raw: dict[str, Any]
    sha256: str
    source_path: Path

    @property
    def pipeline(self) -> int:
        return int(self.raw["pipeline"])

    @property
    def duration_seconds(self) -> float:
        return float(self.raw["duration_seconds"])

    @property
    def rounds(self) -> int:
        return int(self.raw["rounds"])


def load_engine(path: Path) -> EngineConfig:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid engine YAML: {path}")
    tracks: dict[str, TrackConfig] = {}
    for tname, tdata in data.get("tracks", {}).items():
        if tname not in VALID_TRACKS:
            raise ValueError(f"Unknown track '{tname}' in {path}")
        tracks[tname] = TrackConfig(
            name=tname,
            supported=bool(tdata.get("supported", False)),
            image=tdata.get("image"),
            durability_mechanism=str(tdata.get("durability_mechanism", "")),
            command=[str(x) for x in tdata.get("command", [])],
            env={str(k): str(v) for k, v in tdata.get("env", {}).items()},
            post_start_resp=[[str(x) for x in cmd] for cmd in tdata.get("post_start_resp", [])],
            barrier=str(tdata.get("barrier", "none")),
            reason=tdata.get("reason"),
        )
    readiness = data.get("readiness", {})
    return EngineConfig(
        name=str(data["name"]),
        display_name=str(data.get("display_name", data["name"])),
        version=str(data["version"]),
        license=str(data.get("license", "")),
        architecture=str(data.get("architecture", "")),
        port=int(data.get("port", 6379)),
        data_dir=str(data.get("data_dir", "/data")),
        docker_extra_args=[str(x) for x in data.get("docker_extra_args", [])],
        readiness_command=[str(x) for x in readiness.get("resp_command", ["PING"])],
        readiness_expect=str(readiness.get("expect", "PONG")),
        readiness_timeout_seconds=int(readiness.get("timeout_seconds", 30)),
        supported_arches=[str(x) for x in data["supported_arches"]] if "supported_arches" in data else None,
        tracks=tracks,
        source_path=path,
    )


def load_workload(path: Path) -> WorkloadConfig:
    raw_bytes = path.read_bytes()
    data = yaml.safe_load(raw_bytes.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Invalid workload YAML: {path}")
    kind = str(data["kind"])
    if kind not in ("memtier", "collection"):
        raise ValueError(f"Unsupported workload kind '{kind}' in {path}")
    return WorkloadConfig(
        name=str(data["name"]),
        description=str(data.get("description", "")),
        kind=kind,
        raw=data,
        sha256=hashlib.sha256(raw_bytes).hexdigest(),
        source_path=path,
    )


def discover_engines(root: Path | None = None) -> dict[str, EngineConfig]:
    base = (root or default_repo_root()) / "engines"
    engines: dict[str, EngineConfig] = {}
    for p in sorted(base.glob("*.yml")):
        cfg = load_engine(p)
        engines[cfg.name] = cfg
    return engines


def discover_workloads(root: Path | None = None) -> dict[str, WorkloadConfig]:
    base = (root or default_repo_root()) / "workloads"
    workloads: dict[str, WorkloadConfig] = {}
    for p in sorted(base.glob("*.yml")):
        cfg = load_workload(p)
        workloads[cfg.name] = cfg
    return workloads
