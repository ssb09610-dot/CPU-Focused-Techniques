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
from .system import (
    ToolkitError,
    get_affinity,
    get_process_identity,
    get_priority,
    verify_process_identity,
)

logger = logging.getLogger(__name__)


def _state_directory(platform: str | None = None) -> Path:
    platform = os.name if platform is None else platform
    if platform == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / "cpu-toolkit"
        return Path.home() / "AppData" / "Local" / "cpu-toolkit"

    base = os.environ.get("XDG_STATE_HOME")
    if base:
        return Path(base) / "cpu-toolkit"
    return Path.home() / ".local" / "state" / "cpu-toolkit"


def state_path(name: str = "default", *, strict_acl: bool = True) -> Path:
    if not strict_acl:
        raise RuntimeError("Insecure state ACL opt-out is not supported.")
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "-", name).strip(".-") or "default"
    directory = _state_directory()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":
        directory.chmod(directory.stat().st_mode | stat.S_IRWXU)
        directory.chmod(0o700)
    else:
        protected = _protect_windows_directory(directory)
        if strict_acl and not protected:
            raise RuntimeError(
                "Strict ACL mode: Windows could not protect the CPU toolkit state directory."
            )
    return directory / f"{safe_name}.json"


def _protect_windows_directory(directory: Path) -> bool:
    """Best-effort removal of inherited ACLs and restriction to the current user."""
    principal = _windows_current_principal()
    if not principal:
        logger.warning(
            "Could not determine a Windows SID for ACL protection of %s",
            directory,
        )
        return False
    return _run_icacls(directory, principal, "(OI)(CI)(F)")


def _windows_current_principal() -> str | None:
    """Return an SID for the current Windows user, avoiding username escaping."""
    try:
        result = subprocess.run(
            ["whoami", "/user", "/fo", "csv", "/nh"],
            capture_output=True,
            text=False,
            check=False,
            timeout=10,
        )
        if result.returncode == 0:
            text = result.stdout.decode("utf-8-sig", errors="replace")
            rows = list(csv.reader(io.StringIO(text)))
            if rows and len(rows[0]) >= 2:
                sid = rows[0][1].strip()
                if sid.upper().startswith("S-"):
                    return f"*{sid}"
    except subprocess.TimeoutExpired as error:
        raise ToolkitError(
            "whoami timed out after 10 seconds. Windows state ACL protection could not be verified."
        ) from error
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
            timeout=10,
        )
    except subprocess.TimeoutExpired as error:
        raise ToolkitError(
            "icacls timed out after 10 seconds. Windows state ACL protection could not be verified."
        ) from error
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


def save_state(
    pid: int,
    name: str = "default",
    *,
    strict_acl: bool = True,
    power_changed: bool = False,
) -> dict:
    state = {
        "name": name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "pid": pid,
        "process_identity": get_process_identity(pid),
        "priority": get_priority(pid),
        "affinity": get_affinity(pid),
        "power": power_status(),
        "power_changed": power_changed,
    }
    path = state_path(name, strict_acl=strict_acl)
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        if os.name == "nt":
            principal = _windows_current_principal()
            if principal:
                protected = _run_icacls(temporary, principal, "(R,W)")
                if strict_acl and not protected:
                    raise RuntimeError(
                        "Strict ACL mode: Windows could not protect the temporary state file."
                    )
            elif strict_acl:
                raise RuntimeError(
                    "Strict ACL mode: could not determine a Windows SID for the temporary state file."
                )
        temporary.replace(path)
        if os.name != "nt":
            path.chmod(0o600)
        else:
            principal = _windows_current_principal()
            if principal:
                protected = _run_icacls(path, principal, "(R,W)")
                if strict_acl and not protected:
                    path.unlink(missing_ok=True)
                    raise RuntimeError(
                        "Strict ACL mode: Windows could not protect the state file."
                    )
            else:
                if strict_acl:
                    path.unlink(missing_ok=True)
                    raise RuntimeError(
                        "Strict ACL mode: could not determine a Windows SID for the state file."
                    )
                logger.warning("Could not determine a Windows SID for ACL protection of %s", path)
    finally:
        temporary.unlink(missing_ok=True)
    return state


def load_state(
    name: str = "default",
    *,
    verify_identity: bool = True,
    strict_acl: bool = True,
) -> dict:
    path = state_path(name, strict_acl=strict_acl)
    if not path.exists():
        raise FileNotFoundError(
            f"No saved state named {name!r}. Run 'cpu-tools game --name {name}' before restore."
        )
    state = json.loads(path.read_text(encoding="utf-8"))
    if verify_identity:
        pid = int(state.get("pid", 0))
        identity = state.get("process_identity")
        if identity is not None and not verify_process_identity(pid, identity):
            raise RuntimeError(
                f"Saved process identity does not match PID {pid}; refuse restore to avoid PID reuse."
            )
    return state


def clear_state(name: str = "default") -> None:
    path = state_path(name)
    if path.exists():
        path.unlink()
