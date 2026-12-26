"""Task-based CPU parallelism examples using the standard library."""

from __future__ import annotations

from concurrent import futures
from typing import Callable, Iterable, TypeVar


T = TypeVar("T")
R = TypeVar("R")


def map_threaded(function: Callable[[T], R], items: Iterable[T], workers: int | None = None) -> list[R]:
    """Map I/O- or GIL-friendly work concurrently."""
    with futures.ThreadPoolExecutor(max_workers=workers) as executor:
        return list(executor.map(function, items))


def map_processes(function: Callable[[T], R], items: Iterable[T], workers: int | None = None) -> list[R]:
    """Map CPU-bound work across processes.

    On platforms with spawn semantics, ``function`` and any inputs must be picklable.
    """
    with futures.ProcessPoolExecutor(max_workers=workers) as executor:
        return list(executor.map(function, items))


def cpu_work(number: int) -> int:
    """A small CPU-bound task suitable for parallelism demonstrations."""
    total = 0
    for value in range(1, number + 1):
        total = (total + value * value) % 1_000_000_007
    return total
