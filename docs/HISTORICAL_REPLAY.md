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
