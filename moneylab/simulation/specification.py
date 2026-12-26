"""Financial and economic inputs are immutable. Scheduling is a separate decision."""

from dataclasses import dataclass
from datetime import date
from platform import machine, python_version, system

from moneylab.calibration.alternatives import ParameterSet
from moneylab.calibration.conversion import CONVERSION
from moneylab.configuration.models import MonthlyProjectionInputs
from moneylab.configuration.snapshot import ResolvedAnalysis
from moneylab.domain.values import Revision, distinct_ids, distinct_records, identifier, integer
from moneylab.economics.parameters import ParameterProvenance, ParameterSourceKind, StochasticParameters
from moneylab.economics.paths import EconomicPath, SeriesKind, _check_generation_index, _generation_end
from moneylab.economics.stochastic import RANDOM_ALGORITHM, SEED_DERIVATION, generate_economic_path
from moneylab.historical._records import CanonicalRecord
from moneylab.historical.provenance import PermissionStatus
from moneylab.investment.resolve import InvestmentOpening
from moneylab.projection.path_execution import PositionExposure
from moneylab.projection.readiness import METHODOLOGY, PATH_METHODOLOGY, PORTFOLIO_METHODOLOGY
from moneylab.replay.paths import METHOD as HISTORICAL_PATH_METHOD


METHOD = Revision("indexed-financial-simulation", "1")


@dataclass(frozen=True, slots=True)
class Environment:
    python: str
    numpy: str
    system: str
    machine: str
    generator: Revision = RANDOM_ALGORITHM
    addressing: Revision = SEED_DERIVATION
    settlement: Revision = METHODOLOGY
    path_execution: Revision = PATH_METHODOLOGY
    portfolio_execution: Revision = PORTFOLIO_METHODOLOGY
    simulation: Revision = METHOD

    @classmethod
    def current(cls):
        import numpy
        return cls(python_version(), numpy.__version__, system(), machine())


def _research_lineage(provenance: ParameterProvenance) -> bool:
    # Calibration descendants can carry a hypothesis or scenario kind.
    return (
        provenance.kind is ParameterSourceKind.RESEARCH_CALIBRATION
        or provenance.calibration is not None
        or (provenance.dataset is not None and provenance.dataset.id == "evidence")
        or (provenance.source is not None and provenance.source.id in (CONVERSION.id, "parameter-proposal"))
    )


@dataclass(frozen=True, slots=True)
class Gaussian(CanonicalRecord):
    parameters: StochasticParameters
    seed: int
    research: ParameterSet | None = None

    def __post_init__(self):
        _check_generation_index(self.seed, 0)
        if not isinstance(self.parameters, StochasticParameters):
            raise ValueError("expected resolved parameters")
        root = self.parameters.provenance
        series = tuple(item.provenance for item in self.parameters.series if item.provenance is not None)
        if self.research is None:
            if any(_research_lineage(p) for p in (root, *series)):
                raise ValueError("attach the verified research parameter set")
            return
        if not isinstance(self.research, ParameterSet) or self.research.effective != self.parameters:
            raise ValueError("research assumptions do not match")
        if self.research.usage.private_simulation is not PermissionStatus.PERMITTED:
            raise PermissionError("private simulation requires permission")
        for p in series:
            if _research_lineage(p) and (p.dataset not in (None, root.dataset)
                                         or p.calibration not in (None, root.calibration)):
                raise ValueError("series lineage conflicts with the research parameter set")

    def path(self, start: date, months: int, index: int) -> EconomicPath:
        return generate_economic_path(self.parameters, start, months, master_seed=self.seed, path_index=index)


