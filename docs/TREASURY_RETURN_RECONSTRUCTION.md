# Historical Treasury return reconstruction

MoneyLab constructs hypothetical nominal USD Treasury returns from dated
Federal Reserve Board fits. These gross monthly returns include price
movement and contractual receipts. They exclude fees, taxes and trading
costs. The acquired file is a revised retrospective staff research
publication. Historical publication-time availability, live tradability
and representativeness of particular funds remain open research questions.
[Fixed-income pricing](FIXED_INCOME_PRICING.md)

## Exact input and offline workflow

The initial release uses Board source release
`8aea9a5701a64c3b294c0e92e97de48470969a58c60ccf41cb1f0c415b83f284`,
scoped publication artifact
`4498f0f0ac40f659e4c5d2b5d115c4429d73670f60358decb4bca08ed2f84f54`
and raw CSV SHA-256
`3fb24643e017502a50c6c2206e340fbef29a39bc64ec904a2c667efc46b06be8`.
The release includes curves from June 14, 1961 through December 4, 2026.
The reconstruction loads the six fitted parameter series and the
30 fitted zero-yield support series once. Exact input series and the
artifact remain in the same local content-addressed store as the
reconstruction. Keep the whole store together when moving it to another
machine. Missing exact inputs cause an explicit failure.

```text
python -m moneylab.historical.reconstruct_treasuries --root storage/historical-data/m04d1b2b1 --source-release 8aea9a5701a64c3b294c0e92e97de48470969a58c60ccf41cb1f0c415b83f284 --report storage/historical-data/m04d1b2b1/treasury-reconstruction-report.json
```

The command takes optional first and last reference months, an as-of
date, a smaller or larger freshness limit, and repeatable strategy IDs.
Selecting a portfolio on the command line also selects its underlying
par strategies. Python callers can supply immutable custom strategy
definitions in a `ReconstructionPlan`. In both cases the exact source
release is explicit. The shared store keeps dependency resolution offline.
The coverage report is an execution output and can be written to a
separate path.

Current use requires permitted Board evidence for internal research and
normalized retention, including each native series and artifact. The
release also inherits the input release policy. The comparison separately
assesses the benchmark for internal research. Public computation, wider
distribution and calibrated products still require review of all inputs
and intended outputs. [Source-use register](HISTORICAL_SOURCE_USE.md)

## Common monthly calendar

Select the latest usable dated source curve on or before each calendar
month-end, with seven calendar days of freshness by default. First choose
the shared date from the source. Then check each strategy's eligibility
on those same curves. A holding that requires an unsupported tenor cannot
move to another date. The calendar records each cutoff, date, lag, exact
evidence and artifact IDs, or a reason such as no candidate observation,
staleness or unusable fitted parameters.

A return labelled month M opens on the preceding month-end boundary and
closes on M's boundary. Adjacent usable returns share that exact boundary.
If a boundary is unusable, both affected returns are unavailable.
Opening and closing must be distinct, chronologically ordered observation
dates. The bond clock uses actual selected dates. A month must have closed
before the research as-of date. By default the as-of date is the source
release creation date. If the final observed month has already closed but
its last source date falls outside the freshness window, the default
horizon ends in the preceding month. Explicitly requested return windows
must also end within that closed source horizon.

## Contracts and returns

The zero-coupon and coupon-paying strategies each target
1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 20, 25 and 30 years. Each month starts
a new hypothetical USD 100 face bond on the actual date. Its maturity
uses the existing anchored contract calendar, including leap years.
Zero-coupon bonds pay principal. Coupon strategies use the opening par
coupon and regular semiannual payments. The opening par check uses an
absolute `1e-12` USD tolerance at this face value. Negative theoretical
coupons result in unavailable par returns.

The original coupon, maturity and scheduled payments remain in effect
through the holding period. The closing price discounts each outstanding
payment at its actual remaining time on the original Actual/Actual
coupon-period calendar. The target maturity must have support on opening.
Each outstanding payment must have support at closing. The labeled
short-end fit can discount eligible bond payments below one year where
the source has a one-year fitted point. That convention supplies no
observed Treasury bill quote.

Opening and closing valuations use ex-payment dirty prices. Include
receipts after opening through and including closing, where cash earns
zero interest. Close value equals closing dirty price plus received
coupon and principal. Divide close value by positive opening dirty price
and subtract one. Each monthly record has a canonical calendar period.
The shared calendar supplies actual valuation dates separately.

Unavailable periods remain explicit. Diagnostics distinguish opening
tenor, bond construction, unsupported closing cash flows, numerical
valuation, missing boundaries and unavailable constituents. The record
includes maturity, coupon, prices, cash, remaining years, opening and
closing zero yields at their respective principal terms, opening
Fisher–Weil duration and analytical parallel convexity, and short-end
usage. Duration is separate from target maturity.

