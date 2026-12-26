"""Command-line interface for the CPU optimization learning toolkit."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

from .parallel import cpu_work, map_processes, map_threaded
from .power import list_power_plans, power_status, set_power_plan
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
)
from .state import clear_state, load_state, save_state
from .system import SystemCallError, ToolkitError, PermissionDeniedError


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

    affinity = subparsers.add_parser("affinity", help="Set process CPU affinity")
    affinity.add_argument("cpus", nargs="?", help="CPU list, for example 0,2-3")
    affinity.add_argument("--pid", type=int, default=os.getpid())

    trim = subparsers.add_parser("trim", help="Inspect or trim process memory")
    trim.add_argument("--pid", type=int, default=os.getpid())
    trim.add_argument("--apply", action="store_true")
    trim.add_argument(
        "--allow-critical",
        action="store_true",
        help="Allow trimming commonly critical system PIDs",
    )

    power = subparsers.add_parser("power", help="Inspect or switch power plans")
    power.add_argument("identifier", nargs="?", help="Windows power-plan GUID or name")
    power.add_argument("--list", action="store_true")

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

    subparsers.add_parser("restore", help="Restore the settings saved before game mode")

    game = subparsers.add_parser("game", help="Apply a reversible game-performance preset")
    game.add_argument("--pid", type=int, required=True)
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
                        "Re-run with --allow-realtime only if you understand the risk."
                    )
                print(set_priority(args.value, args.pid))
            else:
                print(get_priority(args.pid))

        elif args.command == "affinity":
            if args.cpus:
                cpus = validate_affinity(parse_cpu_list(args.cpus), args.pid)
                print(json.dumps(set_affinity(cpus, args.pid)))
            else:
                print(json.dumps(get_affinity(args.pid)))

        elif args.command == "trim":
            if is_system_critical_pid(args.pid) and not args.allow_critical:
                raise ToolkitError(
                    f"PID {args.pid} is a protected system process. "
                    "Re-run with --allow-critical only if you intentionally need to inspect or trim it."
                )
            before = memory_usage(args.pid)
            if args.apply:
                changed = trim_memory(args.pid)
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
                print(set_power_plan(args.identifier))
            else:
                print(json.dumps(power_status(), ensure_ascii=False, indent=2))

        elif args.command == "game":
            state = save_state(args.pid)
            priority_result = set_priority("high", args.pid)
            power_result = None
            if sys.platform == "win32":
                power_result = set_power_plan("高效能")
            print(json.dumps({
                "saved_state": state,
                "applied_priority": priority_result,
                "applied_power_plan": power_result,
            }, ensure_ascii=False, indent=2))

        elif args.command == "restore":
            state = load_state()
            pid = state["pid"]
            priority = state["priority"]
            if priority in ("idle", "below_normal", "normal", "above_normal", "high", "realtime"):
                priority_result = set_priority(priority, pid)
            elif priority.lstrip("-").isdigit():
                nice = int(priority)
                if nice <= -20:
                    priority_result = set_priority("realtime", pid)
                elif nice <= -10:
                    priority_result = set_priority("high", pid)
                elif nice < 0:
                    priority_result = set_priority("above_normal", pid)
                elif nice >= 10:
                    priority_result = set_priority("idle", pid)
                else:
                    priority_result = set_priority("normal", pid)
            else:
                priority_result = state["priority"]
            affinity_result = set_affinity(state["affinity"], pid)
            power_result = None
            if sys.platform == "win32" and state["power"].get("active_plan"):
                power_result = set_power_plan(state["power"]["active_plan"])
            clear_state()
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
        if isinstance(error, PermissionError) or "access is denied" in message.lower() or "permission" in message.lower():
            message += " — If this operation requires elevation, run the terminal as administrator."
        print(f"Error: {message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
