"""Synthetic integration studies. Run as a module, without any historical store."""

from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory

from moneylab.economics.parameters import LogCorrelation
from moneylab.simulation.backend import Backend, Policy
from moneylab.simulation.comparisons import compare, compatibility
from moneylab.simulation.jobs import Controls, Job, State
from moneylab.simulation.lifecycle import run
from moneylab.simulation.outcomes import report
from moneylab.simulation.precision import Metric, Plan, Target
from moneylab.simulation.retention import Mode, Retention, reconstruct
from moneylab.simulation.specification import Gaussian

from .simulation_workloads import workload


def studies():
    summary = Retention(Mode.SUMMARY)
    saving = workload("saving", 120, points=(0, 60, 120))
    fixed = run(Job(saving, 24, Retention(designated=(2,))))
    values = report(fixed.sample).strategies[0].terminal_nominal_completed
    print("Accumulation", values.n, "mean", round(values.mean, 2), "median", values.median,
          "lower tail", round(values.lower_tail_mean, 2))
    retained = [t.index for t in fixed.sample.trials if t.details]
    assert fixed.sample.trials[2] == reconstruct(fixed.sample, 2)
    other = next(i for i in range(24) if i not in retained)
    print("Selective indices", retained, "on demand", other, reconstruct(fixed.sample, other).content_id)

    # Loose precision to keep this demonstration small.
    plan = Plan((Target(Metric.SHORTFALL, D(".23")),), (12, 36, 64), minimum=12)
    retirement = run(Job(workload("withdrawal", 360), plan), Controls(batch=12))
    for look in retirement.history:
        ci, = look.intervals
        print("Funding", look.n, look.reason, "rate and bounds",
              [round(x, 4) for x in (ci.estimate, ci.lower, ci.upper)])
    first = retirement.sample.trials[0].outcomes[0]
    print("Trial zero", first.status.value, "first unfunded month", first.completed+1, "deficit", first.shortfall)
    assert first.terminal is None and retirement.state is State.COMPLETED

    spec = workload("saving", 120, strategies=2)
    a, b = spec.cases
    base = a.source.parameters
    higher = replace(base, series=tuple(replace(x, annual_expectation=x.annual_expectation+D(".01"))
                                        if x.series.id != "inflation" else x for x in base.series))
    singular = replace(base, correlation=LogCorrelation(base.correlation.series_ids, ((D(1),)*2,)*2))
    def alternative(label, p, seed=42):
        return replace(a, name=label, source=Gaussian(p, seed))
    try:
        compatibility(replace(spec, cases=(a, alternative("mismatch", singular))), 1)
    except ValueError as exc:
        print("Pair rejected", exc)
    else:
        raise AssertionError("mismatched innovation roles")
    multi = replace(spec, cases=(a, b, alternative("shift", higher), alternative("independent", singular, 53)))
    sample = run(Job(multi, 24, summary)).sample
    for j in (1, 2, 3):
        c = compare(sample, j, threshold=D(100))
        print(c.relationship.mode.value, "eligible funding pairs", c.eligible_funding, c.joint,
              "paired median", c.terminal_change.median if c.terminal_change else None,
              "difference of means", round(c.difference_of_completed_means, 2))

    with TemporaryDirectory() as root:
        prefix, done = Path(root)/"partial", Path(root)/"done"
        job = Job(saving, 12, summary)
        events = []
        partial = run(job, Controls(batch=4, checkpoint_every=1), checkpoint=prefix,
                      progress=events.append, cancel=lambda: events[-1].executed >= 4)
        resumed = run(job, resume=prefix, checkpoint=done)
        extended = run(replace(job, objective=24), resume=done)
        assert resumed.parent_id == partial.content_id and extended.parent_id == resumed.content_id
        print("Attempt states", [e.state.value for e in events], "completed totals",
              len(resumed.sample.trials), len(extended.sample.trials))
        reference = run(Job(saving, 24, summary), Controls(policy=Policy(Backend.REFERENCE)))
        assert reference.sample == extended.sample
        print("Reference ms", reference.elapsed_ms, extended.resolution.actual.value,
              "additional 12 trials ms", extended.elapsed_ms)
    accelerated = run(Job(saving, 24, summary))
    assert accelerated.sample == reference.sample
    print("Prepared 24 trial ms", accelerated.elapsed_ms, "sample", accelerated.sample.content_id)


if __name__ == "__main__":
    studies()
