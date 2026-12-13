"""Reviewed monthly research choices. No store locations or implicit current releases."""

from dataclasses import dataclass
from enum import Enum

from moneylab.domain.values import Revision, distinct_records, identifier
from moneylab.fixed_income.treasury_returns import DEFAULT_STRATEGIES, StrategyKind
from moneylab.investment.taxonomy import DEFAULT_TAXONOMY, ResearchPriority

from . import bill_reconstruction as bills
from . import funds
from . import treasury_reconstruction as bonds
from ._records import CanonicalRecord, HistoricalDataError
from .bill_research import FRENCH_RF
from .imports import CPI_PERIOD_CHANGE
from .investment_returns import MARKET_TOTAL_RETURN
from .provenance import DataUse
from .series import (
    Adjustments, CostBasis, Distributions, Frequency, Measurement, PriceBasis, Seasonality, SeriesReference, Timing, Unit,
)
from .storage import ReleaseReference


ALIGNMENT = Revision("retrospective-common-calendar-months", "1")
MISSING = Revision("complete-cases-with-separate-contiguous-segments", "1")
COSTS = Revision("preserve-reported-costs-no-additional-deduction", "1")
CORE = frozenset(d.id for d in DEFAULT_TAXONOMY.definitions if d.priority is ResearchPriority.CORE)
SHORT, INTERMEDIATE, LONG = "us-treasury-short", "us-treasury-intermediate", "us-treasury-long"
BANDS = (SHORT, INTERMEDIATE, LONG)
EQUITIES = {
    "french-us": "us-equity-broad",
    "french-developed-ex-us": "developed-international-equity",
    "french-emerging": "emerging-market-equity",
}
PINS = {
    "bls-cpi": "59bbada41f0b3b05c9ee4a36e1070bea73be5d41b11113b1018def96964da110",
    "french-us": "9eaede8670602c95ad05f0d4eeacb8151ef7445528a7b2bfad3c6b0bb5c1eb65",
    "french-developed-ex-us": "831f029fc731630c090c9eea0205286cc850cb0aa695f764b78c47da6423009f",
    "french-emerging": "61ced0fd99828a718ac96e85fd7d5d0393f464bc7bb3d1774712b388002227c7",
    bonds.COLLECTION: "a53c136ea77cbb5242b887286652970790342c9b01645c0b104a370a34260013",
    bills.COLLECTION: "65d5574fc3a352ef0f614eb1b92d550dc57112374767d89ae1807caad67e4974",
    funds.COLLECTION: "74543a68e799bc0bc57e4e1a9f6dd9e96c673f6c58c2e5f6ae87a3850b1e44d5",
}


class Valuation(str, Enum):
    CPI = "consecutive_cpi_reference_months"
    MARKET = "published_monthly_market_total"
    RF = "published_one_month_rf"
    CURVE = "fitted_month_end_curve_roll"
    ACCRUAL = "calendar_day_quote_accrual"
    CARRY = "held_contract_carrying_value"
    NAV = "filed_monthly_class_nav"


@dataclass(frozen=True, slots=True)
class Mapping:
    series_id: str
    release_id: str
    exposure: str | None
    valuation: Valuation
    measurement: Measurement
    adjustments: Adjustments
    construction: Revision
    normalization: Revision


def _mappings():
    for label, seasonality in (("adjusted", Seasonality.ADJUSTED), ("unadjusted", Seasonality.UNADJUSTED)):
        yield Mapping(f"bls-cpi-inflation-{label}", "bls-cpi", None, Valuation.CPI, Measurement.INFLATION,
                      Adjustments(seasonality, PriceBasis.NOMINAL), CPI_PERIOD_CHANGE, CPI_PERIOD_CHANGE)
    for source, exposure in EQUITIES.items():
        yield Mapping(source + "-market-total-return", source, exposure, Valuation.MARKET, Measurement.TOTAL_RETURN,
                      Adjustments(Seasonality.UNADJUSTED, PriceBasis.NOMINAL, distributions=Distributions.INCLUDED),
                      MARKET_TOTAL_RETURN, MARKET_TOTAL_RETURN)
    yield Mapping(FRENCH_RF, "french-us", "cash", Valuation.RF, Measurement.RISK_FREE_RETURN,
                  Adjustments(Seasonality.UNADJUSTED, PriceBasis.NOMINAL),
                  Revision("french-us-published-construction", "1"),
                  Revision("french-published-monthly-percent-to-fraction", "1"))
    gross = Adjustments(Seasonality.UNKNOWN, PriceBasis.NOMINAL, CostBasis.GROSS, Distributions.INCLUDED)
    portfolios = {"short": SHORT, "intermediate": INTERMEDIATE, "extended-intermediate": INTERMEDIATE, "long": LONG}
    for strategy in DEFAULT_STRATEGIES:
        key = strategy.revision.id
        if strategy.kind is StrategyKind.PORTFOLIO:
            exposure = portfolios[key.removeprefix("treasury-portfolio-")]
        else:
            years, = strategy.maturities
            exposure = SHORT if years <= 3 else INTERMEDIATE if years <= 10 else LONG
        yield Mapping(key, bonds.COLLECTION, exposure, Valuation.CURVE, Measurement.TOTAL_RETURN, gross,
                      strategy.methodology, bonds.PIPELINE)
    for strategy in bills.DEFAULT_STRATEGIES:
        timing = Valuation.ACCRUAL if strategy.family is bills.BillFamily.DAILY_ACCRUAL else Valuation.CARRY
        yield Mapping(strategy.revision.id, bills.COLLECTION, "cash", timing, Measurement.TOTAL_RETURN, gross,
                      strategy.methodology, bills.MONTHLY)
    for fund in funds.FUNDS:
        yield Mapping(fund.key, funds.COLLECTION, fund.exposure, Valuation.NAV, Measurement.TOTAL_RETURN,
                      funds.CONVENTIONS, funds.METHODOLOGY, funds.METHODOLOGY)


