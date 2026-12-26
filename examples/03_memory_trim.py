"""Memory status and optional trimming example."""

from cpu_toolkit.system import memory_usage, trim_memory

before = memory_usage()
print("before:", before)
try:
    print("trim:", trim_memory())
except (NotImplementedError, PermissionError) as error:
    print("trim unavailable:", error)
print("after:", memory_usage())
