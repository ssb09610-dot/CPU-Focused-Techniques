"""Memory status and optional trimming example."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cpu_toolkit.system import memory_usage, trim_memory

before = memory_usage()
print("before:", before)
try:
    print("trim:", trim_memory())
except (NotImplementedError, PermissionError) as error:
    print("trim unavailable:", error)
print("after:", memory_usage())
