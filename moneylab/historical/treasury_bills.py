"""Acquire original Treasury daily secondary-market bill quotations."""

from collections import Counter
import csv
from dataclasses import dataclass
from datetime import date
from io import StringIO

from moneylab.domain.values import Revision

from .acquisition import (
    AcquisitionError, Candidate, RecheckedWindow, RequestPlan, capture_artifact, check_acquisition, numeric_value,
)
from .bill_quotes import BILL_COLLECTION, BILL_SOURCE, CONVENTIONS, QUOTE_METHOD, TERMS, WEEKS, native_discount, quote_key
from .provenance import (
    AcquisitionMethod, ArtifactFormat, DataUse, PermissionPolicy, PermissionStatus, SourceDefinition, SourceSeries,
    UsagePermission,
)
from .series import (
    Adjustments, Frequency, MissingReason, Normalization, NormalizedSeries, Observation, PriceBasis, Quality,
    Seasonality, SeriesDefinition, Timing, Unit, period_containing,
)
from .treasury import _csv_date, _validate_dates


ARCHIVE = "https://home.treasury.gov/system/files/276/bill-rates-2002-2024.csv"
_ARCHIVE_PAGE = "https://home.treasury.gov/interest-rates-data-csv-archive/"
_DAILY_URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv"
PUBLICATION = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
               "TextView?type=daily_treasury_bill_rates")
_CATALOG = "https://catalog.data.gov/dataset/daily-treasury-bill-rates-data"
_METHOD = AcquisitionMethod.PROGRAMMATIC_DOWNLOAD
ARCHIVE_START = date(2002, 1, 2)
ARCHIVE_END = date(2024, 12, 31)
SOURCE = SourceDefinition(
    BILL_SOURCE, "U.S. Department of the Treasury, Office of Debt Management", "Daily Treasury Bill Rates", (_METHOD,),
    official_url=PUBLICATION, documentation_url=_ARCHIVE_PAGE, methodology=QUOTE_METHOD,
    permissions=PermissionPolicy(
        Revision("treasury-bill-quotation-research-assessment", "1"),
        tuple(UsagePermission(use, PermissionStatus.PERMITTED) for use in (
            DataUse.ACQUISITION, DataUse.RETAIN_RAW_BYTES, DataUse.RETAIN_NORMALIZED_OBSERVATIONS, DataUse.INTERNAL_RESEARCH,
        )),
        terms_url=_CATALOG, license_reference="Treasury catalog 015-DO-037, public access and CC0 1.0",
        reviewed_on=date(2026, 12, 11), reviewer=Revision("moneylab-government-data-source-review", "1"),
        attribution="U.S. Department of the Treasury, Daily Treasury Bill Rates, quotations obtained by the New York Fed",
    ),
    notes="Secondary-market quotations for recently auctioned bills, obtained around 3:30 p.m. Eastern. "
          "Bank discount uses face value and 360 days. Coupon-equivalent yield uses price and a 365- or 366-day year.",
)


def _columns(weeks):
    return tuple(f"{week} WEEKS {basis}" for week in weeks for basis in CONVENTIONS)


def annual_url(year):
    return f"{_DAILY_URL}/{year}/all?type=daily_treasury_bill_rates&field_tdr_date_value={year}&_format=csv"


