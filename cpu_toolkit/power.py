"""Windows power-plan and Linux CPU-frequency information."""

from __future__ import annotations

import glob
import locale
import re
import subprocess
import sys
import time
from pathlib import Path

from .system import ToolkitError


_PLAN_CACHE: tuple[float, list[str]] | None = None
_PLAN_CACHE_TTL_SECONDS = 30
HIGH_PERFORMANCE_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"
POWER_CONFIRMATION = "I_UNDERSTAND_THE_RISK"


def _decode_powercfg_output(data: bytes) -> str:
    """Decode redirected powercfg text independently of Python's locale."""
    if not data:
        return ""
    encodings = []
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings.append("utf-16")
    elif b"\x00" in data[:40]:
        encodings.append("utf-16-le")
    encodings.extend(("utf-8-sig", "utf-8", locale.getpreferredencoding(False) or "cp1252"))
    seen: set[str] = set()
    for encoding in encodings:
        normalized = encoding.lower()
        if normalized in seen:
            continue
        seen.add(normalized)
        try:
            return data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("utf-8", errors="replace")


def _run_powercfg(arguments: list[str]) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(
            ["powercfg", *arguments],
            capture_output=True,
            text=False,
            check=False,
            timeout=10,
        )
    except subprocess.TimeoutExpired as error:
        raise ToolkitError(
            "powercfg timed out after 10 seconds. The operation was not completed."
        ) from error


def power_status() -> dict[str, str]:
    """Return the active power profile or CPU-frequency governors."""
    if sys.platform == "win32":
        result = _run_powercfg(["/GETACTIVESCHEME"])
        if result.returncode:
            stderr = _decode_powercfg_output(result.stderr).strip()
            raise RuntimeError(stderr or "powercfg /GETACTIVESCHEME failed")
        return {"active_plan": _decode_powercfg_output(result.stdout).strip()}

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
    global _PLAN_CACHE
    now = time.monotonic()
    if _PLAN_CACHE and now - _PLAN_CACHE[0] < _PLAN_CACHE_TTL_SECONDS:
        return list(_PLAN_CACHE[1])
    result = _run_powercfg(["/LIST"])
    if result.returncode:
        stderr = _decode_powercfg_output(result.stderr).strip()
        raise RuntimeError(stderr or "powercfg /LIST failed")
    stdout = _decode_powercfg_output(result.stdout)
    plans = [line.strip() for line in stdout.splitlines() if line.strip()]
    _PLAN_CACHE = (now, plans)
    return plans


def set_power_plan(
    identifier: str,
    *,
    force_power_change: bool = False,
    confirmation: str | None = None,
) -> str:
    """Activate a Windows power-plan GUID or name."""
    if sys.platform != "win32":
        raise NotImplementedError("Power-plan switching is supported on Windows")
    if (
        not force_power_change
        or confirmation != POWER_CONFIRMATION
    ):
        raise RuntimeError(
            "Power-plan changes are blocked. Pass force_power_change=True and "
            "confirmation='I_UNDERSTAND_THE_RISK'. WARNING: powercfg /SETACTIVE "
            "changes the whole laptop system and may increase heat, fan noise, "
            "power draw, and battery use."
        )
    guid_match = re.search(
        r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",
        identifier,
    )
    resolved = guid_match.group(0) if guid_match else resolve_power_plan(identifier)
    result = _run_powercfg(["/SETACTIVE", resolved])
    if result.returncode:
        stderr = _decode_powercfg_output(result.stderr).strip()
        raise RuntimeError(stderr or "powercfg /SETACTIVE failed")
    return power_status()["active_plan"]


def resolve_power_plan(identifier: str) -> str:
    """Resolve a GUID or localized plan name to a power-plan GUID."""
    value = identifier.strip()
    if re.fullmatch(r"[0-9a-fA-F-]{36}", value):
        return value

    plans = list_power_plans()
    aliases = {
        "高效能": ("high", "performance", "效能"),
        "平衡": ("balanced", "balance"),
        "節能": ("power", "saver", "節能", "省電"),
        "ultimate performance": ("ultimate", "ultimate performance"),
        "ultimate": ("ultimate", "ultimate performance"),
        "high performance": ("high", "performance"),
        "balanced": ("balanced", "balance"),
        "power saver": ("power", "saver", "省電"),
    }
    needle_aliases = aliases.get(value, (value.lower(),))

    for line in plans:
        match = re.search(r"([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})", line)
        if not match:
            continue
        guid = match.group(1)
        name = line.split(guid, 1)[-1].strip(" ()")
        normalized = name.lower()
        if any(alias in normalized for alias in needle_aliases):
            return guid
    raise ValueError(
        f"Could not resolve power plan {identifier!r}. Use a GUID or run 'cpu-tools power --list'."
    )
