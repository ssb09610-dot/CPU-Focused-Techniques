"""Process priority, CPU affinity, and memory working-set utilities."""

from __future__ import annotations

import os
import sys
from ctypes import wintypes
from typing import Iterable


class ToolkitError(RuntimeError):
    """Base exception for CPU toolkit failures."""


class PermissionDeniedError(ToolkitError):
    """Raised when an operation is not permitted."""


class SystemCallError(ToolkitError):
    """Raised when an operating-system call fails."""


WINDOWS_PRIORITY_NAMES = {
    "idle": 0x00000040,
    "below_normal": 0x00004000,
    "normal": 0x00000020,
    "above_normal": 0x00008000,
    "high": 0x00000080,
    "realtime": 0x00000100,
}


def parse_cpu_list(value: str) -> list[int]:
    """Expand a CPU list such as ``0,2-4``."""
    cpus: set[int] = set()
    for item in value.split(","):
        item = item.strip()
        if not item:
            continue
        if "-" in item:
            start_text, end_text = item.split("-", 1)
            start, end = int(start_text), int(end_text)
            if start > end:
                raise ValueError(f"invalid CPU range: {item}")
            cpus.update(range(start, end + 1))
        else:
            cpus.add(int(item))
    if not cpus:
        raise ValueError("CPU list cannot be empty")
    return sorted(cpus)


def validate_affinity(cpus: Iterable[int], pid: int | None = None) -> list[int]:
    """Validate CPU IDs against the process and system CPU availability."""
    selected = sorted(set(cpus))
    if not selected or min(selected) < 0:
        raise ValueError("CPU IDs must be non-negative")
    logical_count = os.cpu_count() or 0
    if logical_count and max(selected) >= logical_count:
        raise ValueError(
            f"CPU {max(selected)} is outside the logical CPU range 0-{logical_count - 1}"
        )
    target = pid or os.getpid()
    if sys.platform != "win32" and hasattr(os, "sched_getaffinity"):
        available = os.sched_getaffinity(target)
        unavailable = sorted(set(selected) - available)
        if unavailable:
            raise ValueError(
                f"CPU(s) {', '.join(map(str, unavailable))} are not available to PID {target}"
            )
    return selected


def open_windows_process(access: int, pid: int):
    """Open a Windows process and convert Win32 errors to toolkit exceptions."""
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    process = kernel32.OpenProcess(access, False, pid)
    if not process:
        error = ctypes.get_last_error()
        if error in (5, 1314):
            raise PermissionDeniedError(
                "Permission denied. Please run this command from an elevated terminal."
            )
        raise SystemCallError(f"OpenProcess failed (Win32 error {error})")
    return kernel32, process


def set_priority(priority: str, pid: int | None = None) -> str:
    """Set process priority. Windows and POSIX both supported."""
    name = priority.lower()
    target = pid or os.getpid()
    if sys.platform == "win32":
        import ctypes

        if name not in WINDOWS_PRIORITY_NAMES:
            raise ValueError(f"unknown priority: {priority}")
        kernel32, process = open_windows_process(0x0200, target)
        try:
            if not kernel32.SetPriorityClass(process, WINDOWS_PRIORITY_NAMES[name]):
                error = ctypes.get_last_error()
                if error in (5, 1314):
                    raise PermissionDeniedError(
                        "Permission denied. Please run this command from an elevated terminal."
                    )
                raise SystemCallError(f"SetPriorityClass failed (Win32 error {error})")
        finally:
            kernel32.CloseHandle(process)
        return name

    nice_delta = {
        "idle": 19,
        "below_normal": 10,
        "normal": 0,
        "above_normal": -5,
        "high": -10,
        "realtime": -20,
    }
    if name not in nice_delta:
        raise ValueError(f"unknown priority: {priority}")
    if target != os.getpid():
        raise PermissionError(
            "Cross-process priority changes are not portable; use a platform-specific supervisor command"
        )
    os.nice(nice_delta[name])
    return name


def get_priority(pid: int | None = None) -> str:
    """Return a portable process-priority label."""
    target = pid or os.getpid()
    if sys.platform == "win32":
        import ctypes

        kernel32, process = open_windows_process(0x0400, target)
        try:
            value = kernel32.GetPriorityClass(process)
            if not value:
                raise OSError(ctypes.get_last_error(), "GetPriorityClass failed")
        finally:
            kernel32.CloseHandle(process)
        reverse = {value: name for name, value in WINDOWS_PRIORITY_NAMES.items()}
        return reverse.get(value, f"0x{value:08x}")

    try:
        if target == os.getpid():
            return str(os.nice(0))
        stat = open(f"/proc/{target}/stat", encoding="ascii").read().split()
        return f"nice={int(stat[18])}"
    except (FileNotFoundError, PermissionError, IndexError, ValueError):
        return "unknown"


