"""Sequential historical runs sharing a verified history, retaining no duplicate monthly ledgers."""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision
from moneylab.historical._records import CanonicalRecord, HistoricalDataError
from moneylab.projection.readiness import ProjectionReadinessError

from .execution import Status, UnknownExpense, _resolve, replay
from .outcomes import (
    PERCENTILES, Boundary, Distribution, Failure, Measure, Outcome, Rate, Representatives, describe,
    representatives, summarize,
)
from .paths import History, SelectionResult, Window
from .requirements import ReplayPlan


@dataclass(frozen=True, slots=True)
class Counts:
    requested: int
    eligible: int
    attempted: int
    completed: int
    shortfalls: int
    stopped: int
    invalid: int
    unsupported: int
    errors: int

    completion: Rate
    provisional: bool

    def __post_init__(self):
        valid = self.completed + self.shortfalls
        if (self.completion != Rate(self.completed, valid) or self.provisional != (valid != self.eligible)
                or self.eligible != valid + self.stopped + self.invalid + self.unsupported + self.errors
                or not valid + self.stopped <= self.attempted <= self.eligible <= self.requested):
            raise ValueError("inconsistent historical execution counts")


@dataclass(frozen=True, slots=True)
class Batch(CanonicalRecord):
    plan_id: str
    selection: SelectionResult
    unknown_costs: tuple[tuple[str, UnknownExpense], ...]
    measure: Measure
    outcomes: tuple[Outcome, ...]
    counts: Counts
    conditional_terminal: Distribution
    trajectory: tuple[Boundary, ...]
    representatives: Representatives | None
    first_shortfall_month: Distribution
    first_shortfall_deficit: Distribution
    methodology: Revision = Revision("historical-window-outcomes", "1")
    percentiles: Revision = PERCENTILES

    def regenerate(self, plan: ReplayPlan, history: History, window: Window):
        """Recover one complete audit ledger from its private financial and economic dependencies."""
        if self.plan_id != plan.content_id or self.selection.collection_id != history.manifest.content_id:
            raise ValueError("regeneration requires the original plan and historical collection")
        saved = next((o for o in self.outcomes if o.window == window), None)
        if saved is None or saved.execution is None:
            raise ValueError("expected a recorded financial execution in this batch")
        run = replay(plan, history, window, unknown_costs=dict(self.unknown_costs))
        if summarize(run) != saved:
            raise ValueError("regenerated execution differs from retained evidence")
        return run


def _validate_selection(history, selection):
    if history.manifest.content_id != selection.collection_id:
        raise HistoricalDataError("selection requires its exact verified collection")
    starts = None
    if not selection.rolling:
        starts = [w.historical_start for w in selection.windows] + [d for d, _ in selection.rejected]
    expected = history.select(selection.financial_start, selection.horizon, starts=starts, stride=selection.stride,
                              match_month=selection.match_month)
    if expected != selection:
        raise HistoricalDataError("selection differs from its verified eligible windows")


def _preflight(plan, history, selection, choices, measure):
    if (plan.start_on, plan.horizon) != (selection.financial_start, selection.horizon):
        raise ValueError("financial dates or horizon differ from window selection")
    if measure is Measure.REAL and not plan.snapshot.preferences.use_real_dollars:
        raise ValueError("real outcomes require real reporting")
    needs = plan.requirements()
    if {b.role for b in needs.bindings} != set(history.roles):
        raise ValueError("collection roles differ from financial requirements")
    _resolve(plan, needs, history, choices)


def batch(plan: ReplayPlan, history: History, selection: SelectionResult, *, measure: Measure,
          unknown_costs=None) -> Batch:
    """Report ineligible starts separately. A technical error never enters the financial denominator."""
    if not isinstance(measure, Measure):
        raise ValueError("choose an explicit net worth measure")
    _validate_selection(history, selection)
    choices = dict(unknown_costs or {})
    if any(not isinstance(k, str) or not isinstance(v, UnknownExpense) for k, v in choices.items()):
        raise ValueError("expected typed historical expense decisions")
    outcomes = []
    samples = [[] for _ in range(selection.horizon + 1)]
    attempted = 0
    try:
        _preflight(plan, history, selection, choices, measure)
    except (NotImplementedError, ValueError) as exc:
        unsupported = isinstance(exc, NotImplementedError) or (
            isinstance(exc, ProjectionReadinessError) and any(i.code.startswith("unsupported") for i in exc.issues))
        issue = Failure.UNSUPPORTED if unsupported else Failure.INVALID
        outcomes = [Outcome(w, issue, diagnostic=str(exc)) for w in selection.windows]
    else:
        for w in selection.windows:
            attempted += 1
            try:
                run = replay(plan, history, w, unknown_costs=choices)
                outcome = summarize(run)
                observations = [run.projection.opening, *(m.closing for m in run.projection.months)]
                values = [measure.read(obs) for obs in observations]
            except NotImplementedError as exc:
                outcomes.append(Outcome(w, Failure.UNSUPPORTED, diagnostic=str(exc)))
            except ProjectionReadinessError as exc:
                outcomes.append(Outcome(w, Failure.INVALID, diagnostic=str(exc)))
            except Exception as exc:
                # No arbitrary exception text in canonical evidence (paths, private values, runtime details).
                outcomes.append(Outcome(w, Failure.ERROR, diagnostic=type(exc).__qualname__))
            else:
                outcomes.append(outcome)
                for series, value in zip(samples, values):
                    series.append(value)

    n = Counter(o.status for o in outcomes)
    valid = n[Status.COMPLETED] + n[Status.SHORTFALL]
    counts = Counts(selection.requested, len(selection.windows), attempted, n[Status.COMPLETED],
                    n[Status.SHORTFALL], n[Status.STOPPED], n[Failure.INVALID], n[Failure.UNSUPPORTED],
                    n[Failure.ERROR], Rate(n[Status.COMPLETED], valid), valid != len(selection.windows))
    completed = [o for o in outcomes if o.status is Status.COMPLETED]
    failed = [o for o in outcomes if o.status is Status.SHORTFALL]
    terminal = describe(measure.read(o.terminal) for o in completed)
    times = Counter(o.completed_months + 1 for o in failed)
    remaining = valid
    trajectory = []
    for i, values in enumerate(samples):
        remaining -= times[i]
        trajectory.append(Boundary(i, month_boundary(selection.financial_start, i), describe(values),
                                   Rate(remaining, valid)))
    return Batch(plan.content_id, selection, tuple(sorted(choices.items())), measure, tuple(outcomes), counts,
                 terminal, tuple(trajectory), representatives(completed, measure, terminal.median),
                 describe(Decimal(o.completed_months + 1) for o in failed), describe(o.deficit for o in failed))