CANDIDATES = {item.series_id: item for item in _mappings()}


class Universe(str, Enum):
    REPLAY = "historical_replay"
    CORE = "core"
    LONG = "reduced_long_history"
    TREASURY = "treasury_comparison"
    CASH = "cash_comparison"


@dataclass(frozen=True, slots=True)
class Selection:
    mapping: Mapping
    release: ReleaseReference
    series: SeriesReference

    def __post_init__(self):
        if (not isinstance(self.mapping, Mapping) or not isinstance(self.release, ReleaseReference)
                or not isinstance(self.series, SeriesReference)
                or CANDIDATES.get(self.series.revision.id) != self.mapping
                or self.series.revision.version != "1" or self.release.revision.id != self.mapping.release_id):
            raise HistoricalDataError("selection requires a reviewed series, release and exposure mapping")
        if self.mapping.exposure is not None:
            DEFAULT_TAXONOMY.require(self.mapping.exposure)
        object.__setattr__(self, "mapping", CANDIDATES[self.series.revision.id])


@dataclass(frozen=True, slots=True)
class CollectionDefinition(CanonicalRecord):
    revision: Revision
    purpose: str
    universe: Universe
    members: tuple[Selection, ...]
    frequency: Frequency = Frequency.MONTHLY
    timing: Timing = Timing.CALENDAR_PERIOD
    unit: Unit = Unit.FRACTION
    currency: str = "USD"
    usage: DataUse = DataUse.INTERNAL_RESEARCH
    alignment: Revision = ALIGNMENT
    missing: Revision = MISSING
    costs: Revision = COSTS
    taxonomy: Revision = DEFAULT_TAXONOMY.revision

    def __post_init__(self):
        identifier(self.purpose)
        if (not isinstance(self.revision, Revision) or not isinstance(self.universe, Universe)
                or self.frequency is not Frequency.MONTHLY or self.timing is not Timing.CALENDAR_PERIOD
                or self.unit is not Unit.FRACTION or self.currency != "USD" or self.usage is not DataUse.INTERNAL_RESEARCH
                or (self.alignment, self.missing, self.costs, self.taxonomy)
                != (ALIGNMENT, MISSING, COSTS, DEFAULT_TAXONOMY.revision)):
            raise HistoricalDataError("unsupported monthly research convention")
        members = distinct_records(self.members, Selection, key=lambda m: m.mapping.series_id)
        object.__setattr__(self, "members", members)
        if len({m.release for m in members}) != len({m.mapping.release_id for m in members}):
            raise HistoricalDataError("select one vintage per source release family")
        slots = {m.mapping.exposure for m in members}
        if self.universe is Universe.REPLAY:
            if not members or len(slots) != len(members):
                raise HistoricalDataError("replay requires one series per selected role, without duplicates")
        elif self.universe in (Universe.CORE, Universe.LONG):
            reduced = {None, "us-equity-broad", "cash", SHORT, INTERMEDIATE}
            required = CORE | {None} if self.universe is Universe.CORE else reduced
            if required != slots or len(slots) != len(members):
                missing = sorted(role or "inflation" for role in required - slots)
                raise HistoricalDataError(f"incomplete {self.universe.value} or duplicate exposure, missing {missing}")
        else:
            allowed = set(BANDS) if self.universe is Universe.TREASURY else {"cash"}
            if len(members) < 2 or not slots <= allowed:
                raise HistoricalDataError("comparison requires distinct series within its stated investment universe")


@dataclass(frozen=True, slots=True)
class Recipe:
    """Named choices become a portable definition only when bound to exact release and series IDs."""

    universe: Universe
    purpose: str
    keys: tuple[str, ...]


def _recipes():
    cpi = "bls-cpi-inflation-unadjusted"
    market = tuple(name + "-market-total-return" for name in EQUITIES)
    short, medium, extended, long = (f"treasury-portfolio-{label}" for label in
                                     ("short", "intermediate", "extended-intermediate", "long"))
    fund = {f.ticker: f.key for f in funds.FUNDS}
    credit = (fund["USIG"], fund["AGG"])
    cash = (FRENCH_RF, *(s.revision.id for s in bills.DEFAULT_STRATEGIES))
    yield "core", Recipe(Universe.CORE, "Nine economic series with published RF and gross Treasury grids.",
                         (cpi, *market, FRENCH_RF, short, medium, *credit))
    yield "long", Recipe(Universe.LONG, "Five-series history with the 3–7 year intermediate grid.",
                         (cpi, market[0], FRENCH_RF, short, extended))
    yield "observed", Recipe(Universe.CORE, "Nine series with five market-valued net bond and bill ETFs.",
                             (cpi, *market, fund["BIL"], fund["VGSH"], fund["VGIT"], *credit))
    yield "treasury-grids", Recipe(Universe.TREASURY, "Compare the four gross maturity grids across available history.",
                                   (short, medium, extended, long))
    for exposure in BANDS:
        band = exposure.removeprefix("us-")
        yield band, Recipe(Universe.TREASURY, f"Compare {band} par, zero, portfolio and net fund histories.",
                           tuple(k for k, m in CANDIDATES.items() if m.exposure == exposure))
    yield "cash-history", Recipe(Universe.CASH, "Published RF versus daily accrual and held bill carrying values.", cash)
    yield "cash", Recipe(Universe.CASH, "Compare RF, accrual and carrying values with market-valued bill ETFs.",
                         (*cash, fund["BIL"], fund["SGOV"]))


RECIPES = dict(_recipes())
