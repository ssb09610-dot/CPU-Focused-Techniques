"""Benchmark and profile example."""

from cpu_toolkit.parallel import cpu_work
from cpu_toolkit.profile import benchmark, profile

workload = lambda: [cpu_work(100_000) for _ in range(4)]
print(benchmark(workload, repeat=3))
print(profile(workload, limit=10))
