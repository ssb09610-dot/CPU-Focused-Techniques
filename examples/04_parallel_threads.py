"""ThreadPoolExecutor example."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cpu_toolkit.parallel import cpu_work, map_threaded

print(map_threaded(cpu_work, [100_000] * 8, workers=4))
