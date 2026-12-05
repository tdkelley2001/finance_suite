"""Immutable monthly economic paths and their construction metadata."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal, localcontext
from enum import Enum
from hashlib import sha256

from moneylab import _codec
from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision, currency_code, distinct_ids, distinct_records, identifier

from .rates import CALCULATION_CONTEXT, monthly_effective_rate, validate_annual_effective_rate


class EconomicPathError(ValueError):
    """Economic observations or exposure inputs are unusable for a path run."""


class SeriesKind(str, Enum):
    INVESTMENT_RETURN = "investment_return"
    INFLATION = "inflation"


@dataclass(frozen=True, slots=True)
class EconomicSeries:
    id: str
    kind: SeriesKind

    def __post_init__(self):
        try:
            identifier(self.id)
        except ValueError as exc:
            raise EconomicPathError(str(exc)) from exc
        if not isinstance(self.kind, SeriesKind):
            raise EconomicPathError("expected an economic series kind")


@dataclass(frozen=True, slots=True)
class EconomicObservation:
    series_id: str
    monthly_rate: Decimal

    def __post_init__(self):
        try:
            identifier(self.series_id)
        except ValueError as exc:
            raise EconomicPathError(str(exc)) from exc
        rate = self.monthly_rate
        if not isinstance(rate, Decimal) or not rate.is_finite() or rate < -1:
            raise EconomicPathError("monthly rates must be finite Decimals at least -1")
        # Keep the canonical whole-number envelope but retain conversion precision.
        if rate.as_tuple().exponent < -60 or (rate and rate.adjusted() >= 18):
            raise EconomicPathError("monthly rates support 18 integer and 60 fractional places")


def _unique(records, record_type, *, key):
    try:
        return distinct_records(records, record_type, key=key)
    except (TypeError, ValueError) as exc:
        raise EconomicPathError(str(exc)) from exc


def _check_boundary(value: date) -> None:
    if type(value) is not date or value.day != 1:
        raise EconomicPathError("economic path boundaries must be first-of-month dates")


@dataclass(frozen=True, slots=True)
class EconomicMonth:
    start_on: date
    end_before: date
    observations: tuple[EconomicObservation, ...]

    def __post_init__(self):
        _check_boundary(self.start_on)
        _check_boundary(self.end_before)
        try:
            following = month_boundary(self.start_on, 1)
        except ValueError as exc:
            raise EconomicPathError("economic month extends beyond the calendar range") from exc
        if self.end_before != following:
            raise EconomicPathError("an economic period must cover exactly one calendar month")
        observations = _unique(self.observations, EconomicObservation, key=lambda item: item.series_id)
        object.__setattr__(self, "observations", observations)


@dataclass(frozen=True, slots=True)
class AnnualRate:
    series_id: str
    annual_effective_rate: Decimal

    def __post_init__(self):
        try:
            identifier(self.series_id)
            validate_annual_effective_rate(self.annual_effective_rate)
        except ValueError as exc:
            raise EconomicPathError(str(exc)) from exc


@dataclass(frozen=True, slots=True)
class PathMetadata:
    methodology: Revision
    source: Revision | None = None
    annual_assumptions: tuple[AnnualRate, ...] = ()
    parameters: Revision | None = None
    seed: int | None = None
    path_index: int | None = None
    random_algorithm: Revision | None = None
    parent_content_id: str | None = None

    def __post_init__(self):
        if not isinstance(self.methodology, Revision):
            raise EconomicPathError("path construction requires a methodology revision")
        for reference in (self.source, self.parameters, self.random_algorithm):
            if reference is not None and not isinstance(reference, Revision):
                raise EconomicPathError("path references must be versioned")
        for name in ("seed", "path_index"):
            value = getattr(self, name)
            if value is not None and (type(value) is not int or value < 0):
                raise EconomicPathError(f"{name} must be a nonnegative integer")
        parent = self.parent_content_id
        if parent is not None and (
            not isinstance(parent, str) or len(parent) != 64
            or any(char not in "0123456789abcdef" for char in parent)
        ):
            raise EconomicPathError("parent content ID must be a lowercase SHA-256 digest")
        assumptions = _unique(self.annual_assumptions, AnnualRate, key=lambda item: item.series_id)
        object.__setattr__(self, "annual_assumptions", assumptions)


MAX_GENERATION_MONTHS = 1200


def _check_generation_index(seed: int, path_index: int) -> None:
    for name, value, bits in (("master seed", seed, 128), ("path index", path_index, 64)):
        if type(value) is not int or not 0 <= value < 2**bits:
            raise EconomicPathError(f"{name} must be an unsigned {bits}-bit integer")


def _generation_end(start_on: date, horizon_months: int) -> date:
    _check_boundary(start_on)
    if type(horizon_months) is not int or not 1 <= horizon_months <= MAX_GENERATION_MONTHS:
        raise EconomicPathError(f"generation horizon must be 1 to {MAX_GENERATION_MONTHS} whole months")
    try:
        return month_boundary(start_on, horizon_months)
    except ValueError as exc:
        raise EconomicPathError("generation horizon extends beyond the calendar range") from exc


@dataclass(frozen=True, slots=True)
class GenerationReference:
    parameter_content_id: str
    parameter_schema_version: int
    currency: str
    stochastic_series_ids: tuple[str, ...]
    seed_derivation: Revision
    numpy_version: str
    python_version: str
    system: str
    machine: str
    start_on: date
    horizon_months: int

    def __post_init__(self):
        digest = self.parameter_content_id
        if (not isinstance(digest, str) or len(digest) != 64
                or any(char not in "0123456789abcdef" for char in digest)):
            raise EconomicPathError("parameter content ID must be a lowercase SHA-256 digest")
        if type(self.parameter_schema_version) is not int or self.parameter_schema_version < 1:
            raise EconomicPathError("parameter schema version must be a positive integer")
        if not isinstance(self.seed_derivation, Revision):
            raise EconomicPathError("expected a versioned seed derivation")
        try:
            currency_code(self.currency)
            for value in (self.numpy_version, self.python_version, self.system, self.machine):
                identifier(value)
            ids = distinct_ids(self.stochastic_series_ids)
        except (TypeError, ValueError) as exc:
            raise EconomicPathError(str(exc)) from exc
        object.__setattr__(self, "stochastic_series_ids", ids)
        _generation_end(self.start_on, self.horizon_months)


@dataclass(frozen=True, slots=True, kw_only=True)
class GeneratedPathMetadata(PathMetadata):
    generation: GenerationReference

    def __post_init__(self):
        PathMetadata.__post_init__(self)
        if not isinstance(self.generation, GenerationReference):
            raise EconomicPathError("generated paths require a generation reference")
        if self.parameters is None or self.random_algorithm is None:
            raise EconomicPathError("generated paths require parameter and random algorithm revisions")
        _check_generation_index(self.seed, self.path_index)


@dataclass(frozen=True, slots=True)
class EconomicPath:
    series: tuple[EconomicSeries, ...]
    months: tuple[EconomicMonth, ...]
    metadata: GeneratedPathMetadata | PathMetadata
    schema_version: int = 1

    def __post_init__(self):
        if not isinstance(self.metadata, PathMetadata):
            raise EconomicPathError("path requires construction metadata")
        generated = isinstance(self.metadata, GeneratedPathMetadata)
        if type(self.schema_version) is not int or self.schema_version != (2 if generated else 1):
            raise EconomicPathError("unsupported economic path schema version for this metadata")
        series = _unique(self.series, EconomicSeries, key=lambda item: item.id)
        try:
            months = tuple(self.months)
        except TypeError as exc:
            raise EconomicPathError("path requires economic months") from exc
        if not months or any(not isinstance(month, EconomicMonth) for month in months):
            raise EconomicPathError("path requires at least one economic month")

        ids = tuple(item.id for item in series)
        inflation = [item.id for item in series if item.kind is SeriesKind.INFLATION]
        if len(inflation) > 1:
            raise EconomicPathError("path supports at most one inflation series")
        if not {item.series_id for item in self.metadata.annual_assumptions} <= set(ids):
            raise EconomicPathError("generation assumptions must reference known series")
        if generated:
            generation = self.metadata.generation
            active = set(generation.stochastic_series_ids)
            fixed = {item.series_id for item in self.metadata.annual_assumptions}
            if active & fixed or active | fixed != set(ids):
                raise EconomicPathError("stochastic and fixed generation series must cover the path exactly once")
            with localcontext(CALCULATION_CONTEXT):
                fixed_rates = {item.series_id: monthly_effective_rate(item.annual_effective_rate)
                               for item in self.metadata.annual_assumptions}
            root_end = _generation_end(generation.start_on, generation.horizon_months)
            if self.metadata.parent_content_id is None:
                if months[0].start_on != generation.start_on or months[-1].end_before != root_end:
                    raise EconomicPathError("generated path coverage differs from its generation reference")
            elif not generation.start_on <= months[0].start_on < months[-1].end_before <= root_end:
                raise EconomicPathError("subpath falls outside its original generation coverage")
        previous_end = months[0].start_on
        for month in months:
            if month.start_on != previous_end:
                raise EconomicPathError("path periods must be chronological, unique, and contiguous")
            previous_end = month.end_before
            if tuple(item.series_id for item in month.observations) != ids:
                raise EconomicPathError(f"{month.start_on}: observations must cover the declared series exactly")
            if generated:
                for item in month.observations:
                    if item.monthly_rate == -1:
                        raise EconomicPathError(f"{month.start_on}: generated growth factors must be positive")
                    if item.series_id in fixed_rates and item.monthly_rate != fixed_rates[item.series_id]:
                        raise EconomicPathError(f"{month.start_on}: {item.series_id} differs from its fixed annual rate")
            if inflation and any(
                item.series_id == inflation[0] and item.monthly_rate <= -1 for item in month.observations
            ):
                raise EconomicPathError(f"{month.start_on}: monthly inflation must be greater than -1")
        object.__setattr__(self, "series", series)
        object.__setattr__(self, "months", months)

    @property
    def start_on(self) -> date:
        return self.months[0].start_on

    @property
    def end_before(self) -> date:
        return self.months[-1].end_before

    @property
    def horizon_months(self) -> int:
        return len(self.months)

    @property
    def inflation_series_id(self) -> str | None:
        return next((item.id for item in self.series if item.kind is SeriesKind.INFLATION), None)

    @property
    def generation_currency(self) -> str | None:
        if isinstance(self.metadata, GeneratedPathMetadata):
            return self.metadata.generation.currency
        return None

    def subpath(self, start_on: date, end_before: date) -> "EconomicPath":
        """Select a nonempty calendar slice and retain its parent content identity."""
        _check_boundary(start_on)
        _check_boundary(end_before)
        if not self.start_on <= start_on < end_before <= self.end_before:
            raise EconomicPathError("requested subpath falls outside existing calendar coverage")
        if start_on == self.start_on and end_before == self.end_before:
            return self
        start = (start_on.year - self.start_on.year) * 12 + start_on.month - self.start_on.month
        count = (end_before.year - start_on.year) * 12 + end_before.month - start_on.month
        return replace(self, months=self.months[start:start + count],
                       metadata=replace(self.metadata, parent_content_id=self.content_id))

    def to_json(self) -> str:
        return _codec.dumps(self)

    @classmethod
    def from_json(cls, payload: str) -> "EconomicPath":
        try:
            return _codec.loads(payload, cls)
        except EconomicPathError:
            raise
        except (TypeError, ValueError) as exc:
            raise EconomicPathError(str(exc)) from exc

    @property
    def content_id(self) -> str:
        return sha256(self.to_json().encode("utf-8")).hexdigest()


CONSTANT_PATH_METHOD = Revision("constant-effective-annual-economic-path", "1.0.0")


def constant_path(
    start_on: date, horizon_months: int, series: Iterable[EconomicSeries],
    annual_assumptions: Iterable[AnnualRate], *, source: Revision | None = None,
) -> EconomicPath:
    """Construct constant realized months from explicit annual effective inputs."""
    _check_boundary(start_on)
    if type(horizon_months) is not int or horizon_months < 1:
        raise EconomicPathError("a constant path requires a positive whole-month horizon")
    try:
        month_boundary(start_on, horizon_months)
    except (ValueError, OverflowError) as exc:
        raise EconomicPathError("path horizon extends beyond the calendar range") from exc
    series = _unique(series, EconomicSeries, key=lambda item: item.id)
    metadata = PathMetadata(CONSTANT_PATH_METHOD, source, annual_assumptions)
    if tuple(item.series_id for item in metadata.annual_assumptions) != tuple(item.id for item in series):
        raise EconomicPathError("constant path assumptions must cover the declared series exactly")
    with localcontext(CALCULATION_CONTEXT):
        observations = tuple(
            EconomicObservation(item.series_id, monthly_effective_rate(item.annual_effective_rate))
            for item in metadata.annual_assumptions
        )
    months = tuple(EconomicMonth(month_boundary(start_on, offset), month_boundary(start_on, offset + 1),
                                 observations) for offset in range(horizon_months))
    return EconomicPath(series, months, metadata)
