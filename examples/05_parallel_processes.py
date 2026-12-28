"""ProcessPoolExecutor example."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cpu_toolkit.parallel import cpu_work, map_processes

if __name__ == "__main__":
    print(map_processes(cpu_work, [100_000] * 8, workers=4))
