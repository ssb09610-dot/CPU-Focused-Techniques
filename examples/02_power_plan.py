"""Power-plan status and Windows switching example."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cpu_toolkit.power import power_status

print(power_status())
