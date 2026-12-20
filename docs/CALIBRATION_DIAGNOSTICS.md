# Statistical diagnostics and chronological validation

Begin with [empirical calibration](EMPIRICAL_CALIBRATION.md).
Only diagnose a reproducible, eligible fit. Invalid evidence and mismatches
raise errors. Unavailable training sets remain explicit failed folds.
Sampling differences, heavy tails and instability are research findings.
There is no aggregate accuracy score or rule to adjust the model.

## Offline inspection

Using the verified `source`, `spec` and `result` from the calibration example,
compare the estimates on the same source and set dates before evaluation.

```python
from dataclasses import replace
from datetime import date
from moneylab.historical.series import Period
from moneylab.calibration.diagnostics import diagnose, sensitivity
from moneylab.calibration.holdout import Split, expanding, validate

diagnostics = diagnose(source, result)
comparison = sensitivity(source, (spec, replace(spec, method=Method.COMMON)))
initial = Split(Period(date(2000, 1, 1), date(2010, 1, 1)),
                Period(date(2010, 1, 1), date(2015, 1, 1)))
study = validate(source, Method.COMMON, expanding(initial, step_months=60, count=3))
print(study.content_id, [f.failures for f in study.folds])
```

Keep all records private. For each role compare raw simple returns and
monthly log changes to the converted generator assumptions. Also compare
complete, nonoverlapping January–December simple returns to their analytical
12-month distribution. All sample SDs use n−1. Report segment growth and
the Gaussian median and central 90% interval separately across breaks.
Fixed, rounded monthly parameters determine expected simple mean and SD
under lognormal compounding, quantiles and tail thresholds. Nothing in
validation selects the thresholds.

## Distribution conventions

* Quantile pairs use p = .01, .05, .25, .50, .75, .95, .99 and linear
  interpolation at zero-based index (n−1)p on sorted simple rates. Retain
  ties. Transform fixed standard normal quantiles (15 decimal places)
  to simple changes. Count strictly below the two lower and strictly above
  the two upper model cutoffs. A point mass has no strict tail probability.
* Downside RMS is the square root of the mean squared negative part with
  all months in the denominator. Empirical lower-tail mean includes every
  tie at the sample fifth percentile. The model tail mean integrates
  exp(X)−1 up to the model fifth percentile with X Gaussian. Use the
  normal CDF via erfc to 14 significant digits and report underflow as null.
  Empty empirical statistics are null. A single value defines quantiles,
  downside and mean, with undefined SD.
* On logs use population central moments scaled by the second moment
  (Fisher–Pearson skew from three observations, excess kurtosis from four).
  Both are undefined for zero variance. The Gaussian benchmarks are zero
  at positive variance. The descriptive Jarque–Bera statistic is
  n(skew² + excess²/4)/6 from four observations. Its asymptotic chi-square
  interpretation requires large independent identically distributed normal
  samples under the null. Small samples and dependence limit inference.
  Report no p-values or accept/reject labels. See
  [NIST conventions](https://www.itl.nist.gov/div898/handbook/eda/section3/eda35b.htm)
  and [SciPy's asymptotic caveat](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.jarque_bera.html).
* The analytical reference uses all available information **inside the
  training interval**. Full-evidence IDs can change if later data changes.
  Out-of-sample rows have no effect on the estimates or cutoffs. Compare
  the training estimates and converted numerical values separately from IDs.

## Calendar, uncertainty and limitations

* Use complete overlapping 12/36/60-month windows for sample log SD times
  sqrt(12) and 36/60 months for synchronized log Pearson correlation.
  An empty point sequence means no such consecutive window. Individual
  correlations are undefined below two pairs or for a constant column.
  Pool valid within-segment pairs for Pearson autocorrelation at lags
  1/3/6/12 of logs, squared logs and squared simple changes, including CPI.
  Drawdown starts at wealth one per segment. Record minimum wealth divided
  by the running peak less one, longest consecutive months below the peak
  and current unrecovered duration. Recovery month is excluded.
* Future process variability belongs to the conditional model. For estimated
  monthly log mean m and SD s, report IID Gaussian standard errors
  s/sqrt(n), sqrt(12)s/sqrt(2(n−1)) for annual log SD, and the delta-method
  12 exp(12m)s/sqrt(n) for geometric growth. Approximate Fisher z standard
  error is 1/sqrt(n−3) for interior correlations with n>3. These estimates
  assume IID observations, and joint normality for dependence. A fitted
  zero variance gives a degenerate plug-in estimate. No parameter draws.
* Fit anew on each specified half-open training interval. Holdouts can
  be shorter than 36 months. Record their gaps, annual counts, and undefined
  metrics. Flag overlaps across validation intervals. Even disjoint validation
  windows can share training data. No independence claim. These are
  retrospective vintage comparisons subject to revisions, availability
  and publication lags. They cannot establish publication-time performance.

### Total loss during validation

Check each fold's `failures` even when `validation` contains a comparison.
A selected investment return of −100% records
`validation/<role>/incompatible-total-loss/<YYYY-MM-DD>` for that month.
The fold keeps its training fit, constructed parameters, coverage, simple
returns, tail diagnostics and compounded results. The affected monthly
sample and any complete calendar-year sample containing the loss have
undefined observed log summaries and shape statistics. Observed log
correlations are undefined only for pairs containing the loss on a joint
date. Model references and unaffected observations remain available.
Subsequent folds use their own masks. A loss included in a later training
fit still prevents Gaussian parameter construction for that fit.

The private study repeats the three five-year validation periods above
for all seven panels. For observed funds, also use September 2019 through
August 2022 to evaluate the next 36 months. Early fund folds remain
unavailable. Use the private report for numerical findings, including
equity tails, CPI persistence, shifting dependence and discrepancies
between observed growth and conditional medians.