def _read_table(data, first_year, last_year, *, archive):
    expected = _columns(tuple(week for week in WEEKS if week != 6) if archive else WEEKS)
    try:
        rows = csv.reader(StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        head = next(rows, [])
        if not head or head[0] != "Date" or len(head) != len(expected) + 1 or set(head[1:]) != set(expected):
            raise AcquisitionError("Treasury bill CSV differs from the reviewed native quotation inventory")
        result = {}
        for row in rows:
            if len(row) != len(head):
                raise AcquisitionError("Treasury bill CSV contains a malformed row")
            day = _csv_date(row[0].strip(), first_year, last_year, archive=archive)
            if day in result or day.weekday() >= 5:
                raise AcquisitionError("Treasury bill CSV contains a duplicate date or a weekend observation")
            cells = {}
            for name, value in zip(head[1:], row[1:]):
                token = value.strip()
                if token in ("", "N/A", "NA"):
                    cells[name] = (None, MissingReason.BLANK if not token else MissingReason.SENTINEL)
                else:
                    try:
                        cells[name] = (numeric_value(token, percent=True), None)
                    except AcquisitionError as exc:
                        raise AcquisitionError(f"Treasury bill {name} on {day}: {exc}") from None
            result[day] = cells
    except (UnicodeError, csv.Error):
        raise AcquisitionError("Treasury returned a malformed bill CSV") from None
    return tuple(head[1:]), result


def _check_partition(days, table, first_year, through, *, archive, pinned):
    _validate_dates(days, first_year, through, pinned=pinned)
    if archive and (days[0] != ARCHIVE_START or (through == ARCHIVE_END and days[-1] != ARCHIVE_END)):
        raise AcquisitionError("Treasury bill archive is missing its reviewed boundary observations")
    expected = Counter(day.year for day in days)
    for name in tuple(native_discount(term) for term in TERMS):
        actual = Counter(day.year for day in days if table[day][name][0] is not None)
        if any(actual[year] * 100 < count * 95 for year, count in expected.items()):
            raise AcquisitionError(f"Treasury bill CSV has incomplete coverage for {name}")


@dataclass(frozen=True, slots=True)
class TreasuryBillAdapter:
    through: date | None = None
    source: SourceDefinition = SOURCE
    collection_id = BILL_COLLECTION
    revision = Revision("treasury-bill-csv-adapter", "1")

    @property
    def sources(self):
        return (self.source,)

    def acquire(self, transport, *, acquired_at, as_of):
        cutoff = self.through or as_of
        if type(cutoff) is not date or not ARCHIVE_START <= cutoff <= as_of:
            raise AcquisitionError("bill cutoff must fall within the source history and acquisition date")
        links = {name: SourceSeries(self.source.revision, name) for name in _columns(WEEKS)}
        check_acquisition(self.source, links.values(), normalize=True)
        plans = [(2002, 2024, "bill-rates-2002-2024.csv", ARCHIVE)]
        plans.extend((year, year, f"daily-treasury-bill-rates-{year}.csv", annual_url(year))
                     for year in range(2025, cutoff.year + 1))
        payloads, observations, artifacts = [], {}, {}
        prior_end = None
        for first_year, last_year, filename, url in plans:
            data = transport.fetch(RequestPlan(f"Treasury {filename}", url, url))
            archive = first_year == ARCHIVE_START.year
            names, table = _read_table(data, first_year, last_year, archive=archive)
            if not archive and first_year == as_of.year and any(day > as_of for day in table):
                raise AcquisitionError("Treasury bill CSV contains an observation after acquisition")
            days = sorted(day for day in table if day <= cutoff)
            if not days and not self.through and cutoff.month == 1 and cutoff.day <= 4 and first_year == cutoff.year:
                continue
            end = min(cutoff, date(last_year, 12, 31))
            _check_partition(days, table, first_year, end, archive=archive, pinned=end == self.through)
            if prior_end is not None and not 0 < (days[0] - prior_end).days <= 14:
                raise AcquisitionError("Treasury bill partitions overlap or have incomplete coverage")
            payload = capture_artifact(
                data, self.source, tuple(links[name] for name in names), name=filename, format=ArtifactFormat.CSV,
                method=_METHOD, acquired_at=acquired_at, locator=url,
                notes="Official daily secondary-market Treasury bill quotations. Source rates are in percent.",
            )
            payloads.append(payload)
            for name in names:
                target = observations.setdefault(name, [])
                artifacts.setdefault(name, []).append(payload.artifact)
                for day in days:
                    value, missing = table[day][name]
                    target.append(Observation(quote_key(name), period_containing(day, Frequency.DAILY), value, missing,
                                              Quality.OBSERVED if value is not None else None, source_on=day,
                                              artifact_content_id=payload.artifact.content_id))
            prior_end = days[-1]

        histories, windows = [], []
        for name, rows in observations.items():
            _, basis = name.split(" WEEKS ")
            definition = SeriesDefinition(
                Revision(quote_key(name), "1"), name, f"Nominal annualized Treasury secondary-market {name.lower()} quotation.",
                CONVENTIONS[basis][1], Unit.FRACTION, Frequency.DAILY, Timing.POINT_IN_TIME, (links[name],), "USD",
                Adjustments(Seasonality.UNADJUSTED, PriceBasis.NOMINAL), QUOTE_METHOD,
                "Source percent divided by 100. Publication dates only. Maturity tranche does not specify exact days remaining.",
            )
            histories.append(NormalizedSeries(definition, tuple(rows), Normalization(self.revision), tuple(artifacts[name])))
            windows.append(RecheckedWindow(definition.revision.id, rows[0].period.start_on, rows[-1].period.start_on))
        return Candidate(self.sources, tuple(histories), tuple(payloads), tuple(windows),
                         tuple((series.definition.revision.id, Unit.PERCENT) for series in histories))
