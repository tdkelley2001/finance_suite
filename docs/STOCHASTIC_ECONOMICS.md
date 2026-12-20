# Parametric stochastic economic paths

Methodology `gaussian-monthly-log-economic-path` version `1.0.0`.
Parameter schema 1. Generated economic path schema 2.

## Model and parameter contracts

Each month draws a vector of log changes from a multivariate normal
distribution with the same mean vector and covariance matrix. Months are
independent conditional on those fixed parameters. A simple observation is
`exp(log_change) - 1`. An investment series represents nominal total return
in the declared currency. A general inflation series represents the change
in its price index. The path can contain one inflation series or none.

`StochasticParameters` in `moneylab.economics.parameters` captures a versioned
set of existing `EconomicSeries` records, a currency, and explicit parameter
provenance. Each series is a `GaussianSeries` with an annual expectation and
annualized log volatility, or a `ConstantSeries` with an effective annual
rate. Constants can describe cash return, inflation, deflation, or other
explicit effective rates. A zero-volatility Gaussian series uses the
existing effective monthly conversion, regardless of expectation convention.
Taxonomy IDs supply no numerical assumptions.

The set records user hypotheses, research calibration, scenario alternatives,
or synthetic validation provenance. Each series can override that provenance.
Versioned source, dataset, and calibration references can distinguish how
the assumptions were obtained. The parameter content ID hashes the canonical
JSON, including the underlying assumptions and provenance. The reader
validates the entire record and derives the monthly representation again.

## Conventions and analytical references

Let `s` denote the supplied annualized **log-change** standard deviation.
The monthly log standard deviation is `s / sqrt(12)`. Annual assumptions
use one of two explicit conventions.

| Annual input | Annual log mean | Interpretation |
| --- | --- | --- |
| Geometric growth `g` | `ln(1 + g)` | `g` is the median compounded one-year simple return. |
| Expected simple return `a` | `ln(1 + a) - s²/2` | `a` is the arithmetic expectation of the compounded one-year simple return. |

Both inputs must exceed −100%. The monthly log mean is the annual log
mean divided by 12. With a 7% geometric assumption and 20% log volatility,
the annual arithmetic expectation is approximately 9.1615%. At the same
volatility, a 7% arithmetic expectation implies a median of approximately
4.8813%. Annual effective inputs use the existing 18-integer, 8-fractional
precision. Annual log volatility is limited to `[0, 10]` on that grid to
bound supported parameter and analytical calculations.

`monthly_log_parameters(series).cumulative(n)` gives the reference
distribution for one series over `n` months. Its log mean is
`m = n * monthly_log_mean` and log variance is
`v = n * monthly_log_standard_deviation²`. The expected simple return is
`exp(m + v/2) - 1`, the median is `exp(m) - 1`, and the simple-return
standard deviation is `sqrt((exp(v) - 1) * exp(2*m + v))`.
`quantile(z)` returns `exp(m + sqrt(v)*z) - 1` for a supplied
standard-normal quantile `z`. Opening value times the corresponding
growth factor gives ending wealth for a single asset without flows.
Portfolios with evolving weights, fees, or financial activity use the
financial executor for their outcomes.

## Correlation and constant series

`LogCorrelation` takes a complete matrix and its row and column series
IDs. It validates explicit coverage, unique IDs, dimensions, symmetry,
a unit diagonal and finite entries in `[-1, 1]` with at most 18 fractional
places. A caller can supply the identity matrix to model zero
contemporaneous log correlation. Only positive-volatility series appear in
the matrix, with a maximum of 64 active series. The generator sorts IDs
and reorders both matrix dimensions. Monthly covariance entry `i,j`
is `rho[i,j] * sigma[i] * sigma[j]`. The matrix describes log-change
relationships. Simple-return correlations generally differ after the
exponential transform.

The generator validates and factors the declared decimals as exact
rationals in canonical order using `L D Lᵀ`. A negative pivot or nonzero
residual at a zero pivot rejects an indefinite matrix. Exact zero pivots
are valid and use no draws. There is no eigenvalue tolerance or matrix
repair. This distinguishes a small positive pivot from true singularity
and supports perfect positive and negative correlations. The positive
pivot roots and standardized loadings are evaluated at 60-digit Decimal
precision before applying the monthly log volatilities.

