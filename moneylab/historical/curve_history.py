"""Assemble and select Board curves from verified local historical evidence."""

from bisect import bisect_right
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import Enum

from moneylab.domain.values import Revision
from moneylab.fixed_income.bonds import FixedRateBond, check_bond_eligibility
from moneylab.fixed_income.curves import CurveModel, DatedCurve, FittedParameters, FixedIncomeError, number

from ._records import HistoricalDataError, digest
from .fed_curve_contract import (
    FED_COLLECTION, METHODOLOGY, PARAMETERS, SVENSSON_FROM, TENORS, ZERO_COLUMNS,
    column_convention, series_key,
)
from .provenance import DataUse, PermissionPolicy, ScopedRawArtifact, SourceDefinition, SourceSeries, UsageAssessment
from .releases import LoadedDataset, assess_usage
from .series import Frequency, Observation, PriceBasis, SeriesReference, Timing
from .storage import HistoricalStore, ReleaseReference


FED_CURVE_ASSEMBLY = Revision("fed-nominal-curve-assembly", "1")


_CURVE_COLUMNS = PARAMETERS + ZERO_COLUMNS
CURVE_SERIES_IDS = tuple(map(series_key, _CURVE_COLUMNS))


class CurveUnavailable(HistoricalDataError):
    """An exact release does not supply an eligible curve for a date."""


@dataclass(frozen=True, slots=True)
class CurveInput:
    native: SourceSeries
    reference: SeriesReference
    observation: Observation


@dataclass(frozen=True, slots=True)
class HistoricalCurve:
    curve: DatedCurve
    release: ReleaseReference
    source: SourceDefinition
    artifact: ScopedRawArtifact
    inputs: tuple[CurveInput, ...]
    release_permissions: PermissionPolicy | None
    research_usage: UsageAssessment


