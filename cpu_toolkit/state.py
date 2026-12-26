"""Persist and restore process and power settings."""

from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timezone
import re
from pathlib import Path

from .power import power_status
from .system import get_affinity, get_priority


def state_path(name: str = "default") -> Path:
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "-", name).strip(".-") or "default"
    base = os.environ.get("XDG_STATE_HOME")
    if base:
        directory = Path(base) / "cpu-toolkit"
    else:
        directory = Path.home() / ".cpu-toolkit"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":
        directory.chmod(directory.stat().st_mode | stat.S_IRWXU)
        directory.chmod(0o700)
    return directory / f"{safe_name}.json"


def save_state(pid: int, name: str = "default") -> dict:
    state = {
        "name": name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "pid": pid,
        "priority": get_priority(pid),
        "affinity": get_affinity(pid),
        "power": power_status(),
    }
    path = state_path(name)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)
    if os.name != "nt":
        path.chmod(0o600)
    return state


def load_state(name: str = "default") -> dict:
    path = state_path(name)
    if not path.exists():
        raise FileNotFoundError(
            f"No saved state named {name!r}. Run 'cpu-tools game --name {name}' before restore."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def clear_state(name: str = "default") -> None:
    path = state_path(name)
    if path.exists():
        path.unlink()
