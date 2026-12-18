# Published investment return acquisition

MoneyLab acquires these published histories for private research using
the existing [refresh, release and coverage workflow](HISTORICAL_ACQUISITION.md).
The [source-use readiness register](HISTORICAL_SOURCE_USE.md) records the
evidence for personal research and the additional assessment required for
broader use. Each provider collection refreshes independently. Ordinary
financial and stochastic execution reads explicitly selected inputs offline.

## Refresh

Run from the repository root. The investment adapters use public
downloads and need no credentials or paid dependencies. The local data
root is `historical-data/` by default or can be chosen using
`--root PATH` or `MONEYLAB_HISTORICAL_DATA_ROOT`.

PowerShell

```powershell
$env:MONEYLAB_HISTORICAL_DATA_ROOT = "storage/historical-data/m04d1b2a"
python -m moneylab.historical refresh --source french-us --source french-developed-ex-us --source french-emerging
python -m moneylab.historical refresh --source french-us-size-value --source damodaran
python -m moneylab.historical current --source french-us
```

Bash

```bash
export MONEYLAB_HISTORICAL_DATA_ROOT=storage/historical-data/m04d1b2a
python -m moneylab.historical refresh --source french-us --source french-developed-ex-us --source french-emerging
python -m moneylab.historical refresh --source french-us-size-value --source damodaran
python -m moneylab.historical current --source french-us
```

`refresh --all` attempts each registered collection. The government
commands remain available for targeted refreshes. The printed JSON
reports record exact release references, source and normalized units,
coverage and revisions. Keep the complete store to reproduce exact
releases. Git transfers the code and evidence register. The ignored
local data store requires its own permitted transfer or backup, and
later source downloads may represent different vintages.

## Kenneth French Data Library

