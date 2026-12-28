"""Command-line interface for the CPU optimization learning toolkit."""

from __future__ import annotations

import argparse
import json
import os
import sys

from .parallel import cpu_work, map_processes, map_threaded
from .power import (
    HIGH_PERFORMANCE_GUID,
    POWER_CONFIRMATION,
    list_power_plans,
    power_status,
    set_power_plan,
)
from .profile import benchmark, memory_profile, profile
from .system import (
    is_system_critical_pid,
    get_affinity,
    get_priority,
    memory_usage,
    parse_cpu_list,
    set_affinity,
    set_priority,
    trim_memory,
    validate_affinity,
    REALTIME_CONFIRMATION,
    REALTIME_ENVIRONMENT_VARIABLE,
    PROCESS_CONFIRMATION,
    TRIM_CONFIRMATION,
)
from .state import clear_state, load_state, save_state
from .system import SystemCallError, ToolkitError, PermissionDeniedError


def is_windows_elevated() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        return bool(shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def warn_elevated_cross_process(pid: int) -> None:
    if pid != os.getpid() and is_windows_elevated():
        print(
            "WARNING: running elevated. Cross-process changes can affect system "
            "stability. Verify the target PID and retain an administrator recovery method.",
            file=sys.stderr,
        )


def format_bytes(value: int) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    amount = float(value)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"


def memory_delta(before: dict[str, int], after: dict[str, int]) -> dict[str, dict]:
    report = {}
    for key in set(before) | set(after):
        old = before.get(key, 0)
        new = after.get(key, 0)
        released = old - new
        percentage = (released / old * 100) if old else 0.0
        report[key] = {
            "before": format_bytes(old),
            "after": format_bytes(new),
            "released": format_bytes(max(released, 0)),
            "released_percent": round(percentage, 1),
        }
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cpu-tools",
        description="CPU-Focused-Techniques: software-only CPU optimisation examples",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    status = subparsers.add_parser("status", help="Show process and system status")
    status.add_argument("--pid", type=int, default=os.getpid())

    priority = subparsers.add_parser("priority", help="Set process priority")
    priority.add_argument("value", nargs="?", choices=[
        "idle", "below_normal", "normal", "above_normal", "high", "realtime"
    ])
    priority.add_argument("--pid", type=int, default=os.getpid())
    priority.add_argument(
        "--allow-realtime",
        action="store_true",
        help="Explicitly allow the dangerous realtime priority",
    )
    priority.add_argument(
        "--confirm-realtime",
        metavar="I_UNDERSTAND_THE_RISK",
        help="Exact acknowledgement required for realtime priority",
    )
    priority.add_argument(
        "--confirm-other-process",
        action="store_true",
        help="Explicitly confirm operations against a process other than this one",
    )
    priority.add_argument("--dry-run", action="store_true")

    affinity = subparsers.add_parser("affinity", help="Set process CPU affinity")
    affinity.add_argument("cpus", nargs="?", help="CPU list, for example 0,2-3")
    affinity.add_argument("--pid", type=int, default=os.getpid())
    affinity.add_argument("--confirm-other-process", action="store_true")
    affinity.add_argument("--dry-run", action="store_true")

    trim = subparsers.add_parser("trim", help="Inspect or trim process memory")
    trim.add_argument("--pid", type=int, default=os.getpid())
    trim.add_argument("--apply", action="store_true")
    trim.add_argument(
        "--allow-critical",
        action="store_true",
        help="Allow trimming commonly critical system PIDs",
    )
    trim.add_argument("--allow-trim-other", action="store_true")
    trim.add_argument(
        "--confirm-trim-other",
        metavar="I_UNDERSTAND_THE_RISK",
    )
    trim.add_argument("--dry-run", action="store_true")

    power = subparsers.add_parser("power", help="Inspect or switch power plans")
    power.add_argument("identifier", nargs="?", help="Windows power-plan GUID or name")
    power.add_argument("--list", action="store_true")
    power.add_argument("--dry-run", action="store_true")
    power.add_argument("--allow-power-change", action="store_true")
    power.add_argument("--confirm-power-change", metavar="I_UNDERSTAND_THE_RISK")

    parallel = subparsers.add_parser("parallel", help="Compare thread and process parallelism")
    parallel.add_argument("--workers", type=int)
    parallel.add_argument("--tasks", type=int, default=16)
    parallel.add_argument("--iterations", type=int, default=100_000)

    bench = subparsers.add_parser("benchmark", help="Run a simple CPU benchmark")
    bench.add_argument("--tasks", type=int, default=16)
    bench.add_argument("--iterations", type=int, default=100_000)
    bench.add_argument("--repeat", type=int, default=3)
    bench.add_argument("--mode", choices=["single", "thread", "process"], default="process")
    bench.add_argument("--workers", type=int)

    profile_parser = subparsers.add_parser("profile", help="Profile a sample CPU workload")
    profile_parser.add_argument("--iterations", type=int, default=100_000)
    profile_parser.add_argument("--memory", action="store_true")
    profile_parser.add_argument("--limit", type=int, default=20)

    restore = subparsers.add_parser("restore", help="Restore settings saved before game mode")
    restore.add_argument("--name", default="default")
    restore.add_argument("--dry-run", action="store_true")
    restore.add_argument("--allow-power-change", action="store_true")
    restore.add_argument("--confirm-power-change", metavar="I_UNDERSTAND_THE_RISK")
    restore.add_argument("--confirm-other-process", action="store_true")
    restore.add_argument(
        "--allow-insecure-acl",
        action="store_true",
        help="Do not fail if Windows state ACL protection fails",
    )

    game = subparsers.add_parser("game", help="Apply a reversible game-performance preset")
    game.add_argument("--pid", type=int, required=True)
    game.add_argument("--name", default="default")
    game.add_argument(
        "--priority",
        choices=["above_normal", "high"],
        default="high",
        help="Priority to apply (default: high)",
    )
    game.add_argument("--no-power", action="store_true")
    game.add_argument("--allow-power-change", action="store_true")
    game.add_argument("--confirm-power-change", metavar="I_UNDERSTAND_THE_RISK")
    game.add_argument("--confirm-other-process", action="store_true")
    game.add_argument(
        "--allow-insecure-acl",
        action="store_true",
        help="Do not fail if Windows state ACL protection fails",
    )
    game.add_argument("--affinity", help="Optional CPU list, for example 2-7")
    game.add_argument("--dry-run", action="store_true")
    game.add_argument(
        "--allow-realtime",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        if args.command == "status":
            usage = memory_usage(args.pid)
            result = {
                "pid": args.pid,
                "priority": get_priority(args.pid),
                "affinity": get_affinity(args.pid),
                "memory": {key: format_bytes(value) for key, value in usage.items()},
                "power": power_status(),
                "logical_cpu_count": os.cpu_count(),
            }
            print(json.dumps(result, ensure_ascii=False, indent=2))

        elif args.command == "priority":
            if args.value:
                if args.value == "realtime" and not args.allow_realtime:
                    raise ToolkitError(
                        "Realtime priority is dangerous and may make the system unresponsive. "
                        "Re-run with --allow-realtime --confirm-realtime I_UNDERSTAND_THE_RISK "
                        "only if you understand that a forced reboot may be required."
                    )
                if args.value == "realtime" and args.confirm_realtime != REALTIME_CONFIRMATION:
                    raise ToolkitError(
                        "Realtime priority requires --confirm-realtime I_UNDERSTAND_THE_RISK."
                    )
                if (
                    args.value == "realtime"
                    and os.environ.get(REALTIME_ENVIRONMENT_VARIABLE)
                    != REALTIME_CONFIRMATION
                ):
                    raise ToolkitError(
                        "Realtime priority requires the environment variable "
                        "CPU_TOOLKIT_ALLOW_REALTIME=I_UNDERSTAND_THE_RISK "
                        "in addition to both CLI confirmations."
                    )
                if args.pid != os.getpid() and not args.confirm_other_process:
                    raise ToolkitError(
                        "Cross-process priority requires --confirm-other-process."
                    )
                if is_system_critical_pid(args.pid):
                    raise ToolkitError(
                        f"PID {args.pid} is protected. Priority changes to critical "
                        "system processes are blocked."
                    )
                warn_elevated_cross_process(args.pid)
                if args.dry_run:
                    print(json.dumps({
                        "dry_run": True,
                        "pid": args.pid,
                        "change": f"priority={args.value}",
                    }, ensure_ascii=False, indent=2))
                    return 0
                print(set_priority(
                    args.value,
                    args.pid,
                    allow_realtime=args.allow_realtime,
                    confirmation=args.confirm_realtime,
                    confirm_other_process=args.confirm_other_process,
                ))
            else:
                print(get_priority(args.pid))

        elif args.command == "affinity":
            if args.cpus:
                cpus = validate_affinity(parse_cpu_list(args.cpus), args.pid)
                if args.pid != os.getpid() and not args.confirm_other_process:
                    raise ToolkitError(
                        "Cross-process affinity requires --confirm-other-process."
                    )
                if is_system_critical_pid(args.pid):
                    raise ToolkitError(
                        f"PID {args.pid} is protected. Affinity changes to critical "
                        "system processes are blocked."
                    )
                warn_elevated_cross_process(args.pid)
                if args.dry_run:
                    print(json.dumps({
                        "dry_run": True,
                        "pid": args.pid,
                        "change": f"affinity={cpus}",
                    }, ensure_ascii=False, indent=2))
                    return 0
                print(json.dumps(set_affinity(
                    cpus,
                    args.pid,
                    confirm_other_process=args.confirm_other_process,
                )))
            else:
                print(json.dumps(get_affinity(args.pid)))

        elif args.command == "trim":
            if is_system_critical_pid(args.pid) and not args.allow_critical:
                raise ToolkitError(
                    f"PID {args.pid} is a protected system process. "
                    "Re-run with --allow-critical only if you intentionally need to inspect or trim it."
                )
            if args.pid != os.getpid() and not args.allow_trim_other:
                raise ToolkitError(
                    "Trimming another process requires --allow-trim-other."
                )
            if (
                args.pid != os.getpid()
                and args.confirm_trim_other != TRIM_CONFIRMATION
            ):
                raise ToolkitError(
                    "Trimming another process requires "
                    "--confirm-trim-other I_UNDERSTAND_THE_RISK."
                )
            if args.pid != os.getpid():
                print(
                    "WARNING: working-set trimming another process may cause immediate "
                    "page faults and temporary slowdowns; this is only an OS hint.",
                    file=sys.stderr,
                )
                warn_elevated_cross_process(args.pid)
            before = memory_usage(args.pid)
            if args.apply:
                if args.dry_run:
                    print(json.dumps({
                        "dry_run": True,
                        "pid": args.pid,
                        "change": "trim working set",
                        "before": {key: format_bytes(value) for key, value in before.items()},
                    }, ensure_ascii=False, indent=2))
                    return 0
                changed = trim_memory(
                    args.pid,
                    allow_trim_other=args.allow_trim_other,
                    allow_critical=args.allow_critical,
                    confirmation=args.confirm_trim_other,
                )
                after = memory_usage(args.pid)
                print(json.dumps({
                    "trim_requested": changed,
                    "memory": memory_delta(before, after),
                }, ensure_ascii=False, indent=2))
            else:
                print(json.dumps({
                    "pid": args.pid,
                    "memory": {key: format_bytes(value) for key, value in before.items()},
                }, ensure_ascii=False, indent=2))

        elif args.command == "power":
            if args.list:
                print("\n".join(list_power_plans()))
            elif args.identifier:
                if args.dry_run:
                    print(json.dumps({
                        "dry_run": True,
                        "change": f"power_plan={args.identifier}",
                        "allowed": bool(
                            args.allow_power_change
                            and args.confirm_power_change == POWER_CONFIRMATION
                        ),
                    }, ensure_ascii=False, indent=2))
                    return 0
                if not args.allow_power_change or args.confirm_power_change != POWER_CONFIRMATION:
                    raise ToolkitError(
                        "Power-plan changes require --allow-power-change "
                        "--confirm-power-change I_UNDERSTAND_THE_RISK."
                    )
                print(set_power_plan(
                    args.identifier,
                    allow_power_change=True,
                    confirmation=args.confirm_power_change,
                ))
            else:
                print(json.dumps(power_status(), ensure_ascii=False, indent=2))

        elif args.command == "game":
            if args.pid != os.getpid() and not args.confirm_other_process:
                raise ToolkitError(
                    "Game mode for another process requires --confirm-other-process."
                )
            if args.pid != os.getpid() and is_system_critical_pid(args.pid):
                raise ToolkitError(
                    f"PID {args.pid} is protected. Game mode cannot modify critical "
                    "system processes."
                )
            if args.pid != os.getpid():
                warn_elevated_cross_process(args.pid)
            if sys.platform == "win32":
                power_requested = args.allow_power_change or args.confirm_power_change is not None
                if power_requested and (
                    args.no_power
                    or not args.allow_power_change
                    or args.confirm_power_change != POWER_CONFIRMATION
                ):
                    raise ToolkitError(
                        "Game mode power changes are opt-in. Use --allow-power-change "
                        "--confirm-power-change I_UNDERSTAND_THE_RISK, or --no-power."
                    )
            if args.affinity:
                cpus = parse_cpu_list(args.affinity)
                if cpus and max(cpus) >= (os.cpu_count() or 0):
                    raise ValueError(
                        f"CPU {max(cpus)} is outside the logical CPU range "
                        f"0-{(os.cpu_count() or 1) - 1}"
                    )
                if not args.dry_run:
                    cpus = validate_affinity(cpus, args.pid)
            else:
                cpus = None
            if args.dry_run:
                priority_status = None
                if sys.platform != "win32" and args.pid != os.getpid():
                    priority_status = "skipped: cross-process priority changes are unsupported on Linux"
                planned_power = (
                    HIGH_PERFORMANCE_GUID
                    if sys.platform == "win32"
                    and not args.no_power
                    and args.allow_power_change
                    and args.confirm_power_change == POWER_CONFIRMATION
                    else None
                )
                print(json.dumps({
                    "dry_run": True,
                    "pid": args.pid,
                    "name": args.name,
                    "change": {
                        "priority": args.priority,
                        "affinity": cpus,
                        "power": planned_power,
                    },
                    "priority_status": priority_status,
                }, ensure_ascii=False, indent=2))
                return 0

            power_will_change = (
                sys.platform == "win32"
                and not args.no_power
                and args.allow_power_change
                and args.confirm_power_change == POWER_CONFIRMATION
            )
            state = save_state(
                args.pid,
                args.name,
                strict_acl=not args.allow_insecure_acl,
                power_changed=power_will_change,
            )
            changed = []
            power_result = None
            affinity_result = None
            priority_status = None
            try:
                priority_result = None
                if sys.platform == "win32" or args.pid == os.getpid():
                    priority_result = set_priority(
                        args.priority,
                        args.pid,
                        confirm_other_process=args.confirm_other_process,
                    )
                    changed.append(("priority", state["priority"]))
                else:
                    priority_status = "skipped: cross-process priority changes are unsupported on Linux"
                if cpus is not None:
                    affinity_result = set_affinity(
                        cpus,
                        args.pid,
                        confirm_other_process=args.confirm_other_process,
                    )
                    changed.append(("affinity", state["affinity"]))
                if power_will_change:
                    power_result = set_power_plan(
                        HIGH_PERFORMANCE_GUID,
                        allow_power_change=True,
                        confirmation=args.confirm_power_change,
                    )
                    changed.append(("power", state["power"]))
            except (ToolkitError, OSError, RuntimeError, NotImplementedError, PermissionError, ValueError) as error:
                rollback_errors = []
                for kind, original in reversed(changed):
                    try:
                        if kind == "priority":
                            set_priority(
                                str(original),
                                args.pid,
                                confirm_other_process=args.confirm_other_process,
                            )
                        elif kind == "affinity":
                            set_affinity(
                                original,
                                args.pid,
                                confirm_other_process=args.confirm_other_process,
                            )
                        elif kind == "power" and sys.platform == "win32":
                            set_power_plan(
                                original["active_plan"],
                                allow_power_change=True,
                                confirmation=args.confirm_power_change,
                            )
                    except Exception as rollback_error:
                        rollback_errors.append(f"{kind}: {rollback_error}")
                raise ToolkitError(
                    f"Game mode failed: {error}. "
                    f"Rolled back completed changes; state {args.name!r} was retained."
                    + (f" Rollback errors: {'; '.join(rollback_errors)}" if rollback_errors else "")
                )
            print(json.dumps({
                "saved_state": state,
                "applied_priority": priority_result,
                "priority_status": priority_status,
                "applied_affinity": affinity_result,
                "applied_power_plan": power_result,
            }, ensure_ascii=False, indent=2))

        elif args.command == "restore":
            state = load_state(
                args.name,
                strict_acl=not args.allow_insecure_acl,
            )
            pid = state["pid"]
            if pid != os.getpid() and not args.confirm_other_process:
                raise ToolkitError(
                    "Restoring another process requires --confirm-other-process."
                )
            if is_system_critical_pid(pid):
                raise ToolkitError(
                    f"PID {pid} is protected. Restore cannot modify critical "
                    "system processes."
                )
            warn_elevated_cross_process(pid)
            if args.dry_run:
                print(json.dumps({
                    "dry_run": True,
                    "name": args.name,
                    "restore": {
                        "pid": pid,
                        "priority": state["priority"],
                        "affinity": state["affinity"],
                        "power": state["power"],
                    },
                }, ensure_ascii=False, indent=2))
                return 0
            priority = state["priority"]
            current_priority = get_priority(pid)
            current_affinity = get_affinity(pid)
            current_power = power_status()
            priority_result = affinity_result = power_result = None
            steps = []
            try:
                if sys.platform != "win32" and pid != os.getpid():
                    priority_result = f"unchanged (cross-process priority unsupported): {priority}"
                elif priority in ("idle", "below_normal", "normal", "above_normal", "high", "realtime"):
                    if priority == "realtime":
                        raise ToolkitError(
                            "Restore refuses realtime priority. A saved realtime state must be "
                            "restored manually with explicit realtime confirmation."
                        )
                    priority_result = set_priority(
                        priority,
                        pid,
                        confirm_other_process=args.confirm_other_process,
                    )
                    steps.append(("priority", priority_result))
                elif priority.lstrip("-").isdigit():
                    nice = int(priority)
                    if nice <= -20:
                        raise ToolkitError(
                            "Restore refuses realtime priority derived from a Linux nice value."
                        )
                    elif nice <= -10:
                        priority_result = set_priority(
                            "high",
                            pid,
                            confirm_other_process=args.confirm_other_process,
                        )
                    elif nice < 0:
                        priority_result = set_priority(
                            "above_normal",
                            pid,
                            confirm_other_process=args.confirm_other_process,
                        )
                    elif nice >= 10:
                        priority_result = set_priority(
                            "idle",
                            pid,
                            confirm_other_process=args.confirm_other_process,
                        )
                    else:
                        priority_result = set_priority(
                            "normal",
                            pid,
                            confirm_other_process=args.confirm_other_process,
                        )
                    steps.append(("priority", priority_result))
                else:
                    priority_result = priority

                affinity_result = set_affinity(
                    state["affinity"],
                    pid,
                    confirm_other_process=args.confirm_other_process,
                )
                steps.append(("affinity", affinity_result))

                if (
                    sys.platform == "win32"
                    and state.get("power_changed", True)
                    and state["power"].get("active_plan")
                ):
                    if not args.allow_power_change or args.confirm_power_change != POWER_CONFIRMATION:
                        raise ToolkitError(
                            "Restore of a Windows power plan requires --allow-power-change "
                            "--confirm-power-change I_UNDERSTAND_THE_RISK."
                        )
                    power_result = set_power_plan(
                        state["power"]["active_plan"],
                        allow_power_change=True,
                        confirmation=args.confirm_power_change,
                    )
                    steps.append(("power", power_result))
            except (ToolkitError, OSError, RuntimeError, NotImplementedError, PermissionError, ValueError) as error:
                rollback_errors = []
                for kind, value in reversed(steps):
                    try:
                        if kind == "priority":
                            set_priority(
                                str(current_priority),
                                pid,
                                confirm_other_process=args.confirm_other_process,
                            )
                        elif kind == "affinity":
                            set_affinity(
                                current_affinity,
                                pid,
                                confirm_other_process=args.confirm_other_process,
                            )
                        elif kind == "power":
                            if sys.platform == "win32":
                                set_power_plan(
                                    current_power["active_plan"],
                                    allow_power_change=True,
                                    confirmation=args.confirm_power_change,
                                )
                    except Exception as rollback_error:
                        rollback_errors.append(f"{kind}: {rollback_error}")
                raise ToolkitError(
                    f"Restore failed: {error}. Completed steps remain recorded; "
                    f"state {args.name!r} was retained."
                    + (f" Rollback errors: {'; '.join(rollback_errors)}" if rollback_errors else "")
                )
            clear_state(args.name)
            print(json.dumps({
                "restored_priority": priority_result,
                "restored_affinity": affinity_result,
                "restored_power_plan": power_result,
            }, ensure_ascii=False, indent=2))

        elif args.command in ("parallel", "benchmark"):
            items = [args.iterations] * args.tasks
            repeat = getattr(args, "repeat", 1)
            if args.command == "parallel":
                thread_result = benchmark(map_threaded, cpu_work, items, args.workers, repeat=repeat)
                process_result = benchmark(map_processes, cpu_work, items, args.workers, repeat=repeat)
                print(json.dumps({
                    "tasks": args.tasks,
                    "workers": args.workers or os.cpu_count(),
                    "threads": thread_result,
                    "processes": process_result,
                }, ensure_ascii=False, indent=2))
            else:
                if args.mode == "single":
                    result = benchmark(lambda: [cpu_work(item) for item in items], repeat=repeat)
                elif args.mode == "thread":
                    result = benchmark(map_threaded, cpu_work, items, args.workers, repeat=repeat)
                else:
                    result = benchmark(map_processes, cpu_work, items, args.workers, repeat=repeat)
                print(json.dumps({"mode": args.mode, "workers": args.workers, "timing": result}, ensure_ascii=False, indent=2))

        elif args.command == "profile":
            workload = lambda: [cpu_work(args.iterations) for _ in range(4)]
            if args.memory:
                _, result = memory_profile(workload)
                print(json.dumps(result, indent=2))
            else:
                print(profile(workload, limit=args.limit))

        return 0
    except PermissionDeniedError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except (ToolkitError, OSError, RuntimeError, NotImplementedError, PermissionError, ValueError, FileNotFoundError) as error:
        message = str(error)
        if isinstance(error, PermissionError) or "access is denied" in message.lower():
            message += " — Target process permissions denied. If elevation is required, run the terminal as administrator."
        elif "permission" in message.lower():
            message += " — Run the terminal as administrator for system-level settings."
        print(f"Error: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