## Fixed-composition portfolios

| Portfolio series suffix | Par component maturities in years | Opening market-value weight |
| --- | --- | --- |
| `short` | 1, 2, 3 | 1/3 |
| `intermediate` | 3, 4, 5, 6, 7, 8, 9, 10 | 1/8 |
| `extended-intermediate` | 3, 4, 5, 6, 7 | 1/5 |
| `long` | 10, 15, 20, 25, 30 | 1/5 |

Each opening dollar is allocated equally across the fixed list. This is
market-value allocation even though opening par prices are nearly
identical. Monthly portfolio return is the sum of component returns
divided by the exact integer component count. An individual contribution
is its canonical return divided by the same count. Marketing labels for
commercial long-bond indices do not define this portfolio's ten-year
boundary exposure. One missing component makes the whole period
unavailable, and its exact strategy ID remains in the diagnostic. Every
new period resets the weights with no external cash contribution or
investment gain attributed to the reset.

## Numerical and lineage contracts

Bond pricing uses the accepted binary64 implementation. The shortest
round-trip decimal representation of its fractional return is rounded
half to even to 18 decimal places with a private Decimal context.
Portfolios average the canonical input returns with a 60-digit context
and round once. This precision retains meaningful numerical results
without assigning empirical accuracy to all 18 places. Nonfinite
returns, values below −100%, and values outside the canonical historical
range are rejected. Numerical comparisons of prices and rates should
use tolerances appropriate to the inputs. Identical results under the
same execution environment yield identical analytical evidence.

| Role | Methodology revision |
| --- | --- |
| Board convention | `federal-reserve-gurkaynak-sack-wright-nominal-curve` v1 |
| Curve assembly | `fed-nominal-curve-assembly` v1 |
| Fitted curve evaluation | `fitted-nominal-curve-evaluation` v1 |
| Fixed-rate bond valuation | `fixed-rate-discounted-cash-flows` v1 |
| Calendar | `common-board-month-end-calendar` v1 |
| Zero-coupon strategy | `rolling-treasury-zero-coupon` v1 |
| Par-coupon strategy | `rolling-treasury-par-coupon` v1 |
| Portfolio strategy | `rolling-treasury-equal-market-value` v1 |
| Return rounding | `treasury-fraction-half-even-18-places` v1 |
| Reconstruction | `board-treasury-monthly-reconstruction` v1 |

The `reconstructed-treasury-monthly` collection is one immutable
dataset release covering its selected strategies. Individual normalized
series depend on exact fitted series. Portfolios depend on the exact
normalized par constituents, with inherited source and artifact
restrictions. The evidence record retains shared boundaries instead of
repeating the source observations. Exact release, artifact, date and
series references allow the original observations to be recovered.
The evidence hash identifies the complete analytical reconstruction and
is the release revision version. The release creation timestamp records
the first successful publication of that analytical result. A repeat
with identical evidence returns the existing release. Structural failures
can leave unreferenced immutable records from staging, while only a
complete release is published.

Consult `HistoricalStore.load_release` for canonical observations, or
`load_reconstruction` for the same release with its separate evidence.
The normalized series use total return, fractions, nominal USD,
monthly calendar periods, gross cost basis, included distributions,
and reconstructed quality. The analytical evidence is a focused
content-addressed record within the same store.

## Empirical validation and coverage

| Local record | Exact identity |
| --- | --- |
| Dataset release | `a53c136ea77cbb5242b887286652970790342c9b01645c0b104a370a34260013` |
| Evidence and release revision version | `d9a5950b0a317c2b5bd1f58b5d532af30ea3c9fd6e3109de5348b467639c9d2d` |
| Shared valuation calendar | `76b4c7a1f5335cd5497ab7602d790cfb07e99cf33a6ef77fd0cdec527b5415d1` |

All 786 boundaries were usable. The first was June 30, 1961 and the
last was November 30, 2026. The maximum lag was four calendar days.
Each of the 32 strategies attempted 785 returns from July 1961 through
November 2026. The 28 individual strategies attempted 21,980 observations
and the four portfolios attempted 3,140. In total, 22,069 were usable
and 3,051 were explicitly unavailable. The missing observations in
this release precede sufficient opening maturity support, either for
the individual contract or for a required portfolio constituent.
Each series has one contiguous usable segment from its verified first
usable month through November 2026. December 2026 is outside the horizon.

