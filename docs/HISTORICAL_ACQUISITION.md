# Historical acquisition

Acquisition is a manually invoked process over the [historical data
contracts](HISTORICAL_DATA.md). Each versioned adapter resolves a fixed
native-series registry, checks source and series permissions, and validates
the identity, format and coverage of retrieved bytes. The refresh runner
checks candidate provenance and permissions, compares against the current
exact release and uses the existing historical store for artifacts,
normalized series and release manifests. Analysis loads those releases
from local storage with no provider calls or credentials.

The [source-use readiness register](HISTORICAL_SOURCE_USE.md) records
current eligibility and outstanding rights review across historical sources.
See [published investment returns](INVESTMENT_HISTORIES.md) for the investment
collection names, commands and published return methodology.
The [fixed-income methodology](FIXED_INCOME_PRICING.md) covers the direct
Federal Reserve Board fitted nominal curve collection and historical
bond valuation.
The [Treasury reconstruction workflow](TREASURY_RETURN_RECONSTRUCTION.md)
publishes monthly strategy returns from an exact retained Board release.
The [Treasury bill workflow](TREASURY_BILL_RECONSTRUCTION.md) refreshes
official daily discount and coupon-equivalent quotations with
`--source treasury-bills` and uses exact local releases for cash
accrual and held-to-maturity reconstruction.
The [observed fund workflow](OBSERVED_FUND_HISTORIES.md) acquires
selected SEC Form N-PORT class histories with `--source nport`.

## Run a refresh

From the repository root, use the Python 3.11 development environment.
Install `requirements.txt`. The N-PORT Parquet reader needs PyArrow on
refresh, including `--all`. Offline historical inspection and the other
source adapters do not import the reader. An ignored
`historical-data/` directory is the default.

PowerShell

```powershell
$env:MONEYLAB_HISTORICAL_DATA_ROOT = "historical-data"
python -m moneylab.historical refresh --all
python -m moneylab.historical refresh --source treasury
python -m moneylab.historical current --source bls
```

Linux and macOS

```bash
export MONEYLAB_HISTORICAL_DATA_ROOT=historical-data
python -m moneylab.historical refresh --all
python -m moneylab.historical refresh --source treasury
python -m moneylab.historical current --source bls
```

`--root PATH` overrides the environment variable. `--bls-start-year YYYY`
sets a bounded initial history. `--bls-through YYYY-MM` pins the most
recent verified reference month. `--treasury-through YYYY-MM-DD` pins an
expected Treasury publication date. These cutoffs select from what the
provider publishes at retrieval time. An existing release with older or
newer observations outside the proposed retrieval windows is retained if
a narrower refresh is attempted. Use a separate root for intentionally
narrow histories.

The command prints the collection outcome, exact current release ID when
one exists, and the content-addressed JSON report path. Exit code 0
indicates an update or a successful unchanged check with no failures.
Exit code 1 indicates at least one failure, even if another collection
advanced. Exit code 2 indicates that all selected collections were
skipped, or that the requested current release does not exist. The
`current` command and `HistoricalStore.load_release(Revision(...),
expected_content_id=...)` work offline. Keep the complete local store for
exact historical reproduction. A later API request can return revised
history and new artifact IDs. Merging source code does not transfer ignored
local datasets to another checkout or development environment. Where
permissions allow, transfer or back up the complete store with its
manifest and dependencies to reproduce an exact release.

