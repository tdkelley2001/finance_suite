"""Historical measurements and immutable normalized observations."""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Context, Decimal, localcontext
from enum import Enum

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision, calendar_date, currency_code, distinct_ids, distinct_records, identifier

from ._records import CanonicalRecord, HistoricalDataError, require_digest, require_revision
from .provenance import ArtifactFormat, RawArtifact, ScopedRawArtifact, SourceSeries


class Measurement(str, Enum):
    TOTAL_RETURN = "total_return"
    MARKET_EXCESS_RETURN = "market_excess_return"
    FACTOR_PREMIUM = "factor_premium"
    RISK_FREE_RETURN = "risk_free_holding_period_return"
    PRICE_RETURN = "price_return"
    TOTAL_RETURN_INDEX = "total_return_index"
    PRICE_INDEX = "price_index"
    CONSUMER_PRICE_INDEX = "consumer_price_index"
    INFLATION = "inflation"
    INTEREST_RATE = "interest_rate_or_yield"
    BILL_BANK_DISCOUNT_RATE = "bill_bank_discount_rate"
    BILL_COUPON_EQUIVALENT_YIELD = "bill_coupon_equivalent_yield"
    FITTED_ZERO_YIELD = "fitted_continuous_zero_coupon_yield"
    FITTED_PAR_YIELD = "fitted_coupon_equivalent_par_yield"
    INSTANT_FORWARD_RATE = "fitted_continuous_instantaneous_forward_rate"
    PAR_FORWARD_RATE = "fitted_coupon_equivalent_par_forward_rate"
    CURVE_COEFFICIENT = "fitted_yield_curve_rate_coefficient"
    CURVE_DECAY = "fitted_yield_curve_decay"
    MONETARY_AMOUNT = "monetary_amount"
    GENERAL_INDEX = "general_index"
    RATIO = "ratio"
    COUNT = "count"
    DURATION = "duration"


class Unit(str, Enum):
    FRACTION = "fraction"
    PERCENT = "percent"
    PERCENTAGE_POINTS = "percentage_points"
    INDEX_POINTS = "index_points"
    CURRENCY = "currency"
    COUNT = "count"
    DAYS = "days"
    MONTHS = "months"
    YEARS = "years"


class Frequency(str, Enum):
    DAILY = "daily"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"


class Timing(str, Enum):
    CALENDAR_PERIOD = "calendar_period"
    REFERENCE_PERIOD = "reference_period"
    PERIOD_END = "period_end"
    PERIOD_AVERAGE = "period_average"
    POINT_IN_TIME = "point_in_time"


class Seasonality(str, Enum):
    UNKNOWN = "unknown"
    ADJUSTED = "seasonally_adjusted"
    UNADJUSTED = "unadjusted"


class PriceBasis(str, Enum):
    UNKNOWN = "unknown"
    NOMINAL = "nominal"
    REAL = "real"


class CostBasis(str, Enum):
    UNKNOWN = "unknown"
    GROSS = "gross"
    NET = "net"


class Distributions(str, Enum):
    UNKNOWN = "unknown"
    INCLUDED = "included"
    EXCLUDED = "excluded"


@dataclass(frozen=True, slots=True)
class Adjustments:
    seasonality: Seasonality = Seasonality.UNKNOWN
    price_basis: PriceBasis = PriceBasis.UNKNOWN
    cost_basis: CostBasis = CostBasis.UNKNOWN
    distributions: Distributions = Distributions.UNKNOWN

    def __post_init__(self):
        for value, expected in ((self.seasonality, Seasonality), (self.price_basis, PriceBasis),
                                (self.cost_basis, CostBasis), (self.distributions, Distributions)):
            if not isinstance(value, expected):
                raise HistoricalDataError(f"expected an explicit {expected.__name__} convention")