@dataclass(frozen=True, slots=True)
class Supplied(CanonicalRecord):
    """A prevalidated realized path, repeated without an IID sampling claim."""
    realized: EconomicPath

    def __post_init__(self):
        if not isinstance(self.realized, EconomicPath):
            raise ValueError("expected a realized path")
        metadata = self.realized.metadata
        if (metadata.methodology.id == HISTORICAL_PATH_METHOD.id
                or (metadata.source is not None and metadata.source.id == "historical-path-source")):
            raise ValueError("use historical replay to validate evidence, permissions and expense treatment")

    def path(self, start, months, index):
        if (start, months) != (self.realized.start_on, self.realized.horizon_months):
            raise ValueError("incompatible supplied path")
        return self.realized


@dataclass(frozen=True, slots=True)
class Strategy(CanonicalRecord):
    snapshot: ResolvedAnalysis
    opening: InvestmentOpening | None = None
    exposures: tuple[PositionExposure, ...] = ()
    real_activities: tuple[str, ...] = ()

    def __post_init__(self):
        s = self.snapshot
        if (not isinstance(s, ResolvedAnalysis) or not isinstance(s.request.inputs, MonthlyProjectionInputs)
                or s.profile is None or s.assumptions.annual_inflation is not None):
            raise ValueError("expected resolved monthly projection with path-supplied inflation")
        if self.opening is not None and (not isinstance(self.opening, InvestmentOpening)
                                         or self.opening.snapshot_content_id != s.content_id):
            raise ValueError("opening must match this financial snapshot")
        object.__setattr__(self, "exposures", distinct_records(
            self.exposures, PositionExposure, key=lambda e: e.position_id))
        object.__setattr__(self, "real_activities", distinct_ids(self.real_activities))

    @property
    def start(self):
        return self.snapshot.request.inputs.start_on

    @property
    def months(self):
        return self.snapshot.preferences.horizon_months


@dataclass(frozen=True, slots=True)
class Case(CanonicalRecord):
    name: str
    strategy: Strategy
    source: Gaussian | Supplied

    def __post_init__(self):
        identifier(self.name)
        s = self.strategy
        if not isinstance(s, Strategy):
            raise ValueError("expected a financial strategy")
        if isinstance(self.source, Gaussian):
            _generation_end(s.start, s.months)
            currency = self.source.parameters.currency
            series = (x.series for x in self.source.parameters.series)
        elif isinstance(self.source, Supplied):
            path = self.source.path(s.start, s.months, 0)
            currency, series = path.generation_currency, path.series
        else:
            raise ValueError("unsupported economic source")
        if currency is not None and currency != s.snapshot.profile.currency:
            raise ValueError("currency mismatch")
        kinds = {x.id: x.kind for x in series}
        if ((s.snapshot.preferences.use_real_dollars or s.real_activities)
                and SeriesKind.INFLATION not in kinds.values()):
            raise ValueError("missing inflation")
        for exposure in s.exposures:
            if exposure.series_id and kinds.get(exposure.series_id) is not SeriesKind.INVESTMENT_RETURN:
                raise ValueError("missing return series")


@dataclass(frozen=True, slots=True)
class Output:
    months: tuple[int, ...] = ()

    def __post_init__(self):
        values = tuple(self.months)
        for k in values:
            integer(k, minimum=0)
        if len(set(values)) != len(values):
            raise ValueError("duplicate observation month")
        object.__setattr__(self, "months", tuple(sorted(values)))


@dataclass(frozen=True, slots=True)
class Specification(CanonicalRecord):
    cases: tuple[Case, ...]
    output: Output = Output()
    methodology: Revision = METHOD

    def __post_init__(self):
        cases = tuple(self.cases)
        if (not cases or any(not isinstance(c, Case) for c in cases)
                or not isinstance(self.output, Output) or self.methodology != METHOD):
            raise ValueError("invalid simulation specification")
        distinct_ids(c.name for c in cases)
        if any(k > c.strategy.months for c in cases for k in self.output.months):
            raise ValueError("observation outside horizon")
        object.__setattr__(self, "cases", cases)


def count(value):
    integer(value, minimum=1)
    _check_generation_index(0, value-1)
    return value
