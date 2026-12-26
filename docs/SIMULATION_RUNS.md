# Local execution and recovery

`python -m examples.simulation_studies` exercises fixed saving, adaptive
withdrawals, same-path policies, a shared shock with different assumptions,
an incompatible rank and independent alternative, valid exhaustion,
selective reconstruction, cancellation, resumption, extension and prepared
execution. Illustrative inputs and loose precision make a short smoke test.
No downloaded data, inferred real-world forecasts or product defaults.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from examples.simulation_workloads import workload
from moneylab.simulation.jobs import Controls, Job
from moneylab.simulation.lifecycle import run
from moneylab.simulation.outcomes import report

job = Job(workload(months=12), 30)
with TemporaryDirectory() as tmp:
    prefix = Path(tmp) / "first"
    first = run(job, Controls.interactive(limit=8), checkpoint=prefix)
    second = run(job, Controls(batch=10), resume=prefix, progress=print)
    assert second.parent_id == first.content_id
    print(second.reason, report(second.sample))
```

## Contract

The [specification](SIMULATION.md), objective (integer or [plan](SIMULATION_PRECISION.md))
and [retention](SIMULATION_OUTCOMES.md) define a job. Execution controls
choose the [backend](SIMULATION_PERFORMANCE.md), batch size, resources and
checkpoint frequency. Interactive and managed calls enter the same synchronous
runner. Interactive presets favor small batches, one worker, 100 trials,
2 seconds and 8 MB of trial records. Choose summary for the lightest runs.
Managed controls default to 128 trials per batch, one worker and the job's
count ceiling. Supply explicit budgets for large studies.

Transitions are pending → preparing → running → one terminal state.
Preparation or running can fail. The progress callback receives state,
reason, elapsed milliseconds, executed prefix, count budget, objective
maximum and latest completed look. That look includes interval widths
via its endpoints, eligible counts and metric decisions. Count progress
cannot forecast convergence. Check run state and reason even when the
sample is complete.

* Completed means exact fixed count or precision achieved. Financial
  shortfall is a valid simulated outcome. Trial errors return failed with
  diagnostics. Preparation, checkpoint I/O and unexpected exceptions notify
  failure and propagate. A failed batch never replaces a good checkpoint.
* Resource-limited identifies count, time, bytes, a maximum without
  convergence, or an unsupported criterion with no valid stopping rule.
  Inspect the specific reason. Cancelled means the caller requested a stop.
  Completed objectives take priority at the same boundary.
* The total count cap includes a restored prefix. Every batch ends at or
  before the next scheduled look and budget. The monotonic time limit is
  per attempt, checked before dispatch. A batch, selection, I/O, process
  teardown or callbacks can overrun it. Cancellation polls a zero-argument
  predicate before dispatch. Active work reaches a safe boundary first.
* The hard retention cap counts the sum of canonical UTF-8 trial JSON
  lengths including stored detail. Reject a whole batch before commitment
  on overflow. A smaller batch or larger budget can retry it. Compact rows
  drive exact reaggregation. Full detail is saved as it arrives. Selective
  detail is reconstructed only at completion. If that exceeds budget,
  return the compact prefix with reason `detail-bytes` and retry selection
  after raising the cap. Metadata, temporary copies, aggregation, checkpoints
  and worker memory require additional space. No OS memory isolation.
* Run identity includes execution metadata, elapsed milliseconds and parent
  digest. Sample identity is independent of elapsed time and scheduling.
  Preserve the software revision alongside the run. Runtime fields and
  methodology versions cannot establish equivalence across arbitrary builds.

## Checkpoints and refinement

Use a new private destination per attempt on a local filesystem supporting
hard links and atomic replacement. Use one writer. Every configured number
of committed batches and at nonfailed termination, serialize the full
prefix to a sibling temporary file, flush, fsync, link exclusively for
first publication and replace atomically thereafter. Keep old attempts
for lineage. An interrupted publication can leave temporary files. There
is no directory power-loss guarantee. Large frequent rewrites can be costly.

The SHA-256 prefix and canonical re-encoding detect accidental damage.
Use trusted files with appropriate access controls. A checksum cannot
authenticate the writer. Recovery checks runtime, version, specification,
objective, required retention, contiguous indices, grid, endpoint availability
and recomputed look history. A crash after computation but before publication
can require replay of the last unsaved batch. Resume dispatch starts at the
first unsaved index. Every selected trajectory is recoverable from its
original index. Keep historical evidence and permission records private.

Increase an attempt budget or a fixed objective without resetting the
prefix. For adaptive refinement only tighten tolerances within the original
preallocated looks, confidence, minimum, estimands and roles. Reassess the
same intervals under the tighter rule. The original simultaneous coverage
already covers those looks. New looks, confidence changes, different output
requests, retention changes and converting a fixed run to adaptive require
a new job and a fresh independent sample for new inferential claims.
A fixed extension chosen after seeing results is descriptive unless covered
by a prespecified design. No background service or automatic retries.
