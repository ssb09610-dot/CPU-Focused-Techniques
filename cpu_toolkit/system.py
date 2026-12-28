"""Process priority, CPU affinity, and memory working-set utilities."""

from __future__ import annotations

import os
import sys
import errno
from ctypes import wintypes
from typing import Iterable

PROCESS_CONFIRMATION = "I_UNDERSTAND_THE_RISK"
TRIM_CONFIRMATION = "I_UNDERSTAND_THE_RISK"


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
}

QUOTA_LIMITS_HARDWS_MIN_ENABLE = 0x00000001
QUOTA_LIMITS_HARDWS_MIN_DISABLE = 0x00000002
QUOTA_LIMITS_HARDWS_MAX_ENABLE = 0x00000004
QUOTA_LIMITS_HARDWS_MAX_DISABLE = 0x00000008

WIN32_ERROR_HINTS = {
    5: "Access denied.",
    87: "Invalid parameter.",
    1314: "Privilege not held; elevation is required.",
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
    target = os.getpid() if pid is None else pid
    if is_system_critical_pid(target):
        raise PermissionDeniedError(
            "Affinity validation is prohibited for protected system processes."
        )
    if sys.platform == "win32":
        import ctypes

        kernel32, process = open_windows_process(0x0400, target)
        try:
            process_mask = ctypes.c_size_t()
            system_mask = ctypes.c_size_t()
            if not kernel32.GetProcessAffinityMask(
                process,
                ctypes.byref(process_mask),
                ctypes.byref(system_mask),
            ):
                error = ctypes.get_last_error()
                hint = WIN32_ERROR_HINTS.get(error)
                detail = f" (Hint: {hint})" if hint else ""
                raise SystemCallError(
                    f"GetProcessAffinityMask failed (Win32 error {error}){detail}"
                )
        finally:
            kernel32.CloseHandle(process)
        available = {
            cpu
            for cpu in range(system_mask.value.bit_length())
            if system_mask.value & (1 << cpu)
        }
        unavailable = sorted(set(selected) - available)
        if unavailable:
            raise ValueError(
                f"CPU(s) {', '.join(map(str, unavailable))} are not available "
                f"(system mask: {system_mask.value:#x})"
            )
    elif hasattr(os, "sched_getaffinity"):
        logical_count = os.cpu_count() or 0
        if logical_count and max(selected) >= logical_count:
            raise ValueError(
                f"CPU {max(selected)} is outside the logical CPU range "
                f"0-{logical_count - 1}"
            )
    return selected


def open_windows_process(access: int, pid: int):
    """Open a Windows process and convert Win32 errors to toolkit exceptions."""
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.SetPriorityClass.restype = wintypes.BOOL
    kernel32.GetPriorityClass.argtypes = [wintypes.HANDLE]
    kernel32.GetPriorityClass.restype = wintypes.DWORD
    kernel32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    kernel32.SetProcessAffinityMask.restype = wintypes.BOOL
    kernel32.GetProcessAffinityMask.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(ctypes.c_size_t),
        ctypes.POINTER(ctypes.c_size_t),
    ]
    kernel32.GetProcessAffinityMask.restype = wintypes.BOOL
    process = kernel32.OpenProcess(access, False, pid)
    if not process:
        error = ctypes.get_last_error()
        if error in (5, 1314):
            raise PermissionDeniedError(
                "Permission denied. Please run this command from an elevated terminal."
            )
        hint = WIN32_ERROR_HINTS.get(error)
        detail = f" Hint: {hint}" if hint else ""
        raise SystemCallError(f"OpenProcess failed (Win32 error {error}).{detail}")
    return kernel32, process


