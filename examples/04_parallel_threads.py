"""ThreadPoolExecutor example."""

from cpu_toolkit.parallel import cpu_work, map_threaded

print(map_threaded(cpu_work, [100_000] * 8, workers=4))
