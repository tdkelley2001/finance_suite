# Historical financial replay

## Economic inputs

A retrospective window maps month zero of a [verified collection](HISTORICAL_RESEARCH_COLLECTIONS.md)
to the financial plan's opening month. Both calendars use first-of-month
dates and exclusive ends. Month i reads every series from the same historical
row and applies it to financial month i. Ages, debts, changes and policies
keep their actual financial dates. The sample includes revisions, differing
valuation conventions and information published later. It cannot establish
what an investor could have known at the time.

1. Resolve the financial snapshot. For sleeve or aggregate investment
   accounts call `resolve_opening(snapshot, investment_plan, ...)` with
   the existing scenario, preset and local layers. This separates the
   existing opening resolver from path validation. The usual
   `resolve_investments` still calls both steps. An unbound opening cannot
   execute. Use `ReplayPlan(snapshot, opening, exposures, real_activities)`.
2. Inspect `plan.requirements()`. Any positive holding or positive disclosed
   allocation in a funded account counts. A positive scheduled receipt
   includes later amount changes, transfers and future starts. Check custom,
   current fallback, target and directed destinations and any enabled
   rebalance target. Withdrawals can only reduce existing value. Unfunded
   destinations with no way to receive money need no history. Require every
   possibly used exposure throughout the horizon, even before its first use.
   Explicit annual position and investment rates stay deterministic.
3. Investment links name a taxonomy role and a path series ID. Outside
   accounts and assets use a PositionExposure whose series ID is the
   role itself, or an explicit annual rate. Missing and conflicting
   treatments are errors. Real-dollar reporting and explicit real income
   or spending separately require inflation. Leave annual inflation unset.
   With no historical dependencies, use the deterministic driver.
4. Call `for_plan(stores, plan, choices)` to bind one reviewed series per
   required role. Only inflation has a default, unadjusted CPI-U. Specify
   `bls-cpi-inflation-adjusted` for adjusted CPI-U. Catalog pins identify
   immutable releases. An explicitly supplied pin map replaces them.
   Comparative collections require a new explicit selection. No current
   pointer, automatic replacement, interpolation or splicing participates.
5. `histories(stores, definitions)` verifies releases and inherited rights
   once per batch. Keep the definition and recompute the manifest on
   reopening. Its digest covers normalized references, cost and valuation
   classifications, upstream releases, gaps, restrictions and common
   segments. Local paths have no role in identity. Personal research
   and normalized retention must both be permitted. Follow the
   [source-use register](HISTORICAL_SOURCE_USE.md) before any change of use.

## Offline example

Run from a checkout with the private store parent below, adjusting the
local path as needed. This example inspects economic inputs independently
of any particular financial plan.

```python
from datetime import date
from pathlib import Path
from moneylab.historical.storage import HistoricalStore
from moneylab.replay.paths import definition, histories, for_plan

root = Path("storage/historical-data")
stores = [HistoricalStore(root / k) for k in
          ("m04d1b1", "m04d1b2a", "m04d1b2b1", "m04d1b2b3", "m04d1b2c")]
choices = {"us-equity-broad": "french-us-market-total-return",
           "us-treasury-intermediate": "treasury-portfolio-intermediate"}
d = definition(stores, [*choices, "inflation"], choices)
h, = histories(stores, [d])
selection = h.select(date(2030, 3, 1), 360)
w = selection.windows[0]
print(h.manifest.content_id, len(selection.windows), w.correspondence(0))
path = h.path(w)
print(path.content_id, h.source(w).to_json())
```

Use `h.window(date(1972, 1, 1), date(2030, 3, 1), 360)` for a single
start. Supply distinct dates with `starts=(... ,)` for a specific set.
The selection sorts starts and reports ineligible requests with reasons.
For rolling selections, each segment of L months independently contributes
max(0, floor((L−H)/S)+1) starts for horizon H and stride S.
Anchor at the segment start, advance by S, then filter for the financial
start month when `match_month=True`. Thus a stride can exclude all matches.
No gaps, wrapping, padding or duplicate starts. H ranges from 1 through
1,200 months. Windows have equal descriptive weight and can heavily overlap.

The version 1 historical path source records a window and its explicit
bindings. Retain its canonical JSON and the exact manifest alongside the
financial inputs. The existing schema 1 EconomicPath identifies the source
by SHA-256 and preserves the Decimal values directly. This leaves supplied,
constant and generated path formats intact. No seed is involved.
For plan aliases pass `plan.requirements().bindings` to both `h.source`
and `h.path`. Rebuild a shorter replay with a new window to preserve the
two calendars.

