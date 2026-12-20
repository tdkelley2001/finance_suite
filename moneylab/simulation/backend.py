"""Explicit backend resolution and bounded, index-ordered local execution."""

from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from enum import Enum
import multiprocessing
import os
from time import perf_counter

from .execution import Sample, Timing, trial
from .prepared import Prepared, supported
from .specification import Environment, count


class Backend(str, Enum):
    AUTO = "auto"
    REFERENCE = "reference"
    PREPARED = "prepared-direct-v1"


@dataclass(frozen=True, slots=True)
class Policy:
    backend: Backend = Backend.AUTO
    workers: int = 1
    fallback: bool = True

    def __post_init__(self):
        count(self.workers)
        if not isinstance(self.backend, Backend) or type(self.fallback) is not bool:
            raise ValueError("invalid backend policy")


@dataclass(frozen=True, slots=True)
class Resolution:
    policy: Policy
    actual: Backend
    reason: str


def resolve(spec, policy, detail):
    if policy.workers > min(os.cpu_count() or 1, 61):
        raise ValueError("worker limit exceeds available CPU or portable process limit")
    if policy.backend is Backend.REFERENCE:
        return Resolution(policy, Backend.REFERENCE, "requested")
    if not detail and supported(spec):
        return Resolution(policy, Backend.PREPARED, "compact direct Gaussian cases")
    if not policy.fallback:
        raise ValueError("requested acceleration unavailable and fallback disabled")
    reason = "full detail" if detail else "investment policy or supplied path"
    return Resolution(policy, Backend.REFERENCE, reason)


class _Local:
    def __init__(self, spec, actual, detail):
        self.spec = spec
        self.detail = detail
        self.prepared = Prepared(spec) if actual is Backend.PREPARED else None

    def batch(self, indices, timing):
        if self.prepared:
            return tuple(self.prepared.trial(i, timing) for i in indices)
        return tuple(trial(self.spec, i, detail=self.detail, timing=timing) for i in indices)


def _initialize(spec, actual, detail):
    global _worker
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "BLIS_NUM_THREADS"):
        os.environ[name] = "1"
    _worker = _Local(spec, actual, detail)


def _work(indices):
    clock = Timing()
    start = perf_counter()
    result = _worker.batch(indices, clock)
    return result, clock, perf_counter()-start


class Runner:
    """Reuse one plan or pool for all batches of a job. Caller owns retention."""

    def __init__(self, spec, policy=Policy(), *, detail=False):
        self.spec = spec
        self.resolution = resolve(spec, policy, detail)
        self.detail = detail
        self.clock = Timing()
        self.pool = self.local = None
        self.worker_seconds = 0.

    def __enter__(self):
        start = perf_counter()
        if self.pool or self.local:
            raise RuntimeError("already running")
        actual = self.resolution.actual
        workers = self.resolution.policy.workers
        if workers == 1:
            self.local = _Local(self.spec, actual, self.detail)
        else:
            self.pool = ProcessPoolExecutor(workers, mp_context=multiprocessing.get_context("spawn"),
                                            initializer=_initialize, initargs=(self.spec, actual, self.detail))
        self.clock.preparation += perf_counter()-start
        return self

    def __exit__(self, *exc):
        if self.pool:
            self.pool.shutdown(wait=True, cancel_futures=True)
        self.pool = self.local = None

    def batch(self, first, end):
        count(end)
        if type(first) is not int or not 0 <= first < end:
            raise ValueError("invalid interval")
        if self.local:
            return self.local.batch(range(first, end), self.clock)
        if not self.pool:
            raise RuntimeError("use the runner as a context manager")
        # At most two tasks per worker in flight. map preserves input order.
        tasks = 2*self.resolution.policy.workers
        step = (end-first+tasks-1)//tasks
        slices = (range(i, min(i+step, end)) for i in range(first, end, step))
        rows = []
        for results, clock, seconds in self.pool.map(_work, slices):
            rows.extend(results)
            self.worker_seconds += seconds
            self.clock.generation += clock.generation
            self.clock.preparation += clock.preparation
            self.clock.execution += clock.execution
            self.clock.aggregation += clock.aggregation
        return tuple(rows)

    def fixed(self, requested, *, size=64, reverse=False):
        count(requested)
        count(size)
        env = Environment.current()
        starts = range(0, requested, size)
        rows = (row for i in (reversed(starts) if reverse else starts)
                for row in self.batch(i, min(i+size, requested)))
        return Sample(self.spec, env, requested, tuple(rows))
