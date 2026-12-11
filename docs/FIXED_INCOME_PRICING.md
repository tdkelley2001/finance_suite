# Fixed-income pricing and historical nominal curves

`moneylab.fixed_income.curves` evaluates immutable dated nominal curves.
`moneylab.fixed_income.bonds` values fixed-rate contracts and individual
holding periods. `moneylab.historical.curve_history` assembles curves
from exact local releases and selects eligible valuation dates. The
pricing and offline loading interfaces use the standard library and
require no source credentials or application services.

## Federal Reserve publication

The collection `fed-nominal-yield-curve` downloads the Board's nominal
Gürkaynak–Sack–Wright staff research CSV directly. The Board generally
posts updates weekly, typically Tuesday through the prior Friday's
observations. Staff can revise historical values and methods. The source
fits nominal off-the-run coupon securities. It excludes bills, floating
rate notes and the most liquid issues. The paper also describes exclusions
of coupon securities with less than three months remaining and some other
issues. Historically the underlying quotes came from CRSP through
November 1987 and subsequently from a New York Fed database. The acquired
CSV contains the staff estimates and parameters.
[Board data and FAQ](https://www.federalreserve.gov/data/nominal-yield-curve.htm)
· [Official CSV](https://www.federalreserve.gov/data/yield-curve-tables/feds200628.csv)
· [GSW paper, sections 2–5](https://www.federalreserve.gov/pubs/feds/2006/200628/)

The Board's copyright notice supports attributed acquisition, local
retention and analysis of this unmarked staff publication. The source-use
review covers the published estimates and the original Board endpoint.
The [source-use register](HISTORICAL_SOURCE_USE.md) records downstream
review questions and the underlying data dependencies.

### Acquisition and offline loading

Run from the repository root on Windows PowerShell or Linux/macOS.

```text
python -m moneylab.historical refresh --source fed-nominal-yield-curve --root storage/historical-data/m04d1b2b1
python -m moneylab.historical current --source fed-nominal-yield-curve --root storage/historical-data/m04d1b2b1
```

The official file exceeds the usual small source response limit. Its
request explicitly permits up to 32 MiB. The adapter verifies the complete
99-column inventory, published quotation headings, dates, exact decimal
syntax, and a row for every weekday from the reviewed start. It checks
that the tail is recent enough for the weekly source. Duplicate dates,
unrecognized fields and truncated or stale input fail without changing
the current release. The original CSV is stored under its byte hash.
The staff disclaimer is normalized as analytical metadata. The CSV
declares no publication vintage. Retrieval time remains a separate
artifact field, and HTTP modification time is not used as a vintage.

The six parameters retain precise source decimals. `BETA0` through
`BETA3` are stored in percent and `TAU1` and `TAU2` in years.
`SVENYxx` is a continuously compounded zero yield, `SVENPYxx` a
semiannual coupon-equivalent par yield, and `SVENFxx` a continuously
compounded instantaneous forward. `SVEN1F01`, `04` and `09` are
one-year semiannual **par forwards** starting one, four and nine years
ahead. Published rates retain their source percent units. Convert
them to fractions for comparisons with curve evaluations. The
measurement categories and the extended-precision parameter observation
are additive. Existing historical observations still use their original
canonical decimal contract and identities.

Pass an exact `ReleaseReference` to `FedCurveHistory.load(store, ref)`.
It loads the six parameter histories and 30 zero-yield histories that
identify published maturity support. The assembled dated curve records
the source and methodology, release, common scoped artifact, exact source
observations and series references, and their applicable research
permissions. Assembly requires one date and publication across all inputs
and rejects conflicting vintages. The other published series can be
loaded from the same manifest using `HistoricalStore.load_release` and its
optional `series_ids` selection. Local artifacts and manifests require a
separate permitted transfer or backup when using another checkout.

### Evidence and methodology identities

The dated curve's `evidence_id` identifies its exact release, scoped
artifact and observation date. The enclosing `HistoricalCurve` also
retains the source definition and each contributing series reference
and observation. Reassembling the same evidence under a new methodology
revision keeps the evidence ID.

| Methodology | Revision | Responsibility |
| --- | --- | --- |
| Board source, `HistoricalCurve.source.methodology` | `federal-reserve-gurkaynak-sack-wright-nominal-curve` v1 | Describes the published fits and quotation conventions. |
| MoneyLab assembly, `DatedCurve.assembly_methodology` | `fed-nominal-curve-assembly` v1 | Interprets parameter units and inactivity, selects the model regime, and assembles the dated maturity support from exact source evidence. |
| MoneyLab evaluation, `DatedCurve.evaluation_methodology` | `fitted-nominal-curve-evaluation` v1 | Defines the fitted equations, numerical evaluation and tenor eligibility rules. |
| MoneyLab valuation, `BondPrice.methodology` | `fixed-rate-discounted-cash-flows` v1 | Defines contractual cash-flow timing, discounting, price and accrual conventions. |

Each price retains the dated curve, including its evidence ID and
analytical revisions. Keep the opening and closing `HistoricalCurve`
records with future reconstruction evidence so the underlying
observations and artifact references remain available. The revisions
are fields of the in-memory analytical curve. Existing serialized
historical records and release identities use their original schemas.

### Acquired release

The Board's direct CSV was retrieved on December 11, 2026 at
`20:53:21.896501Z`. It contains 16,686,600 bytes and 17,083 weekday
rows from June 14, 1961 through December 4, 2026. The 99 series contain
1,290,314 usable cells and 400,903 explicit missing cells. All 750 dates
without a fitted parameter set and March 21, 2008, which has parameters
but lacks published zero yields, are unavailable for pricing. The
release has 4,620 usable Nelson–Siegel dates and 11,712 usable Svensson
dates. December 31, 1979
was the last usable Nelson–Siegel date. January 2, 1980 was the first
usable Svensson date.

| Exact record | Identity |
| --- | --- |
| Release content ID | `8aea9a5701a64c3b294c0e92e97de48470969a58c60ccf41cb1f0c415b83f284` |
| Release revision version | `2026-12-11T20:53:21.896501Z-835ff66a16ae1fbc1507d585f0f34e8ffef8e0d02cbdc4b64b1d9c28931fbef4` |
| Scoped artifact content ID | `4498f0f0ac40f659e4c5d2b5d115c4429d73670f60358decb4bca08ed2f84f54` |
| Raw CSV SHA-256 | `3fb24643e017502a50c6c2206e340fbef29a39bc64ec904a2c667efc46b06be8` |
| Verified coverage report ID | `83a26b5c183fb14fd272cd5f0813a8e222bdb26c820761dd84a84d49cea5aac7` |

The release manifest and the report's `coverage` array contain all 99
exact series references, including their content IDs. Find the report
under `storage/historical-data/m04d1b2b1/reports/`. The original run's
report mislabeled the source units of the published rates, whose values
and stored units were already correct. The verified report comes from
replaying the retained bytes. It reports the percent units correctly
and preserved the current release and all 99 series content IDs. There
is no declared source vintage.

| Native series | Series ID suffix | Usable | Explicitly missing |
| --- | --- | ---: | ---: |
| `BETA0`, `BETA1`, `BETA2`, `BETA3`, `TAU1` | Each lowercase mnemonic | 16,333 each | 750 each |
| `TAU2` | `tau2` | 11,713 | 5,370 |
| `SVENY01` and `SVENY07` | `sveny01`, `sveny07` | 16,332 each | 751 each |
| `SVENY10` | `sveny10` | 13,796 | 3,287 |
| `SVENY15` | `sveny15` | 13,735 | 3,348 |
| `SVENY20` | `sveny20` | 11,337 | 5,746 |
| `SVENY30`, `SVENPY30`, `SVENF30` | `sveny30`, `svenpy30`, `svenf30` | 10,242 each | 6,841 each |
| `SVEN1F01`, `SVEN1F04` | `sven1f01`, `sven1f04` | 16,332 each | 751 each |
| `SVEN1F09` | `sven1f09` | 13,796 | 3,287 |

The series ID prefix is `fed-nominal-yield-curve-` and the series
definition revision is `1`. The `TAU2` missing count includes 4,620
inactive pre-1980 fields.

| Highest published tenor on a usable date | First date with that maximum | Dates |
| ---: | --- | ---: |
| 7 years | 1961-06-14 | 2,536 |
| 10 years | 1971-08-16 | 61 |
| 15 years | 1971-11-15 | 2,398 |
| 20 years | 1981-07-02 | 1,095 |
| 30 years | 1985-11-25 | 10,242 |

Published zero-yield points ran continuously from one year through the
date's maximum on each usable row of this release.

## Curve evaluation

Maturity is measured in years and rates in fractional units. Given
$x=t/\tau$, use $A(x)=(1-e^{-x})/x$ and
$B(x)=A(x)-e^{-x}$. The zero yield is
$\beta_0+\beta_1 A(t/\tau_1)+\beta_2 B(t/\tau_1)$.
Svensson adds $\beta_3 B(t/\tau_2)$.

The pre-1980 Nelson–Siegel rows use a zero `BETA3` and an inactive
`TAU2`. The current CSV uses `-999.99` for that inactive field and
`NA` for unpublished values. The artifact preserves these source tokens.
From the first valid post-transition weekday, the Svensson fit requires
all four coefficients and positive decay times. A missing active
parameter makes the dated curve unusable. Assembly also validates the
parameters against their dated regime instead of choosing the fit by date
alone.

- Discounting uses $D(t)=e^{-tz(t)}$. The mathematical origin has
  $D(0)=1$ and $z(0)=f(0)=\beta_0+\beta_1$.
- For instantaneous forwards the slope loading is $e^{-x}$ and the
  curvature loading is $xe^{-x}$.
- Interval forwards are continuous rates equal to the log discount ratio
  divided by elapsed years. The implementation integrates the analytical
  loadings over the interval to avoid subtracting close discount logs.
  These rates are present pricing quantities.
- Regular par yields use $m[D(t_0)-D(T)]/\sum_i D(t_i)$, with $m=2$
  for semiannual published comparisons. The implementation accepts
  explicit positive coupon accrual weights, replacing the denominator
  with $\sum_i a_iD(t_i)$. Settlement is $t_0=0$ for spot and is
  positive for a forward par schedule.
- Continuous, effective annual and nominal semiannual rate conversions
  use `log1p` and `expm1` with a strictly positive growth factor.

Exact source decimal coefficients are kept with their evidence and
converted to IEEE binary64 for numerical calculations. Evaluation uses
the standard library's exponential functions, stable small-argument
loadings, and stable sums. There is no dependence on the active Decimal
context. Outputs are unrounded binary64 values. Reporting rounds only
for display. Exact input identity and tolerance-based numerical
reproducibility are expected across platforms. Nonfinite values,
unusable exponentials and impossible valuation inputs fail explicitly.
Negative rates and discount factors above one are supported.

### Maturity and selection policy

Empirical evaluation accepts a published integer tenor, or a fractional
tenor bracketed by two adjacent published integer tenors on that dated
curve. Every required cash-flow time must be eligible. This policy uses
the availability of the fitted zero yields as evidence for the curve's
interpolation domain. It establishes no direct observations at every
intermediate maturity. Missing tenor slots are skipped only by choosing
another eligible valuation date within the freshness window. Terms
beyond the available long end are rejected.

For pricing coupons and the remaining payments of seasoned eligible
bonds, the curve may discount within the unpublished sub-one-year
range when the one-year fitted point is present. The price result flags
this short-end model use. A new standalone exposure with original term
less than one year is ineligible for empirical bond pricing through
this source. Standalone spot or forward observations below one year
require explicit mathematical evaluation. The fitted short end is not
a Treasury bill quotation or an observed overnight rate. The
`MATHEMATICAL` mode is explicit and can be used for separate analytical
checks, including above the supported long end.

`FedCurveHistory.select` selects the latest eligible observation up to
the cutoff, within seven calendar days by default. `month_end` applies
that rule to calendar month-end and requires an as-of date after the
month closes. Both methods return the exact selected date on the curve
and explicit unavailability if the search finds no eligible observation.

- **Opening a target exposure.** Pass `required_maturities=(1,)` for a
  one-year target. This checks standalone tenor support, which starts
  at one year. Construct the bond on the selected observation date.
  Par construction also checks its full payment schedule.
- **Valuing an existing bond.** Pass `bond=original_bond`. Selection
  uses the same schedule and maturity policy as pricing and recalculates
  the times of every outstanding coupon and principal payment on each
  candidate's own observation date. A payment on the observation date
  is already paid. A seasoned one-year bond can close with less than
  a year remaining when the short-end fit is supported on that date.
  A gap at any required payment time or a payment beyond the supported
  long end makes the candidate ineligible.

A one-year par bond opened on October 31, 2023 and maturing on
October 31, 2024 selects November 30, 2023 for its first closing
valuation. It has 0.917582 years remaining, uses the labeled short-end
fit for its remaining cash flows, and returns 0.616531% over that
holding period.

Supply target maturities or an existing bond in each call. Empirical
selection uses published tenor support and the limited short-end policy
described above. Mathematical extrapolation requires a separate analytical
valuation. The cutoff bounds observation dates. The current CSV is a
revised historical release and does not establish which vintage had
already been published on each past day.

## Bond contract and valuation

A bond records currency, face value, issue and maturity dates, a
nonnegative nominal annual coupon, payment frequency and day count.
Regular semiannual and annual schedules are supported. Payment dates
are anchored to the issue day of month. Month-end issues stay at month
end, and a shorter month clips a non-month-end anchor only in that
month. Unsupported stub maturities are rejected. The final cash flow
repays face value. Zero-coupon bonds use the same reference calendar
and have a single principal payment. Contractual dates are unadjusted
for weekends and holidays. There is no CUSIP settlement, ex-coupon
period, stub, credit, inflation or option model.

The source curve is quoted on a maturity-in-years axis with theoretical
semiannual points for publication comparisons. For dated hypothetical
bonds, curve times use an Actual/Actual coupon-period clock, following
the regular coupon accrual idea. A complete reference period consumes
$1/m$ years. Within a period, use the actual day ratio over the whole
reference period. For elapsed time on the same original bond, add
actual fractions of crossed intervals. This clock gives exact integer
curve terms for regular one-year through 30-year contracts and
date-specific roll-down after issue. It is a research convention,
independent of a claim to reproduce actual Treasury settlement or an
annualization convention.

Dirty price discounts future coupon and principal payments at their
individual curve maturities. Payments on the valuation date are already
paid. Clean price is dirty price less accrued interest. Accrual is
the current coupon times the actual elapsed fraction of its coupon
period, with zero on issue, a payment date, or after maturity. At
maturity the ex-payment bond price is zero. Price components report
coupon PV, principal PV, accrued interest, and remaining time on the
original reference calendar.

Par construction determines the coupon on the opening curve, with
each coupon period weighted by $1/m$. The initial dirty price equals
face value within floating-point computation tolerance. Negative theoretical
par rates can be evaluated, but an ordinary negative-coupon bond is
outside the contract. Later valuations retain the original coupon,
dates and face value.

## Risk and holding-period valuation

Fisher–Weil duration is the dirty-PV-weighted payment time. Analytical
parallel convexity is the corresponding weighted squared time. These
are sensitivities to shifts of continuous zero yields. For one zero
payment they equal its maturity and maturity squared. Positive coupons
move duration earlier than final maturity. These measures and an
explicit yield-to-maturity convention answer different questions.

Effective duration and convexity use central dirty repricing under
an explicit fractional parallel shock, default 0.0001. DV01 is
$\left(P_{-1bp}-P_{+1bp}\right)/2$ in the bond currency for the stated face
value. It reports positive sensitivity for ordinary positive cash
flows. Change the full dated curve to reprice a nonparallel shift.

An individual holding period uses the opening and closing ex-payment
dirty prices of the same bond. The cash window excludes the opening date
and includes the closing date.
Each coupon and principal payment is retained in cash at zero
interest. The closing economic value is the closing dirty price plus
those receipts. Divide by the positive opening dirty price and subtract
one. The result supports a period ending after maturity with principal
recognized once. It is gross of fees, expenses, tax and trading costs.

## Validation on the acquired release

### Reproducing the published curves

The sample spans the first observation, both models around the
transition, high rates in 1981, low rates in 2020, an inverted 2023
curve and the latest observation. It covers eligible 1-, 5-, 7-, 10-,
20- and 30-year maturities, plus the 1-, 4- and 9-year settlement points
for the published one-year par forwards. The CSV reports yields to
four decimal places in percent. Half the last published decimal is
0.00005 percentage points or 0.005 bp. The check allowed 0.00501 bp
including a margin for floating-point evaluation. The recent values
also agree with the Board's separately rendered table.
[Board nominal yield curve table](https://www.federalreserve.gov/data/yield-curve-tables/feds200628_1.html)

Each cell shows published percent / calculated percent / absolute error
in bp. One bp equals 0.01 percentage point.

| Date | Tenor in years | Zero yield | Par yield | Instantaneous forward |
| --- | ---: | --- | --- | --- |
| 1961-06-14 | 7 | 3.7612 / 3.761210 / 0.000974 | 3.7787 / 3.778748 / 0.004801 | 3.9176 / 3.917606 / 0.000608 |
| 1979-12-31 | 5 | 9.9727 / 9.972674 / 0.002564 | 10.3289 / 10.328872 / 0.002754 | 9.5796 / 9.579649 / 0.004878 |
| 1980-01-02 | 10 | 10.0960 / 10.095983 / 0.001721 | 10.4136 / 10.413596 / 0.000439 | 10.2474 / 10.247372 / 0.002755 |
| 1981-09-30 | 20 | 14.8443 / 14.844341 / 0.004052 | 15.5864 / 15.586399 / 0.000087 | 14.8089 / 14.808944 / 0.004355 |
| 2020-03-31 | 1 | 0.2563 / 0.256282 / 0.001781 | 0.2564 / 0.256450 / 0.004963 | 0.2584 / 0.258427 / 0.002666 |
| 2023-03-31 | 10 | 3.5217 / 3.521748 / 0.004819 | 3.5677 / 3.567703 / 0.000309 | 3.6692 / 3.669216 / 0.001618 |
| 2026-12-04 | 30 | 5.4315 / 5.431532 / 0.003165 | 5.4047 / 5.404714 / 0.001419 | 4.7215 / 4.721455 / 0.004468 |

| Quotation | Checks | Maximum absolute difference, percentage points | Maximum absolute difference, bp |
| --- | ---: | ---: | ---: |
| Continuous zero | 34 | 0.000048190 | 0.004819 |
| Semiannual par | 34 | 0.000049627 | 0.004963 |
| Continuous instantaneous forward | 34 | 0.000049302 | 0.004930 |
| One-year semiannual par forward | 20 | 0.000048512 | 0.004851 |

The one-year par forward settling in year 1 on 1979-12-31 was
10.2752% published and 10.275249% calculated. The year-9 settlement on
2026-12-04 was 5.6220% published and 5.621995% calculated. To reproduce
`SVEN1F09`, use `curve.par_yield((9.5, 10), (.5, .5), start=9)`.
The continuous interval forward uses `curve.interval_forward(9, 10)`.

### Comparison with U.S. Treasury par yields

The Treasury comparison uses the existing `us-treasury-par-yields`
release `fe9dacff5e100e21bc54eb28c294b1c8778de2a58c5b6c78e26fa902eee093fe`
at the same observation dates and maturities. Each cell shows fitted
Board percent / Treasury percent / signed Board-minus-Treasury bp.

| Date | 2 years | 5 years | 10 years | 30 years |
| --- | --- | --- | --- | --- |
| 2020-03-31 | 0.276968 / 0.23 / +4.697 | 0.449614 / 0.37 / +7.961 | 0.778858 / 0.70 / +7.886 | 1.484933 / 1.35 / +13.493 |
| 2023-03-31 | 4.133080 / 4.06 / +7.308 | 3.635124 / 3.60 / +3.512 | 3.567703 / 3.48 / +8.770 | 3.829089 / 3.67 / +15.909 |
| 2026-12-03 | 4.869717 / 4.86 / +0.972 | 4.919385 / 4.92 / −0.061 | 5.093116 / 5.08 / +1.312 | 5.452920 / 5.42 / +3.292 |

Different securities and fit methods plausibly explain the spread.
Treasury uses recent issues and moved from a quasi-cubic Hermite spline
to monotone convex interpolation in December 2021. The Board fits
off-the-run coupons using parametric models. Treasury's published
precision also limits interpretation of sub-basis-point differences.
[Treasury methodology](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology)
· [Board methodology](https://www.federalreserve.gov/pubs/feds/2006/200628/)

### Individual five-year bond valuations

The examples use USD 100 face value and the original schedules.
Coupon bonds start at par. Curve moves show the changes in the
one- and five-year continuous zero yields. Prices and cash are USD.
Principal receipts are zero in these windows.

| Open → close | Original maturity | Original coupon | Curve move 1y / 5y, bp | Opening dirty | Remaining years | Closing dirty | Coupon cash | Return |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2022-08-31 → 2022-09-30 | 2027-08-31 | 0% | +82.01 / +73.72 | 84.726228 | 4.917127 | 81.908038 | 0 | −3.326230% |
| 2023-10-31 → 2023-11-30 | 2028-10-31 | 4.846660% | −23.94 / −48.98 | 100.000000 | 4.917582 | 102.544425 | 0 | +2.544425% |
| 2024-11-29 → 2024-12-31 | 2029-11-29 | 4.074249% | −11.52 / +32.41 | 100.000000 | 4.911602 | 98.984436 | 0 | −1.015564% |
| 2022-08-31 → 2023-03-31 | 2027-08-31 | 3.349176% | +114.04 / +26.47 | 100.000000 | 4.415761 | 98.950938 | 1.674588 | +0.625525% |

The nonparallel example starts from one- and five-year zero yields
of 4.313383% and 4.027315%, and closes at 4.198180% and 4.351441%.
The last example retains the February 28 coupon at zero interest.
Adding it to the closing price gives a closing economic value of
USD 100.625525.

```python
from datetime import date
from moneylab.fixed_income.bonds import construct_par_bond, holding_period_return
from moneylab.historical.curve_history import FedCurveHistory
from moneylab.historical.storage import HistoricalStore

store = HistoricalStore("storage/historical-data/m04d1b2b1")
release = next(ref for ref in store.list_releases()
               if ref.content_id == "8aea9a5701a64c3b294c0e92e97de48470969a58c60ccf41cb1f0c415b83f284")
history = FedCurveHistory.load(store, release)
opening = history.on(date(2024, 11, 29)).curve
closing = history.on(date(2024, 12, 31)).curve
par = construct_par_bond(opening, date(2029, 11, 29))
result = holding_period_return(par.bond, opening, closing)
```

### Methodology impact and validation scope

Source extraction checks verify dates, raw bytes, exact decimal values,
missing cells and the series inventory. Published-value checks verify
curve reproduction against all four Board quotation families.
Independent mathematical tests cover high-precision curve loadings,
closed-form discounting and bond prices, cash-flow reconciliation, and
shock sensitivities. Simple currency price checks use tolerances of
`1e-12` at USD 100 face and `1e-10` at USD 1,000 face.
Empirical validation of rolling strategies against compatible observed
benchmarks belongs to M04D1B2B2.

The change adds fixed-income methods and source coverage. Existing
financial, portfolio, economic-path and stochastic methods were left
intact. Twenty-one representative serialized records were byte-identical
to merged main `72f57953b2ac445e6c1d3722756583f8539d7980`. All seven
previously accepted government and investment releases loaded by exact
identity, and their local files had identical hashes before and after
verification.

## Next milestones

M04D1B2B2 still needs explicit strategy calendars, admissible
target maturities by date, rolling exposure construction, monthly
rebalancing and equal market-value weights. For each new exposure,
select the opening month-end with `required_maturities` and construct
the contract on the selected date. At the closing month-end, pass that
contract as `bond` and value it on the selected date before forming
the next exposure. Preserve both exact dated curve references, the
analytical revisions, and explicit unavailable observations. Decide how
to handle asynchronous publication, differences in selected dates across
holdings, and changing maturity-bucket eligibility. Validate reconstructed
portfolios separately against eligible observed benchmarks and account
for differences in holdings, curve methodology, costs and liquidity.

M04D1B2B3 needs original bill discount quotations, their day-count
conversion, maturity and roll rules, and independent cash-return
validation. The published French benchmark holding-period return is
complementary evidence. The fitted curve, bill returns, money-market
fund returns and bank interest remain distinct measurements.
