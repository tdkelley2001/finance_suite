from dataclasses import replace
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from examples.simulation_workloads import workload
from moneylab.simulation.backend import Backend, Policy
from moneylab.simulation.checkpoint import Writer, load
from moneylab.simulation.execution import Status, fixed
from moneylab.simulation.jobs import Controls, Job, State
from moneylab.simulation.lifecycle import run
from moneylab.simulation.precision import Metric, Plan, Target, adaptive
from moneylab.simulation.retention import Mode, Retention, collect, reconstruct


class LifecycleTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name)/"attempt"
        self.spec = workload(months=3, points=(0, 3))
        self.job = Job(self.spec, 7, Retention(Mode.SUMMARY))
        self.plan = Plan((Target(Metric.COMPLETION, D(".5")),), (4, 12, 36), 4)

    def test_interactive_managed_and_transitions(self):
        events = []
        fast = run(self.job, Controls.interactive(milliseconds=60000, batch=3), progress=events.append)
        self.assertEqual(fast.sample, run(self.job, Controls(policy=Policy(Backend.REFERENCE))).sample)
        self.assertEqual([x.executed for x in events], [0, 0, 0, 3, 6, 7, 7])
        self.assertEqual([x.state for x in events],
                         [State.PENDING, State.PREPARING]+[State.RUNNING]*4+[State.COMPLETED])
        self.assertEqual(fast.reason, "fixed-count")
        with self.assertRaises(ValueError):
            Controls(batch=0)

    def test_cancel_resume_all_retention_modes(self):
        for mode in Mode:
            path = self.path.with_suffix("."+mode.value)
            job = replace(self.job, retention=Retention(mode))
            calls = []
            stopped = run(job, Controls(batch=3, checkpoint_every=1), progress=calls.append,
                          cancel=lambda: calls[-1].executed >= 3, checkpoint=path)
            self.assertEqual((stopped.state, len(stopped.sample.trials)), (State.CANCELLED, 3))
            before = path.read_bytes()
            done = run(job, Controls(batch=2), resume=path, checkpoint=path.with_suffix(".done"+mode.value))
            self.assertEqual(done.parent_id, stopped.content_id)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(done.sample, collect(self.spec, 7, job.retention))
            self.assertTrue(reconstruct(done.sample, 2).details)
            self.assertEqual(load(path.with_suffix(".done"+mode.value), job), done)

    def test_no_duplicate_work_on_fixed_extension(self):
        first = run(self.job, checkpoint=self.path)
        larger = replace(self.job, objective=11)
        from moneylab.simulation.prepared import Prepared
        calls = []
        execute = Prepared.trial
        def record(p, i, clock):
            calls.append(i)
            return execute(p, i, clock)
        with patch.object(Prepared, "trial", record):
            extended = run(larger, resume=self.path)
        self.assertEqual(calls, [7, 8, 9, 10])
        self.assertEqual(extended.parent_id, first.content_id)
        self.assertEqual(extended.sample, fixed(self.spec, 11))
        with self.assertRaises(FileExistsError):
            run(larger, resume=self.path, checkpoint=self.path)
        with self.assertRaises(ValueError):
            run(replace(self.job, objective=6), resume=self.path)

    def test_adaptive_checkpoint_and_tightening(self):
        job = replace(self.job, objective=self.plan)
        partial = run(job, Controls(limit=6), checkpoint=self.path)
        self.assertEqual(partial.reason, "count-limit")
        self.assertEqual((partial.history[-1].n, len(partial.sample.trials)), (4, 6))
        path = self.path.with_suffix(".completed")
        first = run(job, resume=self.path, checkpoint=path)
        self.assertEqual(first.reason, "converged")
        self.assertEqual(len(first.sample.trials), 12)
        precise = replace(self.plan, targets=(Target(Metric.COMPLETION, D(".27")),))
        refined = run(replace(job, objective=precise), resume=path)
        self.assertEqual(refined.parent_id, first.content_id)
        self.assertEqual(refined.history[1].reason, "continue")
        self.assertEqual(refined.reason, "converged")
        self.assertEqual(len(refined.sample.trials), 36)
        expected = adaptive(self.spec, precise)
        self.assertEqual((refined.sample, refined.history), (expected.sample, expected.history))
        for plan in (replace(precise, confidence=D(".90")), replace(precise, looks=(4, 36)),
                     replace(precise, targets=(Target(Metric.SHORTFALL, D(".25")),)), 36):
            with self.assertRaises(ValueError):
                run(replace(job, objective=plan), resume=path)

    def test_output_limits_and_time(self):
        size = len(fixed(self.spec, 1).trials[0].to_json().encode())
        result = run(self.job, Controls(batch=1, retained_bytes=size))
        self.assertEqual((result.reason, len(result.sample.trials)), ("retained-bytes", 1))
        job = Job(self.spec, 1)
        compact = run(job, Controls(retained_bytes=size), checkpoint=self.path)
        self.assertEqual((compact.state, compact.reason), (State.LIMITED, "detail-bytes"))
        self.assertEqual(run(job, resume=self.path).sample, collect(self.spec, 1))
        with patch("moneylab.simulation.lifecycle.monotonic_ns", side_effect=[0, 2_000_000, 3_000_000]):
            self.assertEqual(run(self.job, Controls(milliseconds=1)).reason, "time-limit")

    def test_corrupt_or_incompatible_checkpoints(self):
        result = run(self.job, checkpoint=self.path)
        for job in (Job(workload(months=4), 7), Job(self.spec, 7),
                    replace(self.job, specification=workload(months=3, points=(0, 3), seed=8))):
            with self.assertRaises(ValueError):
                run(job, resume=self.path)
        for sample in (replace(result.sample, environment=replace(result.sample.environment, numpy="other")),
                       replace(result.sample, trials=result.sample.trials[1:])):
            bad = self.path.with_suffix("."+sample.content_id)
            Writer(bad).save(replace(result, sample=sample, state=State.RUNNING))
            with self.assertRaises(ValueError):
                run(self.job, resume=bad)
        self.path.write_bytes(self.path.read_bytes()[:-1])
        with self.assertRaisesRegex(ValueError, "digest"):
            run(self.job, resume=self.path)

    def test_interrupt_during_and_after_publication(self):
        controls = Controls(batch=2, checkpoint_every=1)
        seen = []
        with patch("moneylab.simulation.checkpoint.os.replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                run(self.job, controls, checkpoint=self.path, progress=seen.append)
        self.assertEqual(seen[-1].state, State.FAILED)
        saved = load(self.path, self.job)
        self.assertEqual((saved.state, len(saved.sample.trials)), (State.RUNNING, 2))
        def interrupt(progress):
            if progress.executed == 7:
                raise KeyboardInterrupt
        second = self.path.with_suffix(".next")
        with self.assertRaises(KeyboardInterrupt):
            run(self.job, controls, resume=self.path, checkpoint=second, progress=interrupt)
        self.assertEqual(load(second, self.job).state, State.RUNNING)
        self.assertEqual(run(self.job, resume=second).sample, fixed(self.spec, 7))

    def test_failed_execution_vs_valid_shortfall(self):
        c, = self.spec.cases
        bad = replace(c, strategy=replace(c.strategy, exposures=()))
        job = Job(replace(self.spec, cases=(bad,)), 2)
        failed = run(job, Controls(policy=Policy(Backend.REFERENCE)))
        self.assertEqual((failed.state, failed.sample.errors), (State.FAILED, 2))
        stopped = run(Job(workload("withdrawal", 360), 1, Retention(Mode.SUMMARY)))
        self.assertEqual(stopped.state, State.COMPLETED)
        self.assertEqual(stopped.sample.trials[0].outcomes[0].status, Status.SHORTFALL)

    def test_adaptive_maximum_and_invalid_history(self):
        plan = replace(self.plan, targets=(Target(Metric.SHORTFALL, D(".01")),))
        job = replace(self.job, objective=plan)
        result = run(job)
        self.assertEqual((result.state, result.reason), (State.LIMITED, "maximum"))
        Writer(self.path).save(replace(result, history=result.history[1:]))
        with self.assertRaisesRegex(ValueError, "history"):
            run(job, resume=self.path)

    def test_synthetic_research_round_trip_across_milestones(self):
        from examples.calibration_research import execute, fixture, report
        from examples.historical_replay import BALANCED, sample
        from moneylab.simulation.specification import Case, Gaussian, Specification, Strategy
        parameters = report(fixture()).parameter_sets[0]
        prior_path, prior_ledger = execute(parameters)
        portfolio = sample(BALANCED, 60, income=500, rebalance=True)
        case = Case("prior", Strategy(portfolio.snapshot, portfolio.opening),
                    Gaussian(parameters.effective, 173, parameters))
        job = Job(Specification((case,)), 8, Retention(designated=(7,)))
        result = run(job, checkpoint=self.path)
        self.assertEqual(load(self.path, job), result)
        detail, = result.sample.trials[7].details
        self.assertEqual(detail.path_json, prior_path.path.to_json())
        self.assertEqual(detail.financial_json, prior_ledger.to_json())

    def test_worker_change_after_an_adaptive_boundary(self):
        job = replace(self.job, objective=self.plan)
        partial = run(job, Controls(limit=4, batch=3), checkpoint=self.path)
        resumed = run(job, Controls(policy=Policy(workers=2), batch=5), resume=self.path)
        serial = run(job, Controls(policy=Policy(Backend.REFERENCE)))
        self.assertEqual(partial.history, resumed.history[:1])
        self.assertEqual((serial.sample, serial.history), (resumed.sample, resumed.history))
