"""Synthetic cold and warm wall time, cumulative parent high water and stage work."""

import argparse
from dataclasses import asdict
from hashlib import sha256
import json
from time import perf_counter

from moneylab.simulation.backend import Backend, Policy, Runner
from moneylab.simulation.execution import Timing
from moneylab.simulation.retention import Mode, Retention, retain

from .simulation_benchmark import peak_mib
from .simulation_workloads import workload


def measure(case, months, n, strategies, retention, workers, size, reference, once=False):
    policy = Policy(Backend.REFERENCE if reference else Backend.AUTO, workers)
    keep = Retention(Mode(retention))
    start = perf_counter()
    spec = workload(case, months, strategies)
    setup = perf_counter()-start
    with Runner(spec, policy, detail=keep.mode is Mode.FULL) as runner:
        runner.clock.preparation += setup
        previous = None
        for run in (("cold",) if once else ("cold", "warm")):
            if run == "warm":
                runner.clock = Timing()
                start = perf_counter()
            sample = runner.fixed(n, size=size)
            before = perf_counter()
            if keep.mode is Mode.SELECTIVE:
                sample = retain(sample, keep)
            simulated = sum(o.completed for t in sample.trials for o in t.outcomes)
            completed = [o.terminal.nominal for t in sample.trials for o in t.outcomes if o.terminal]
            mean = sum(completed)/len(completed) if completed else None
            runner.clock.aggregation += perf_counter()-before
            elapsed = perf_counter()-start
            peak = peak_mib()
            digest = sha256()
            for t in sample.trials:
                digest.update(t.content_id.encode())
            key = digest.hexdigest()
            if sample.errors or (previous and previous != key):
                raise RuntimeError("benchmark failed or was not reproducible")
            print(json.dumps(dict(case=case, horizon=months, paths=n, strategies=strategies, retention=retention,
                                  workers=workers, size=size, resolution=asdict(runner.resolution), run=run,
                                  seconds=elapsed, stages=asdict(runner.clock), parent_peak_mib=peak,
                                  financial_months=simulated, throughput=simulated/elapsed, mean=str(mean),
                                  digest=key)), flush=True)
            previous = key
            del sample


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=("saving", "withdrawal", "household"))
    parser.add_argument("months", type=int)
    parser.add_argument("n", type=int)
    parser.add_argument("--strategies", type=int, default=1)
    parser.add_argument("--retention", default="summary", choices=[mode.value for mode in Mode])
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--size", type=int, default=128)
    parser.add_argument("--reference", action="store_true")
    parser.add_argument("--once", action="store_true")
    measure(**vars(parser.parse_args()))