| Strategy targets or portfolio | First usable month | Usable months | Missing months |
| --- | --- | ---: | ---: |
| Both families for 1–7 years | 1961-07 | 785 | 0 |
| Both families for 8, 9 and 10 years | 1971-09 | 663 | 122 |
| Both families for 15 years | 1971-12 | 660 | 125 |
| Both families for 20 years | 1981-08 | 544 | 241 |
| Both families for 25 and 30 years | 1985-12 | 492 | 293 |
| Short and extended intermediate | 1961-07 | 785 | 0 |
| Intermediate | 1971-09 | 663 | 122 |
| Long | 1985-12 | 492 | 293 |

Series IDs are `treasury-zero-{years}y`, `treasury-par-{years}y` and
`treasury-portfolio-{suffix}` for the exact targets and suffixes above.
All use definition revision `1`. The local
`treasury-reconstruction-report.json` enumerates all 32 normalized content
IDs, missing reasons and complete usable segments. The initial publication
took about 108 seconds on the local Windows workstation, including source
loading and immutable writing. The 32 normalized series occupy 8,118,011
bytes and the shared evidence 11,314,635 bytes. The process holds the
verified 36 input histories, selected curves and output evidence in
memory. The release shares the original artifact and series files.
A full repeat with dependency verification took about 149 seconds and
reused the exact release, calendar and all 32 series.

### Independent pricing and portfolio checks

Tests use closed-form unchanged flat zero-coupon growth at the actual
elapsed fraction, independent changing-rate discount factors, a nonflat
coupon example with cash reconciliation, and independent allocation and
wealth accounting. A synthetic short portfolio of +0.25%, −0.40%, and
−1.10% returns −0.4166666667% at market weights of exactly one third.
The following actual monthly results reproduce the comparable pricing
examples. The longer example with a coupon paid during the holding period
in the pricing guide has a different window from a monthly roll.

| Monthly strategy | Opening → closing curve | Remaining years | Opening → closing dirty price, USD | Return |
| --- | --- | ---: | --- | ---: |
| Five-year zero, rising rates | 2022-08-31 → 2022-09-30 | 4.917127 | 84.726228 → 81.908038 | −3.326230% |
| Five-year par, falling rates | 2023-10-31 → 2023-11-30 | 4.917582 | 100.000000 → 102.544425 | +2.544425% |
| Five-year par, nonparallel change | 2024-11-29 → 2024-12-31 | 4.911602 | 100.000000 → 98.984436 | −1.015564% |
| Seasoned one-year par | 2023-10-31 → 2023-11-30 | 0.917582 | 100.000000 → 100.616531 | +0.616531% |

### Annual benchmark and portfolio behavior