def set_priority(
    priority: str,
    pid: int | None = None,
    *,
    confirm_other_process: bool = False,
) -> str:
    """Set process priority. Windows and POSIX both supported."""
    name = priority.lower()
    target = os.getpid() if pid is None else pid
    valid_names = (
        WINDOWS_PRIORITY_NAMES
        if sys.platform == "win32"
        else {"idle", "below_normal", "normal", "above_normal", "high"}
    )
    if name not in valid_names:
        raise ValueError(f"unknown priority: {priority}")
    if is_system_critical_pid(target):
        raise PermissionDeniedError(
            "Priority changes are prohibited for protected system processes."
        )
    if target != os.getpid() and not confirm_other_process:
        raise PermissionDeniedError(
            "Cross-process priority changes require confirm_other_process=True."
        )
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
    }
    if name not in nice_delta:
        raise ValueError(f"unknown priority: {priority}")
    if target != os.getpid():
        raise PermissionError(
            "Cross-process priority changes are not portable; use a platform-specific supervisor command"
        )
    try:
        os.nice(nice_delta[name])
    except PermissionError as error:
        raise PermissionDeniedError(
            "Cannot increase process priority on this Linux system. "
            "This requires sufficient privileges such as CAP_SYS_NICE or an allowed "
            "RLIMIT_NICE setting; lowering priority (a less negative nice value) "
            "usually does not require elevation."
        ) from error
    except OSError as error:
        if error.errno in (errno.EPERM, errno.EACCES):
            raise PermissionDeniedError(
                "Cannot increase process priority on this Linux system. "
                "This requires CAP_SYS_NICE or an allowed RLIMIT_NICE setting."
            ) from error
        raise
    return name


def get_priority(pid: int | None = None) -> str:
    """Return a portable process-priority label."""
    target = os.getpid() if pid is None else pid
    if sys.platform == "win32":
        import ctypes

        kernel32, process = open_windows_process(0x0400, target)
        try:
            value = kernel32.GetPriorityClass(process)
            if not value:
                error = ctypes.get_last_error()
                if error in (5, 1314):
                    raise PermissionDeniedError(
                        "Permission denied. Please run this command from an elevated terminal."
                    )
                raise SystemCallError(
                    f"GetPriorityClass failed (Win32 error {error})"
                )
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


def set_affinity(
    cpus: Iterable[int],
    pid: int | None = None,
    *,
    confirm_other_process: bool = False,
) -> list[int]:
    """Set process affinity and return the selected CPU list."""
    selected = validate_affinity(cpus, pid)
    target = os.getpid() if pid is None else pid
    if is_system_critical_pid(target):
        raise PermissionDeniedError(
            "Affinity changes are prohibited for protected system processes."
        )
    if target != os.getpid() and not confirm_other_process:
        raise PermissionDeniedError(
            "Cross-process affinity changes require confirm_other_process=True."
        )

    if sys.platform == "win32":
        import ctypes

        if max(selected) >= 64:
            raise NotImplementedError(
                "Windows processor groups 64+ are not supported by SetProcessAffinityMask. "
                "Use a system with fewer than 64 logical CPUs or the processor-group-aware APIs "
                "GetActiveProcessorGroupCount/GetActiveProcessorCount."
            )
        kernel32, process = open_windows_process(0x0200, target)
        if hasattr(kernel32, "GetActiveProcessorGroupCount"):
            kernel32.GetActiveProcessorGroupCount.restype = wintypes.WORD
            group_count = kernel32.GetActiveProcessorGroupCount()
            if group_count > 1:
                kernel32.CloseHandle(process)
                raise NotImplementedError(
                    "This system has multiple active processor groups. "
                    "SetProcessAffinityMask is not processor-group aware; use a "
                    "processor-group-aware API or reduce the target to one group."
                )
        mask = sum(1 << cpu for cpu in selected)
        try:
            if not kernel32.SetProcessAffinityMask(process, mask):
                error = ctypes.get_last_error()
                if error in (5, 1314):
                    raise PermissionDeniedError(
                        "Permission denied. Please run this command from an elevated terminal."
                    )
                raise SystemCallError(
                    f"SetProcessAffinityMask failed (Win32 error {error})"
                )
        finally:
            kernel32.CloseHandle(process)
        return selected

    if not hasattr(os, "sched_setaffinity"):
        raise NotImplementedError("CPU affinity is not supported on this platform")
    os.sched_setaffinity(target, selected)
    return sorted(os.sched_getaffinity(target))


