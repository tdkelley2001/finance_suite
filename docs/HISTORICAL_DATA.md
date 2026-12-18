# Historical data foundations

`moneylab.historical` stores and inspects historical evidence offline.
Dataset releases and [stochastic parameters](STOCHASTIC_ECONOMICS.md) have
independent revision cycles. A historical revision does not change a
projection assumption. Economic path methodologies determine how evidence
becomes executable, and financial drivers determine its financial effects.
See [Historical acquisition](HISTORICAL_ACQUISITION.md) for the on-demand
source adapters, refresh reports, and initial government releases.
See [published investment returns](INVESTMENT_HISTORIES.md) for the acquired
investment research histories and the source-specific transformations.
The [monthly research collections](HISTORICAL_RESEARCH_COLLECTIONS.md)
link exact releases across stores and expose aligned observation blocks,
costs, usage restrictions and complete research windows.

## Sources, artifacts, and permissions

A `SourceDefinition` records a publisher, source revision, official and
documentation URLs, supported acquisition methods, methodology, and
applicable usage evidence. A `SourceSeries` identifies a particular native
series and can carry its own permission policy. A normalized definition
may have multiple contributing sources.

A `RawArtifact` identifies the source revision, logical filename, format,
SHA-256 of original bytes, byte size, and actual acquisition method.
Acquisition time is an ISO timestamp normalized to UTC. The source vintage
date describes publication or revision, and the observation period
describes the underlying activity. API and programmatic download records
require an acquisition timestamp and public retrieval locator.

Permission policies independently record acquisition, raw-byte retention, normalized and
derived observation retention, research, public computation, derived output
display, raw observation display, and raw redistribution. Evidence can
include terms URLs, license references, review dates, provenance, and
attribution. Each applicable scope needs explicit permission from the
combined publisher, series, artifact, and release declarations. An explicit
prohibition blocks the use. Conditional and unknown evidence require review.
Silence at one level leaves room for evidence at another level. Raw-byte
permission conveys no normalized retention or public-use permission.

| Operation | Evidence checked before writing |
| --- | --- |
| Retain original bytes | Supply a `ScopedRawArtifact` with the full native-series inventory and the original bytes. `assess_raw_retention()` checks `RETAIN_RAW_BYTES` for every member using publisher, native-series, and artifact evidence. A mixed-permission file can be retained only when all members qualify. |
| Register a reference | Register a `REFERENCE_ONLY` artifact to keep metadata and an observed or supplied hash. An inventory is optional for metadata-only registration. Reproducing the original import requires obtaining the same bytes elsewhere. |
| Retain normalized observations | Register exact source revisions and contributing artifacts first. `save_series()` checks `RETAIN_NORMALIZED_OBSERVATIONS` for the selected native series, their artifacts, and all ancestors. A permitted selection can be retained separately from a mixed-permission artifact. A reference-only artifact does not grant permission to save observations. |
| Publish a release | `save_release()` checks normalized retention for the complete release, including applicable release policy and input lineage, before publishing the manifest. |

The legacy `ACQUIRE_AND_STORE` grant counts toward raw-byte retention.
Normalized retention requires explicit evidence for that use. Legacy
prohibitions and unresolved conditions apply to both kinds of writes.
Public accessibility alone conveys no redistribution rights. Assessments
summarize recorded evidence for review. The operator or adapter must verify
acquisition rights before retrieval, determine which native series are
actually present and selected, and supply complete applicable rights
evidence. The store enforces those declarations during retention and
publication.

Scoped artifacts use schema 2 and record the native-series inventory in
their content identity. Identical bytes can still share one blob ID. Existing
unscoped artifact records remain readable with their original JSON and
identities. The normalized series and release schema numbers stay the same.
Records embedding scoped artifacts or new permission uses require the
updated reader. Previously stored records can be inspected by exact ID
and remain subject to the new checks on new writes and publications.

## Historical measurements and dates

A `SeriesDefinition` declares one measurement and unit, a frequency, timing,
currency where applicable, adjustment conventions, construction reference,
and known limitations. Total returns and price returns have separate
measurements. A market excess return records the difference from a cash
benchmark, and a factor premium records a research spread. Both may be
below −100%. A risk-free holding-period return records the published
period return on a cash benchmark. It uses calendar-period timing and
the investment return floor. Quoted yields follow rate validation.
Total-return, price, consumer-price and general index levels
also remain distinct. The library can represent rates and yields, monetary
amounts, ratios, percentages, counts and time durations. A Treasury yield
describes a rate, and can be negative. Bond investment returns require
separate evidence. A proxy describes the selected exposure or methodology.
Actual investment performance requires appropriate source evidence.

Units include decimal fractions, percent-form numbers, percentage points,
index points, currency, counts, days, months and years. Currency encodes the
actual denomination. Changing metadata performs no conversion. Adjustment
fields distinguish seasonal treatment, nominal or real values, gross or net
cost treatment, and distributions. Unknown conventions remain unknown.
Observation quality can record observed, estimated, derived, reconstructed,
provisional or revised values when supported by source evidence.