_UNLEVERED = {Measurement.TOTAL_RETURN, Measurement.PRICE_RETURN, Measurement.RISK_FREE_RETURN}
_PREMIUMS = {Measurement.MARKET_EXCESS_RETURN, Measurement.FACTOR_PREMIUM}
_INVESTMENT = _UNLEVERED | _PREMIUMS | {Measurement.TOTAL_RETURN_INDEX, Measurement.PRICE_INDEX}
_CHANGES = _UNLEVERED | _PREMIUMS | {Measurement.INFLATION}
_POSITIVE_LEVELS = {Measurement.TOTAL_RETURN_INDEX, Measurement.PRICE_INDEX, Measurement.CONSUMER_PRICE_INDEX}
_PERCENT_UNITS = {Unit.FRACTION, Unit.PERCENT}
_FITTED_RATES = {
    Measurement.FITTED_ZERO_YIELD, Measurement.FITTED_PAR_YIELD, Measurement.INSTANT_FORWARD_RATE,
    Measurement.PAR_FORWARD_RATE, Measurement.CURVE_COEFFICIENT,
}
_QUOTED_RATES = {Measurement.INTEREST_RATE, Measurement.BILL_BANK_DISCOUNT_RATE, Measurement.BILL_COUPON_EQUIVALENT_YIELD}
_UNITS = {
    **{item: _PERCENT_UNITS for item in _CHANGES | _FITTED_RATES | _QUOTED_RATES},
    **{item: {Unit.INDEX_POINTS} for item in _POSITIVE_LEVELS | {Measurement.GENERAL_INDEX}},
    Measurement.RATIO: _PERCENT_UNITS | {Unit.PERCENTAGE_POINTS},
    Measurement.MONETARY_AMOUNT: {Unit.CURRENCY},
    Measurement.COUNT: {Unit.COUNT},
    Measurement.DURATION: {Unit.DAYS, Unit.MONTHS, Unit.YEARS},
    Measurement.CURVE_DECAY: {Unit.YEARS},
}


@dataclass(frozen=True, slots=True)
class SeriesDefinition(CanonicalRecord):
    revision: Revision
    name: str
    meaning: str
    measurement: Measurement
    unit: Unit
    frequency: Frequency
    timing: Timing
    sources: tuple[SourceSeries, ...]
    currency: str | None = None
    adjustments: Adjustments = Adjustments()
    construction: Revision | None = None
    limitations: str = ""

    def __post_init__(self):
        require_revision(self.revision)
        identifier(self.name)
        identifier(self.meaning)
        if (not isinstance(self.measurement, Measurement) or not isinstance(self.unit, Unit)
                or self.unit not in _UNITS[self.measurement]):
            raise HistoricalDataError("unit is incompatible with the historical measurement")
        if not isinstance(self.frequency, Frequency) or not isinstance(self.timing, Timing):
            raise HistoricalDataError("expected explicit frequency and observation timing")
        if self.measurement in _CHANGES and self.timing is not Timing.CALENDAR_PERIOD:
            raise HistoricalDataError("historical changes require an explicit calendar period")
        if self.currency is not None:
            currency_code(self.currency)
        elif self.measurement in _INVESTMENT | {Measurement.MONETARY_AMOUNT}:
            raise HistoricalDataError("currency-dependent measurements require a currency")
        if self.construction is not None:
            require_revision(self.construction)
        if not isinstance(self.adjustments, Adjustments) or not isinstance(self.limitations, str):
            raise HistoricalDataError("expected adjustment conventions and series limitations")
        if ((self.measurement in {Measurement.TOTAL_RETURN, Measurement.TOTAL_RETURN_INDEX}
             and self.adjustments.distributions is Distributions.EXCLUDED)
                or (self.measurement in {Measurement.PRICE_RETURN, Measurement.PRICE_INDEX}
                    and self.adjustments.distributions is Distributions.INCLUDED)):
            raise HistoricalDataError("distribution treatment contradicts the return measurement")
        sources = distinct_records(self.sources, SourceSeries, key=lambda item: (
            item.source.id, item.source.version, item.source_series_id,
        ))
        if not sources:
            raise HistoricalDataError("a historical series requires at least one source series reference")
        object.__setattr__(self, "sources", sources)


@dataclass(frozen=True, slots=True, order=True)
class Period:
    start_on: date
    end_before: date

    def __post_init__(self):
        calendar_date(self.start_on)
        calendar_date(self.end_before)
        if self.start_on >= self.end_before:
            raise HistoricalDataError("a period requires a positive calendar interval")


