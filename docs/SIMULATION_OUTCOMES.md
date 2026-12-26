# Outcome populations and retention

Use [indexed execution](SIMULATION.md) and the private original inputs.

```python
from examples.simulation_workloads import workload
from moneylab.simulation.retention import collect, reconstruct
from moneylab.simulation.comparisons import compare
from moneylab.simulation.outcomes import report

s = collect(workload("saving", 120, 3, points=(0, 60, 120)), 20)
summary = report(s)
contrasts = [compare(s, i) for i in (1, 2)]
detail = reconstruct(s, 5)
```

* Summary keeps all indexed outcomes and requested observed points.
  Selective (default) additionally regenerates the lower middle completed
  nominal terminal value and earliest shortfall per strategy. Optional
  lowest, highest and designated indices are unioned across strategies.
  Ties use the lowest index. Representatives need successful computation
  across the trial. Full retains available economic and financial JSON
  for each execution. Keep the retention policy alongside the sample.
* Reconstruction reruns the original index. Check sample content ID against
  a trusted reference before reading. Check runtime metadata, methodology,
  compact outcomes and any stored detail. Reproduce in the original software
  environment. Different arithmetic libraries and platforms can change draws.
* Requested, executed, error and other-stop counts are distinct. Frequencies
  of completion and first funding shortfall divide by executed non-error
  observations including unresolved policy stops. Missing denominators give
  null. Check completeness and error counts before inference. No final value
  is imputed beyond a funding stop. Deficit is the sum of unmet debits at
  the first uncommitted month when quantified. Duration after that month is
  unknown. Stop timing starts at month one.
* Terminal wealth is conditional on completion. At month k include all
  observations committed through k (opening is zero). Cross-sections are
  unconditional over the executed financial population only while all are
  present. Report counts separately, including availability of real dollars.
  Successive quantiles do not represent a single path. An optional goal is
  first observed net worth at or above a same-basis threshold among selected
  points plus completion. Denominator requires at least one observed point.
  Report first observed month and excess conditional on hitting. Events
  between observations can be missed.
* Arithmetic mean and sample SD (n−1, undefined below two), extremes,
  median, IQR and configurable percentiles use retained values with Decimal
  arithmetic. Quantiles interpolate at zero-based (n−1)p. Lower-tail mean
  integrates the empirical inverse CDF through p, taking fractional weight
  at the boundary. It describes wealth in the worst p fraction. Negate to
  express expected loss relative to zero. Empty populations are undefined.
* Baseline is the first case. Compare each alternative separately. Identical
  sources share one realized path per index. Shared innovations require the
  same seed, absolute calendar, generator, ordered series, active columns and
  exact LDL pivot roles from calibration. Environment and index are common
  by construction. Different loadings change outcomes. Distinct seeds use
  independent comparisons with separate conditional means, without paired
  distributions. Absolute dates and horizons must agree. Elapsed-month
  comparison permits shifted starts for independent samples only. Supply
  economically comparable same-currency endpoints and purchasing power.
* Paired change is alternative less baseline among pairs with both endpoints.
  Improvement exceeds the materiality threshold, deterioration falls below
  its negative, and ties include both boundaries. Joint funding outcomes
  require completion or explicit shortfall on both sides. Timing and deficit
  changes require both to stop for funding and both measurements to exist.
  Positive timing means later failure. Positive severity means a larger
  deficit. No ranking rule follows from these separate criteria.
