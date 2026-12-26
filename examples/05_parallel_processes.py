"""ProcessPoolExecutor example."""

from cpu_toolkit.parallel import cpu_work, map_processes

if __name__ == "__main__":
    print(map_processes(cpu_work, [100_000] * 8, workers=4))
