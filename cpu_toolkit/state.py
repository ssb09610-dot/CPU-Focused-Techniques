"""Persist and restore process and power settings."""

from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timezone
import re
import subprocess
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
    else:
        _protect_windows_directory(directory)
    return directory / f"{safe_name}.json"


def _protect_windows_directory(directory: Path) -> None:
    """Best-effort removal of inherited ACLs and restriction to the current user."""
    username = os.environ.get("USERNAME")
    if not username:
        return
    try:
        subprocess.run(
            [
                "icacls",
                str(directory),
                "/inheritance:r",
                "/grant:r",
                f"{username}:(OI)(CI)(F)",
            ],
            capture_output=True,
            check=False,
        )
    except OSError:
        pass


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
    elif os.environ.get("USERNAME"):
        try:
            subprocess.run(
                [
                    "icacls",
                    str(path),
                    "/inheritance:r",
                    "/grant:r",
                    f"{os.environ['USERNAME']}:(R,W)",
                ],
                capture_output=True,
                check=False,
            )
        except OSError:
            pass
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