| Collection | Official publication and ZIP download | Selected monthly measures |
| --- | --- | --- |
| `french-us` | [Fama/French 3 Factors](https://mba.tuck.dartmouth.edu/pages/faculty/Ken.French/ftp/F-F_Research_Data_Factors_CSV.zip) | Market excess, SMB, HML, RF, derived broad market |
| `french-developed-ex-us` | [Fama/French Developed ex US 3 Factors](https://mba.tuck.dartmouth.edu/pages/faculty/Ken.French/ftp/Developed_ex_US_3_Factors_CSV.zip) | Market excess, SMB, HML, RF, derived broad market |
| `french-emerging` | [Fama/French Emerging 5 Factors](https://mba.tuck.dartmouth.edu/pages/faculty/Ken.French/ftp/Emerging_5_Factors_CSV.zip) | Market excess, SMB, HML, RMW, CMA, RF, derived broad market |
| `french-us-size-value` | [6 Portfolios Formed on Size and Book-to-Market (2 × 3)](https://mba.tuck.dartmouth.edu/pages/faculty/Ken.French/ftp/6_Portfolios_2x3_CSV.zip) | Six value-weighted long-only research portfolios |

The adapters use the official `ftp/` CSV ZIP downloads linked from
the publisher's catalog. Each archive must contain the exact reviewed
member. ZIP inventory and extraction size are bounded. Paths, compression,
duplicate or ambiguous members, and the expected table layout are checked
before accepting observations. Files are read in memory. The local
artifact preserves the original ZIP and hash. It also identifies the
extracted member, its digest and the native table-and-column inventory.
Annual tables and auxiliary tables remain in that inventory. The
normalized histories use only the selected monthly tables.
[French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html)

The U.S. market factor uses a value-weighted eligible CRSP universe of
U.S. firms on NYSE, AMEX, and Nasdaq. The developed ex-U.S. and emerging
market publications use their respective regional value-weighted markets,
in USD including dividends and capital gains. These are simple nominal
period returns. SMB and HML record size and book-to-market research
premiums. The emerging five-factor publication also reports profitability
(RMW) and investment (CMA) premiums. These spreads remain separate from
long-only investments. The six U.S. long-only portfolios use the
publisher's size and book-to-market sorts and value weighting. Their
small/big and low/neutral/high book-to-market portfolios represent
academic strategies with their own breakpoints and construction.
[U.S. factors](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library/f-f_factors.html)
· [Developed factors](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library/f-f_3developed.html)
· [Emerging factors](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library/f-f_5emerging.html)
· [U.S. portfolio sorts](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library/six_portfolios.html)

`RF` is the published USD one-month Treasury bill benchmark
holding-period return. The U.S. documentation identifies Ibbotson
Associates through May 2024 and the ICE BofA US 1-Month Treasury Bill
Index from June 2024. Each international calculation uses the RF
published in that country's or region's source file. It requires no
annualization, division by 12, or currency conversion. [U.S. RF methodology](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library/f-f_factors.html)

The versioned `market-excess-plus-same-dataset-risk-free` transformation
adds the exact fraction values of `Mkt-RF` and `RF` for the same period.
For example, 2.40% and 0.30% produce a 0.027 market return. Both series
must have matching period, frequency, denomination and return conventions
and link to distinct native series in the same source revision. Each
present observation must cite an exact publication artifact shared by
both series, with a scoped inventory identifying both native inputs.
Each overlapping period must cite the same artifact on both sides.
Conflicting observation vintage dates, when both are declared, also
block the calculation. A common source revision or a shared vintage
date alone does not establish compatibility. The French inputs carry
the exact ZIP artifact that supplied both columns.

For synthetic or local inputs, register a common source artifact such
as a CSV containing both native columns. Record both columns in its
`ScopedRawArtifact` inventory and link each observation to that exact
artifact. Apply the usual permission and retention rules. Both input
references and all their contributing artifacts and restrictions are
preserved in the output. Missing or absent input produces a missing
return. A resulting return below −100% is invalid. That floor applies
to unlevered total returns and cash holding-period returns. Long-short
and excess measurements may fall below that bound.

The same-publication check enforces the input requirement of the
existing methodology revision. The exact arithmetic, missing-value
behavior and record schemas are unchanged.

French moved its U.S. series from CRSP FIZ to CIZ starting with the
January 2025 data release. FIZ used month-to-month holding-period
returns with month-end dividend reinvestment. CIZ compounds daily returns
and reinvests dividends on their ex-dates. The source change can revise
historical estimates. MoneyLab preserves the publication actually
retrieved, with older FIZ archives available as separate vintages. Developed
international and emerging series have separate upstream and construction
evidence. [French catalog and historical FIZ archive](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html)

## Damodaran annual histories

The official `histretSP.xlsx` download supplies the `Returns by year`
worksheet. The selected annual calendar-year observations include the
U.S. large-cap series including dividends, the value-weighted bottom
size decile, the three-month Treasury bill average quotation and the
published 10-year Treasury bond total return. The T-bill series is an
annual average quote and is recorded as an interest rate. The published
long Treasury return is reference evidence for later reconstruction,
which would need separately approved cash-flow and pricing rules.
MoneyLab preserves the author-published nominal USD measurements and
annual periods. The workbook also reports cumulative wealth and other
asset histories, which are excluded from this release.
[Published annual table](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/histretSP.html)

The workbook reader is limited to ordinary XLSX data and checks the
expected worksheet and header structure. It only reads published
numeric values and formula caches and performs no workbook calculation.
It runs without an Office application or spreadsheet engine. The
original workbook receives reference-only retention because it contains
underlying third-party series beyond the assessed normalized columns.
The reference preserves the download hash and the selected member
identity. A changed upstream workbook may prevent reconstructing the
original byte stream from the endpoint, while the normalized historical
release remains loadable offline.
[Damodaran workbook](https://pages.stern.nyu.edu/~adamodar/pc/datasets/histretSP.xlsx)
· [Damodaran usage rules](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/guide.html)

## Refresh and revisions

Adapters recheck the complete selected history and validate all required
tables, columns, periods and gaps before publication. Previously accepted
periods are protected against unexplained omission. Invalid archive
offsets, malformed CSV or XML, and unsupported numeric values fail with
source-specific diagnostics. The workbook validates numeric grammar and
the canonical decimal bounds before accepting cached values. A malformed
candidate leaves its current release in place while independent collections
can refresh. The refresh report
compares meaningful values, quality, source notes, methodology and
applicable permissions. Equivalent packaging, transport fields and
retrieval timestamps alone leave the accepted release current. Every
permitted artifact keeps its exact content identity. A revised market
premium or RF updates the corresponding derived history in the same
candidate. The previous release remains independently retrievable.

The historical record schemas retain their shape. The three additive
measurement values describe market excess returns, factor premiums, and
risk-free holding-period returns. Existing records keep their original
serialized names and identities. Existing financial and stochastic
methodologies are unaffected by the published-data transformation.

## Initial acquisition and coverage

The five releases were acquired on December 11, 2026, and loaded
offline from `storage/historical-data/m04d1b2a/`. All 27 series
use nominal USD and decimal fractions. The series are unadjusted for
seasonality, and cost treatment is unspecified. The French source quotes
are percent-form observations. The workbook contains decimal numeric values
displayed as percentages. The four French archives declare an October
2026 source database vintage, recorded as October 1. MoneyLab leaves
the Damodaran vintage unset. Its workbook has conflicting document
dates, and the end of the observation history is December 2025.

| Collection | Recorded observation bounds | Exact release content ID | Initial JSON report ID |
| --- | --- | --- | --- |
| `french-us` | Jul 1926–Oct 2026 | `9eaede8670602c95ad05f0d4eeacb8151ef7445528a7b2bfad3c6b0bb5c1eb65` | `346fec813f4f7e086b5e4fdcda170a74811ff617a1fb6fa5457fcf3873aa606b` |
| `french-developed-ex-us` | Jul 1990–Oct 2026 | `831f029fc731630c090c9eea0205286cc850cb0aa695f764b78c47da6423009f` | `c156da041c3bda9957efe0316b78d98c52889523b3e7ed8061901fd0beacc92b` |
| `french-emerging` | Jul 1989–Oct 2026 | `61ced0fd99828a718ac96e85fd7d5d0393f464bc7bb3d1774712b388002227c7` | `440ae324f4d1f82c2aede0ad55429e050d0d1b1509a3cd47a423c4f250d95b86` |
| `french-us-size-value` | Jul 1926–Oct 2026 | `8e0d70ccd9d0cafbe156e4e145081db60b8bd2f66702ffd5a514a999355fb75b` | `0bcd29be1e756fe8f79e388007c10cdae088d2c4ef1fbfc679e25fce4278f013` |
| `damodaran-us-annual` | 1928–2025 | `c224406ab7f4489ce7ecfdfacb1be26d0e7035b6ef87e26dec857e01f94c81cc` | `9dbb7d40666a8b52ce6cb85cf61d69f3d76de65803dbeeba642135c41f5a9bd4` |

French acquisition time is `2026-12-11T15:32:05.351515Z`.
Damodaran acquisition time is `2026-12-11T15:33:42.043191Z`.
There are 18,952 observations, including 60 explicit source sentinels.
All series are usable at both recorded bounds except emerging RMW
and CMA, which first become usable in July 1991 and July 1992,
respectively. No calendar rows are absent inside the reported spans.
All releases passed the internal research eligibility check. Broader
use assessments and the upstream limitations are in the source-use register.

| Normalized series ID | Native source inputs | Usable | Explicit missing | Exact normalized content ID |
| --- | --- | ---: | ---: | --- |
| `french-us-market-excess-return` | `monthly-factors/Mkt-RF` | 1,204 | 0 | `0a69bd529c713af86f5b3f0e5e980c97c28d9da298039edf63aa869eeed0f662` |
| `french-us-smb` | `monthly-factors/SMB` | 1,204 | 0 | `db7ba193ed94e7c88ecc12484d4c178cc1bac809bf0b404f9f91c929e05c3df3` |
| `french-us-hml` | `monthly-factors/HML` | 1,204 | 0 | `7c5e35c4d0d6835946ffbffadcbeef3d6248c536bdd40cb7c3336389a3739f4c` |
| `french-us-risk-free-return` | `monthly-factors/RF` | 1,204 | 0 | `f7cdda52113f0c8539a3214df5172e8df86fac71ba398491aba907c262551858` |
| `french-us-market-total-return` | `monthly-factors/Mkt-RF` + `monthly-factors/RF` | 1,204 | 0 | `ccc6248ada110ad54e5eb06472e855db6d128546b10d4e31378706d87d761df7` |
| `french-developed-ex-us-market-excess-return` | `monthly-factors/Mkt-RF` | 436 | 0 | `03c53de605a308eed1185bf7800cc124cf0e0ae682fb34338689591048e6e11a` |
| `french-developed-ex-us-smb` | `monthly-factors/SMB` | 436 | 0 | `dc96c74e3201e59d5e66d2f749c6c942605cdccde25c0a906f7151a29239e341` |
| `french-developed-ex-us-hml` | `monthly-factors/HML` | 436 | 0 | `d24bc887f7f83718314b1db4ae75d4963c9921f06bbff987ef53844f890d5841` |
| `french-developed-ex-us-risk-free-return` | `monthly-factors/RF` | 436 | 0 | `79cc4bde545559ae7322c8fa5ebe302f9a447f6aa377e8daaaf1968b0f449ef8` |
| `french-developed-ex-us-market-total-return` | `monthly-factors/Mkt-RF` + `monthly-factors/RF` | 436 | 0 | `8999b51dfffac79960725619c0694df937c696e78091b4aeaee42c18a8ce01a0` |
| `french-emerging-market-excess-return` | `monthly-factors/Mkt-RF` | 448 | 0 | `13fbd32937fed947e1ac3ad5df5b2bc4fb4b3b257624f21b59f100316908b54e` |
| `french-emerging-smb` | `monthly-factors/SMB` | 448 | 0 | `859580c434658fe2e01141d881fdfcc3e5684199af1ee0cb51b03df82dc98cf3` |
| `french-emerging-hml` | `monthly-factors/HML` | 448 | 0 | `6050c501bb8b5d5c351b443ca7276346dbe2e043a0b3db40ae13573d264a03be` |
| `french-emerging-rmw` | `monthly-factors/RMW` | 424 | 24 | `964cb6e65d8eee7bcbfef8d478e7ba10ccef0cec3a303e3861b0fcb7c505d0f9` |
| `french-emerging-cma` | `monthly-factors/CMA` | 412 | 36 | `3debfadaa5cc28b63458410eb4ca4ff3e1c66c39c452eb6f78ff2c031cc0a7be` |
| `french-emerging-risk-free-return` | `monthly-factors/RF` | 448 | 0 | `1e12f0c566c4b14c6f97887d537ed0e0f00efa7cfe74e68222f20402f787c71a` |
| `french-emerging-market-total-return` | `monthly-factors/Mkt-RF` + `monthly-factors/RF` | 448 | 0 | `76401132fb8e05835e49ea2651d44d69d22b2d0bdbb36cbe13fd8fd84a56cd2a` |
| `french-us-size-value-small-low-book-to-market` | `value-weighted-monthly/SMALL LoBM` | 1,204 | 0 | `6bd04877e034245a09577d8fbc5e2e9b44d85273102d4a84f06d1db6fce8d2e1` |
| `french-us-size-value-small-middle-book-to-market` | `value-weighted-monthly/ME1 BM2` | 1,204 | 0 | `14db843003aba60aa53dc21fbc326b6162d15fd02ff209c687721ce10aabe14a` |
| `french-us-size-value-small-high-book-to-market` | `value-weighted-monthly/SMALL HiBM` | 1,204 | 0 | `413e5f74c92a3fef50e9e275763a50ba092351c0e9bbe6870a1a994e872fdf89` |
| `french-us-size-value-big-low-book-to-market` | `value-weighted-monthly/BIG LoBM` | 1,204 | 0 | `6e60b8bfda8c2245f056307188935e27543782774a69a5c3a9eaa9f7aa227e00` |
| `french-us-size-value-big-middle-book-to-market` | `value-weighted-monthly/ME2 BM2` | 1,204 | 0 | `37e62c6c750c3a7c4c05495304b8bef46cda0abb4a73682d3136b773564fa984` |
| `french-us-size-value-big-high-book-to-market` | `value-weighted-monthly/BIG HiBM` | 1,204 | 0 | `6e1b5e58cde1ea641d6302b9bc7b7db06aebc1304d2141e7b5c60671c80b8e67` |
| `damodaran-sp500-total-return` | `Returns by year!B` | 98 | 0 | `f916307138e7ecc65bd3b558d7604938c73156c4c0c61fa51554bf22866f69ef` |
| `damodaran-small-cap-bottom-decile` | `Returns by year!C` | 98 | 0 | `e4bc3e3804a085c10b25b9964229f6f03927f69cb5db18ce7fe6189381cab16c` |
| `damodaran-treasury-bill-3m-rate` | `Returns by year!D` | 98 | 0 | `9d2a25ccf484051f353cdc335c7645e14980bd47e2d37360fde105b504bff48f` |
| `damodaran-treasury-10y-total-return` | `Returns by year!E` | 98 | 0 | `078a20c489baab28bf399e618fa501cb02cd9ff6c8bec9442f8b69510e438d56` |

For exact loading, take the release revision and its content ID from
`current` or the JSON report. The manifest and normalized series
provide the publisher, method, adjustment conventions and exact
artifact/member lineage. The four French archives record 8, 8, 12 and
60 native entries in collection order. The mixed Damodaran artifact is
reference-only and identifies the original workbook and
`xl/worksheets/sheet2.xml` by SHA-256.

## Source-value and revision checks

Independent reads of the French publisher's fixed-width TXT downloads
matched all native factor columns at the first month, October 2008
and October 2026. Adding the respective TXT excess and RF percentages
gave these market returns. The last US excess observation, −1.37%,
also matched the catalog's October display. All 7,224 size/book-to-market
values matched the corresponding TXT series within 0.005 percentage
points, consistent with the TXT publication's two decimal percent
precision. [French catalog and original CSV and TXT links](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html)

| Market | First month and fraction | October 2008 fraction | October 2026 fraction |
| --- | --- | ---: | ---: |
| U.S. | Jul 1926 `(2.89 + 0.22) / 100 = 0.0311` | −0.1712 | −0.0101 |
| Developed ex-U.S. | Jul 1990 `(1.99 + 0.68) / 100 = 0.0267` | −0.2103 | −0.0067 |
| Emerging markets | Jul 1989 `(0.60 + 0.70) / 100 = 0.0130` | −0.2723 | −0.0795 |

The Damodaran 1928 and 2022 observations agree with the separate
HTML table at its display precision for all four series. For example,
the 1928 large-cap total return is 43.81%, and the 2022 Treasury
bond total return is −17.83%. The dates map to January 1 through
January 1 of the following year, exclusive. In 2025, the workbook
large-cap return is `0.17723658237597398` (17.72% rounded),
which matches the author's research slides. The HTML table gives
17.78%. The other three 2025 selected columns agree at display
precision. The release retains the workbook's value and identity.
[Published HTML table](https://pages.stern.nyu.edu/~adamodar/New_Home_Page/datafile/histretSP.html)
· [Damodaran 2026 research slides](https://pages.stern.nyu.edu/~adamodar/pdfiles/blog/DataUpdate2for2026.pdf#page=5)

A cross-source check compounded twelve exact French U.S. market
returns as `product(1 + monthly_return) - 1` and compared the result
with the Damodaran annual U.S. large-cap series. The French series
covers a broader CRSP universe. The author-published large-cap
series uses S&P 500 construction with earlier historical index
backfill. Differences can reflect constituent coverage, weights,
dividend handling, and vintage. No series was substituted or rescaled.

| Calendar year | Compounded French U.S. | Damodaran large-cap | French minus Damodaran, percentage points |
| --- | ---: | ---: | ---: |
| 1928 | 39.0786% | 43.8112% | −4.7326 |
| 2008 | −36.6561% | −36.5523% | −0.1037 |
| 2022 | −19.8697% | −18.0375% | −1.8322 |
| 2025 | 17.5885% | 17.7237% | −0.1351 |

Replaying the four retained French archives through the refresh runner
at a later acquisition time yielded four unchanged reports and kept
all five release manifests and current selections in place. Offline
regressions also exercised a changed source return, updated derived
values, revised methodology notes and incomplete acquisition. The
prior BLS and Treasury releases still load at their exact reviewed IDs.
All 57 files in the existing government store matched the previously
recorded integrity fingerprint.

These checks validate extraction, timing, measurement, and published
return arithmetic. They provide no validation of a broader economic
model. Twenty-one representative serialized financial, portfolio,
stochastic, and historical outputs matched merged main
`b21cf8489abb129d4cd52e10880b7296285b710f` byte for byte.

## Investigation and next milestones

Shiller's extended U.S. source was investigated and acquisition
deferred. Its mixed legacy workbook and upstream rights need separate
review. Monthly average equity prices and interpolated dividend inputs
require explicit treatment in any proposed return reconstruction.
[Shiller source assessment](HISTORICAL_SOURCE_USE.md#robert-j-shillers-extended-us-equity-evidence)

M04D1B2B2 published monthly hypothetical Treasury returns and compared
complete calendar years of the ten-year par strategy with the retained
Damodaran annual bond series. M04D1B2B3 published six separate bill
accrual and held-to-maturity series and compared complete monthly
returns with the retained French RF benchmark.
[Treasury reconstruction](TREASURY_RETURN_RECONSTRUCTION.md)
· [Treasury bill and cash returns](TREASURY_BILL_RECONSTRUCTION.md)

M04D1B2C adds [ten observed ETF classes](OBSERVED_FUND_HISTORIES.md)
from SEC N-PORT via a fixed publication. Corporate and aggregate funds
supply net-of-expense candidates. The Treasury and bill funds provide
monthly checks against the reconstructed portfolios and the retained
French RF evidence. Keep class, cost, calendar and lineage distinctions
when assembling research samples.
The [research collection guide](HISTORICAL_RESEARCH_COLLECTIONS.md)
records the exact primary selections, alternatives and complete windows.
