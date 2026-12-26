"""Persist and restore process and power settings."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .power import power_status
from .system import get_affinity, get_priority


def state_path() -> Path:
    base = os.environ.get("XDG_STATE_HOME")
    if base:
        return Path(base) / "cpu-toolkit" / "state.json"
    return Path.home() / ".cpu-toolkit" / "state.json"


def save_state(pid: int) -> dict:
    state = {
        "pid": pid,
        "priority": get_priority(pid),
        "affinity": get_affinity(pid),
        "power": power_status(),
    }
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    return state


def load_state() -> dict:
    path = state_path()
    if not path.exists():
        raise FileNotFoundError(
            "No saved state found. Run 'cpu-tools game' or set a priority before 'cpu-tools restore'."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def clear_state() -> None:
    path = state_path()
    if path.exists():
        path.unlink()
