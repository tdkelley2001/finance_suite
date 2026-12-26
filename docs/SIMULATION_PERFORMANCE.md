# Prepared and parallel execution

```python
from examples.simulation_workloads import workload
from moneylab.simulation.backend import Policy, Runner

if __name__ == "__main__":
    with Runner(workload(), Policy(workers=2)) as runner:
        print(runner.resolution)
        sample = runner.fixed(100, size=32)
```

## Decisions

Profiling the [reference workloads](SIMULATION.md) with cProfile over a
cold and warm pair found Decimal exp using 0.495 s for 9600 calls in
2.72 s (saving 120 20). Canonical encoding used .339 s inclusive. Four
480-month households took 6.11 s, including .615 s in exp and .655 s
in encoding. Financial reconciliation and policy settlement are required.

1. Prepare direct Gaussian cases once per worker. Validate calendar, currency,
   exposures and readiness once using the exact series shape. Precompute
   boundaries, fixed rates, log moments and loadings. Store observations
   as rate mappings per shared driver. Generate the entire requested draw
   even when a financial case will stop early. Omit intermediate canonical
   economic records, ledger serialization and their digests for compact runs.
2. Use the original PCG64 streams, shared Decimal rate transform, position
   mapping and monthly executor including transaction order, range checks,
   inflation indexing and reconciliation. Zero numerical tolerance. No balance,
   shortfall or policy decision is cached. Malformed invariant inputs may fail
   during preparation. The reference is always available explicitly.
3. Portfolio rules, supplied paths and full detail use the reference for
   the entire trial. Check the resolution reason or disable fallback to
   reject. Selective reconstruction uses the reference and verifies outcomes.
   Preserve resolution separately from the sample for execution audit.
4. Rejected vectorized NumPy and an isolated Numba 0.68.1 JIT experiment.
   For 10000 × 120 pre-generated standard normals (seed 18), apply
   expm1(.004 + .05z), round each growth posting to 1e-8 and add 500 from
   100000. Vectorized across paths took .012/.014 s, compiled scalar loops
   .949/.020 s including first compilation. This simplified microbenchmark
   skips real financial work. Both float64 representations collapse
   100000000.00000001 and 100000000.00000002, changing an exhaustion
   decision. JIT has no demonstrated break-even against vectorization.
   No new runtime dependency or production compilation.
5. Use a reusable spawn pool, one initialization per worker, at most twice
   the worker count in tasks per batch, passing index ranges and returning
   ordered rows. Each worker owns its plan and transient ledger. Worker
   initialization requests one thread from common numerical libraries
   before lazy imports. For hosts that preload libraries, set thread limits
   before launch. No threaded BLAS is required. Workers are capped by OS
   logical CPU count and 61, with no coordination between independent jobs.

## Measurements

Run `python -m examples.simulation_speed saving 120 100` in a fresh process.
Use the E1 synthetic inputs, same workstation, 128-index batches unless
specified. E1 includes repeated fixture construction. E4 warm reuses the
pool and plan. Timings include first worker startup but exclude shutdown
and post-run digest verification. A single pair per workload, other local
activity possible. Peak parent working set is cumulative through each
measurement. Workers and temporary allocations need additional space.
Timing stages sum worker work and cannot be added to infer parallel elapsed
time. Cold setup includes input construction, preparation and pool creation.
Spawn and child initialization are in cold wall time only.

| Workload, one worker | E1 cold/warm s | E4 cold/warm s | Speedup cold/warm | E1 peak MiB | E4 peak MiB | E4 cold prep s |
|---|---|---|---|---|---|---:|
| saving 120 100 | 2.952/2.695 | 2.013/1.706 | 1.47/1.58 | 43/44 | 44.5/44.6 | .0046 |
| withdrawal 360 12 --strategies 2 | 4.022/3.236 | 3.524/3.130 | 1.14/1.03 | 48/48 | 48.5/49.2 | .187 |
| household 480 6 --retention full | 2.376/2.045 | 2.332/2.099 | 1.02/.97 | 59/76 | 60.7/62.8 | .062 |
| saving 720 5 | .940/.662 | .776/.513 | 1.21/1.29 | 45/46 | 45.8/45.8 | .0091 |

Both middle rows are fallbacks. Treat the slight household regression
and withdrawal gain as observations with uncontrolled noise. The prepared
100-path warm run spent 1.273 s generating and .422 s settling. Reuse
saves roughly 10 ms per path here with setup under 5 ms. Parallel cold
break-even versus serial prepared is roughly 100 paths on this workload
from additional cold overhead divided by warm per-path savings.

| Saving months × paths | Workers | Retention | Cold/warm s | Parent MiB | Warm committed months/s |
|---|---:|---|---|---|---:|
| 120 × 100 | 4 | summary | 1.915/.503 | 43.6/43.6 | 23873 |
| 120 × 1000 | 1 | summary | 16.559/16.908 | 46.2/46.4 | 7097 |
| 120 × 1000 | 6 | summary | 5.079/3.577 | 44.2/44.5 | 33552 |
| 120 × 20, five strategies | 4 | selective | 1.554/.300 | 47.2/49.0 | 40049 |
| 120 × 10000, size 512 | 8 | summary | 28.994/26.801 | 49.5/50.8 | 44775 |
| 1 × 100000, size 1024 | 8 | summary | 10.982/9.069 | 103.9/115.5 | 11026 |
| 120 × 100000, size 1024 --once | 8 | summary | 290.955/single run | 103.1 | 41243 cold |

In the same E4 harness, forcing reference for 120 × 100 took 2.352/2.005 s
(45.9 MiB). The prepared serial advantage here was 1.17/1.18×.
All three 100-path digests matched. At 1000 paths the six-worker speedup
was 3.26/4.73× with identical ordered trial hashes.
During the 10000 run eight Python worker peaks sampled at about 39 MiB
each. A single realized 120-month projection (index 7, excluding generation)
took 7.26 ms first and 6.87 ms mean over ten repeats. This meets the
deterministic aspiration for that profile. The 10-year stochastic workloads
miss the 1 and 5 second aspirations. The one-month stress case isolates
scheduling and retention. The 100000-path 10-year run committed 12 million
financial months during offline regression checks and missed the 30-second
aspiration. Its 41k months/s suggests about 20 minutes for the first
sufficient research look at 410000 with this workload and worker count,
before precision evaluation or persistence. Decimal
transforms still dominate long direct projections. Larger portfolios,
longer horizons and full retained ledgers need separate budgets.