class SelectionStatus(str, Enum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    INCOMPLETE_MONTH = "incomplete_month"


class CurveAbsence(str, Enum):
    NO_OBSERVATION = "no_observation"
    STALE = "stale"
    UNUSABLE = "unusable_curve"
    INELIGIBLE = "ineligible_curve"


@dataclass(frozen=True, slots=True)
class CurveSelection:
    cutoff: date
    status: SelectionStatus
    result: HistoricalCurve | None = None
    lag_days: int | None = None
    reason: str = ""
    absence: CurveAbsence | None = None


class FedCurveHistory:
    """Read-only date index of exact curve coefficients and fitted tenor evidence."""

    @classmethod
    def load(cls, store: HistoricalStore, release: ReleaseReference):
        return cls(store.load_release(release.revision, expected_content_id=release.content_id, series_ids=CURVE_SERIES_IDS))

    def __init__(self, dataset: LoadedDataset):
        release = dataset.release
        if release.revision.id != FED_COLLECTION:
            raise HistoricalDataError("curve assembly requires the Board nominal curve collection")
        histories = {item.definition.revision.id: item for item in dataset.series}
        if not set(CURVE_SERIES_IDS) <= histories.keys():
            raise HistoricalDataError("curve assembly requires all parameter and zero-yield support series")
        references = {ref.revision.id: ref for ref in release.series}
        sources = tuple(item for item in release.sources
                        if item.revision.id == FED_COLLECTION and item.methodology == METHODOLOGY)
        if len(sources) != 1:
            raise HistoricalDataError("curve assembly does not recognize the exact source methodology")
        self._source, = sources
        self._release = ReleaseReference(release.revision, release.content_id)
        self._release_permissions = release.permissions
        self._histories = tuple(histories[key] for key in CURVE_SERIES_IDS)
        self._evidence = []
        for native, key, history in zip(_CURVE_COLUMNS, CURVE_SERIES_IDS, self._histories):
            definition = history.definition
            measurement, unit, _ = column_convention(native)
            if (references.get(key) != history.reference or definition.measurement is not measurement
                    or definition.unit is not unit or definition.timing is not Timing.POINT_IN_TIME
                    or definition.frequency is not Frequency.DAILY or definition.currency != "USD"
                    or definition.adjustments.price_basis is not PriceBasis.NOMINAL
                    or definition.construction != METHODOLOGY or len(definition.sources) != 1):
                raise HistoricalDataError(f"curve series {key} differs from its required published convention")
            link, = definition.sources
            if link.source != self._source.revision or link.source_series_id != native:
                raise HistoricalDataError(f"curve series {key} has incompatible source identity")
            rows = {row.period.start_on: row for row in history.observations}
            artifacts = {item.content_id: item for item in history.artifacts}
            self._evidence.append((link, history.reference, rows, artifacts))
        self._dates = tuple(sorted(self._evidence[0][2]))
        self._usage = assess_usage(self._histories, (self._source,), DataUse.INTERNAL_RESEARCH,
                                   release_permissions=release.permissions)
        if not self._usage.explicitly_permitted:
            raise HistoricalDataError("curve evidence requires explicit permission for internal research")

    @property
    def observation_span(self) -> tuple[date, date]:
        if not self._dates:
            raise HistoricalDataError("the curve release has no dated coefficient observations")
        return self._dates[0], self._dates[-1]

    def on(self, day: date) -> HistoricalCurve:
        if type(day) is not date:
            raise HistoricalDataError("curve observation date must be a calendar date")
        inputs, artifacts = [], set()
        for link, reference, dates, inventory in self._evidence:
            row = dates.get(day)
            if row is None or row.source_on != day or row.artifact_content_id not in inventory:
                raise CurveUnavailable(f"missing dated evidence for {link.source_series_id} on {day}")
            artifacts.add(inventory[row.artifact_content_id])
            inputs.append(CurveInput(link, reference, row))
        vintages = {item.observation.vintage_on for item in inputs if item.observation.vintage_on is not None}
        if len(artifacts) != 1 or len(vintages) > 1:
            raise CurveUnavailable(f"mixed curve publication or observation vintages on {day}")
        artifact, = artifacts
        if (not isinstance(artifact, ScopedRawArtifact) or artifact.source != self._source.revision
                or not set(_CURVE_COLUMNS) <= {item.source_series_id for item in artifact.source_series}):
            raise CurveUnavailable(f"curve publication inventory is incomplete on {day}")
        beta0, beta1, beta2, beta3, tau1, tau2 = (item.observation.value for item in inputs[:len(PARAMETERS)])
        if any(value is None for value in (beta0, beta1, beta2, beta3, tau1)):
            raise CurveUnavailable(f"required fitted coefficients are missing on {day}")
        mode = CurveModel.NELSON_SIEGEL if day < SVENSSON_FROM else CurveModel.SVENSSON
        try:
            parameters = FittedParameters(mode, _fraction(beta0), _fraction(beta1), _fraction(beta2), tau1,
                                          _fraction(beta3), tau2)
        except FixedIncomeError as exc:
            raise CurveUnavailable(f"unusable fitted parameters on {day}: {exc}") from None
        support = tuple(tenor for tenor, item in zip(TENORS, inputs[len(PARAMETERS):])
                        if item.observation.value is not None)
        if not support:
            raise CurveUnavailable(f"no published zero-yield tenor on {day}")
        identity = digest(f"{self._release.content_id}/{artifact.content_id}/{day}".encode("ascii"))
        curve = DatedCurve(day, parameters, support, evidence_id=identity, assembly_methodology=FED_CURVE_ASSEMBLY)
        return HistoricalCurve(curve, self._release, self._source, artifact, tuple(inputs), self._release_permissions,
                               self._usage)

    def select(self, cutoff: date, *, max_lag_days=7, required_maturities=(),
               bond: FixedRateBond | None = None) -> CurveSelection:
        """Find a supported target exposure or a curve eligible for an original bond contract."""
        if type(cutoff) is not date or type(max_lag_days) is not int or max_lag_days < 0:
            raise HistoricalDataError("curve selection needs a calendar cutoff and nonnegative lag limit")
        target = tuple(number(value, "required maturity") for value in required_maturities)
        if any(t <= 0 for t in target):
            raise HistoricalDataError("required maturity must be positive")
        if bond is not None and (not isinstance(bond, FixedRateBond) or target):
            raise HistoricalDataError("select using either target maturities or one existing fixed-rate bond")
        latest = bisect_right(self._dates, cutoff)
        reason = "no observation within the configured freshness window"
        absence = CurveAbsence.STALE if latest else CurveAbsence.NO_OBSERVATION
        for index in range(latest - 1, -1, -1):
            day = self._dates[index]
            lag = (cutoff - day).days
            if lag > max_lag_days:
                break
            try:
                result = self.on(day)
                if bond is not None:
                    check_bond_eligibility(bond, result.curve)
                else:
                    for maturity in target:
                        result.curve.maturity(maturity)
            except (CurveUnavailable, FixedIncomeError) as exc:
                reason = str(exc)
                absence = CurveAbsence.UNUSABLE if isinstance(exc, CurveUnavailable) else CurveAbsence.INELIGIBLE
            else:
                return CurveSelection(cutoff, SelectionStatus.AVAILABLE, result, lag)
        return CurveSelection(cutoff, SelectionStatus.UNAVAILABLE, reason=reason, absence=absence)

    def month_end(self, month: date, *, as_of: date, max_lag_days=7, required_maturities=(),
                  bond: FixedRateBond | None = None) -> CurveSelection:
        if type(month) is not date or type(as_of) is not date:
            raise HistoricalDataError("month-end selection requires calendar dates")
        cutoff = date(month.year, month.month, monthrange(month.year, month.month)[1])
        if as_of <= cutoff:
            return CurveSelection(cutoff, SelectionStatus.INCOMPLETE_MONTH, reason="calendar month has not closed")
        return self.select(cutoff, max_lag_days=max_lag_days, required_maturities=required_maturities, bond=bond)


def _fraction(percent: Decimal) -> Decimal:
    sign, digits, exponent = percent.as_tuple()
    return Decimal((sign, digits, exponent - 2))