_MONTHS = {Frequency.MONTHLY: 1, Frequency.QUARTERLY: 3, Frequency.ANNUAL: 12}


def period_containing(day: date, frequency: Frequency) -> Period:
    calendar_date(day)
    if not isinstance(frequency, Frequency):
        raise HistoricalDataError("unsupported historical frequency")
    try:
        if frequency is Frequency.DAILY:
            return Period(day, day + timedelta(days=1))
        months = _MONTHS[frequency]
        start = date(day.year, day.month - (day.month - 1) % months, 1)
        return Period(start, month_boundary(start, months))
    except (ValueError, OverflowError) as exc:
        raise HistoricalDataError("historical period exceeds the supported calendar") from exc


class MissingReason(str, Enum):
    BLANK = "blank"
    SENTINEL = "sentinel"
    UNREPORTED = "unreported"
    UNAVAILABLE = "unavailable"
    REJECTED = "rejected"


class Quality(str, Enum):
    UNKNOWN = "unknown"
    OBSERVED = "observed"
    ESTIMATED = "estimated"
    DERIVED = "derived"
    RECONSTRUCTED = "reconstructed"
    PROVISIONAL = "provisional"
    REVISED = "revised"


def require_historical_decimal(value: Decimal, *, fractional_places=24) -> None:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise HistoricalDataError("historical values must be finite Decimals")
    if not value:
        return
    _, digits, exponent = value.as_tuple()
    for digit in reversed(digits):
        if digit:
            break
        exponent += 1
    if value.adjusted() >= 24 or exponent < -fractional_places:
        raise HistoricalDataError(f"historical values support 24 integer and {fractional_places} fractional places")


@dataclass(frozen=True, slots=True)
class Observation:
    series_id: str
    period: Period
    value: Decimal | None
    missing: MissingReason | None = None
    quality: Quality | None = None
    source_on: date | None = None
    vintage_on: date | None = None
    artifact_content_id: str | None = None

    def __post_init__(self):
        identifier(self.series_id)
        if not isinstance(self.period, Period):
            raise HistoricalDataError("expected a historical observation period")
        if self.value is None:
            if not isinstance(self.missing, MissingReason) or self.quality is not None:
                raise HistoricalDataError("a missing observation requires an explicit reason and no value quality")
        else:
            self._validate_decimal()
            if self.missing is not None or (self.quality is not None and not isinstance(self.quality, Quality)):
                raise HistoricalDataError("recorded values cannot carry a missing reason")
        if self.source_on is not None:
            calendar_date(self.source_on)
            if not self.period.start_on <= self.source_on < self.period.end_before:
                raise HistoricalDataError("source date must be inside the observation period")
        if self.vintage_on is not None:
            calendar_date(self.vintage_on)
        if self.artifact_content_id is not None:
            require_digest(self.artifact_content_id)

    def _validate_decimal(self):
        require_historical_decimal(self.value)


@dataclass(frozen=True, slots=True, kw_only=True)
class CurveParameterObservation(Observation):
    """Preserve very small fitted coefficients with their exact source precision."""

    precision_version: int = 1

    def __post_init__(self):
        if type(self.precision_version) is not int or self.precision_version != 1:
            raise HistoricalDataError("unsupported curve parameter precision version")
        Observation.__post_init__(self)

    def _validate_decimal(self):
        require_historical_decimal(self.value, fractional_places=48)


@dataclass(frozen=True, slots=True)
class ReturnFiling:
    """One published monthly field, including corroborating or superseded evidence."""

    accession: str
    form: str
    reported_name: str
    report_on: date
    filed_on: date
    month_index: int
    reported_percent: Decimal | None
    metadata_file: str
    returns_file: str

    def __post_init__(self):
        for value in (self.accession, self.form, self.reported_name, self.metadata_file, self.returns_file):
            identifier(value)
        calendar_date(self.report_on)
        calendar_date(self.filed_on)
        if self.filed_on < self.report_on or type(self.month_index) is not int or self.month_index < 1:
            raise HistoricalDataError("inconsistent filing dates or field position")
        if self.reported_percent is not None:
            require_historical_decimal(self.reported_percent)
            if self.reported_percent < -100:
                raise HistoricalDataError("filed investment return below -100%")