Treasury bill bank-discount quotations and coupon-equivalent yields
have separate measurements. Bill research strategies derive monthly
total returns from the exact daily quotation series and keep their
analytical evidence in the same local store. [Treasury bill reconstruction](TREASURY_BILL_RECONSTRUCTION.md)

Every observation has an inclusive start and exclusive end. Monthly,
quarterly and annual intervals follow the calendar, and a daily observation
spans one calendar day. Timing distinguishes changes covering the entire
period, period-end levels, reference-period levels, period-average values,
and point-in-time values.
The latter require their source date. A January return tagged January 31
covers January 1 through February 1. Source date labels are separate from
vintage dates and acquisition timestamps.

Values are finite Decimals with up to 24 integer and 24 meaningful
fractional places. Fitted curve parameter observations have an explicit
extended encoding with up to 48 meaningful fractional places. That
encoding is scoped to source coefficients and decay parameters. The
[fixed-income methodology](FIXED_INCOME_PRICING.md) describes their
precision, source units, and the distinct fitted rate measurements.
Import preserves exact representable values, including
zero, and validates values by measurement. Simple price and total returns
can reach −100%, and inflation changes require a positive growth factor.
Indices used for ratio-based changes must be strictly positive. Counts are
nonnegative integers and durations can be nonnegative fractions. Present
records can declare blanks, source sentinels, unreported values, unavailable
values or rejected observations. An absent period has no record. Neither
case supplies a zero, and neither triggers filling or interpolation.

## Explicit CSV import and index changes

`CsvSpecification` names date and value columns, or uses zero-based indices
with `header=False`. Set the date format and date anchor explicitly. The
supported monthly labels are `%Y-%m` and `%Y%m`. Annual labels can use
`%Y`. These abbreviated dates require first-day anchoring. Full dates use
`%Y-%m-%d` or `%m/%d/%Y` with first-day, last-day, or within-period
anchoring. Point-in-time records use full dates. Set source and target units,
encoding, delimiter, missing tokens, and whether blanks mean missing.
Tokens match after trimming outer whitespace. Normalization supports
identity conversion and exact percent-to-fraction conversion.

`import_csv()` reads an explicitly supplied local file. `import_csv_bytes()`
accepts bytes and verifies their hash and size against the supplied CSV
artifact. Both keep the CSV specification and normalization revision.
Malformed rows, invalid numbers or dates, missing required columns and
both identical and conflicting duplicate periods fail the import. Row and
period diagnostics identify the affected records when available.

`derive_index_changes()` divides a positive index level by the immediately
preceding level and subtracts one. The result belongs to the later
observation's period. Investment total-return and price-return changes
still require period-end levels and use
`consecutive-historical-index-changes` version 1. It also remains available
for CPI series explicitly measured at period-end.

CPI tagged `REFERENCE_PERIOD` or `PERIOD_AVERAGE` uses
`consecutive-cpi-reference-period-changes` version 1. It measures inflation
between comparable published reference-period values. An investment
holding-period return uses period-end levels as valuation boundaries.
The CPI change keeps its original timing through the exact linked input
and labels the derived change with the later calendar period.

Both methods preserve frequency, currency, conventions, source references,
and the precise input series hash. Results round half-even to 24
fractional places using an 80-digit Decimal context and require a positive
growth factor. A first level or a missing or nonconsecutive prior level
leaves the change unavailable. A missing current level keeps its reason.
A January level of 100, missing February, and March level of 110 yields no
March one-month change.

## Releases, local storage, and coverage

`HistoricalStore` uses a caller-selected local root. Repository-local data
can live under the ignored `historical-data/` or `storage/` directory.

| Directory | Record key |
| --- | --- |
| `sources/` | Hash of the source revision |
| `artifacts/` | Hash of the artifact provenance record |
| `raw/` | SHA-256 of retained source bytes |
| `series/` | Hash of normalized observations, definitions, and lineage |
| `releases/` | Hash of the release revision |

Versioned normalized series and release records use canonical JSON.
Dataset releases retain exact series content IDs, source definitions,
creation or publication information and structural validation status. Store
lookups verify canonical contents, recorded identities, lineage, and all
required retained blobs. An immutable release revision can be retrieved
with its expected content ID. Changed historical values require a new
release revision and leave prior releases available. Structural validation
verifies the recorded data and references. Empirical accuracy and eligibility
for a particular use require separate review.

Publication writes validated dependencies first and the release manifest
last. Files are flushed before a same-directory hard link publishes the
record atomically without replacing an existing record. A local filesystem
with hard-link support is required. A failure can leave immutable unreferenced
dependencies. Repeat writes are safe when bytes match. Storage derives
filenames from validated hashes, checks paths against the configured root,
and rejects redirecting symlinks. Source filenames are metadata. Use an
operator-controlled local filesystem and limit write access to trusted
processes. The store has neither access controls for other filesystem users
nor protection against concurrent hostile directory or file replacement.

