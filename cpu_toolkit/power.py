"""Windows power-plan and Linux CPU-frequency information."""

from __future__ import annotations

import glob
import subprocess
import sys
from pathlib import Path


def power_status() -> dict[str, str]:
    """Return the active power profile or CPU-frequency governors."""
    if sys.platform == "win32":
        result = subprocess.run(
            ["powercfg", "/GETACTIVESCHEME"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or "powercfg /GETACTIVESCHEME failed")
        return {"active_plan": result.stdout.strip()}

    governors: dict[str, str] = {}
    for governor_file in glob.glob("/sys/devices/system/cpu/cpu*/cpufreq/scaling_governor"):
        cpu = Path(governor_file).parts[-3]
        governors[cpu] = Path(governor_file).read_text(encoding="ascii").strip()
    if governors:
        return {"governors": ", ".join(f"{cpu}:{value}" for cpu, value in sorted(governors.items()))}
    return {"governors": "not available"}


def list_power_plans() -> list[str]:
    """List power plans on Windows."""
    if sys.platform != "win32":
        raise NotImplementedError("Power plans are exposed by powercfg on Windows")
    result = subprocess.run(
        ["powercfg", "/LIST"], capture_output=True, text=True, check=False
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "powercfg /LIST failed")
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def set_power_plan(identifier: str) -> str:
    """Activate a Windows power-plan GUID or name."""
    if sys.platform != "win32":
        raise NotImplementedError("Power-plan switching is supported on Windows")
    result = subprocess.run(
        ["powercfg", "/SETACTIVE", identifier],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "powercfg /SETACTIVE failed")
    return power_status()["active_plan"]