## Generation and replay

`generate_economic_path(parameters, start_on, horizon_months, *, master_seed, path_index)`
in `moneylab.economics.stochastic` returns one complete realized path.
The start is a first-of-month date and the horizon is 1 to 1,200 whole months
within the supported calendar. A seed is an unsigned 128-bit integer and a
path index is an unsigned 64-bit integer. The explicit `SeedSequence` uses
the master seed as entropy, a four-word pool, and a two-word spawn key
containing the low and high halves of the index in that order. A fresh
NumPy `PCG64` generator samples float64 standard normals with
`Generator.standard_normal`, whose implementation uses the Ziggurat
method. The dependency is already pinned to NumPy 2.4.1 and is imported
only at generation. [NumPy normal sampling](https://numpy.org/doc/2.4/reference/random/new-or-different.html)

The generator samples in calendar order and then by positive pivot in
canonical series order. It applies the loadings and adds the monthly mean.
Constant series consume no draws. Independent path addressing uses
separately initialized pseudorandom streams. The derivation is designed
to make collisions overwhelmingly unlikely. Compatible software and the
same specification, seed and index reproduce the same path regardless of
request order. Extending the horizon at the same start preserves the
observation prefix. Different dimensions, correlation structure, or
software can change the realized values. Compare financial strategies on
the same retained path. [NumPy seed spawning](https://numpy.org/doc/2.4/reference/random/parallel.html)

The generator converts each binary64 draw exactly to Decimal. It
calculates the simple observation with a 90-digit Decimal exponential
and rounds half to even at 60 fractional places. The extra precision
preserves representable changes near zero and growth factors near zero.
A draw fails generation if the rounded result loses a nonzero change,
collapses to a nonpositive growth factor, is nonfinite, or reaches the
18-integer observation bound. The error identifies the path index, month
and series. The generator keeps the original distribution's draw and
returns an error for an unrepresentable path. Monetary posting precision
remains a separate financial contract.

Generated path metadata records the parameter hash, revision and schema,
currency, ordered stochastic IDs, generation methodology, RNG and seed
derivation versions, master seed, index, original calendar coverage and
the NumPy/Python versions and platform. A sliced path keeps this generation
reference as well as its parent ID. Retain the full parameter JSON and
compatible software to regenerate. Retain the realized path for exact
financial replay. The path hash includes both metadata and realized
observations. [Economic path schemas](ECONOMIC_PATHS.md)

## Validation and research boundaries

The tests check analytical conversions, singular and invalid matrices,
zero volatility, deterministic rate equivalence, numerical range errors,
and indexed replay. Fixed-seed statistical checks use 14,400 joint monthly
draws from 12 paths for means, variances and correlations, 1,200 nonoverlapping
years for log aggregation, and 600 nonoverlapping two-year windows for
terminal wealth. Tolerances use five estimated sampling standard errors
from Gaussian moments, Fisher-transformed correlations, the lognormal
wealth variance and log-space quantile density. Both financial drivers
consume the same generated observations without changing their projection
methodologies. Tests compare scenarios and investment policies on common
paths, including real-dollar reporting.

These checks validate implementation against the specified distribution.
They establish no empirical forecast accuracy. The Gaussian log-change
baseline assumes fixed expectations, volatility and cross-series
correlations, independent months, and fixed parameters rather than a
distribution over them. Persistent inflation, interest-rate dynamics,
volatility clustering and regime switching lie outside the model. Its tails
can underrepresent extreme market events, and the theoretical growth factor
stays strictly positive. Historical replay and stress scenarios provide
complementary evidence.

The [historical data library](HISTORICAL_DATA.md) defines immutable releases
with measurement, currency, calendar, licensing and quality metadata.
The [research collections](HISTORICAL_RESEARCH_COLLECTIONS.md) support
[historical replay](HISTORICAL_REPLAY.md). The [calibration layer](EMPIRICAL_CALIBRATION.md)
uses these same parameter contracts for empirical benchmarks,
[diagnostics](CALIBRATION_DIAGNOSTICS.md) and
[fixed alternative assumptions](PARAMETER_RESEARCH.md).
M04E will use indexed paths for financial simulation orchestration, paired
policy comparisons, outcome statistics, convergence and performance work.
M04C supplies no recommended numerical assumptions.
