"""Run a synthetic cold/warm pair in a fresh process. Times are outside research identity."""

import argparse
from dataclasses import asdict
import json
import platform
from time import perf_counter

from moneylab.simulation.execution import Timing, fixed

from .simulation_workloads import workload


def peak_mib():
    if platform.system() == "Windows":
        import ctypes as c
        counters = (c.c_size_t*10)()
        counters[0] = c.sizeof(counters)
        if not c.windll.psapi.GetProcessMemoryInfo(c.c_void_p(-1), c.byref(counters), c.sizeof(counters)):
            raise OSError("working set unavailable")
        return counters[1]/2**20
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (2**20 if platform.system() == "Darwin" else 1024)


def measure(case, months, n, strategies, detail):
    previous = None
    for run in ("cold", "warm"):
        clock = Timing()
        start = perf_counter()
        spec = workload(case, months, strategies)
        clock.preparation = perf_counter()-start
        sample = fixed(spec, n, detail=detail, timing=clock)
        before = perf_counter()
        outcomes = [o for t in sample.trials for o in t.outcomes]
        simulated = sum(o.completed for o in outcomes)
        completed = [o.terminal.nominal for o in outcomes if o.terminal]
        mean = sum(completed)/len(completed) if completed else None
        clock.aggregation += perf_counter()-before
        elapsed = perf_counter()-start
        if sample.errors or (previous and previous != sample.content_id):
            raise RuntimeError("benchmark execution failed or was not reproducible")
        print(json.dumps(dict(case=case, horizon=months, paths=n, strategies=strategies, detail=detail,
                              run=run, seconds=elapsed, stages=asdict(clock), peak_mib=peak_mib(),
                              financial_months=simulated, throughput=simulated/elapsed, mean=str(mean),
                              environment=asdict(sample.environment), platform=platform.platform())), flush=True)
        previous = sample.content_id
        del sample


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=("saving", "withdrawal", "household"))
    parser.add_argument("months", type=int)
    parser.add_argument("n", type=int)
    parser.add_argument("--strategies", type=int, default=1)
    parser.add_argument("--detail", action="store_true")
    measure(**vars(parser.parse_args()))