The comparator uses the retained Damodaran annual release
`c224406ab7f4489ce7ecfdfacb1be26d0e7035b6ef87e26dec857e01f94c81cc`
and `damodaran-treasury-10y-total-return` series
`078a20c489baab28bf399e618fa501cb02cd9ff6c8bec9442f8b69510e438d56`.
Its annual investment definition includes coupon and price change on a
constant-maturity ten-year bond. The author's worked 2022 example uses
year-start par construction, annual coupons, one quoted yield at each
endpoint and a ten-year pricing term at year end. MoneyLab rolls every
month, discounts the remaining coupon schedule individually using the
Board fit, and values actual trading observations. Even when conceptually
similar, sample dates, roll-down, curve and security inputs, quotation
precision and cash treatment can differ.
[Damodaran annual data methodology](https://pages.stern.nyu.edu/adamodar/New_Home_Page/datafile/histretSPX.html)
· [Damodaran worked example](https://pages.stern.nyu.edu/~adamodar/pdfiles/blog/DataUpdate3for2023.pdf#page=4)

```text
python -m moneylab.historical.treasury_research --root storage/historical-data/m04d1b2b1 --release a53c136ea77cbb5242b887286652970790342c9b01645c0b104a370a34260013 --benchmark-root storage/historical-data/m04d1b2a --benchmark-release c224406ab7f4489ce7ecfdfacb1be26d0e7035b6ef87e26dec857e01f94c81cc --report storage/historical-data/m04d1b2b1/treasury-comparison-report.json
```

Compound all 12 synchronized monthly observations to obtain each annual
MoneyLab result. This gives 54 overlapping calendar years, 1972–2025.
Arithmetic means, geometric means and sample standard deviations use
those same annual observations. Pearson correlation is 0.9851.
Differences are MoneyLab minus the published benchmark. Mean signed
difference is +0.867 percentage points, mean absolute difference is
1.444 points and root mean squared difference is 1.882 points.

| Annual return statistic | Reconstructed ten-year par | Damodaran ten-year |
| --- | ---: | ---: |
| Arithmetic mean | 7.206% | 6.339% |
| Geometric mean | 6.782% | 5.898% |
| Sample volatility | 9.722% | 9.790% |

The largest absolute differences occur in 2009 (+5.21 percentage
points), 1981 (−4.11), 1987 (+3.93), 1982 (+3.74) and 1991 (+3.61).
To investigate, a separate sensitivity check holds one Board-curve
ten-year par bond from one calendar year-end observation to the next.
In 2009 that single holding returned −5.52%, versus −5.90% for the
monthly roll. The change in roll frequency accounts for only about
0.39 percentage points and moves the Board result farther from the
benchmark when removed. Differences in curve inputs and pricing
conventions remain plausible contributors. In 1982 the same sensitivity
reduced the Board result from +36.55% to +33.03%, accounting for
approximately 3.53 of the 3.74 percentage point benchmark difference
under that controlled change. Neither sensitivity changes the
published reconstructed series.

The four portfolios share 492 consecutive usable months, December 1985
through November 2026. The geometric mean grows monthly returns for 12
periods per year. Annualized volatility is monthly sample standard
deviation multiplied by √12. Drawdown compares month-end wealth with
the highest previous wealth in the same contiguous segment. Opening
duration is the average of the monthly market-value-weighted
Fisher–Weil measures. These are sample statistics for research.

| Portfolio | Annualized geometric | Annualized volatility | Worst month | Best month | Maximum drawdown | Mean opening duration, years |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Short | 4.26% | 1.91% | −1.37% | +2.17% | −5.25% | 1.93 |
| Extended intermediate | 5.35% | 4.43% | −3.57% | +4.78% | −13.60% | 4.52 |
| Intermediate | 5.67% | 5.38% | −4.82% | +6.48% | −16.98% | 5.62 |
| Long | 6.52% | 10.72% | −11.02% | +13.92% | −40.05% | 12.35 |

| Pearson monthly correlation | Short | Extended intermediate | Intermediate | Long |
| --- | ---: | ---: | ---: | ---: |
| Short | 1 | 0.9178 | 0.8701 | 0.6907 |
| Extended intermediate | 0.9178 | 1 | 0.9909 | 0.8742 |
| Intermediate | 0.8701 | 0.9909 | 1 | 0.9247 |
| Long | 0.6907 | 0.8742 | 0.9247 | 1 |

| Reference month | Short | Extended intermediate | Intermediate | Long |
| --- | ---: | ---: | ---: | ---: |
| 1981-09, elevated yields | +1.26% | +0.25% | −0.05% | Unavailable |
| 1981-11, declining yields | +5.04% | +8.25% | +9.34% | Unavailable |
| 2020-03, falling rates toward zero | +1.24% | +2.37% | +2.78% | +5.38% |
| 2022-09, sharp rate increase | −1.21% | −3.05% | −3.79% | −7.22% |
| 2023-11, declining yields | +1.04% | +2.52% | +3.16% | +6.67% |
| 2024-12, short rates down and longer rates up | +0.20% | −0.99% | −1.52% | −4.52% |

The longer portfolio had substantially higher average duration and
larger losses in September 2022 and December 2024. In September 2022 the
30-year hypothetical zero lost 11.69%, compared with 8.28% for the
30-year par strategy. The short and long portfolios diverged in December
2024 when one- and five-year continuous zero yields moved by −11.52 and
+32.41 basis points, respectively. This behavior is consistent with
the repriced cash-flow exposures.

### Methodology impact

Source interpretation remains the reviewed Board fit. The milestone
adds monthly return construction and synthetic portfolio accounting
using the existing bond prices and risk formulas. Canonical source
records and acquired releases retain their identities. Published-value
and independent pricing checks establish numerical consistency.
The annual comparison measures empirical reasonableness across the
observed overlap. Actual ETF comparisons below cover a shorter sample.
They do not establish equivalence to commercial indices.

## Handoff

M04D1B2B3 uses distinct Treasury bill quotations with separate
cash-accrual and held-to-maturity methodologies. French published
risk-free returns, cash-account interest and actual money-market
returns are separate evidence. [Treasury bill reconstruction](TREASURY_BILL_RECONSTRUCTION.md)

M04D1B2C [compares all four grids with VGSH, VGIT and VGLT](OBSERVED_FUND_HISTORIES.md#offline-comparisons)
over 81 months. The comparison checks constituent durations and curve
lags while keeping distinct holdings, weighting, costs and sampling
conventions. The [monthly research collections](HISTORICAL_RESEARCH_COLLECTIONS.md)
retain the exact reconstruction and source releases, valuation
conventions, unsupported periods and contiguous segments.
