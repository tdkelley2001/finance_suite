# Indexed financial simulation

See [population definitions](SIMULATION_OUTCOMES.md), [sampling precision](SIMULATION_PRECISION.md),
[backend measurements](SIMULATION_PERFORMANCE.md) and the
[execution and recovery guide](SIMULATION_RUNS.md).

A specification fixes ordered named cases and observation months. Each case
combines a financial strategy (resolved snapshot, optional investment opening,
exposures and indexed activities) with an economic source. The seed, source,
calendar and unsigned 64-bit index identify each draw. A trial groups all
strategies at that index. Gaussian generation uses the original indexed
[generator](STOCHASTIC_ECONOMICS.md). A supplied realized path is repeatable
evidence without a sampling claim. Add a typed source with a path method and
explicit identity and compatibility checks to extend generation. Use the
[replay pipeline](HISTORICAL_REPLAY.md) for its historical permissions, calendar
and expense logic. Never strip provenance to reroute a restricted history.
Keep all derived studies private and retain the verified parent research
records and [usage decisions](HISTORICAL_SOURCE_USE.md).

```python
from examples.simulation_workloads import workload
from moneylab.simulation.execution import fixed, batches

spec = workload("saving", 120, points=(0, 60, 120))
sample = fixed(spec, 100, size=20)
assert sample.complete and not sample.errors
assert sample == fixed(spec, 100, size=7, reverse=True)
```

The scheduler canonicalizes by index, independent of slicing and order.
Compact rows retain the last committed month count, requested observations,
terminal amounts only upon completion, and any first funding deficit or
other stop reason. Expected input, range and arithmetic exceptions are
execution errors. Unexpected exceptions propagate. Check both completeness
and error count. Timing is separate from identity. Preserve the sample,
original software revision and all inputs for exact reproduction. A matching
environment is necessary, without a portability guarantee.

## Reference measurements before optimization

Run each row in a new process with `python -m examples.simulation_benchmark`
and the arguments below. First invocation includes lazy NumPy import and
plan construction. Warm repeats in process. Seconds include execution and
summary reduction but exclude interpreter start and final identity verification.
Preparation counts fixture creation and opening binding. Internal readiness
and reconciliation are in execution. Memory is process peak working set in
MiB through that run, cumulative for the warm repeat. One local observation
on Ryzen 7 8745HX, 8 cores / 16 logical, Windows 11, CPython 3.12.10,
NumPy 2.4.1, one worker, concurrent offline verification. Synthetic seed 42.

| Arguments | Cold / warm s | Peak MiB cold / warm | Warm generation / prep / execution / aggregation s | Committed months/s warm |
| --- | --- | --- | --- | ---: |
| saving 120 100 | 2.952 / 2.695 | 43 / 44 | 1.836 / .002 / .841 / .002 | 4452 |
| withdrawal 360 12 --strategies 2 | 4.022 / 3.236 | 48 / 48 | .776 / .186 / 2.249 / .001 | 1916 |
| household 480 6 --detail | 2.376 / 2.045 | 59 / 76 | .547 / .075 / .909 / .502 | 1408 |
| saving 720 5 | .940 / .662 | 45 / 46 | .457 / .002 / .199 / <.001 | 5436 |

Saving uses direct monthly contributions. Withdrawals use real spending
and annual rebalancing. Household includes a deposit account, loan,
income, bills and transfers. Generation dominates direct accumulation.
Investment settlement and detailed ledger serialization are significant
in the other workloads. These profiles provide no recommended assumptions.
