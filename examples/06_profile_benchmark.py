"""Benchmark and profile example."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cpu_toolkit.parallel import cpu_work
from cpu_toolkit.profile import benchmark, profile

workload = lambda: [cpu_work(100_000) for _ in range(4)]
print(benchmark(workload, repeat=3))
print(profile(workload, limit=10))