`inspect_coverage()` reports earliest and latest present and usable periods,
explicit missing counts, calendar gaps and contiguous usable segments.
`common_coverage()` intersects usable periods at one shared frequency
without requiring identical measurement types. Nominal overlap can contain
internal gaps and missing observations. Daily coverage follows the calendar,
including weekends without records. `selection_mismatches()` checks the
measurement, unit, timing, frequency and currency expected for each role.
A release's `assess_usage()` supports evaluating the selected series.

## Offline synthetic example

Run the following with Python from the repository directory. The CSV and
store go under the ignored local data directory. The usage evidence is
synthetic and applies only to this example.

```python
from pathlib import Path

from moneylab.domain.values import Revision
from moneylab.historical.coverage import inspect_coverage
from moneylab.historical.imports import import_csv
from moneylab.historical.provenance import (
    AcquisitionMethod, ArtifactFormat, DataUse, PermissionPolicy, PermissionStatus,
    RawRetention, ScopedRawArtifact, SourceDefinition, SourceSeries, UsagePermission,
)
from moneylab.historical.releases import DatasetRelease
from moneylab.historical.series import CsvSpecification, DateAnchor, Frequency, Measurement, SeriesDefinition, Timing, Unit
from moneylab.historical.storage import HistoricalStore

root = Path("historical-data/synthetic-example")
store = HistoricalStore(root / "store")
csv_file = root / "example.csv"
csv_file.write_bytes(b"period,return_percent\n2020-01,2.50\n2020-02,-5.00\n2020-03,0.00\n")
permissions = PermissionPolicy(Revision("example-permissions", "2"), (
    UsagePermission(DataUse.RETAIN_RAW_BYTES, PermissionStatus.PERMITTED),
    UsagePermission(DataUse.RETAIN_NORMALIZED_OBSERVATIONS, PermissionStatus.PERMITTED),
    UsagePermission(DataUse.INTERNAL_RESEARCH, PermissionStatus.PERMITTED),
))
source = SourceDefinition(Revision("synthetic-source", "2"), "Example publisher", "Synthetic returns",
                          (AcquisitionMethod.LOCAL_FILE,), permissions=permissions)
data = csv_file.read_bytes()
native = SourceSeries(source.revision, "synthetic-returns")
artifact = ScopedRawArtifact.from_bytes(
    data, source=source.revision, name=csv_file.name, format=ArtifactFormat.CSV,
    acquisition_method=AcquisitionMethod.LOCAL_FILE, retention=RawRetention.RETAINED,
    acquired_at="2020-04-03T12:00:00Z", source_series=(native,),
)
store.save_artifact(artifact, source, data=data)
definition = SeriesDefinition(Revision("example-return", "2"), "Synthetic total returns", "Example data in USD",
                              Measurement.TOTAL_RETURN, Unit.FRACTION, Frequency.MONTHLY, Timing.CALENDAR_PERIOD,
                              (native,), currency="USD")
specification = CsvSpecification("period", "return_percent", True, "%Y-%m", DateAnchor.START,
                                 Unit.PERCENT, Unit.FRACTION)
history = import_csv(csv_file, definition, artifact, specification)
print(inspect_coverage(history).usable_segments)
series_ref = store.save_series(history)
release = DatasetRelease(Revision("synthetic-collection", "2"), "2020-04-03T12:00:00Z", (series_ref,), (source,))
reference = store.save_release(release)
exact = store.load_release(reference.revision, expected_content_id=reference.content_id)
print(exact.release.content_id, exact.series[0].artifacts[0].sha256)
print(exact.assess_usage(DataUse.INTERNAL_RESEARCH).status.value)
```

## Acquisition handoff

M04D1B should prefer official free APIs, then programmatic public file
downloads, with manual imports as a fallback. The data budget is zero.
Candidate investigations include government consumer-price, Treasury and
Federal Reserve series, and academic research returns subject to usage
rights. Verify coverage, terms, currency and measurement conventions for each
series and artifact. Release approval depends on those checks and source
reproducibility. Ordinary analyses consume immutable local releases offline.

Construct public provenance locators explicitly from a public endpoint and
approved non-secret query parameters. Keep credentials, signed transport
URLs and other authorization material in the acquisition layer. The
canonical URL checks catch common credential forms as a defensive safeguard.
The adapter is responsible for deciding which locator is safe to persist.

A future adapter can retrieve bytes, register a source and artifact with its
actual method, normalize, and publish through the same store. The artifact
contract supports CSV, ZIP, Excel, text, JSON, and other explicitly
identified formats. CSV is the available parser. A future archive parser can
link the original archive and a normalized member as contributing artifacts,
and record its extraction and normalization methodology. Provider-specific
formats, vintage handling, and terms need implementation and testing before
use. A unified on-demand refresh can publish new immutable releases.
Scheduling, live ingestion, historical replay, and calibration belong to
later work.