def get_affinity(pid: int | None = None) -> list[int]:
    """Get process affinity."""
    target = os.getpid() if pid is None else pid
    if sys.platform == "win32":
        import ctypes

        kernel32, process = open_windows_process(0x0400, target)
        try:
            process_mask = ctypes.c_size_t()
            system_mask = ctypes.c_size_t()
            if not kernel32.GetProcessAffinityMask(
                process, ctypes.byref(process_mask), ctypes.byref(system_mask)
            ):
                error = ctypes.get_last_error()
                if error in (5, 1314):
                    raise PermissionDeniedError(
                        "Permission denied. Please run this command from an elevated terminal."
                    )
                raise SystemCallError(
                    f"GetProcessAffinityMask failed (Win32 error {error})"
                )
        finally:
            kernel32.CloseHandle(process)
        mask = process_mask.value
        return [cpu for cpu in range(mask.bit_length()) if mask & (1 << cpu)]

    if not hasattr(os, "sched_getaffinity"):
        return []
    return sorted(os.sched_getaffinity(target))


def get_process_identity(pid: int) -> str | None:
    """Return a stable-enough process identity for restoration checks."""
    if sys.platform == "win32":
        import ctypes

        class FileTime(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD),
                        ("dwHighDateTime", wintypes.DWORD)]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime),
            ctypes.POINTER(FileTime),
        ]
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        process = kernel32.OpenProcess(0x1000, False, pid)
        if not process:
            return None
        try:
            creation = FileTime()
            exit_time = FileTime()
            kernel_time = FileTime()
            user_time = FileTime()
            if not kernel32.GetProcessTimes(
                process,
                ctypes.byref(creation),
                ctypes.byref(exit_time),
                ctypes.byref(kernel_time),
                ctypes.byref(user_time),
            ):
                return None
            creation_value = (
                (creation.dwHighDateTime << 32) | creation.dwLowDateTime
            )
            return f"win32-create:{creation_value}"
        finally:
            kernel32.CloseHandle(process)

    try:
        with open(f"/proc/{pid}/stat", encoding="ascii") as stat_file:
            stat = stat_file.read().split()
        return f"linux-start:{stat[21]}"
    except (FileNotFoundError, PermissionError, IndexError, ValueError):
        return None


def verify_process_identity(pid: int, identity: str | None) -> bool:
    """Verify that the saved identity still matches the target PID."""
    if identity is None:
        return True
    return get_process_identity(pid) == identity


def is_system_critical_pid(pid: int) -> bool:
    """Return whether a PID is commonly reserved for an operating-system core process."""
    if pid <= 0:
        return True
    if sys.platform == "win32":
        if pid == 4:
            return True
        try:
            import ctypes

            class ProcessName(ctypes.c_wchar * 260):
                pass

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.CloseHandle.restype = wintypes.BOOL
            kernel32.QueryFullProcessImageNameW.argtypes = [
                wintypes.HANDLE,
                wintypes.DWORD,
                ctypes.POINTER(wintypes.WCHAR),
                ctypes.POINTER(wintypes.DWORD),
            ]
            kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
            process = kernel32.OpenProcess(0x1000, False, pid)
            if not process:
                return False
            try:
                buffer = ProcessName()
                size = wintypes.DWORD(len(buffer))
                if kernel32.QueryFullProcessImageNameW(
                    process,
                    0,
                    ctypes.cast(buffer, ctypes.POINTER(wintypes.WCHAR)),
                    ctypes.byref(size),
                ):
                    name = str(buffer[:size.value]).rsplit("\\", 1)[-1].lower()
                    return name in {
                        "smss.exe",
                        "csrss.exe",
                        "wininit.exe",
                        "services.exe",
                        "lsass.exe",
                        "winlogon.exe",
                        "dwm.exe",
                        "lsaiso.exe",
                        "svchost.exe",
                        "registry.exe",
                        "ntoskrnl.exe",
                        "spoolsv.exe",
                        "searchindexer.exe",
                        "trustedinstaller.exe",
                        "fontdrvhost.exe",
                        "memory compression",
                    }
            finally:
                kernel32.CloseHandle(process)
        except (AttributeError, OSError):
            return False
    if sys.platform.startswith("linux"):
        if pid == 1:
            return True
        try:
            with open(f"/proc/{pid}/stat", encoding="ascii") as stat_file:
                stat = stat_file.read().split()
            comm = stat[1].strip("()")
            if comm.startswith("[") and comm.endswith("]"):
                return True
        except (FileNotFoundError, PermissionError, IndexError, ValueError):
            return False
    return False


