"""Run local batches, reporting progress and publishing recoverable prefixes."""

from dataclasses import replace
from time import monotonic_ns

from .backend import Runner
from .checkpoint import Writer, load
from .execution import Sample, Status
from .jobs import Controls, Job, Progress, Run, State, evaluations
from .precision import assess
from .retention import Mode, retain, selected
from .specification import Environment


_TRANSITIONS = {
    State.PENDING: (State.PREPARING,),
    State.PREPARING: (State.RUNNING, State.FAILED),
    State.RUNNING: (State.COMPLETED, State.LIMITED, State.CANCELLED, State.FAILED),
}


def _bytes(row):
    return len(row.to_json().encode())


class _Attempt:
    def __init__(self, job, controls, progress):
        self.job = job
        self.controls = controls
        self.progress = progress
        self.budget = min(job.maximum, controls.limit or job.maximum)
        self.start = monotonic_ns()
        self.rows = []
        self.history = []
        self.state = State.PENDING
        self.parent_id = None
        self.used = 0

    def elapsed(self):
        return (monotonic_ns()-self.start)//1_000_000

    def notify(self, reason, state=None):
        if state is not None:
            if state not in _TRANSITIONS.get(self.state, ()):
                raise RuntimeError("invalid run transition")
            self.state = state
        if self.progress:
            self.progress(Progress(self.state, len(self.rows), self.job.maximum, self.budget, self.elapsed(),
                                   self.history[-1] if self.history else None, reason))

    def sample(self):
        return Sample(self.job.specification, self.env, self.job.maximum, tuple(self.rows))

    def restore(self, path):
        old = load(path, self.job)
        self.parent_id = old.content_id
        if len(old.sample.trials) > self.budget:
            raise ValueError("budget smaller than existing prefix")
        self.rows = [replace(t, details=()) if t.details and self.job.retention.mode is Mode.SELECTIVE else t
                     for t in old.sample.trials]
        self.history = list(evaluations(self.sample(), self.job.plan))
        if self.controls.retained_bytes is not None:
            self.used = sum(map(_bytes, self.rows))
            if self.used > self.controls.retained_bytes:
                raise ValueError("retention limit smaller than existing prefix")

    def snapshot(self, state, reason):
        return Run(self.sample(), self.job.objective, self.job.retention, self.controls, self.runner.resolution,
                   self.parent_id, tuple(self.history), state, reason, self.elapsed())

    def finish(self, state, reason):
        if state is State.COMPLETED and self.job.retention.mode is Mode.SELECTIVE:
            compact = self.sample()
            keep = selected(compact, self.job.retention)
            detailed = retain(compact, self.job.retention)
            if self.controls.retained_bytes is not None:
                extra = sum(_bytes(t)-_bytes(self.rows[t.index]) for t in detailed.trials if t.index in keep)
                if self.used+extra > self.controls.retained_bytes:
                    state, reason = State.LIMITED, "detail-bytes"
            if state is State.COMPLETED:
                self.rows = list(detailed.trials)
        result = self.snapshot(state, reason)
        if self.writer and state is not State.FAILED:
            self.writer.save(result)
        self.notify(reason, state)
        return result

    def execute(self, resume, checkpoint, cancel):
        self.notify("queued")
        self.notify("initializing", State.PREPARING)
        self.env = Environment.current()
        if resume is not None:
            self.restore(resume)
        self.writer = Writer(checkpoint) if checkpoint is not None else None
        detail = self.job.retention.mode is Mode.FULL
        self.runner = Runner(self.job.specification, self.controls.policy, detail=detail)
        with self.runner:
            self.notify("ready", State.RUNNING)
            return self.loop(cancel)

    def loop(self, cancel):
        plan = self.job.plan
        groups = 0
        while True:
            n = len(self.rows)
            if plan and self.history:
                reason = self.history[-1].reason
                if reason == "converged":
                    return self.finish(State.COMPLETED, reason)
                if reason in ("maximum", "unsupported"):
                    return self.finish(State.LIMITED, reason)
            if plan is None and n == self.job.maximum:
                return self.finish(State.COMPLETED, "fixed-count")
            if cancel is not None and cancel():
                return self.finish(State.CANCELLED, "cancelled")
            if n >= self.budget:
                return self.finish(State.LIMITED, "count-limit")
            if self.controls.milliseconds is not None and self.elapsed() >= self.controls.milliseconds:
                return self.finish(State.LIMITED, "time-limit")

            next_look = plan.looks[len(self.history)] if plan else self.job.maximum
            end = min(next_look, self.budget, n+self.controls.batch)
            rows = self.runner.batch(n, end)
            if tuple(t.index for t in rows) != tuple(range(n, end)):
                raise RuntimeError("backend returned a different index range")
            if self.controls.retained_bytes is not None:
                size = sum(map(_bytes, rows))
                if self.used+size > self.controls.retained_bytes:
                    return self.finish(State.LIMITED, "retained-bytes")
                self.used += size
            self.rows.extend(rows)
            if any(o.status is Status.ERROR for t in rows for o in t.outcomes):
                return self.finish(State.FAILED, "execution-error")
            if plan and end == next_look:
                self.history.append(assess(self.sample(), plan))
            groups += 1
            if self.writer and groups % self.controls.checkpoint_every == 0:
                self.writer.save(self.snapshot(State.RUNNING, "batch"))
            self.notify("batch")


def run(job: Job, controls=Controls(), *, progress=None, cancel=None, checkpoint=None, resume=None) -> Run:
    """Synchronous. A callback can request cancellation at the next batch boundary."""
    attempt = _Attempt(job, controls, progress)
    try:
        return attempt.execute(resume, checkpoint, cancel)
    except Exception as exc:
        if State.FAILED in _TRANSITIONS.get(attempt.state, ()):
            attempt.notify(type(exc).__name__, State.FAILED)
        raise