def set_affinity(cpus: Iterable[int], pid: int | None = None) -> list[int]:
    """Set process affinity and return the selected CPU list."""
    selected = validate_affinity(cpus, pid)
    target = pid or os.getpid()

    if sys.platform == "win32":
        import ctypes

        kernel32, process = open_windows_process(0x0200, target)
        mask = sum(1 << cpu for cpu in selected)
        try:
            if not kernel32.SetProcessAffinityMask(process, mask):
                raise OSError(ctypes.get_last_error(), "SetProcessAffinityMask failed")
        finally:
            kernel32.CloseHandle(process)
        return selected

    if not hasattr(os, "sched_setaffinity"):
        raise NotImplementedError("CPU affinity is not supported on this platform")
    os.sched_setaffinity(target, selected)
    return sorted(os.sched_getaffinity(target))


def get_affinity(pid: int | None = None) -> list[int]:
    """Get process affinity."""
    target = pid or os.getpid()
    if sys.platform == "win32":
        import ctypes

        kernel32, process = open_windows_process(0x0400, target)
        try:
            process_mask = wintypes.DWORD()
            system_mask = wintypes.DWORD()
            if not kernel32.GetProcessAffinityMask(
                process, ctypes.byref(process_mask), ctypes.byref(system_mask)
            ):
                raise OSError(ctypes.get_last_error(), "GetProcessAffinityMask failed")
        finally:
            kernel32.CloseHandle(process)
        mask = process_mask.value
        return [cpu for cpu in range(mask.bit_length()) if mask & (1 << cpu)]

    if not hasattr(os, "sched_getaffinity"):
        return []
    return sorted(os.sched_getaffinity(target))


def is_system_critical_pid(pid: int) -> bool:
    """Return whether a PID is commonly reserved for an operating-system core process."""
    if pid <= 0:
        return True
    if sys.platform == "win32":
        return pid == 4
    if sys.platform.startswith("linux"):
        return pid == 1
    return False


def memory_usage(pid: int | None = None) -> dict[str, int]:
    """Read RSS and virtual-memory usage; Linux provides both, Windows RSS only."""
    target = pid or os.getpid()
    if sys.platform == "win32":
        import ctypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("psapi", use_last_error=True)
        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        process = ctypes.windll.kernel32.OpenProcess(0x0400, False, target)
        try:
            if not kernel32.GetProcessMemoryInfo(
                process, ctypes.byref(counters), ctypes.sizeof(counters)
            ):
                raise OSError(ctypes.get_last_error(), "GetProcessMemoryInfo failed")
        finally:
            ctypes.windll.kernel32.CloseHandle(process)
        return {"rss": counters.WorkingSetSize, "vms": counters.PagefileUsage}

    fields: dict[str, int] = {}
    with open(f"/proc/{target}/status", encoding="ascii") as status:
        for line in status:
            if line.startswith("VmRSS:"):
                fields["rss"] = int(line.split()[1]) * 1024
            elif line.startswith("VmSize:"):
                fields["vms"] = int(line.split()[1]) * 1024
    return fields


def trim_memory(pid: int | None = None) -> bool:
    """Request memory trimming for the selected process.

    Windows calls SetProcessWorkingSetSize(-1, -1).
    Linux may call libc.malloc_trim(0) only when the target is the current process.
    """
    target = pid or os.getpid()
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        process = kernel32.OpenProcess(0x001F0FFF, False, target)
        if not process:
            raise OSError(ctypes.get_last_error(), "OpenProcess failed")
        try:
            if not kernel32.SetProcessWorkingSetSizeEx(
                process, ctypes.c_size_t(-1).value, ctypes.c_size_t(-1).value, 0x1
            ):
                raise OSError(ctypes.get_last_error(), "SetProcessWorkingSetSizeEx failed")
        finally:
            kernel32.CloseHandle(process)
        return True

    if target != os.getpid():
        raise PermissionError("On Linux/macOS, malloc trimming can only target the current process")
    if sys.platform.startswith("linux"):
        import ctypes

        try:
            libc = ctypes.CDLL("libc.so.6")
            trim = getattr(libc, "malloc_trim")
            trim.argtypes = [ctypes.c_size_t]
            trim.restype = ctypes.c_int
            return bool(trim(0))
        except (AttributeError, OSError) as error:
            raise NotImplementedError("This system does not expose malloc_trim") from error
    raise NotImplementedError("No portable working-set trimming API is available")
