"""Validate SEC N-PORT B.5.a fields, match reported classes and resolve filing evidence."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Context, Decimal, localcontext
from math import isfinite
import re

from moneylab._calendar import month_boundary
from moneylab.domain.values import Revision

from .acquisition import AcquisitionError
from .funds import BY_CLASS, BY_SERIES, CONVENTIONS, METHODOLOGY
from .series import (
    FiledReturnObservation, Frequency, Measurement, MissingReason, Normalization, NormalizedSeries, Period,
    Quality, ReturnFiling, SeriesDefinition, Timing, Unit,
)


_DAY = timedelta(days=1)


def _name(value):
    return " ".join(value.casefold().replace("®", "(r)").split()) if isinstance(value, str) else ""


def _filing(row, quarter, as_of):
    series = row["series_id"]
    fund = BY_SERIES.get(series)
    if not fund or fund.cik != row["registrant_cik"] or _name(row["series_name"]) not in map(_name, fund.names):
        raise AcquisitionError(f"N-PORT {quarter} has an unreviewed registrant, series or fund name")
    accession, form = row["accession_number"], row["form_type"]
    report, filed = row["report_date"], row["filed_date"]
    if (not isinstance(accession, str) or not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", accession)
            or form not in ("NPORT-P", "NPORT-P/A") or row["is_amendment"] is not (form == "NPORT-P/A")):
        raise AcquisitionError(f"N-PORT {quarter} has an invalid accession, form or amendment flag")
    if (type(report) is not date or type(filed) is not date or not date(2019, 1, 1) <= report <= filed <= as_of
            or row["source_quarter"] != quarter or report != month_boundary(report, 1) - _DAY):
        raise AcquisitionError(f"N-PORT {quarter} has invalid filing or reporting dates")
    return fund


def _field(row, filing, quarter, metadata_file, returns_file):
    index, end = row["month_index"], row["month_end"]
    report = filing["report_date"]
    if (type(index) is not int or index not in (1, 2, 3) or type(end) is not date
            or end != month_boundary(report, index - 2) - _DAY):
        raise AcquisitionError("N-PORT return month must match its chronological B.5.a position")
    if (row["filed_date"] != filing["filed_date"] or row["source_quarter"] != quarter
            or row["series_id"] != filing["series_id"] or row["class_id"] != BY_SERIES[filing["series_id"]].share_class):
        raise AcquisitionError("N-PORT return disagrees with the reported class, series or filing")
    raw = row["total_return_pct"]
    if raw is not None and (type(raw) is not float or not isfinite(raw) or raw < -100):
        raise AcquisitionError("invalid N-PORT monthly total return percentage")
    # The compilation publishes binary64 percentages. Preserve the shortest round-trip decimal.
    percent = Decimal(str(raw)) if raw is not None else None
    if percent is not None and (percent.adjusted() >= 24 or percent.as_tuple().exponent < -12):
        raise AcquisitionError("N-PORT percentage exceeds the reviewed decimal range")
    return ReturnFiling(filing["accession_number"], filing["form_type"], filing["series_name"].strip(),
                        report, row["filed_date"], index, percent, metadata_file, returns_file)


def quarter_fields(filings, returns, quarter, as_of, metadata_file, returns_file):
    """Require both directions of the accession join, including all reported months of the selected class."""
    headers, seen = {}, {}
    for row in filings:
        fund = _filing(row, quarter, as_of)
        key = row["accession_number"]
        if key in headers:
            raise AcquisitionError("duplicate N-PORT filing header")
        headers[key] = row
        seen[key] = set()
    results = []
    for row in returns:
        key = row["accession_number"]
        fund = BY_CLASS.get(row["class_id"])
        if key not in headers or fund is None:
            raise AcquisitionError(f"N-PORT {quarter} has an unmatched accession or class")
        evidence = _field(row, headers[key], quarter, metadata_file, returns_file)
        if evidence.month_index in seen[key]:
            raise AcquisitionError("duplicate N-PORT field within one filing")
        seen[key].add(evidence.month_index)
        results.append((fund, row["month_end"], evidence))
    for key, slots in seen.items():
        header = headers[key]
        fund = BY_SERIES[header["series_id"]]
        required = {index for index in (1, 2, 3) if fund.first_full_month is None or
                    month_boundary(header["report_date"], index - 3) >= fund.first_full_month}
        if not required <= slots:
            raise AcquisitionError(f"{quarter} lacks required {fund.ticker} return fields for {key}")
    return results


def select_evidence(fields):
    """An explicit amendment supersedes the same report only. Other windows must agree."""
    reports = defaultdict(list)
    for field in fields:
        reports[field.report_on].append(field)
    if len({field.accession for field in fields}) != len(fields):
        raise AcquisitionError("duplicated N-PORT accession for one class-month")
    candidates = []
    for group in reports.values():
        changes = [field for field in group if field.form == "NPORT-P/A"]
        original = [field for field in group if field.form == "NPORT-P"]
        if changes:
            last = max(field.filed_on for field in changes)
            if any(item.filed_on > last for item in original):
                raise AcquisitionError("N-PORT original postdates its amendment")
            candidates.extend(item for item in changes if item.filed_on == last)
        else:
            candidates.extend(original)
    if not candidates or len({item.reported_percent for item in candidates}) != 1:
        raise AcquisitionError("conflicting N-PORT filings or overlapping returns require review")
    # Earliest corroborating disclosure, with accession as a stable tie-break for equal values.
    ordered = lambda row: (row.filed_on, row.accession)
    chosen = min(candidates, key=ordered)
    return (chosen, *sorted((item for item in fields if item != chosen), key=ordered))


def normalize_fund(fund, native, records, artifacts):
    """Convert one exact class. Unsupported and missing source fields never become zero."""
    rows = []
    files = {item.name: item for item in artifacts}
    for end, fields in sorted(records.items()):
        evidence = select_evidence(fields)
        selected = evidence[0]
        start = end.replace(day=1)
        value, quality, missing = None, None, None
        if fund.first_full_month and start < fund.first_full_month:
            missing = MissingReason.UNAVAILABLE
        elif selected.reported_percent is None:
            missing = MissingReason.UNREPORTED
        else:
            with localcontext(Context(prec=60)):
                value = selected.reported_percent.scaleb(-2)
            quality = Quality.REVISED if selected.form == "NPORT-P/A" else Quality.OBSERVED
        rows.append(FiledReturnObservation(
            fund.key, Period(start, end + _DAY), value, missing, quality, end, selected.filed_on,
            files[selected.returns_file].content_id, filings=evidence,
        ))
    if not any(row.value is not None for row in rows):
        raise AcquisitionError(f"no complete reported monthly performance for {fund.ticker}")
    definition = SeriesDefinition(
        Revision(fund.key, "1"), f"{fund.names[-1]} ({fund.ticker})",
        f"{fund.sponsor}, {fund.class_name}. {fund.objective} Reported class NAV total return with reinvested "
        "distributions and embedded fund operating expenses, before investor tax.",
        Measurement.TOTAL_RETURN, Unit.FRACTION, Frequency.MONTHLY, Timing.CALENDAR_PERIOD, (native,), "USD",
        CONVENTIONS, METHODOLOGY,
        "Retrospective SEC N-PORT B.5.a monthly performance. One-time loads and redemption fees can be omitted. "
        "Exchange prices, investor brokerage, advisory charges and investor-specific taxes are outside this series.",
    )
    return NormalizedSeries(definition, tuple(rows), Normalization(METHODOLOGY), tuple(artifacts))
