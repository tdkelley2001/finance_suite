# Monte Carlo precision

Use an immutable plan **before** inspecting any realizations. For a fixed
analysis, use one scheduled look at n, or pass the one-time error allocation
to `interval`. Repeatedly calling the latter with 0.05 loses the guarantee.

```python
from examples.simulation_workloads import workload
from moneylab.simulation.precision import adaptive, profile

a = adaptive(workload("saving", months=12), profile("quick"), budget=600)
assert a.reason == "resource-limit" and a.history[-1].n == 500
```

The joint claim assumes independent identically distributed trials across
indices under a fixed model, treating indexed PCG64 as an IID simulation
source. Dependence **within** a trial is allowed. No repeated supplied paths,
data-dependent cases or post hoc selection of favorable seeds or targets.
An execution error blocks inference. An inference on completed outcomes
estimates that conditional population. At each deterministic look, conditional
on the eligible count, the eligible values have the corresponding IID
conditional distribution (each trial is filtered by its own outcome). No
eligible observations gives no precision claim. Models where the conditioning
event has zero probability have no such estimand. Funding indicators exclude
other stops. Paired binary changes require classifiable funding on both sides.
Wealth changes require both endpoints on the selected basis. See
[populations and contrasts](SIMULATION_OUTCOMES.md).

Divide total error probability equally across all prespecified looks and
metrics, including secondary diagnostics. By the union bound, simultaneous
coverage is at least the chosen confidence, including at a data-dependent
stop among those looks. No independence across metrics or looks is required.
For per-cell error a and eligible count n, use r = sqrt(log(2/a)/(2n)).

* [Hoeffding's bounded mean inequality](https://perso.ens-lyon.fr/aurelien.garivier/teaching/lectureNotes.pdf#page=33)
  gives sample mean ± r times the range, intersected with the support.
  Completion and shortfall use [0,1]. Zero or all events still give a
  nontrivial interval. Signed paired shortfall change uses [-1,1]. Wealth
  means and paired mean changes require justified, pre-existing hard bounds.
  Contradictory observations are errors. Sample extremes, clipping and
  numerical overflow limits are invalid justifications.
* The [DKW empirical CDF band](https://statgrades.berkeley.edu/~stark/Teach/S210b/Notes/Lec11/lec11.pdf#page=8)
  of radius r gives generalized inverse quantile endpoints at p−r and
  p+r, using empirical rank ceil(nu). Outside the interior use known support
  or withhold that endpoint. Works for atoms, ties and paired differences.
  The reported point uses linear interpolation. Precision checks its maximum
  distance to the endpoints, even for an asymmetric band.
* Lower expected shortfall averages the empirical inverse over [0,p].
  Integrate both shifted inverse bounds, padding outside with the support
  limits. Require np ≥ 2 and known support. Unbounded means and tail
  means remain descriptive only. Normal, Student and bootstrap intervals
  were excluded from guaranteed stopping because distributional or asymptotic
  assumptions have not been established for these financial outcomes.

Use the larger of absolute tolerance and relative tolerance times the
smallest possible absolute value in the interval (zero for a crossing).
All primary metrics must pass together at or above the minimum. A resource
stop between looks reports the last evaluated prefix. Maximum, unsupported
and precision met are distinct outcomes. Computations use 96-digit Decimal
statistics with outward adjustment of the spending and concentration radius.
Sampling error says nothing about future economic risk, missing historical
evidence, parameter error or model validity.

## Engineering profiles

Single primary shortfall probability, 95% joint coverage, all trials eligible.
Four looks cost log(160) in the squared-radius numerator. These are tunable
engineering plans. More metrics or exclusions can exhaust the budget.

| Profile | Absolute target | Looks | Required eligible | First sufficient look | Estimated warm saving cost |
|---|---:|---|---:|---:|---:|
| quick | .02 | 500, 1500, 3500, 7000 | 6344 | 7000 | 189 s |
| standard | .01 | 2000, 10000, 26000, 50000 | 25376 | 26000 | 701 s |
| research | .0025 | 10000, 100000, 410000, 1000000 | 406014 | 410000 | 3.07 h |

At 5000 the quick radius is .02253, hence the revised maximum. Costs
extrapolate the [10-year single-worker reference](SIMULATION.md) linearly,
excluding evaluation overhead. Research-scale work needs substantial time.

## Validation

Run `python -m examples.simulation_coverage`. Seed 4501, NumPy 2.4.1,
1000 independent repetitions, fixed n=800 and three possible joint looks
at 100, 300 and 800. Bernoulli .35 fixed bias +.000185, coverage 99.6%.
At .001, 43.5% had no events and 100% covered. Discrete uniform 0..100
has median 50 and lower 10% mean 46/10.1. Fixed bounded tail coverage
was 100%. The joint plan (probability absolute .05 or relative .34,
median ±12) stopped 115 times at 300 and 885 at 800. Joint coverage at
stop was 99.9%, probability bias +.003393. Valid intervals do not imply
unbiased stopped estimates. Changing a .35 threshold to .40 gave empirical
SD .00763 for the paired change versus .02380 with independent uniforms
(theoretical sqrt(.05×.95/800) and sqrt((.35×.65+.4×.6)/800)).
Coverage frequency has binomial standard error at most 1.59 percentage
points here. Even 100% observed coverage cannot establish certainty.
These controlled examples exercise selected distributions only. Tests
also cover incompatible pairs, mixed convergence, interrupted budgets,
near zero, ties, severe skew, insufficient tails and unavailable populations.