@dataclass(frozen=True, slots=True, kw_only=True)
class FiledReturnObservation(Observation):
    """The first filing is selected. Logical filenames resolve within this exact series."""

    filings: tuple[ReturnFiling, ...]

    def __post_init__(self):
        Observation.__post_init__(self)
        if (type(self.filings) is not tuple or not self.filings
                or any(not isinstance(row, ReturnFiling) for row in self.filings)
                or len({row.accession for row in self.filings}) != len(self.filings)):
            raise HistoricalDataError("expected distinct filing evidence")
        chosen = self.filings[0]
        if (self.vintage_on != chosen.filed_on or self.artifact_content_id is None
                or any(row.report_on < self.period.start_on for row in self.filings)):
            raise HistoricalDataError("filed return dates or artifact disagree with its evidence")
        with localcontext(Context(prec=60)):
            expected = chosen.reported_percent.scaleb(-2) if chosen.reported_percent is not None else None
        if self.value != expected and self.missing is not MissingReason.UNAVAILABLE:
            raise HistoricalDataError("normalized return differs from selected filing")


class DateAnchor(str, Enum):
    START = "first_day"
    END = "last_day"
    WITHIN = "within_period"


@dataclass(frozen=True, slots=True)
class CsvSpecification:
    date_column: str | int
    value_column: str | int
    header: bool
    date_format: str
    date_anchor: DateAnchor
    source_unit: Unit
    target_unit: Unit
    missing_tokens: tuple[str, ...] = ()
    blank_is_missing: bool = False
    delimiter: str = ","
    encoding: str = "utf-8-sig"
    quality: Quality | None = None

    def __post_init__(self):
        if type(self.header) is not bool or type(self.blank_is_missing) is not bool:
            raise HistoricalDataError("expected explicit CSV header and blank-value settings")
        for column in (self.date_column, self.value_column):
            if self.header:
                identifier(column)
            elif type(column) is not int or column < 0:
                raise HistoricalDataError("headerless CSV columns require zero-based nonnegative indices")
        if self.date_column == self.value_column:
            raise HistoricalDataError("CSV date and value columns must be different")
        if self.date_format not in {"%Y-%m", "%Y%m", "%Y-%m-%d", "%m/%d/%Y", "%Y"}:
            raise HistoricalDataError("unsupported explicit CSV date format")
        if not isinstance(self.date_anchor, DateAnchor):
            raise HistoricalDataError("expected an explicit CSV date anchor")
        if not isinstance(self.source_unit, Unit) or not isinstance(self.target_unit, Unit):
            raise HistoricalDataError("CSV requires explicit source and normalized units")
        if self.source_unit is not self.target_unit and (self.source_unit, self.target_unit) != (Unit.PERCENT, Unit.FRACTION):
            raise HistoricalDataError("unsupported CSV unit conversion")
        object.__setattr__(self, "missing_tokens", distinct_ids(self.missing_tokens))
        if not isinstance(self.delimiter, str) or len(self.delimiter) != 1 or self.delimiter in {'"', "\r", "\n", "\x00"}:
            raise HistoricalDataError("expected a valid one-character CSV delimiter")
        identifier(self.encoding)
        if self.quality is not None and not isinstance(self.quality, Quality):
            raise HistoricalDataError("expected a documented CSV observation quality")


@dataclass(frozen=True, slots=True)
class SeriesReference:
    revision: Revision
    content_id: str

    def __post_init__(self):
        require_revision(self.revision)
        require_digest(self.content_id)


@dataclass(frozen=True, slots=True)
class Normalization:
    methodology: Revision
    csv: CsvSpecification | None = None
    inputs: tuple[SeriesReference, ...] = ()

    def __post_init__(self):
        require_revision(self.methodology)
        inputs = distinct_records(self.inputs, SeriesReference, key=lambda item: item.content_id)
        object.__setattr__(self, "inputs", inputs)
        if self.csv is not None and (not isinstance(self.csv, CsvSpecification) or inputs):
            raise HistoricalDataError("CSV import settings apply to an original series")


