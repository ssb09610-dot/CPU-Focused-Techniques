import os
import unittest

from cpu_toolkit.parallel import cpu_work
from cpu_toolkit.profile import benchmark
from cpu_toolkit.system import parse_cpu_list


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


if __name__ == "__main__":
    unittest.main()
