# Empirical calibration

Use [reviewed histories](HISTORICAL_RESEARCH_COLLECTIONS.md) under the
[private use assessment](HISTORICAL_SOURCE_USE.md). The result describes
retrospective data. It carries no forecast recommendation. Revised vintages,
publication lags, proxy differences and fund availability limit interpretation.

## Reproduce offline

Use the same stores as [historical replay](HISTORICAL_REPLAY.md). For example,
run this with the retained store parent as the working directory and the
repository on the Python path.

```python
from pathlib import Path
from moneylab.historical.storage import HistoricalStore
from moneylab.historical.research_collections import bind
from moneylab.calibration.evidence import open_evidence
from moneylab.calibration.samples import Method, Specification
from moneylab.calibration.estimates import fit
from moneylab.calibration.conversion import construct, verify

stores = tuple(HistoricalStore(p) for p in Path.cwd().glob("m04d1b*")
               if (p / "releases").is_dir())
source, = open_evidence(stores, [bind(stores, "long")])
spec = Specification(source.reference, Method.HYBRID)
result = fit(source, spec)
converted = construct(result)
print(result.content_id, result.sample.common, converted.failures)
verify(source, result, converted)
```

Save each canonical JSON record privately under its content ID. To reopen,
use the saved specification's `source.collection.definition` with
`open_evidence`, deserialize using the record's `from_json`, check the
expected content ID, and run `verify`. Never trust the embedded permissions
or claimed fit in an arbitrary JSON document. The resolver rechecks exact
dependencies through the original historical store. Synthetic inputs have a
separate content identity and require regeneration from the original fixture.

## Sample and estimator decisions

* Column order follows sorted economic roles. The immutable manifest binds
  each role to one exact series, its reported cost basis, construction,
  release and underlying source. Use monthly nominal USD fractions with
  separate inflation and no extra cost deduction. No fallback or interpolation.
* With no interval use each full history. `Method.MARGINAL` reports individual
  estimates only for multiple roles. Common uses synchronized months for
  everything. Hybrid uses individual means and volatilities and the same
  all-role complete cases for dependence. This conservative synchronization
  includes constant columns before removing them from correlation. Both sets
  of estimates are always retained. No pairwise mixing.
* Intervals are half open. Explicit intervals require observed boundary
  months and permit documented interior gaps. `Interval.trailing(20, end_before)`
  requires every month of the specified 10, 20 or 30 years. Retain partial
  statistics as exploratory. Coverage runs and per-column exclusions,
  including source gap reasons, specify every included and excluded month.
* Version 1 uses project cutoffs 36, 120, 240 and 360 for limited, moderate,
  substantial and extensive coverage. Below 36 is insufficient. Require the
  minimum for each selected history and for joint fits. Also check centered
  degrees of freedom against active dimension. Singular dependence can be
  valid. These are eligibility checks only.
* For monthly simple changes x, estimate arithmetic means and sample SDs
  (n−1) of x and log(1+x). Let m and s be monthly log mean and SD.
  Annual log SD is sqrt(12)s, geometric growth exp(12m)−1, Gaussian expected
  simple growth exp(12m+6s²)−1. Calendar statistics use nonoverlapping
  complete January through December products of (1+x), less one. Empty
  means and SDs with fewer than two observations are undefined. Total loss
  keeps the simple return and date and makes the affected log fit unavailable.
* Use 96 significant decimal digits, sample log covariance and Pearson
  correlations. Constant columns retain covariance but have no defined
  correlation. Reject an active hybrid column constant on the joint sample.
  Numerical rank and PSD diagnostics use symmetric diagonal pivoting with
  tolerance 10⁻⁷² times the infinity norm. Report the infinity norm condition
  number for nonsingular nonempty matrices. No modification to the estimate.
* Conversion rounds geometric growth and annual log SD half-even to eight
  places, correlations to 18. Deltas are converted minus empirical. Refuse
  lost volatility, invalid rates and failures of the generator's exact
  rational PSD check. Preserve the result and reasons on failure. Use
  `require()` for a hard gate. The [Gaussian generator](STOCHASTIC_ECONOMICS.md)
  and financial execution contracts are unchanged. Other estimators can
  consume the same evidence and coverage without adopting this conversion.

## Review evidence

The local study covers US, intermediate and extended Treasury, international,
aggregate fund, long-history and core combinations including inflation.
Compare individual, common and hybrid estimates, trailing years ending
December 2024, an explicit 2000–2019 interval and a trailing gap case ending
December 2025. Fund availability limits the broad panel. CPI gaps preclude
a complete trailing sample through 2025. Keep actual estimates and source
reports outside version control. Synthetic regression tests include an
independent NumPy reference and a singular matrix whose rounded form fails
exact validation.