def validate_observation(definition: SeriesDefinition, item: Observation) -> None:
    if item.series_id != definition.revision.id:
        raise HistoricalDataError("observation must reference the declared series")
    if item.period != period_containing(item.period.start_on, definition.frequency):
        raise HistoricalDataError("observation period must match the declared frequency and boundaries")
    if definition.timing is Timing.POINT_IN_TIME and item.source_on is None:
        raise HistoricalDataError("point-in-time observations require their source date")
    if isinstance(item, CurveParameterObservation) and definition.measurement not in {
        Measurement.CURVE_COEFFICIENT, Measurement.CURVE_DECAY,
    }:
        raise HistoricalDataError("extended source precision is scoped to fitted curve parameters")
    value = item.value
    if value is None:
        return
    measurement = definition.measurement
    if measurement in _UNLEVERED or measurement is Measurement.INFLATION:
        minimum = -1 if definition.unit is Unit.FRACTION else -100
        if value < minimum or (measurement is Measurement.INFLATION and value == minimum):
            raise HistoricalDataError("return below -100% or nonpositive inflation growth factor")
    if measurement in _POSITIVE_LEVELS and value <= 0:
        raise HistoricalDataError("ratio-based index levels must be strictly positive")
    if measurement in (Measurement.COUNT, Measurement.DURATION) and value < 0:
        raise HistoricalDataError("counts and durations must be nonnegative")
    if measurement is Measurement.COUNT and value != value.to_integral_value():
        raise HistoricalDataError("count values must be whole numbers")


@dataclass(frozen=True, slots=True)
class NormalizedSeries(CanonicalRecord):
    definition: SeriesDefinition
    observations: tuple[Observation | CurveParameterObservation | FiledReturnObservation, ...]
    normalization: Normalization
    artifacts: tuple[ScopedRawArtifact | RawArtifact, ...] = ()
    limitations: str = ""
    schema_version: int = 1

    def __post_init__(self):
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise HistoricalDataError("unsupported normalized series schema")
        if not isinstance(self.definition, SeriesDefinition) or not isinstance(self.normalization, Normalization):
            raise HistoricalDataError("expected a series definition and normalization")
        if not isinstance(self.limitations, str):
            raise HistoricalDataError("expected normalization limitations")
        artifacts = distinct_records(self.artifacts, RawArtifact, key=lambda item: item.content_id)
        observed_sources = {item.source for item in self.definition.sources}
        if any(item.source not in observed_sources for item in artifacts):
            raise HistoricalDataError("artifact source must match a declared source revision")
        native_series = {(item.source, item.source_series_id) for item in self.definition.sources}
        for artifact in artifacts:
            if isinstance(artifact, ScopedRawArtifact) and not any(
                (item.source, item.source_series_id) in native_series for item in artifact.source_series
            ):
                raise HistoricalDataError("artifact inventory must include a contributing native series")
        csv = self.normalization.csv
        if csv is not None and (csv.target_unit is not self.definition.unit
                                or not any(item.format is ArtifactFormat.CSV for item in artifacts)):
            raise HistoricalDataError("CSV normalization requires its artifact and matching target unit")
        ids = {item.content_id for item in artifacts}
        by_name = {item.name: item.content_id for item in artifacts}
        observations = distinct_records(self.observations, Observation, key=lambda item: item.period)
        for item in observations:
            validate_observation(self.definition, item)
            if isinstance(item, FiledReturnObservation):
                if (self.definition.measurement is not Measurement.TOTAL_RETURN
                        or self.definition.frequency is not Frequency.MONTHLY or self.definition.unit is not Unit.FRACTION
                        or len(by_name) != len(ids)
                        or any(f.metadata_file not in by_name or f.returns_file not in by_name for f in item.filings)
                        or by_name[item.filings[0].returns_file] != item.artifact_content_id):
                    raise HistoricalDataError("filed total return requires exact monthly evidence and artifacts")
            if item.artifact_content_id is not None and item.artifact_content_id not in ids:
                raise HistoricalDataError("observation artifact must be included in the normalized series")
        object.__setattr__(self, "artifacts", artifacts)
        object.__setattr__(self, "observations", observations)

    @property
    def reference(self) -> SeriesReference:
        return SeriesReference(self.definition.revision, self.content_id)