## Verified coverage

Using the [initial pinned releases](HISTORICAL_RESEARCH_COLLECTIONS.md#exact-local-evidence),
the segments below show start → **exclusive** end, then months in parentheses.
Every selection includes unadjusted inflation. Counts are monthly starts.

| Sample | Segments | 1y | 5y | 10y | 20y | 30y | 40y |
| --- | --- | --- | --- | --- | --- | --- | --- |
| us | 1926-07 → 2025-10 (1191), 2025-12 → 2026-11 (11) | 1180 | 1132 | 1072 | 952 | 832 | 712 |
| balanced | 1971-09 → 2025-10 (649), 2025-12 → 2026-11 (11) | 638 | 590 | 530 | 410 | 290 | 170 |
| global | 1990-07 → 2025-10 (423), 2025-12 → 2026-11 (11) | 412 | 364 | 304 | 184 | 64 | 0 |
| aggregate | 2019-09 → 2025-10 (73), 2025-12 → 2026-06 (6) | 62 | 14 | 0 | 0 | 0 | 0 |
| core | 2019-09 → 2025-10 (73), 2025-12 → 2026-06 (6) | 62 | 14 | 0 | 0 | 0 | 0 |
| long | 1961-07 → 2025-10 (771), 2025-12 → 2026-11 (11) | 760 | 712 | 652 | 532 | 412 | 292 |
| alt | 1961-07 → 2025-10 (771), 2025-12 → 2026-11 (11) | 760 | 712 | 652 | 532 | 412 | 292 |

US uses the published French US total market. Balanced adds the 3–10 year
Treasury portfolio. The alternative uses the 3–7 year extended-intermediate
portfolio. The grids limit starts to September 1971 and July 1961
respectively and have different durations. Global adds French developed
ex-US and emerging markets to US, with developed ex-US limiting the start.
Aggregate adds observed AGG to US. The filed fund spans limit aggregate
and core. Core and long reuse the original nine- and five-role definitions.
The missing October 2025 CPI level removes two inflation changes everywhere.
The remaining short segment cannot contribute a whole year.

| Sample | Manifest SHA-256 |
| --- | --- |
| us | `8c9d576c2033aeb65d530eea472432c9983620e6d21775e84f34f6067b941c27` |
| balanced | `0e4be41b3b81c188fb89226837942eebefea039d0ac642881b9653d7a422c4c1` |
| global | `34924f2f36567fa9b447bc9b9e8915735d5f55c2be7db912b58f3a0b56daee08` |
| aggregate | `ce415f9a4c6a92309073b0d4dee099aa46884c6d0ecf13ea79075ae20a130c1a` |
| core | `b245b40b758be24a7965c2c148859f3725adda0f88de8c9d7d69723b33201498` |
| long | `c8706c1608e6b8a0aae21e4c83ace0b515538846fd0c5c1627e768911b7620c2` |
| alt | `1dd18e8a859385db9cdc2b996600f1c7e484d3cefbd258720a1325729e93a959` |

Independent checks intersected non-null months in the normalized JSON,
then compared the integer distance between first and last observations for
each possible start. All 42 counts matched. First and last eligible paths
at each horizon matched every corresponding original Decimal and survived
JSON round trips. Verification and these checks took 52.10 seconds locally
with socket access blocked. All nine prior manifests reopened identically.

## Financial execution

Call `replay(plan, history, window, unknown_costs=choices)` from
`moneylab.replay.execution`. Each call binds an independent copy of
the effective opening inputs and runs the existing [monthly financial](DETERMINISTIC_MONTHLY_PROJECTION.md)
or [portfolio](PORTFOLIO_PROJECTION.md) driver. Preserve the private
ReplayPlan, exact manifest, PathSource, cost decisions and methodology
versions. The execution reference links them to the realized path and
financial execution hashes. A fresh run starts with original nominal
dollars and no previous window's state. The same window can serve another
compatible plan with the same dates, roles and horizon.

### Spending, valuation and fees

The existing financial contract treats recurring amounts as nominal.
An optional tuple of explicit `real_activities` IDs now designates
in-scope external income or spending in opening dollars. The shared
month executor selects any scheduled replacement first, then multiplies
by the **opening** index and rounds once to the eight-place money grid.
All scheduled replacements of an indexed instruction use opening dollars.
This also determines the requested debit on a failed attempt. Every
other posting, including debt servicing, retains its nominal convention.
Ordinary calls preserve their original execution references. Indexed calls
add IDs and the opening-purchasing-power methodology to the reference.

The index begins at one and compounds signed CPI changes without a floor.
Apply nominal returns once. Divide closing wealth or individual balances
by the **closing** index for real reporting. Spending of $2,000 at 1%
first-month inflation uses $2,000 then $2,020. Explicit planned real
changes thus combine multiplicatively with inflation. There is no new
real growth scheduler or category escalation model.

- Gross returns use the configured fund expense. A net observed fund
  retains its embedded cost and yields no additional fund expense even
  for a different product. Treat the class as a proxy unless independently
  established otherwise. No current expense ratio is added back.
- Supply exactly one `UnknownExpense.APPLY` or `UnknownExpense.OMIT` per
  required unknown-cost role, even if the configured charge is zero.
  APPLY uses the configured implementation expense without reclassifying
  the underlying return. Outside positions and aggregate returns have no
  separate fund charge in the accepted model. A composite with conflicting
  cost decisions and a nonzero fee requires separate modeled sleeves.
- The ledger charges each fund after returns, then advisory fees at the
  account level using the existing effective monthly convention. Per-sleeve
  decisions repeat the account fee for traceability. Do not sum those rates.
  Contribution and withdrawal allocations, calendar and threshold triggers,
  drift and funding restrictions remain in the existing engine.
- Unreachable empty sleeves or positions remain visible in the complete
  financial catalog. A static, zero-value treatment on the execution copy
  keeps them out of the historical sample. No historical observation is
  imputed. A funded closing balance in any such position fails reconciliation.

### Stops and evidence

Account or custom-sleeve funding deficits stop the entire attempted
month. Inspect `run.projection.termination` for affected accounts, planned
debits and amounts. Sleeve issues identify a sleeve in the diagnostic.
`run.stopped_on` gives the financial and historical attempted months.
`run.last` is always committed, and `run.terminal` exists only on completion.
A debt servicing or policy stop is separately unresolved. Technical
exceptions propagate from an individual replay. Funding does not establish
solvency, investment depletion or a decision on a financial objective.

### Synthetic financial demonstrations

Run `python -m examples.historical_replay storage/historical-data` from
the repository root. Substitute `../historical-data` in the isolated
review checkout. The printed IDs identify each manifest and execution.
All scenarios start January 2030, use unadjusted CPI-U and apply explicitly
configured implementation charges to unknown-cost French US returns.
All historical end dates below are exclusive. Values in dollars are
rounded to cents here. The last two columns describe the last committed
boundary, including on stops.

| Profile | Historical window | Completed months | Nominal | Real |
| --- | --- | ---: | ---: | ---: |
| US growth | 1990-01 to 2020-01 | 360 | 1,802,927.90 | 884,716.77 |
| US saving | 1990-01 to 2020-01 | 360 | 2,797,506.87 | 1,372,767.74 |
| Balanced spending | 1973-01 to 2003-01 | 210 of 360 | 7,830.34 | 2,561.89 |
| Balanced spending | 1985-01 to 2015-01 | 360 | 7,725,758.32 | 3,464,568.89 |
| US and AGG | 2020-01 to 2025-01 | 60 | 149,243.24 | 121,517.82 |
| Household | 2008-01 to 2009-01 | 12 | 102,800.40 | 102,706.52 |
| US spending | 2008-01 to 2009-01 | 3 of 12 | 135.82 | 133.60 |

Growth starts with $100,000. Saving adds $500 nominal external income to
the investment account at each close. Balanced spending starts with $1M,
60% US and 40% 3–10 year Treasuries, $4,500 monthly real expenses,
proportional liquidation and December rebalancing. The earlier sequence
stopped in July 1990 (financial July 2047), $5,932.90 short. The AGG example
starts with $100,000, uses 60/40 and rebalances in December. These three
runs configure 0.10% annual implementation and 0.20% advisory fees.
AGG suppresses the former. Other examples use zero fees.

The household starts with the $100,000 balanced allocation without
rebalancing, $10,000 static cash and a $12,000 loan at 6% nominal.
Monthly earnings of $3,000 fund $1,200 expenses, up to $1,100 loan
payment and $500 contributed from cash. Cash closes at $13,228.98 and
the loan is extinguished. US spending starts with $10,000 and requests
$3,000 real monthly. April 2008 (financial April 2030) lacked $2,907.55.

The seven runs with verification and independent checks took 60.05 s
offline. A separate Decimal calculation reading the original normalized
JSON matched every committed growth, saving and US spending month at
eight places, the first US spending deficit and each loan and bank
balance. Synthetic tests compare detailed ledger and sleeve results
across historical, constant and zero-volatility generated paths,
including a separate indexed rollback case. These examples illustrate
financial mechanics and historical sequence sensitivity. No investment
recommendation or forward probability is implied.

## Rolling outcomes

Use `moneylab.replay.batch.batch(plan, history, selection, measure=Measure.REAL, unknown_costs=choices)`
or choose `Measure.NOMINAL`. Each measurement is household net worth in
the selected plan scope. Real reporting must be enabled for the real
measure. To reproduce one start use `history.select(..., starts=(day,))`.
Explicit sets and exhaustive monthly selections use the same implementation.
The batch verifies the selection against the exact history, then runs
each eligible window in chronological order. Compatible scenarios can
reuse that selection object. Source files and permissions are verified
when opening the history. They are never reloaded inside a window loop.

### Denominators and censoring

- For rolling enumeration, requested counts eligible starts after filtering.
  For explicit sets it counts distinct requested dates, including rejected
  dates with reasons. Eligibility checks calendar and collection evidence.
  Attempted counts calls to the financial runner. A configuration rejected
  before the loop records invalid or unsupported outcomes and zero attempts.
- Completion is completed / (completed + first terminating funding
  shortfalls). Each count appears in the report. A zero denominator gives
  no fraction. Account funding and mandated sleeve deficits qualify. Other
  servicing or policy stops, configuration errors, unsupported cases and
  unexpected technical errors are separately counted and excluded from this
  denominator. Any such unresolved eligible window makes the report
  provisional. An unexpected exception records its type. Rerun the individual
  case privately to inspect it.
- Elapsed boundary zero is the financial opening. Boundary i is the close
  of month i. Each distribution includes only actual committed observations
  there, including a stopped path's earlier observations. Errors without
  returned financial observations contribute none. The through-time measure
  is valid paths without a terminating funding shortfall in attempts 1 to i
  divided by the same fixed valid denominator. A failed attempt j contributes
  through boundary j−1. The first deficit sums simultaneous funding shortages
  in that month's nominal dollars. It is neither a lifetime loss nor an
  estimate of future required borrowing.
- Requested-horizon statistics and representatives condition on actual
  completion. This can favor stronger outcomes. Always read the completion
  counts beside them. Completion makes no statement about goal achievement.
  The first-failure distribution uses one-based elapsed months. Inspect
  `outcome.stop_dates` and `outcome.termination` for the two calendar dates
  and affected activity. No subsequent financial values are filled in.

### Statistics and retained evidence

The version 1 linear percentile convention sorts n Decimal observations
and uses zero-based rank (n−1)p for p in [0,1]. Interpolate between adjacent
values by the fractional rank. Endpoints return the extrema. One observation
gives the same value at every percentile and no sample standard deviation.
Empty distributions have count zero and all estimates undefined. Compute
the arithmetic mean, median, 5/10/25/75/90/95 percentiles and sample
standard deviation (n−1 divisor) using the 60-digit financial context.
A sequence of cross-sectional percentiles need not match any single run.
Worst, best and nearest to the interpolated median refer to actual completed
windows. Ties select the earliest historical start. Overlapping windows
are descriptive scenarios, with no independence, forecasting, confidence
interval or probability interpretation.

Keep `Batch.to_json()` and its content ID privately with the selected
collection and `ReplayPlan.to_json()`. The batch retains full window
references, expense choices, realized path and financial execution IDs,
opening and last committed observations, stop details and cross-sectional
statistics. It releases individual monthly ledgers after extracting values.
Reopen the verified dependencies, verify the retained IDs and call
`batch_result.regenerate(plan, history, window)` to recover activity,
postings, inflation, sleeve changes and rebalances for a recorded execution.
This checks the regenerated summary. Use individual replay directly to
retain full audits. Report identities exclude elapsed runtime, memory,
machine location, timestamps of execution and mutable current selections.

### Rolling research profiles

Run `python -m examples.historical_outcomes storage/historical-data`.
This performs all five exhaustive monthly selections on the pinned
manifests listed above, reusing the same 290 windows for both balanced
plans. It prints both conditional terminal distributions and representative
starts. All use the January 2030 financial opening and unadjusted CPI-U.

- Saving uses the US example with $500 fixed nominal credits and $100,000
  initial value. Annual and drift use the $1M balanced spending example
  with and without December rebalancing. Both liquidate proportionally.
- Global uses $100,000, 60% US, 30% developed ex-US, 10% emerging,
  December rebalancing, and zero configured expenses. Aggregate uses
  the $100,000 US and AGG example. For all five, apply configured
  implementation charges on unknown-cost roles. The aggregate horizon
  is five years. The other four use 30 years.

### Measured outcomes

All requested starts were eligible and attempted. There were zero
unresolved executions. Dollar estimates below use completed horizons
only, rounded for display. The samples are different across profiles.

| Profile | Attempts | Complete | Shortfall | Nominal median | Real P05 | Real median | Real P95 | Seconds | JSON bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| saving | 832 | 832 | 0 | 3,313,506 | 682,973 | 1,298,722 | 2,334,580 | 77.32 | 1,801,781 |
| annual | 290 | 263 | 27 | 4,837,864 | 1,131,322 | 1,978,782 | 3,816,048 | 45.10 | 892,631 |
| drift | 290 | 263 | 27 | 5,012,468 | 1,167,889 | 1,988,385 | 3,454,959 | 44.30 | 892,796 |
| global | 64 | 64 | 0 | 1,335,153 | 556,157 | 632,347 | 820,058 | 7.40 | 349,722 |
| aggregate | 14 | 14 | 0 | 154,006 | 120,142 | 124,448 | 130,654 | 0.41 | 66,036 |

The annual and drift policies used identical paths and both stopped on
the same 27 starts. For annual, first shortfalls occurred in months
207–323, median 231. Median nominal deficit was $8,392.69 among those
27. For drift, months 198–293, median 217, with median deficit $6,684.23.
After 240 months, 273/290 annual and 270/290 drift paths remained free
of terminating shortfalls. After 360 months, both had 263/290. Differences
in first-deficit amounts also reflect differing price levels at termination.
These observations do not establish a preferred policy.

Representative starts refer to actual completed real net worth outcomes.

| Profile | Worst | Best | Nearest median | Batch SHA-256 |
| --- | --- | --- | --- | --- |
| saving | 1952-08 | 1932-06 | 1974-01 | `2446512a4b98af4625847d3cf49ea77a7216628a79b67f0ac6f15b78c0a6b406` |
| annual | 1973-12 | 1982-08 | 1991-06 | `93400ae07082a73dd62981d4dc569f3d87f8657855bd94ec5f7f2787d8f6313e` |
| drift | 1973-12 | 1982-08 | 1989-04 | `afe30bab57b515258eb83bd8317e538e084bf9e3234ecdb48d29292ca0cdc683` |
| global | 1993-11 | 1991-01 | 1994-07 | `d54e528944bb8801f81c036d32abd41643085faa3a762ce07237f03f76eb8963` |
| aggregate | 2020-09 | 2020-04 | 2019-11 | `d4d963d081568ffa30dd4d92ad2b9e151f0a93813d8de81956758c4081d94dbd` |

Verification of all required stores for the five profiles took 52.12 s.
The sequential batches took 174.54 s combined, excluding JSON writing,
separate regeneration and independent checks. Peak process working set
including verified inputs was 426.26 MiB. The reports total 4,002,966
bytes. These are local Windows measurements. An initial memory-counter
call failed before financial execution. Measurements use a complete rerun.

A separate integer-unit reference read normalized files directly. It
independently enumerated starts, applied returns, fees, proportional
allocations, scheduled trades, cash flows and CPI, and rebuilt all
525,427 committed months. It matched each final committed nominal and
real balance, first shortfall month and amount, boundary sample size,
shortfall-free count and selected representative. Independent inclusive
quantiles, means and sample standard deviations matched all real
boundary summaries and conditional terminal statistics to within
10⁻³⁸ dollars. A separate ledger pass checked all 299,520 monthly nominal
and real saving balances individually. The other profiles were checked
against each boundary's distribution and individual final and stop
evidence. The examples also regenerated each representative execution.

Historical replay does not calibrate a stochastic model. Later calibration
requires explicit sample and transformation decisions, particularly for
overlapping windows, CPI gaps, proxy fees, vintage changes and unequal
history lengths. Recheck the relevant input, retention and output
permissions before using or distributing model parameters.
