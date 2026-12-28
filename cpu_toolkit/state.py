"""Persist and restore process and power settings."""

from __future__ import annotations

import json
import csv
import io
import logging
import os
import stat
from datetime import datetime, timezone
import re
import subprocess
from pathlib import Path

from .power import power_status
from .system import get_affinity, get_priority

logger = logging.getLogger(__name__)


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
    principal = _windows_current_principal()
    if not principal:
        logger.warning(
            "Could not determine a Windows SID for ACL protection of %s",
            directory,
        )
        return
    _run_icacls(directory, principal, "(OI)(CI)(F)")


def _windows_current_principal() -> str | None:
    """Return an SID for the current Windows user, avoiding username escaping."""
    try:
        result = subprocess.run(
            ["whoami", "/user", "/fo", "csv", "/nh"],
            capture_output=True,
            text=False,
            check=False,
        )
        if result.returncode == 0:
            text = result.stdout.decode("utf-8-sig", errors="replace")
            rows = list(csv.reader(io.StringIO(text)))
            if rows and len(rows[0]) >= 2:
                sid = rows[0][1].strip()
                if sid.upper().startswith("S-"):
                    return f"*{sid}"
    except (OSError, csv.Error):
        pass

    username = os.environ.get("USERNAME")
    domain = os.environ.get("USERDOMAIN")
    if username:
        return f"{domain}\\{username}" if domain else username
    return None


def _run_icacls(path: Path, principal: str, permissions: str) -> bool:
    """Run icacls and report failures instead of silently losing ACL protection."""
    try:
        result = subprocess.run(
            [
                "icacls",
                str(path),
                "/inheritance:r",
                "/grant:r",
                f"{principal}:{permissions}",
            ],
            capture_output=True,
            text=False,
            check=False,
        )
    except OSError as error:
        logger.warning("Could not protect %s with icacls: %s", path, error)
        return False
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8-sig", errors="replace").strip()
        stdout = result.stdout.decode("utf-8-sig", errors="replace").strip()
        detail = stderr or stdout or f"exit code {result.returncode}"
        logger.warning("Could not protect %s with icacls: %s", path, detail)
        return False
    return True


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
    else:
        principal = _windows_current_principal()
        if principal:
            _run_icacls(path, principal, "(R,W)")
        else:
            logger.warning("Could not determine a Windows SID for ACL protection of %s", path)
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