Generate optional keys through the providers' free registration flows.
Supply `BLS_API_KEY` and `FRED_API_KEY` through the process environment.
For example, PowerShell can use [`Read-Host -MaskInput`](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.utility/read-host)
on PowerShell 7.2 or later and Bash can use `read -rs` followed by
`export`. Store keys outside Git and exclude them from local authorization
files. See [FRED configuration](#fred-configuration) for the separate
authorization and series selection requirements.

Generic local CSV imports documented in [Historical data](HISTORICAL_DATA.md)
remain available for operator-supplied files. The refresh command is
suitable for a future scheduler with the same explicit configuration.

## Source registry and rights

The government source review is dated December 5, 2026. For the reviewed
BLS series and Treasury CSVs, the registered policies grant acquisition,
raw retention, normalized retention and internal research. Public
production computation, derived output display, raw display and raw
redistribution each remain unknown in the registry. Attribution and
source-use evidence are recorded with the exact source revisions.

### Bureau of Labor Statistics

- `CUUR0000SA0` is all-items CPI-U for the U.S. city average, unadjusted,
  published monthly beginning in January 1913. `CUSR0000SA0` is its
  seasonally adjusted counterpart beginning in January 1947. Levels
  use index points with reference base 1982–84 = 100 and monthly
  reference-period timing. [BLS series catalog](https://download.bls.gov/pub/time.series/cu/cu.series)
  · [CPI methodology](https://www.bls.gov/opub/hom/cpi/)
- The official unregistered `POST /publicAPI/v1/timeseries/data/`
  permits 10 years, 25 series per request and 25 requests per day.
  A free registered key enables `POST /publicAPI/v2/timeseries/data/`
  with 20 years, 50 series per request and 500 requests per day. Requests
  run newest-first in bounded year partitions and split at changes in
  the native-series inventory. A POST is attempted once. The date
  range, status, native IDs, duplicate years and periods, and monthly
  coverage are verified. The automatic cutoff uses the uniquely flagged
  latest publication for each series, with a three-month freshness
  bound. An explicit cutoff handles an independently verified older
  release. [BLS API FAQ](https://www.bls.gov/developers/api_faqs.htm)
  · [API signature](https://www.bls.gov/developers/api_signature_v2.htm)
- The monthly outputs exclude `M13` annual averages. Published missing
  markers are explicit. Original footnotes remain in raw responses.
  Normalized series limitations also record monthly footnote wording
  alongside its native series, reference month, and code if supplied.
  Recognizable preliminary and revision markers set observation quality.
  October 2025 is a documented data gap; an omitted row is allowed only
  for that known month. Seasonal factors can revise the previous five
  years as part of the annual recalculation. [October 2025 data gap](https://www.bls.gov/cpi/additional-resources/2025-federal-government-shutdown-impact-cpi-faq.htm)
  · [Seasonal adjustment](https://www.bls.gov/cpi/seasonal-adjustment/home.htm)
- BLS permits use of agency-produced public-domain material and requests
  attribution, subject to exceptions for third-party material. The
  review covers these two BLS-produced series and the API terms.
  [BLS web policy](https://www.bls.gov/bls/linksite.htm)
  · [API terms](https://www.bls.gov/developers/termsOfService.htm)

For each level family, the existing historical transformation computes
`CPI[t] / CPI[t-1] - 1` as a fraction in the later calendar month when
both consecutive levels exist. The first month, a missing level, and a
month that follows a missing level have no derived change. Each derived
history points to its exact input level history and original artifacts.
The output stays monthly and unannualized.

### U.S. Treasury

The keyless adapter reads the official [1990–2024 CSV](https://home.treasury.gov/system/files/276/yield-curve-rates-1990-2024.csv)
and the [annual CSV endpoint](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/2025/all?type=daily_treasury_yield_curve&field_tdr_date_value=2025&_format=csv)
for 2025 onward. It normalizes `3 Mo`, `1 Yr`, `2 Yr`, `5 Yr`,
`10 Yr`, and `30 Yr`. These are nominal annualized constant-maturity
par yields at the published daily rate date. A quoted 4.25 percent is
stored as the fraction 0.0425. The rates provide no realized return or
bond price history. Treasury changed its published fitting method to
monotone convex on December 6, 2021. Earlier observations keep their
published methodology. [Daily rate archives](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rate-archives)
· [Treasury methodology and publication gaps](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology)

Each retained file records its complete column inventory. Validation
checks the reviewed schema, source date formats, duplicated dates,
calendar bounds, density and long gaps across files. Treasury provides
no declared observation count, so the first acquisition cannot establish
that every possible trading date is present. Later refreshes protect all
previously accepted periods against unverified omission. Blank or `N/A`
tenors are explicit missing values. Dates with no row remain gaps,
including weekends and holidays. The [Treasury Data.gov catalog](https://catalog.data.gov/dataset/interest-rate-statistics-daily-treasury-yield-curve-rates)
lists CC0 for this dataset.

### Federal Reserve Board and FRED

The opt-in FRED adapter covers Board of Governors H.15 daily nominal
constant maturities `DGS3MO`, `DGS1`, `DGS2`, `DGS5`, `DGS10`
and `DGS30`, and the daily effective federal funds rate `DFF`, an
overnight market rate. It reads `/fred/series` for the native identity
and its individual daily coverage, then `/fred/series/observations` for
the same series in ascending date order. Every page must agree on the
query scope and count. Full-page validation also checks offset, size,
identity if echoed, date range and temporal ordering. A single-series
request binds pages that do not echo the ID. Percent quotations are
converted to fractions, and `.` is recorded as missing. The metadata's
last-updated date is stored as the dataset vintage, separate from the
retrieval timestamp and each original observation's release date.
[Board H.15 release and definitions](https://www.federalreserve.gov/releases/h15/current/)
· [FRED metadata API](https://fred.stlouisfed.org/docs/api/fred/series.html)
· [FRED observations API](https://fred.stlouisfed.org/docs/api/fred/series_observations.html)

The Board's H.15 catalog lists the underlying investment-basis daily
maturities as available from September 1981 for `DGS3MO`, January 1962
for `DGS1`, `DGS5` and `DGS10`, June 1976 for `DGS2`, and February
1977 for `DGS30`. The standard daily federal funds history begins in
July 1954. These dates describe source coverage. The adapter obtains
each exact range from the API when authorized to run.
[Board nominal rate catalog](https://www.federalreserve.gov/datadownload/Review.aspx?filetype=spreadsheetml&label=include&lastobs=5&layout=seriescolumn&rel=H15&series=bf17364827e38702b42a58cf8eaa3f78)
· [Board federal funds history](https://www.federalreserve.gov/econres/feds/files/2020059pap.pdf#page=3)

The original publisher is the Board, whose copyright notice addresses
material it produces. FRED's display of publisher attribution and
series copyright designations does not resolve its separate service
terms for use in software development. This run retrieved no FRED
dataset. There was no `FRED_API_KEY` or separately verified authorization
for that use. The Treasury original-publisher route provided the six
nominal maturities. The initial release has no effective federal funds
history. The Board is retiring its fixed Data Download Program packages
in March 2027. Its H.15 XML remains a candidate for future direct federal
funds acquisition. [Board copyright notice](https://www.federalreserve.gov/disclaimer.htm)
· [FRED service terms](https://fred.stlouisfed.org/legal/)
· [Board download notice](https://www.federalreserve.gov/datadownload/Download.aspx?rel=H15)

#### FRED configuration

Supply `FRED_API_KEY`, a repeatable `--fred-series ID`, and the local
authorization file via `--fred-policy PATH` or `MONEYLAB_FRED_POLICY`.
The file is a JSON object keyed by native series ID. Each value is the
decoded JSON object from that series' reviewed `PermissionPolicy.to_json()`.
For example, a DFF-only file has one top-level key, `DFF`. The earlier
single-policy file format must be replaced with reviewed per-series entries.

For each selected ID, verify applicable FRED and publisher terms and the
scope of any separate authorization. Record the official terms URL,
authorization reference, review date, and reviewer. Each selected policy
must explicitly permit acquisition, normalized retention, and internal
research. A separate grant governs raw-byte retention. MoneyLab records
the policy on the native series and artifact inventory. The API key
authenticates access and conveys no usage permission.

```text
python -m moneylab.historical refresh --source fred --fred-policy secrets/fred-dff.json --fred-series DFF
python -m moneylab.historical refresh --source fred --fred-policy secrets/fred-rates.json --fred-series DFF --fred-series DGS10
```

The first example requests only the federal funds rate. The second
requires both native policies. These flags also work with `--all`.
FRED has no default selection. An absent or ineligible policy for any
selected series skips the entire FRED collection before network contact.
Adding authorized series to a previously accepted collection requires
rechecking its existing series as part of the same release. A narrower
selection cannot replace a release containing omitted series. Use a
separate storage root for an intentionally narrower collection. Review
source-use eligibility before using earlier data after a scope change.

### Observed fund returns

`--source nport` selects ten reviewed CIK, series and class combinations.
`--nport-revision` accepts an exact 40-character publication commit,
defaulting to the [reviewed revision](OBSERVED_FUND_HISTORIES.md#acquisition-and-evidence).
The public Hub API and mixed SEC-derived filing and return partitions
use reference-only artifacts. Their public locators and byte hashes
are retained alongside the selected normalized fields. Unscoped
captures cannot carry raw payloads. See the [source-use register](HISTORICAL_SOURCE_USE.md#sec-form-n-port-via-ziplime).

## Transport, refresh decisions and current state

The standard-library HTTP transport uses timeouts, a byte cap,
content-length checks and bounded retries for temporary failures.
Rate-limit responses are retried only with an actionable `Retry-After`
within the configured delay. Redirects are refused except for the
single anonymous HTTPS Hub file-to-CDN hop on the specific N-PORT
partition pattern. The adapter verifies the pinned LFS digest and
stores only the public Hub locator. The transport
receives private URLs and request bodies separately from approved
public retrieval locators. The adapters validate application status and
reject credential-bearing responses. Request bodies and provider error
payloads are excluded from records and diagnostics.

Each source collection is atomic and normally rechecks its full
configured history. Comparison uses stable series IDs, definitions,
units, frequency, timing, currency, adjustments, methodology, relevant
source revisions, limitations, applicable permissions, observations and
derived ancestry. Periods, values, missing reasons, quality and published
vintage evidence are compared. Acquisition timestamps, transport
method, filenames, locators, raw byte hashes, artifact IDs and request
partitioning alone do not trigger new analytical releases. Canonical
content hashes still include their recorded provenance.

BLS annotations use the existing normalized `limitations` field, with
one line per native series, reference month, code and wording. The
corresponding derived inflation history carries the level annotations.
Canonical annotation text collapses whitespace, uppercases codes,
ignores empty placeholders and sorts and deduplicates notes within
each month. JSON formatting and row or note ordering therefore have
no analytical effect. Substantive wording changes, additions and
removals are reported as series metadata changes. The report's coverage
includes the dated annotations, and numerical and observation-quality
changes continue to be reported separately.

The record schemas and CPI calculation revision stay the same. Existing
release and raw artifact IDs remain valid. The first refresh using the
annotation-aware adapter can publish a successor with the same values
because it promotes previously raw-only wording into normalized metadata.
An offline reparse of the December 5 BLS responses confirmed metadata
changes across all four CPI series with the same observations and
measurement conventions. The original BLS and Treasury releases and
their local artifacts were verified byte for byte. The reparse published
no successor release.

The JSON report includes validated date windows, artifact IDs, series
coverage and use assessments, exact release references, candidate
series fingerprints and changes. On an unchanged event the coverage
references the existing accepted series and the candidate fingerprints
describe the comparison. Permitted new artifact evidence is retained.
The initial release reports series coverage, and subsequent releases
report added, revised, missing, resolved or removed observations.
Numerical differences require compatible measurement conventions. A
removal needs affirmative source coverage evidence. Otherwise the
candidate is rejected and the prior release retained.

The local store keeps raw bytes, artifacts, sources, normalized series
and release manifests under their existing immutable identities.
Reports are immutable. An operating-system file lock serializes writers
for each collection. A separate current pointer is replaced atomically
after publication, with the exact manifest and its dependencies checked
before selection. A failed acquisition or pointer update retains the
existing current release. A failed write can leave a complete immutable
candidate and its proposed report available for inspection. The failure
report and current pointer identify the retained release. Other collections proceed
independently. A skipped refresh due to new permission restrictions
does not grant ongoing usage rights for old evidence. Use the current
source evidence to review past releases before continued use.

## Initial acquisition and value checks

The December 5, 2026 acquisitions were saved in the ignored local
`storage/historical-data/m04d1b1/` store. BLS supplied 12 unregistered API
responses at `2026-12-05T17:03:20.224674Z`. Treasury supplied its archive
and two annual files at `2026-12-05T17:08:21.131904Z`. Neither collection
published a separate vintage in these responses. FRED reported a skip
before any network requests. A second live Treasury retrieval returned
equivalent history and kept the same exact release current. Its report
ID is `8387ef6feca6cff15c0293567f3c5ddaf50282c76930429d12f1cd299ba5eb9b`.

| Collection | Exact release content ID | Acquisition report ID |
| --- | --- | --- |
| `bls-cpi` | `59bbada41f0b3b05c9ee4a36e1070bea73be5d41b11113b1018def96964da110` | `8df7ec465f4806d5c245d2ef554834c33690b502dd91ed5ccfae2047f3cea2b1` |
| `us-treasury-par-yields` | `fe9dacff5e100e21bc54eb28c294b1c8778de2a58c5b6c78e26fa902eee093fe` | `6fac1a20efa6f078b0fdc3ce9cb222c88c436bda5bf48d4c429156778adb7f12` |

The reports contain the exact version labels needed for release loading.
The BLS rows below are monthly. Treasury rows are daily, with 2,033
intervals between observed dates for each maturity, mainly weekends
and holidays. First and last dates include explicit missing records.
Both inflation histories have their first usable value in February of
the initial year. Every other series has usable values at both bounds.

| Series ID · native ID | First to latest | Usable | Explicit missing | Exact normalized content ID |
| --- | --- | ---: | ---: | --- |
| `bls-cuur0000sa0` · `CUUR0000SA0` | Jan 1913–Oct 2026 | 1,365 | 1 | `2f3c793b9098bf0cd2cb0b884764c935fe3eece3f0b0cdbf1931ca6c09474847` |
| `bls-cusr0000sa0` · `CUSR0000SA0` | Jan 1947–Oct 2026 | 957 | 1 | `191d178d7d814cab165134ad7aafbf767f45b755c1f15b8f20f80be77c44981d` |
| `bls-cpi-inflation-unadjusted` · derived from `CUUR0000SA0` | Jan 1913–Oct 2026 | 1,363 | 3 | `0ce4649814411ad8a5dec724101ce8686fec2fe00b10316844c6968d58a71539` |
| `bls-cpi-inflation-adjusted` · derived from `CUSR0000SA0` | Jan 1947–Oct 2026 | 955 | 3 | `1accea1bf791f46a98e47b02800ad10ce2268b1123f9c2691124346c817009aa` |
| `treasury-cmt-3mo` · `3 Mo` | 1990-01-02–2026-12-03 | 9,233 | 4 | `ffb8fda6d1381302bd96d163a17c9b1c576d4751c75b8f398a6b580547983aec` |
| `treasury-cmt-1yr` · `1 Yr` | 1990-01-02–2026-12-03 | 9,236 | 1 | `30668d4c821c9a1e157d610277fc40f25525c4b12cfe565e4241a1565db7d602` |
| `treasury-cmt-2yr` · `2 Yr` | 1990-01-02–2026-12-03 | 9,236 | 1 | `6a2cb5f30c8ec381c77fd4702a710e24a21e3b094b11514f0536b41b36240802` |
| `treasury-cmt-5yr` · `5 Yr` | 1990-01-02–2026-12-03 | 9,236 | 1 | `76fe6d92b9b5d6f185f9a29800606a47f464908332f47b6d08013c4934864e87` |
| `treasury-cmt-10yr` · `10 Yr` | 1990-01-02–2026-12-03 | 9,236 | 1 | `7021dbf8e05565952324fca419e5f83e8d31dd9ef0b26f5a105b7b4f55cd5b5d` |
| `treasury-cmt-30yr` · `30 Yr` | 1990-01-02–2026-12-03 | 8,242 | 995 | `f268ee3624810f112fcc6978cfaada65138b60e3486b5edc0eb93c8b9b749b3b` |

- BLS's historical table matched January 1913's unadjusted level of
  9.8. The September and October 2026 unadjusted levels matched
  336.940 and 337.511. The separate BLS Real Earnings release
  matched the adjusted levels 336.298 and 337.476. Recomputing the
  October ratios independently gave the stored fractions
  0.001694663738351041728498 and 0.003502845690429321613569.
  The October period is October 1 through November 1 exclusive.
  The documented October 2025 gap leaves both October and November
  2025 inflation missing because the required consecutive levels are
  unavailable. [BLS historical CPI publication](https://www.bls.gov/cpi/tables/historical-cpi-u-201707.pdf)
  · [BLS unadjusted CPI table](https://www.bls.gov/regions/mid-atlantic/data/consumerpriceindexhistorical_us_table.htm)
  · [October 2026 BLS Real Earnings release](https://www.bls.gov/news.release/archives/realer_11102026.pdf)
- Treasury's independent HTML publication matched the January 2,
  1990 10-year rate of 7.94 percent, stored as 0.0794. The archive
  retained the all-blank October 11, 2010 row. The 30-year series
  was confirmed missing on February 19, 2002 and February 8, 2006,
  then available again on February 9, 2006, consistent with the
  publisher's hiatus. [Treasury daily table and notes](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?field_tdr_date_value=all&type=+daily_treasury_yield_curve)
- All six December 3, 2026 Treasury yields matched the separate
  Federal Reserve Board H.15 publication at its published precision.
  The 3-month through 30-year rates in selected maturity order were
  4.34, 4.71, 4.86, 4.92, 5.08 and 5.42 percent. Each is stored as
  the quoted rate divided by 100. H.15 credits Treasury as the
  underlying curve source, so this checks publication agreement
  and normalization. There is no acquired overlapping FRED dataset.
  [December 4 Federal Reserve Board H.15 release](https://www.federalreserve.gov/releases/h15/current/)

These are point checks against public government publications. Release
validation is structural. The milestone leaves financial, economic
path and stochastic methodologies unchanged. Twenty-one representative
serialized outputs match merged main `5094eebb1aa87f1f0223c91781cb086b56c94178`
byte for byte across financial execution, stochastic paths and
historical contracts.
