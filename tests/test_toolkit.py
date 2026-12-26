import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cpu_toolkit.parallel import cpu_work
from cpu_toolkit.profile import benchmark
from cpu_toolkit.system import parse_cpu_list, validate_affinity
from cpu_toolkit import state


class CpuListTests(unittest.TestCase):
    def test_parse_cpu_list(self):
        self.assertEqual(parse_cpu_list("0,2-4"), [0, 2, 3, 4])

    def test_parse_cpu_list_rejects_empty(self):
        with self.assertRaises(ValueError):
            parse_cpu_list("")


class ParallelTests(unittest.TestCase):
    def test_cpu_work_is_repeatable(self):
        self.assertEqual(cpu_work(100), cpu_work(100))

    def test_benchmark_shape(self):
        result = benchmark(lambda: 1 + 1, repeat=2)
        self.assertGreater(result["min_seconds"], 0)
        self.assertEqual(result["repeat"], 2.0)


class AffinityTests(unittest.TestCase):
    def test_local_affinity_is_nonempty_where_supported(self):
        if not hasattr(os, "sched_getaffinity"):
            self.skipTest("sched_getaffinity unavailable")
        self.assertGreater(len(os.sched_getaffinity(os.getpid())), 0)

    def test_affinity_range_rejects_too_high_cpu(self):
        logical_count = os.cpu_count() or 1
        with self.assertRaises(ValueError):
            validate_affinity([logical_count], os.getpid())


class StateTests(unittest.TestCase):
    def test_state_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(state, "state_path", return_value=Path(directory) / "state.json"):
                with patch.object(state, "get_priority", return_value="normal"), \
                     patch.object(state, "get_affinity", return_value=[0]), \
                     patch.object(state, "power_status", return_value={"active_plan": "test"}):
                    saved = state.save_state(os.getpid())
                    loaded = state.load_state()
                self.assertEqual(saved, loaded)
                state.clear_state()
                self.assertFalse(state.state_path().exists())


if __name__ == "__main__":
    unittest.main()