def memory_usage(pid: int | None = None) -> dict[str, int]:
    """Read RSS and virtual-memory usage; Linux provides both, Windows RSS only."""
    target = os.getpid() if pid is None else pid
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

        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        kernel32, process = open_windows_process(0x0400, target)
        try:
            if not psapi.GetProcessMemoryInfo(
                process, ctypes.byref(counters), ctypes.sizeof(counters)
            ):
                error = ctypes.get_last_error()
                if error in (5, 1314):
                    raise PermissionDeniedError(
                        "Permission denied. Please run this command from an elevated terminal."
                    )
                raise SystemCallError(
                    f"GetProcessMemoryInfo failed (Win32 error {error})"
                )
        finally:
            kernel32.CloseHandle(process)
        return {"rss": counters.WorkingSetSize, "vms": counters.PagefileUsage}

    fields: dict[str, int] = {}
    with open(f"/proc/{target}/status", encoding="ascii") as status:
        for line in status:
            if line.startswith("VmRSS:"):
                fields["rss"] = int(line.split()[1]) * 1024
            elif line.startswith("VmSize:"):
                fields["vms"] = int(line.split()[1]) * 1024
    return fields


def trim_memory(
    pid: int | None = None,
    *,
    allow_trim_other: bool = False,
    confirmation: str | None = None,
) -> bool:
    """Request memory trimming for the selected process.

    Windows calls SetProcessWorkingSetSize(-1, -1).
    Linux may call libc.malloc_trim(0) only when the target is the current process.
    """
    target = os.getpid() if pid is None else pid
    if is_system_critical_pid(target):
        raise PermissionDeniedError(
            "Memory trimming is prohibited for protected system processes."
        )
    if target != os.getpid() and not allow_trim_other:
        raise PermissionDeniedError(
            "Trimming another process requires allow_trim_other=True."
        )
    if target != os.getpid() and confirmation != TRIM_CONFIRMATION:
        raise PermissionDeniedError(
            "Trimming another process requires confirmation='I_UNDERSTAND_THE_RISK'. "
            "This may cause page faults and temporary slowdowns."
        )
    if sys.platform == "win32":
        import ctypes

        kernel32, process = open_windows_process(0x0400 | 0x0100, target)
        kernel32.SetProcessWorkingSetSizeEx.argtypes = [
            wintypes.HANDLE,
            ctypes.c_size_t,
            ctypes.c_size_t,
            wintypes.DWORD,
        ]
        kernel32.SetProcessWorkingSetSizeEx.restype = wintypes.BOOL
        try:
            if not kernel32.SetProcessWorkingSetSizeEx(
                process,
                ctypes.c_size_t(-1).value,
                ctypes.c_size_t(-1).value,
                QUOTA_LIMITS_HARDWS_MIN_ENABLE,
            ):
                error = ctypes.get_last_error()
                if error in (5, 1314):
                    raise PermissionDeniedError(
                        "Permission denied. Please run this command from an elevated terminal."
                    )
                raise SystemCallError(
                    f"SetProcessWorkingSetSizeEx failed (Win32 error {error})"
                )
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
