"""Reviewed fund identities and monthly return semantics, independent of the retrieval service."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
import re

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision
from moneylab.investment.taxonomy import DEFAULT_TAXONOMY

from ._records import HistoricalDataError
from .series import (
    Adjustments, CostBasis, Distributions, FiledReturnObservation, Frequency, Measurement, MissingReason, Normalization,
    PriceBasis, Quality, Seasonality, Timing, Unit,
)


COLLECTION = "sec-nport-observed-funds"
SOURCE_REVISION = Revision("sec-nport-via-ziplime", "1")
METHODOLOGY = Revision("nport-b5a-class-monthly-total-return", "1")
CONVENTIONS = Adjustments(Seasonality.UNADJUSTED, PriceBasis.NOMINAL, CostBasis.NET, Distributions.INCLUDED)
DAY = timedelta(days=1)


def _name(value):
    return " ".join(value.casefold().replace("®", "(r)").split()) if isinstance(value, str) else ""


def publication_quarter_matches(filed_on, quarter):
    """SEC can put late filings from the final business day in the next posting."""
    if f"{filed_on.year}q{(filed_on.month + 2) // 3}" == quarter:
        return True
    if filed_on.month not in (3, 6, 9, 12):
        return False
    following = month_boundary(filed_on, 1)
    last_weekday = following - DAY
    while last_weekday.weekday() >= 5:
        last_weekday -= DAY
    return filed_on == last_weekday and quarter == f"{following.year}q{(following.month + 2) // 3}"


def select_evidence(fields):
    """An explicit amendment supersedes the same report only. Other windows must agree."""
    reports = defaultdict(list)
    for field in fields:
        reports[field.report_on].append(field)
    if len({field.accession for field in fields}) != len(fields):
        raise HistoricalDataError("duplicated N-PORT accession for one class-month")
    candidates = []
    for group in reports.values():
        changes = [field for field in group if field.form == "NPORT-P/A"]
        original = [field for field in group if field.form == "NPORT-P"]
        if len(changes) + len(original) != len(group):
            raise HistoricalDataError("unrecognized N-PORT filing type")
        if changes:
            last = max(field.filed_on for field in changes)
            if any(item.filed_on > last for item in original):
                raise HistoricalDataError("N-PORT original postdates its amendment")
            candidates.extend(item for item in changes if item.filed_on == last)
        else:
            candidates.extend(original)
    if not candidates or len({item.reported_percent for item in candidates}) != 1:
        raise HistoricalDataError("conflicting N-PORT filings or overlapping returns require review")
    # Earliest corroborating disclosure, with accession as a stable tie-break for equal values.
    def ordered(row):
        return row.filed_on, row.accession

    chosen = min(candidates, key=ordered)
    return (chosen, *sorted((item for item in fields if item != chosen), key=ordered))


@dataclass(frozen=True, slots=True)
class Fund:
    ticker: str
    cik: str
    series: str
    share_class: str
    names: tuple[str, ...]
    sponsor: str
    exposure: str
    objective: str
    first_full_month: date | None = None

    @property
    def native_id(self):
        return f"{self.cik}/{self.series}/{self.share_class}/B.5.a"

    @property
    def key(self):
        return f"nport-{self.series.lower()}-{self.share_class.lower()}"

    @property
    def class_name(self):
        return "ETF Shares" if self.sponsor == "Vanguard" else self.names[-1]

    def accepts_name(self, label):
        return _name(label) in map(_name, self.names)

    def require_series(self, item):
        """Validate the registered class and its field chronology even when reopening offline."""
        definition = item.definition
        if (definition.revision != Revision(self.key, "1") or definition.construction != METHODOLOGY
                or definition.measurement is not Measurement.TOTAL_RETURN or definition.currency != "USD"
                or definition.frequency is not Frequency.MONTHLY or definition.unit is not Unit.FRACTION
                or definition.timing is not Timing.CALENDAR_PERIOD or definition.adjustments != CONVENTIONS
                or item.normalization != Normalization(METHODOLOGY) or not item.observations
                or tuple((link.source, link.source_series_id) for link in definition.sources)
                != ((SOURCE_REVISION, self.native_id),)):
            raise HistoricalDataError(f"expected the reviewed monthly USD fund class for {self.ticker}")
        for row in item.observations:
            if (not isinstance(row, FiledReturnObservation) or row.source_on != row.period.end_before - DAY
                    or row.filings != select_evidence(row.filings)):
                raise HistoricalDataError(f"expected selected filing evidence for {self.ticker}")
            for field in row.filings:
                quarter = field.metadata_file[:6]
                if (not publication_quarter_matches(field.filed_on, quarter)
                        or not self.accepts_name(field.reported_name)
                        or not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", field.accession)
                        or field.month_index not in (1, 2, 3)
                        or field.report_on != month_boundary(row.period.start_on, 4 - field.month_index) - DAY
                        or field.metadata_file != f"{quarter}-filings.parquet"
                        or field.returns_file != f"{quarter}-returns.parquet"):
                    raise HistoricalDataError(f"inconsistent N-PORT field evidence for {self.ticker}")
            selected = row.filings[0]
            if self.first_full_month and row.period.start_on < self.first_full_month:
                expected = MissingReason.UNAVAILABLE
            elif selected.reported_percent is None:
                expected = MissingReason.UNREPORTED
            else:
                expected = Quality.REVISED if selected.form == "NPORT-P/A" else Quality.OBSERVED
            if (row.quality or row.missing) is not expected:
                raise HistoricalDataError(f"inconsistent N-PORT field status for {self.ticker}")


_ISHARES = "0001100663"
_SCOTTSDALE = "0001021882"
FUNDS = (
    Fund("USIG", _ISHARES, "S000013699", "C000037541", ("iShares Broad USD Investment Grade Corporate Bond ETF",),
         "BlackRock", "us-corporate-investment-grade",
         "Track the ICE BofA US Corporate Index, broad USD investment-grade corporates including non-US issuers."),
    Fund("LQD", _ISHARES, "S000004361", "C000012091", ("iShares iBoxx $ Investment Grade Corporate Bond ETF",),
         "BlackRock", "us-corporate-investment-grade",
         "Track the iBoxx USD Liquid Investment Grade Index, with liquidity and maturity screens."),
    Fund("VCIT", _SCOTTSDALE, "S000026863", "C000080855", ("Vanguard Intermediate-Term Corporate Bond Index Fund",),
         "Vanguard", "us-corporate-investment-grade",
         "Track Bloomberg US 5-10 Year Corporate, a maturity-restricted USD investment-grade corporate alternative."),
    Fund("AGG", _ISHARES, "S000004362", "C000012092", ("iShares Core U.S. Aggregate Bond ETF",),
         "BlackRock", "us-bond-aggregate",
         "Track the Bloomberg US Aggregate Bond Index across taxable USD investment-grade sectors."),
    Fund("BND", "0000794105", "S000002564", "C000046844", ("Vanguard Total Bond Market Index Fund",),
         "Vanguard", "us-bond-aggregate",
         "Track Bloomberg US Aggregate Float Adjusted, including government, credit and securitized USD debt."),
    Fund("VGSH", _SCOTTSDALE, "S000026859", "C000080843", ("Vanguard Short-Term Treasury Index Fund",),
         "Vanguard", "us-treasury-short", "Track Bloomberg US Treasury 1-3 Year."),
    Fund("VGIT", _SCOTTSDALE, "S000026860", "C000080846", ("Vanguard Intermediate-Term Treasury Index Fund",),
         "Vanguard", "us-treasury-intermediate", "Track Bloomberg US Treasury 3-10 Year."),
    Fund("VGLT", _SCOTTSDALE, "S000026861", "C000080849", ("Vanguard Long-Term Treasury Index Fund",),
         "Vanguard", "us-treasury-long", "Track the long Bloomberg US Treasury universe, over ten years."),
    Fund("BIL", "0001064642", "S000017326", "C000047963",
         ("SPDR(R) Bloomberg Barclays 1-3 Month T-Bill ETF", "SPDR(R) Bloomberg 1-3 Month T-Bill ETF",
          "State Street(R) SPDR(R) Bloomberg 1-3 Month T-Bill ETF"),
         "State Street", "cash", "Track the Bloomberg 1-3 Month US Treasury Bill Index."),
    Fund("SGOV", _ISHARES, "S000068768", "C000219740", ("iShares 0-3 Month Treasury Bond ETF",),
         "BlackRock", "cash", "Track ICE 0-3 Month US Treasury Securities, including the very short end.",
         date(2020, 6, 1)),
)
BY_TICKER = {fund.ticker: fund for fund in FUNDS}
BY_SERIES = {fund.series: fund for fund in FUNDS}
BY_CLASS = {fund.share_class: fund for fund in FUNDS}
for _fund in FUNDS:
    DEFAULT_TAXONOMY.require(_fund.exposure)
