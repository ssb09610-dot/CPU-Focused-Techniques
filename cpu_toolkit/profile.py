"""Simple benchmark and profiling helpers."""

from __future__ import annotations

import cProfile
import io
import pstats
import time
import tracemalloc
from collections.abc import Callable, Iterable
from typing import Any


def benchmark(function: Callable[..., Any], *args: Any, repeat: int = 5, **kwargs: Any) -> dict[str, float]:
    """Measure minimum, median, and mean elapsed wall time."""
    import statistics

    samples = []
    for _ in range(repeat):
        start = time.perf_counter()
        function(*args, **kwargs)
        samples.append(time.perf_counter() - start)
    return {
        "min_seconds": min(samples),
        "median_seconds": statistics.median(samples),
        "mean_seconds": statistics.mean(samples),
        "repeat": float(repeat),
    }


def profile(function: Callable[..., Any], *args: Any, sort: str = "cumulative", limit: int = 20, **kwargs: Any) -> str:
    """Run cProfile and return a compact human-readable report."""
    profiler = cProfile.Profile()
    profiler.enable()
    try:
        function(*args, **kwargs)
    finally:
        profiler.disable()
    stream = io.StringIO()
    pstats.Stats(profiler, stream=stream).strip_dirs().sort_stats(sort).print_stats(limit)
    return stream.getvalue()


def memory_profile(function: Callable[..., Any], *args: Any, **kwargs: Any) -> tuple[Any, dict[str, int]]:
    """Measure peak Python heap allocation with tracemalloc."""
    tracemalloc.start()
    try:
        result = function(*args, **kwargs)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    return result, {"peak_bytes": peak}
