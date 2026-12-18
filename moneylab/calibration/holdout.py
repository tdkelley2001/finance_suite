"""Prespecified retrospective chronological splits on a single retained vintage."""

from dataclasses import dataclass
from decimal import localcontext

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision
from moneylab.historical._records import CanonicalRecord
from moneylab.historical.series import Period

from .conversion import Construction, construct
from .diagnostics import Comparison, evaluate
from .estimates import PRECISION, Result, fit
from .evidence import Evidence
from .samples import Interval, Method, Specification, resolve


@dataclass(frozen=True, slots=True)
class Split:
    training: Period
    validation: Period

    def __post_init__(self):
        Interval(self.training)
        Interval(self.validation)
        if self.training.end_before > self.validation.start_on:
            raise ValueError("training must end before validation observations")


def expanding(first: Split, step_months: int, count: int) -> tuple[Split, ...]:
    if type(step_months) is not int or type(count) is not int or min(step_months, count) < 1:
        raise ValueError("positive whole step and split count required")
    train, test = first.training, first.validation
    return tuple(Split(Period(train.start_on, month_boundary(train.end_before, k)),
                       Period(month_boundary(test.start_on, k), month_boundary(test.end_before, k)))
                 for k in range(0, count*step_months, step_months))


@dataclass(frozen=True, slots=True)
class Fold:
    split: Split
    training: Result
    construction: Construction
    validation: Comparison | None
    failures: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Holdout(CanonicalRecord):
    folds: tuple[Fold, ...]
    validation_overlap: bool
    methodology: Revision = Revision("retrospective-chronological-gaussian", "1")


def _fold(evidence, method, split):
    training = fit(evidence, Specification(evidence.reference, method, Interval(split.training)))
    construction = construct(training)
    if construction.failures:
        return Fold(split, training, construction, None, construction.failures)
    # All comparisons use exactly the training assumptions. A shorter validation
    # sample can be described without meeting the policy threshold for fitting.
    mask = resolve(evidence, Specification(evidence.reference, method, Interval(split.validation)))
    missing = tuple(s for s in mask.unavailable if s.endswith("/requested-coverage-unavailable"))
    if missing:
        return Fold(split, training, construction, None, missing)
    with localcontext(PRECISION):
        comparison, values, _ = evaluate(evidence, construction.require(), mask.selected, mask.common)
    failures = tuple(f"validation/{c.role}/incompatible-total-loss/{day.isoformat()}"
                     for c in comparison.characteristics for day in c.coverage.dates()
                     if values[c.role][day] == -1)
    return Fold(split, training, construction, comparison, failures)


def validate(evidence: Evidence, method: Method, splits: tuple[Split, ...]) -> Holdout:
    if not splits or any(not isinstance(s, Split) for s in splits):
        raise ValueError("expected chronological splits")
    if any(a.validation.start_on >= b.validation.start_on for a, b in zip(splits, splits[1:])):
        raise ValueError("validation starts must be strictly increasing")
    overlap = any(a.validation.end_before > b.validation.start_on for a, b in zip(splits, splits[1:]))
    return Holdout(tuple(_fold(evidence, method, s) for s in splits), overlap)
