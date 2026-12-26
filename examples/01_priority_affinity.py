"""Priority and affinity example."""

from cpu_toolkit.system import get_affinity, get_priority, set_affinity, set_priority

print("priority:", get_priority())
print("affinity:", get_affinity())
set_priority("normal")
print("affinity after setting normal:", get_affinity())
