"""Immutable job requests, execution policy and auditable run snapshots."""

from dataclasses import dataclass, replace
from enum import Enum

from moneylab.domain.values import Revision, integer
from moneylab.historical._records import CanonicalRecord, require_digest

from .backend import Policy, Resolution
from .execution import Sample, Status
from .precision import Look, Plan, assess, validate_plan
from .retention import Mode, Retention, selected
from .specification import Environment, Specification, count


class State(str, Enum):
    PENDING = "pending"
    PREPARING = "preparing"
    RUNNING = "running"
    COMPLETED = "completed"
    LIMITED = "resource-limited"
    CANCELLED = "cancelled"
    FAILED = "failed"


class Execution(str, Enum):
    INTERACTIVE = "interactive"
    MANAGED = "managed"


@dataclass(frozen=True, slots=True)
class Controls:
    mode: Execution = Execution.MANAGED
    policy: Policy = Policy()
    batch: int = 128
    limit: int | None = None
    milliseconds: int | None = None
    retained_bytes: int | None = None
    checkpoint_every: int = 10

    def __post_init__(self):
        if not isinstance(self.mode, Execution) or not isinstance(self.policy, Policy):
            raise ValueError("invalid execution controls")
        for n in (self.batch, self.checkpoint_every):
            count(n)
        for n in (self.limit, self.milliseconds, self.retained_bytes):
            if n is not None:
                count(n)

    @classmethod
    def interactive(cls, *, batch=4, limit=100, milliseconds=2000, retained_bytes=8_000_000, **options):
        return cls(Execution.INTERACTIVE, batch=batch, limit=limit, milliseconds=milliseconds,
                   retained_bytes=retained_bytes, **options)


@dataclass(frozen=True, slots=True)
class Job(CanonicalRecord):
    specification: Specification
    objective: int | Plan
    retention: Retention = Retention()

    def __post_init__(self):
        if not isinstance(self.specification, Specification) or not isinstance(self.retention, Retention):
            raise ValueError("invalid job")
        if isinstance(self.objective, Plan):
            validate_plan(self.specification, self.objective)
        else:
            count(self.objective)
        if any(i >= self.maximum for i in self.retention.designated):
            raise ValueError("designated index outside request")

    @property
    def plan(self):
        return self.objective if isinstance(self.objective, Plan) else None

    @property
    def maximum(self):
        return self.plan.maximum if self.plan else self.objective


@dataclass(frozen=True, slots=True)
class Progress:
    state: State
    executed: int
    maximum: int
    budget: int
    elapsed_ms: int
    latest: Look | None
    reason: str


@dataclass(frozen=True, slots=True)
class Run(CanonicalRecord):
    sample: Sample
    objective: int | Plan
    retention: Retention
    controls: Controls
    resolution: Resolution
    parent_id: str | None
    history: tuple[Look, ...]
    state: State
    reason: str
    elapsed_ms: int
    version: Revision = Revision("local-simulation-run", "1")

    @property
    def job(self):
        return Job(self.sample.specification, self.objective, self.retention)


def reusable(old, job):
    if old.specification != job.specification or old.retention != job.retention:
        return False
    if old.plan is None:
        return job.plan is None and old.maximum <= job.maximum
    if job.plan is None or replace(job.plan, targets=old.plan.targets) != old.plan:
        return False
    # Same population, confidence and looks. Only narrow the precision rule.
    return len(old.plan.targets) == len(job.plan.targets) and all(
        a.absolute >= b.absolute and a.relative >= b.relative
        and replace(a, absolute=b.absolute, relative=b.relative) == b
        for a, b in zip(old.plan.targets, job.plan.targets)
    )


def evaluations(sample, plan):
    if not plan:
        return ()
    history = []
    for n in plan.looks:
        if n > len(sample.trials):
            break
        look = assess(replace(sample, trials=sample.trials[:n]), plan)
        if look.reason not in ("below-minimum", "continue") and n < len(sample.trials):
            raise ValueError("checkpoint ran past a stopping look")
        history.append(look)
    return tuple(history)


def validate_resume(run, job):
    sample = run.sample
    integer(run.elapsed_ms, minimum=0)
    if run.parent_id is not None:
        require_digest(run.parent_id)
    if (run.version != Revision("local-simulation-run", "1") or sample.environment != Environment.current()
            or run.resolution.policy != run.controls.policy or not reusable(run.job, job)
            or run.job.maximum != sample.requested or sample.errors
            or run.state not in (State.RUNNING, State.COMPLETED, State.LIMITED, State.CANCELLED)):
        raise ValueError("incompatible checkpoint")
    if run.state is State.COMPLETED:
        if run.job.plan:
            if not run.history or run.history[-1].reason != "converged":
                raise ValueError("missing convergence")
        elif not sample.complete:
            raise ValueError("missing fixed trials")
    full = job.retention.mode is Mode.FULL
    detailed = selected(sample, job.retention) if run.state is State.COMPLETED else set()
    for k, row in enumerate(sample.trials):
        if row.index != k:
            raise ValueError("checkpoint is not a contiguous prefix")
        names = tuple(o.name for o in row.outcomes) if full or k in detailed else ()
        if tuple(d.name for d in row.details) != names:
            raise ValueError("inconsistent retained detail")
        for c, o in zip(job.specification.cases, row.outcomes, strict=True):
            end = o.status is Status.COMPLETED
            months = tuple(i for i in job.specification.output.months if i <= o.completed)
            if (not 0 <= o.completed <= c.strategy.months or end != (o.completed == c.strategy.months)
                    or end != (o.terminal is not None) or (end and o.terminal.month != o.completed)
                    or tuple(p.month for p in o.trajectory) != months):
                raise ValueError("inconsistent outcome")
    if evaluations(sample, run.job.plan) != run.history:
        raise ValueError("invalid checkpoint look history")
