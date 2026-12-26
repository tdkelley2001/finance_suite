"""Select compact results first. Restore details only against the original sample."""

from dataclasses import dataclass, replace
from enum import Enum

from .execution import Sample, Status, Trial, fixed, trial
from .specification import Environment


class Mode(str, Enum):
    SUMMARY = "summary"
    SELECTIVE = "selective"
    FULL = "full"


class Representative(str, Enum):
    WORST = "lowest_completed"
    MEDIAN = "lower_middle_completed"
    BEST = "highest_completed"
    ADVERSE = "earliest_shortfall"


@dataclass(frozen=True, slots=True)
class Retention:
    mode: Mode = Mode.SELECTIVE
    designated: tuple[int, ...] = ()
    rules: tuple[Representative, ...] = (Representative.MEDIAN, Representative.ADVERSE)

    def __post_init__(self):
        ids, rules = tuple(self.designated), tuple(self.rules)
        if (not isinstance(self.mode, Mode) or any(type(i) is not int or i < 0 for i in ids)
                or any(not isinstance(r, Representative) for r in rules)
                or (ids and self.mode is not Mode.SELECTIVE)):
            raise ValueError("invalid retention policy")
        object.__setattr__(self, "designated", tuple(sorted(set(ids))))
        object.__setattr__(self, "rules", tuple(sorted(set(rules), key=lambda r: r.value)))


def reconstruct(sample: Sample, index: int) -> Trial:
    if type(index) is not int or sample.environment != Environment.current():
        raise ValueError("invalid index or incompatible simulation environment")
    expected = next((t for t in sample.trials if t.index == index), None)
    if expected is None:
        raise ValueError("index was not executed")
    actual = trial(sample.specification, index, detail=True)
    if (expected.outcomes != actual.outcomes or (expected.details and expected != actual)
            or any(o.status is Status.ERROR for o in actual.outcomes)):
        raise ValueError("cannot reproduce recorded trial")
    return actual


def selected(sample, policy):
    if policy.mode is Mode.FULL:
        return {t.index for t in sample.trials}
    if policy.mode is Mode.SUMMARY:
        return set()
    if any(i >= sample.requested for i in policy.designated):
        raise ValueError("designated index outside request")
    indices = set(policy.designated)
    valid = [t for t in sample.trials if all(o.status is not Status.ERROR for o in t.outcomes)]
    for j in range(len(sample.specification.cases)):
        completed = sorted((t.outcomes[j].terminal.nominal, t.index) for t in valid if t.outcomes[j].terminal)
        if completed:
            for rule, k in ((Representative.WORST, 0), (Representative.MEDIAN, (len(completed)-1)//2),
                            (Representative.BEST, -1)):
                if rule in policy.rules:
                    target = completed[k][0]
                    indices.add(next(i for value, i in completed if value == target))
        if Representative.ADVERSE in policy.rules:
            stops = [(t.outcomes[j].completed, t.index) for t in valid if t.outcomes[j].status is Status.SHORTFALL]
            if stops:
                indices.add(min(stops)[1])
    return indices


def retain(sample, policy=Retention()):
    ids = selected(sample, policy)
    def detail(t):
        if t.index not in ids:
            return replace(t, details=()) if t.details else t
        if t.details or any(o.status is Status.ERROR for o in t.outcomes):
            return t
        return reconstruct(sample, t.index)
    return replace(sample, trials=tuple(map(detail, sample.trials)))


def collect(spec, requested, policy=Retention(), *, size=32):
    return retain(fixed(spec, requested, size=size, detail=policy.mode is Mode.FULL), policy)
