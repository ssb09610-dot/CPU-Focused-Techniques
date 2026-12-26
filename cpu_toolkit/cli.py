"""Command-line interface for the CPU optimization learning toolkit."""

from __future__ import annotations

import argparse
import json
import os
from concurrent import futures

from .parallel import cpu_work, map_processes, map_threaded
from .power import list_power_plans, power_status, set_power_plan
from .profile import benchmark, memory_profile, profile
from .system import (
    get_affinity,
    get_priority,
    memory_usage,
    parse_cpu_list,
    set_affinity,
    set_priority,
    trim_memory,
)


def format_bytes(value: int) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    amount = float(value)
    for unit in units:
        if amount < 1024 or unit == units[-1]:
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"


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

    affinity = subparsers.add_parser("affinity", help="Set process CPU affinity")
    affinity.add_argument("cpus", nargs="?", help="CPU list, for example 0,2-3")
    affinity.add_argument("--pid", type=int, default=os.getpid())

    trim = subparsers.add_parser("trim", help="Inspect or trim process memory")
    trim.add_argument("--pid", type=int, default=os.getpid())
    trim.add_argument("--apply", action="store_true")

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
                print(set_priority(args.value, args.pid))
            else:
                print(get_priority(args.pid))

        elif args.command == "affinity":
            if args.cpus:
                cpus = parse_cpu_list(args.cpus)
                print(json.dumps(set_affinity(cpus, args.pid)))
            else:
                print(json.dumps(get_affinity(args.pid)))

        elif args.command == "trim":
            before = memory_usage(args.pid)
            if args.apply:
                changed = trim_memory(args.pid)
                after = memory_usage(args.pid)
                print(json.dumps({
                    "trim_requested": changed,
                    "before": {key: format_bytes(value) for key, value in before.items()},
                    "after": {key: format_bytes(value) for key, value in after.items()},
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
    except (OSError, RuntimeError, NotImplementedError, PermissionError, ValueError) as error:
        print(f"Error: {error}", file=__import__("sys").stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
