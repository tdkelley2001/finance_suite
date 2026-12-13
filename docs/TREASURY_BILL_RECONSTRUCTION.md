# Treasury bill and cash return reconstruction

MoneyLab reconstructs three nominal USD quotation-linked cash accrual
benchmarks and three rolling held-to-maturity bill strategies. These are
hypothetical gross investment returns. Carrying values follow the
contractual book-value calculation. Treasury quotations are market
references, and actual security transactions, fund values and executable
purchase terms require separate evidence.

## Source and acquisition

The U.S. Treasury Office of Debt Management publishes daily secondary
market quotations for recently auctioned bills. The New York Fed obtains
reference quotations around 3:30 p.m. Eastern on business days. Bank
discount measures the discount from face value on a 360-day basis.
Coupon-equivalent yield uses purchase price on the publisher's 365- or
366-day convention. MoneyLab keeps the two quote types distinct and
normalizes each quoted percent by dividing by 100. The nominal Treasury
tranche identifies a type of bill. Its quote does not establish that
an individual security has precisely 28, 91 or 182 days remaining.
[Treasury quotation definitions](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_bill_rates)

The unified refresh reads the official 2002–2024 archive and the annual
CSV endpoints from 2025 onward. It checks the native inventory, decimal
syntax, partition date bounds, duplicate dates, calendar coverage and
target-series density. It preserves the complete inventory of each CSV
and its original bytes. Blank and missing tokens stay missing. The
adapter adds no weekend or holiday observations. An unsuccessful
refresh leaves the earlier accepted release available.
[Treasury CSV archive](https://home.treasury.gov/interest-rates-data-csv-archive/)

The Treasury catalog marks the publication public and provides a CC0
1.0 license. MoneyLab's reviewed policy authorizes direct acquisition,
local raw and normalized retention, and personal research. Attribute
the U.S. Treasury and the New York Fed's quotation role. Public or
commercial use of a particular analysis requires review of its exact
inputs and outputs, particularly when it includes the French benchmark.
[Government source catalog](https://catalog.data.gov/dataset/daily-treasury-bill-rates-data)
· [MoneyLab source-use register](HISTORICAL_SOURCE_USE.md)

```text
python -m moneylab.historical refresh --source treasury-bills --root storage/historical-data/m04d1b2b3
python -m moneylab.historical current --source treasury-bills --root storage/historical-data/m04d1b2b3
```

## Pricing and monthly accounting

A contract identifies currency, face value $F$, fractional bank-discount
quote $d$, purchase date and maturity date. The original term $n$
is the positive difference in calendar days. Purchase price is
$P=F(1-dn/360)$. Maturity return is $F/P-1$. The daily effective
return is $(F/P)^{1/n}-1$ and the annual effective return is
$(F/P)^{365/n}-1$, with 365 fixed for annualization. For USD 100 face,
a 4.25% quote and 28 days give USD 99.6694444444, a 0.33165185%
contractual return, a 0.01182581% equivalent daily return and a
4.41066650% annual effective rate.

The engine uses the accepted binary64 representation with
`log1p(-d*n/360)` and `expm1` for stable effective returns. The
reported fractional monthly return uses the shortest round-trip decimal
representation of the binary64 result rounded half to even to 18
decimal places in a private Decimal context. This is a numerical
representation, with no claim of 18-place empirical accuracy. Reject
nonfinite inputs and results, invalid terms, nonpositive prices, and
returns outside the canonical historical range. A negative discount
rate implies a price above face and a negative contractual return.

### Quotation-linked accrual

For each calendar day $D$, the last eligible quote on or before $D$
governs the modeled interval from $D$ to $D+1$. A quote dated $D$
first affects that forward interval, using the publisher's observation
date at daily granularity. The model assumes no intraday execution.
Use the actual days in the month, including holidays and leap days.
The quote-age limit defaults to seven calendar days. Nonpublication
days may use a fresh preceding quote, without adding a source
observation. Compound the daily growth factors by summing their logs
and applying `expm1`. A month with a missing or stale accrual interval
has an unavailable return. A later complete month can be usable.

### Held-to-maturity rolls

Invest the available cash on the first eligible observed quote date
and subsequently on the next eligible observed quote after each
maturity. Fractional face value exhausts the available cash. After
$k$ days, carrying value is $P(F/P)^{k/n}$ for elapsed days from zero to maturity.
It starts at invested capital and reaches exactly face value. Later
quotes have no effect on an outstanding purchase. The target terms
are exactly 28, 91 and 182 calendar days and mature on those modeled
dates, including weekends and holidays.

On a date with a maturity, settle at face value before any new purchase.
The default reinvestment policy allows same-date reinvestment when a
valid quote exists. The alternate policy starts looking on the next
date. Only a published, usable observation can purchase a new bill.
Cash remains constant at zero interest while waiting. Settlement and
purchase preserve total wealth at the transition and create no
separate maturity gain posting.

Apply those events before recording first-of-month boundary states.
Value each outstanding bill at contractual carrying value and add
the cash balance. Report end wealth divided by opening wealth minus
one. Replacing a bill on a boundary does not change the preceding
interval's return. State runs from the earliest eligible purchase
even when the requested output starts later. A partially initialized
month is unavailable. Ordinary short funding delays remain modeled
cash intervals. A gap beyond the configured freshness limit excludes
affected months from both strategy families. The held strategy
retains its contractual path through the gap, waits in zero-interest
cash when due, and resumes with the next observed quote. Treat the
unavailable periods as breaks in research return coverage.

## Strategy and release contracts

The six default IDs follow `treasury-bill-accrual-{4|13|26}w` and
`treasury-bill-held-{4|13|26}w`. Each uses revision `1`, the
corresponding annual bank-discount series, nominal USD and gross
monthly return reporting. The month is the complete calendar interval
from its first-day boundary to the next. The as-of date defaults to
the UTC date of the exact source release creation timestamp. A report ends by that date
and within the local source horizon, allowing the configured quote age
for trailing calendar days of a closed month.

| Identity | Revision |
| --- | --- |
| Original quote interpretation | `us-treasury-secondary-market-bill-quotations` v1 |
| Bank-discount pricing | `treasury-bill-bank-discount-actual-360` v1 |
| Daily cash accrual | `treasury-bill-quotation-linked-daily-accrual` v1 |
| Carrying valuation | `treasury-bill-effective-interest-carrying-value` v1 |
| Held-to-maturity roll | `treasury-bill-held-to-maturity-roll` v1 |
| Settlement and reinvestment | `treasury-bill-settle-then-reinvest` v1 |
| Monthly calendar and return | `treasury-bill-calendar-month-book-value` v1 |
| Return precision | `treasury-fraction-half-even-18-places` v1 |

The output collection `reconstructed-treasury-bill-monthly` uses one
immutable release and the same local content-addressed store as its
exact quotation dependencies. Normalized monthly observations carry
reconstructed quality, exact native-series and artifact restrictions,
and explicit missing values. The evidence record retains intervals
with their original quote date or gap reason, calendar-month growth,
and the exact underlying quotation references. For held rolls it also
retains original terms, spent capital, purchase artifact IDs, maturity
proceeds, idle days, and opening and closing state. Boundary holdings
refer to the exact date of the corresponding purchase. A revised
source is replayed from inception. The evidence hash is the analytical
release revision. Identical runs reuse the first publication; staging
failures cannot replace an earlier valid release.

```text
python -m moneylab.historical.reconstruct_bills --root storage/historical-data/m04d1b2b3 --source-release cfa2c8a924751518c077afb43c73e219e1216a5f7d35689fcb096f59236e16fe --benchmark-root storage/historical-data/m04d1b2a --benchmark-release 9eaede8670602c95ad05f0d4eeacb8151ef7445528a7b2bfad3c6b0bb5c1eb65 --report storage/historical-data/m04d1b2b3/bill-reconstruction-report.json
```

Use repeatable `--strategy`, `--first-month`, `--last-month`,
`--as-of`, `--max-lag-days` and `--reinvestment` options to change
the research run. The benchmark options are optional and select exact
local evidence. Preserve both stores for offline reproduction when
using the comparison.

## Actual quotation and return coverage

The Treasury files were acquired on December 11, 2026 at
`23:30:39.816147Z`. The exact quote release is
`cfa2c8a924751518c077afb43c73e219e1216a5f7d35689fcb096f59236e16fe`.
The local acquisition report
`160b59b7f57af6a2b46079b15f1028758bf5d1ab9074a9e30f33b55d81cd77b0`
records all 14 normalized series IDs, quote conventions, source percent
and normalized fraction units, and permissions. The CSVs declare no
source vintage. The original bytes and scoped captures are distinct.
The three source CSVs occupy 343,611 bytes, and the 14 normalized
quotation histories occupy 22,184,741 bytes.

| Source CSV | Scoped artifact content ID | Original SHA-256 |
| --- | --- | --- |
| 2002–2024 archive | `2b8e42ba7ca9635346a869be8eeef945a3bd12fbf41b4f5d7402bbf6359b818b` | `331479ee87a56034528659b705f6dcc05ee8280f369ddb74562f0fe782ba6253` |
| 2025 annual | `230eb33cf8b3ba6f9d932b6fd32eda6b06b59196325b2906e317b27fa8d8c766` | `aa024dfde7700a971b287d7cc8284fd8c34f4dd6c66cb009cf39f501be33b562` |
| 2026 annual | `424f19ad3ad1de93c0325da9dd5353fbcdc492133caba1bc1656a8447fd03060` | `657857f55eba4b542ee2b80e81070b8f8d4d1bbda718f8a36a67b5704a12130c` |

Each row below covers two original daily columns, `{N} WEEKS BANK
DISCOUNT` and `{N} WEEKS COUPON EQUIVALENT`. Their row counts match
within each tranche. The last usable value and the last observation
in each series are December 11, 2026.

| Weeks | First source row | First usable | Usable per column | Explicit missing per column |
| ---: | --- | --- | ---: | ---: |
| 4 | 2002-01-02 | 2002-01-02 | 6,239 | 2 |
| 6 | 2025-01-02 | 2025-02-18 | 455 | 31 |
| 8 | 2002-01-02 | 2018-10-16 | 2,038 | 4,203 |
| 13 | 2002-01-02 | 2002-01-02 | 6,240 | 1 |
| 17 | 2002-01-02 | 2022-10-19 | 1,036 | 5,205 |
| 26 | 2002-01-02 | 2002-01-02 | 6,240 | 1 |
| 52 | 2002-01-02 | 2002-01-30 | 4,639 | 1,602 |

All three input tenors have blank quotations on October 11, 2010.
Four-week quotes also have a blank on December 21, 2009. The retained
52-week archive has a long gap between its February 5, 2002 and
June 3, 2008 observations. Original missing cells remain visible even
where bounded prior-quote accrual provides a complete modeled month.

The reconstructed release is
`65d5574fc3a352ef0f614eb1b92d550dc57112374767d89ae1807caad67e4974`
with evidence
`fb4c0fe89f790977789e8a4acfa859657b298bf041ac4af451289a89856ea778`.
Every strategy attempted January 2002 through November 2026. Each
has a single usable contiguous segment from February 2002 to November
2026 (298 months). January is unavailable because the native quote
and initial purchase begin January 2. December 2026 is incomplete.
The 1,794 attempted returns include 1,788 usable and six unavailable.

| Normalized strategy ID | Content ID |
| --- | --- |
| `treasury-bill-accrual-4w` | `6e2d5733d3301c6ba92ac215bf7ef58431a806e354e5d458f4256dc7a8a53e0b` |
| `treasury-bill-accrual-13w` | `9e8f92471446d123ff666fc63e31a3b20f6271a77cb139c84811b3a0af0146c6` |
| `treasury-bill-accrual-26w` | `c0c300e184ff435e5ee0e9b8f06c426cb86392e4d56c6345b737c4fc9a5f0433` |
| `treasury-bill-held-4w` | `ea9565e21b7ef35776a46977c620d925db4f13a0ca0691b304f57dd0d32caa27` |
| `treasury-bill-held-13w` | `34a5e00746ebcf40e11da68179c8a9839bf9aeff099b51902474ad7939294c78` |
| `treasury-bill-held-26w` | `63b8645798b4001bc096aefbd0b8eae490b40bf0ca26cd8078054d3e064bea26` |

| Held term | First purchase | Purchases | Maturities | Delayed reinvestments | Cash days | Longest delay, days | Months with maturities | Months with carry-in |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 28 days | 2002-01-02 | 325 | 324 | 14 | 20 | 3 | 299 | 289 |
| 91 days | 2002-01-02 | 100 | 99 | 13 | 19 | 3 | 99 | 293 |
| 182 days | 2002-01-02 | 50 | 49 | 13 | 19 | 3 | 49 | 295 |

Each delayed roll was one or three calendar days. No cash delay was
pending at the final boundary, and the retained source has no
freshness breach after the partial first month under the default limit.
Inception-to-boundary counts include purchases and settlements on
the final date if applicable. Months with maturities count events
within each reference month.

The first offline publication took 3.86 seconds on the local Windows
workstation before the comparison. The normalized return series occupy
469,282 bytes and the evidence occupies 4,255,797 bytes. The repeat took
7.12 seconds, including reloading the exact existing release, and
produced identical analytical and benchmark results. The engine holds
the selected daily quote histories and the compressed evidence in memory.

## French RF comparison

The exact French US release is
`9eaede8670602c95ad05f0d4eeacb8151ef7445528a7b2bfad3c6b0bb5c1eb65`,
series `french-us-risk-free-return` content ID
`f7cdda52113f0c8539a3214df5172e8df86fac71ba398491aba907c262551858`.
The monthly nominal USD one-month Treasury bill holding-period
benchmark has source vintage October 2026. French identifies Ibbotson
Associates through May 2024 and the ICE BofA US 1-Month Treasury Bill
Index from June 2024. Exact input use is assessed under the retained
personal research policy. [French benchmark description](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library/f-f_factors.html)
· [Published investment histories](INVESTMENT_HISTORIES.md)

All six strategies have the same 297 compatible complete months of
overlap, February 2002 through October 2026. There are 268
Ibbotson-era and 29 ICE BofA-era months. Pairwise maximum availability
coincides with the common sample. Annualized growth is the 12th
power of the geometric monthly growth factor, and annualized
volatility is sample monthly standard deviation times √12.
Differences are monthly MoneyLab minus French RF, in basis points.

| Strategy | Mean month, bp | Geometric annual | Annualized volatility | Pearson r | Mean signed, bp | Mean absolute, bp | RMSE, bp |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| French RF | 14.05 | 1.698% | 0.527% | | | | |
| 4-week accrual | 14.18 | 1.714% | 0.529% | 0.9932 | +0.13 | 1.06 | 1.78 |
| 13-week accrual | 14.72 | 1.779% | 0.532% | 0.9907 | +0.67 | 1.38 | 2.20 |
| 26-week accrual | 15.48 | 1.873% | 0.529% | 0.9844 | +1.43 | 2.05 | 3.05 |
| 4-week held | 14.18 | 1.713% | 0.528% | 0.9960 | +0.13 | 0.86 | 1.36 |
| 13-week held | 14.41 | 1.742% | 0.525% | 0.9929 | +0.36 | 1.15 | 1.85 |
| 26-week held | 15.44 | 1.867% | 0.526% | 0.9807 | +1.39 | 1.97 | 3.29 |

The 4-week held strategy has the lowest mean absolute difference.
Its largest was −8.11 bp in April 2008. For 4-week accrual the
largest was +10.54 bp in May 2023. The 26-week accrual benchmark
differed by +15.74 bp in July 2022, and 26-week held by +14.85 bp in
December 2008. The 4-week held absolute difference averaged 0.79 bp
in the Ibbotson-era sample and 1.55 bp in the shorter ICE BofA-era
sample. Timing, actual security selection, quotation method and
valuation conventions can all explain differences. The report
records the five largest discrepancies per strategy.

| Reference month and rate environment | Accrual 4w / 13w / 26w, bp | Held 4w / 13w / 26w, bp |
| --- | ---: | ---: |
| 2006-07, elevated rates | 41.23 / 42.88 / 44.20 | 40.84 / 42.29 / 44.06 |
| 2008-10, rapid easing | 1.93 / 5.53 / 10.14 | 4.44 / 7.42 / 17.93 |
| 2015-01, near zero | 0.16 / 0.23 / 0.72 | 0.11 / 0.09 / 0.86 |
| 2020-04, near zero after easing | 0.97 / 1.20 / 1.44 | 0.75 / −0.42 / 13.14 |
| 2022-09, rapid tightening | 21.03 / 25.86 / 30.24 | 19.26 / 17.32 / 19.89 |
| 2023-07, high, relatively flat short end | 44.94 / 45.59 / 46.06 | 44.26 / 44.74 / 45.30 |
| 2024-09, easing with shorter quotes above longer quotes | 40.79 / 39.74 / 37.41 | 43.22 / 41.92 / 43.58 |

The held 13-week strategy bought a bill on March 26, 2020 with a
−0.05% bank-discount quote, producing the April carrying loss despite
positive April daily quotes. In September 2022, observed 26-week
quotes rose from 3.27% to 3.82%. The accrual benchmark responded during
the month while held terms stayed fixed. In September 2024,
the four-week quote fell from 5.16% to 4.74% and the 26-week from
4.65% to 4.23%. Contractual accrual remained higher for the longer
held exposure. Those differences reflect reset timing and contractual
income, independent of price changes a market-valued fund may show.

## Methodology impact and handoff

Source extraction is checked against the official CSV inventory and
exact normalized releases. Independent tests cover discount pricing,
day-count conversion, flat and changing rates, overnight accrual,
negative contract returns, settlement and reinvestment, monthly cash
state and wealth reconciliation. The benchmark checks empirical
reasonableness for one related published return stream. M04D1B2C
[compares BIL and SGOV with all six strategies and French RF](OBSERVED_FUND_HISTORIES.md#offline-comparisons)
on 84 and 72 common months respectively.
The added bill methods leave the accepted financial, fixed-income and
Treasury coupon-bond numerical conventions intact.

Future historical research collections should preserve the distinction
between reference quotations, hypothetical accrual, contractual held
returns, published French RF and actual cash fund performance. Preserve
each exact local release and missing-period segment when assembling
research inputs. A held contract's carrying value omits interim
mark-to-market changes reflected in an ETF's NAV.
