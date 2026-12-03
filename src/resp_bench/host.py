"""Cross-platform host and hardware metadata collector."""

from __future__ import annotations

import os
import platform
import subprocess
from pathlib import Path
from typing import Any


def _detect_memory_gib() -> float:
    system = platform.system()
    if system == "Linux":
        meminfo = Path("/proc/meminfo")
        if meminfo.exists():
            for line in meminfo.read_text(encoding="utf-8").splitlines():
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return round(kb / (1024 * 1024), 2)
    elif system == "Darwin":
        try:
            out = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True).strip()
            return round(int(out) / (1024**3), 2)
        except (OSError, ValueError, subprocess.CalledProcessError):
            pass
    return 1.0


def _detect_cpu_model() -> str | None:
    system = platform.system()
    if system == "Linux":
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.exists():
            for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.lower().startswith(("model name", "hardware", "cpu part")):
                    parts = line.split(":", 1)
                    if len(parts) == 2 and parts[1].strip():
                        return parts[1].strip()
    elif system == "Darwin":
        try:
            out = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
            if out:
                return out
        except (OSError, subprocess.CalledProcessError):
            pass
    return platform.processor() or None


def collect_host_info(
    profile: str | None = None,
    storage: str | None = None,
    topology: str = "loopback-shared-host",
) -> dict[str, Any]:
    arch = platform.machine().lower()
    os_name = platform.system().lower()
    cpu_count = os.cpu_count() or 1
    mem_gib = _detect_memory_gib()
    default_profile = f"{os_name}-{arch}-{cpu_count}c-{int(round(mem_gib))}g"
    return {
        "profile": profile or default_profile,
        "arch": arch,
        "os": os_name,
        "kernel": platform.release() or None,
        "cpu_model": _detect_cpu_model(),
        "cpu_count": cpu_count,
        "memory_gib": mem_gib,
        "storage": storage,
        "topology": topology,
    }
