import argparse
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import runqueue
import sim_resource as sim


UDID = "A0000000-0000-0000-0000-00000000000B"
RUNTIME = "com.apple.CoreSimulator.SimRuntime.iOS-18-2"
GOOD = {"status": "ok", "logical_cpus": 8, "load_1m": 1.2, "memory_pressure": "normal",
        "swapout_mib_per_s": 0.0, "disk_free_gib": 24.0}


def inventory(state):
    return json.dumps({"devices": {RUNTIME: [
        {"udid": UDID, "state": state, "isAvailable": True, "name": "Fixture"}]}})


def start(db):
    runqueue.apply(db, [
        {"id": "plan", "type": "plan", "project": "a", "goal": "check", "reviewer": "r"},
        {"id": "active", "type": "start", "project": "a", "worker": "w"}])


@unittest.skipUnless(os.name == "posix", "simulator tests use POSIX host locks")
class SimTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.folder = Path(home.name)
        self.path = self.folder / "one.db"
        self.db = runqueue.connect(self.path)
        self.addCleanup(self.db.close)
        start(self.db)
        self.registry = self.folder / "host"
        self.patch("_device_dir", return_value=self.registry)
        self.simctl = self.patch("_simctl", return_value=inventory("Shutdown"))
        self.sample = self.patch("_host_sample", return_value=GOOD)
        self.cli = argparse.ArgumentParser()
        sim.add_commands(self.cli.add_subparsers(required=True))

    def patch(self, name, **settings):
        item = patch.object(sim, name, **settings)
        self.addCleanup(item.stop)
        return item.start()

    def check(self, mode="inventory", request="check-1", db=None, run="active", reconcile=False):
        cmd = ["sim-reconcile" if reconcile else "sim-check", "a", "--run", run,
               "--udid", UDID.lower(), "--request", request]
        if not reconcile:
            cmd.extend(["--mode", mode])
        args = self.cli.parse_args(cmd)
        return args.pilot_handler(db or self.db, args)

    def test_inventory_claim_verify_return_and_retry(self):
        def observe(*args):
            self.assertEqual(runqueue.replay(self.db).resources, {"ios-simulator:" + UDID: "active"})
            return inventory("Shutdown")

        self.simctl.side_effect = observe
        receipt = self.check()
        self.assertEqual(receipt["outcome"], "verified")
        self.assertEqual(receipt["returned"]["state"], "Shutdown")
        self.assertEqual(self.check(), receipt)
        self.assertEqual(self.simctl.call_count, 2)
        self.sample.assert_not_called()
        self.assertEqual(runqueue.replay(self.db).resources, {})
        with self.assertRaisesRegex(ValueError, "different mode"):
            self.check(mode="boot")
        history = [row["event"]["type"] for row in runqueue.history(self.db)]
        self.assertEqual(history, ["plan", "start", "acquire", "release", "note"])

    def test_boot_observes_initial_ready_and_powered_down(self):
        self.simctl.side_effect = [inventory("Shutdown"), "", "", inventory("Booted"), "",
                                   inventory("Shutting Down"), inventory("Shutdown")]
        with patch.object(sim.time, "sleep"):
            receipt = self.check(mode="boot")
        self.assertEqual([call.args[0] for call in self.simctl.call_args_list],
                         ["list", "boot", "bootstatus", "list", "shutdown", "list", "list"])
        self.assertEqual(receipt["booted"]["state"], "Booted")
        self.assertEqual(receipt["sample"], GOOD)
        self.assertEqual(receipt["returned"]["state"], "Shutdown")
        self.assertEqual(runqueue.replay(self.db).resources, {})

    def test_successful_shutdown_command_needs_a_real_shutdown_observation(self):
        self.simctl.side_effect = [inventory("Shutdown"), "", "", inventory("Booted"), "",
                                   inventory("Shutting Down")]
        with patch.object(sim.time, "monotonic", side_effect=[0, 0, sim.RETURN_SECONDS + 1]):
            with self.assertRaisesRegex(ValueError, "Shutting Down"):
                self.check(mode="boot")
        self.assertEqual(runqueue.replay(self.db).resources, {"ios-simulator:" + UDID: "active"})
        self.simctl.side_effect = [inventory("Shutdown")]
        self.assertEqual(self.check(reconcile=True)["outcome"], "reconciled")

    def test_slow_cold_boot_and_timed_out_readiness_keep_distinct_outcomes(self):
        def device(*args, timeout=20):
            if args[0] == "list":
                return inventory(next(observations))
            if args[0] == "bootstatus" and timeout < required_seconds:
                raise ValueError("simctl bootstatus timed out")
            return ""

        observations = iter(("Shutdown", "Booted", "Shutdown"))
        required_seconds = 200
        self.simctl.side_effect = device
        self.assertEqual(self.check(mode="boot")["outcome"], "verified")
        self.assertGreaterEqual(sim.BOOT_READY_SECONDS, required_seconds)
        observations = iter(("Shutdown", "Shutdown", "Shutdown"))
        required_seconds = sim.BOOT_READY_SECONDS + 1
        with self.assertRaisesRegex(ValueError, "bootstatus timed out"):
            self.check(mode="boot", request="slow-again")
        self.assertEqual(runqueue.replay(self.db).resources, {"ios-simulator:" + UDID: "active"})
        with self.assertRaisesRegex(ValueError, "pending"):
            self.check(mode="boot", request="slow-again")
        self.assertEqual(self.check(reconcile=True, request="slow-again")["outcome"], "reconciled")

    def test_timeout_of_shutdown_command_can_be_resolved_by_observation(self):
        self.simctl.side_effect = [inventory("Shutdown"), "", "", inventory("Booted"),
                                   ValueError("shutdown timed out"), inventory("Shutdown")]
        receipt = self.check(mode="boot")
        self.assertEqual(receipt["outcome"], "verified")
        self.assertEqual(receipt["returned"]["state"], "Shutdown")
        self.assertEqual(receipt["shutdown_command_warning"], "shutdown timed out")
        self.assertFalse(runqueue.replay(self.db).resources)

    def test_unconfirmed_return_reports_both_readiness_and_return_failure(self):
        self.simctl.side_effect = [inventory("Shutdown"), "", ValueError("readiness expired"),
                                   ValueError("shutdown timed out"), inventory("Booted")]
        with patch.object(sim.time, "monotonic", side_effect=[0, 0, sim.RETURN_SECONDS + 1]):
            with self.assertRaisesRegex(ValueError, "readiness expired.*shutdown timed out.*Booted"):
                self.check(mode="boot")
        self.assertEqual(runqueue.replay(self.db).resources, {"ios-simulator:" + UDID: "active"})

    def test_pressure_is_fail_closed_before_claim(self):
        for change in [{"memory_pressure": "warning"}, {"status": "partial"}, {"load_1m": 7},
                       {"swapout_mib_per_s": 2}, {"disk_free_gib": 9}, {"load_1m": float("nan")},
                       {"logical_cpus": 0}]:
            with self.subTest(change=change):
                self.sample.return_value = dict(GOOD, **change)
                with self.assertRaises(sim.ResourceDeferred):
                    self.check(mode="boot")
        self.simctl.assert_not_called()
        self.assertEqual(runqueue.replay(self.db).resources, {})
        self.sample.return_value = GOOD
        self.check()

    def test_foreign_boot_survives_and_blocks_other_database_until_reconciled(self):
        self.simctl.return_value = inventory("Booted")
        with self.assertRaisesRegex(ValueError, "Shutdown required") as failure:
            self.check(mode="boot")
        self.assertNotIsInstance(failure.exception, sim.ResourceDeferred)
        self.assertEqual(self.simctl.call_count, 1)
        with closing(runqueue.connect(self.folder / "two.db")) as other:
            start(other)
            with self.assertRaisesRegex(ValueError, "pending reconciliation"):
                self.check(db=other)
            with self.assertRaisesRegex(ValueError, "No matching request"):
                self.check(db=other, reconcile=True)
            with self.assertRaisesRegex(ValueError, "Shutdown required"):
                self.check(reconcile=True)
            self.assertTrue(all(call.args[0] == "list" for call in self.simctl.call_args_list))
            self.simctl.return_value = inventory("Shutdown")
            with closing(runqueue.connect(self.path)) as reopened:
                self.assertEqual(self.check(db=reopened, reconcile=True)["outcome"], "reconciled")
            self.assertEqual(self.check(db=other)["outcome"], "verified")

    def test_interrupted_boot_is_never_reissued_or_shut_down_by_a_retry(self):
        self.simctl.side_effect = [inventory("Shutdown"), KeyboardInterrupt()]
        with self.assertRaisesRegex(ValueError, "KeyboardInterrupt"):
            self.check(mode="boot")
        with self.assertRaisesRegex(ValueError, "pending"):
            self.check(mode="boot")
        self.simctl.side_effect = [inventory("Shutdown")]
        self.assertEqual(self.check(reconcile=True)["outcome"], "reconciled")
        self.assertEqual(self.check(mode="boot")["outcome"], "reconciled")
        self.assertEqual([call.args[0] for call in self.simctl.call_args_list], ["list", "boot", "list"])

    def test_replacement_queue_at_same_path_does_not_inherit_receipts(self):
        self.check()
        self.db.close()
        self.path.rename(self.folder / "original.db")
        with closing(runqueue.connect(self.path)) as replacement:
            start(replacement)
            self.check(db=replacement)
            self.assertEqual(self.simctl.call_count, 4)
            self.assertEqual(len(list(runqueue.history(replacement))), 5)

    def test_missing_or_unavailable_device_retains_claim(self):
        self.simctl.return_value = '{"devices": {}}'
        with self.assertRaisesRegex(ValueError, "not found"):
            self.check()
        self.assertTrue(runqueue.replay(self.db).resources)
        with self.assertRaisesRegex(ValueError, "not found"):
            self.check(reconcile=True)

    def test_process_dies_after_claim_without_reporting_shutdown(self):
        child = """
import argparse, os, sys
from pathlib import Path
import runqueue
import sim_resource as sim
sim._device_dir = lambda: Path(sys.argv[1])
sim._simctl = lambda *args, **kwargs: os._exit(71)
cli = argparse.ArgumentParser()
sim.add_commands(cli.add_subparsers(required=True))
args = cli.parse_args(["sim-check", "a", "--run", "active", "--request", "check-1",
                       "--udid", sys.argv[3], "--mode", "inventory"])
args.pilot_handler(runqueue.connect(sys.argv[2]), args)
"""
        died = subprocess.run([sys.executable, "-c", child, str(self.registry), str(self.path), UDID],
                              cwd=Path(sim.__file__).parent, capture_output=True, text=True, timeout=8)
        self.assertEqual(died.returncode, 71, died.stderr)
        self.assertTrue(runqueue.replay(self.db).resources)
        with self.assertRaisesRegex(ValueError, "pending"):
            self.check()
        self.simctl.assert_not_called()
        self.assertEqual(self.check(reconcile=True)["outcome"], "reconciled")
        self.assertFalse(runqueue.replay(self.db).resources)

    def test_stale_run_rejected_before_probing(self):
        with self.assertRaisesRegex(ValueError, "active run"):
            self.check(run="old")
        self.simctl.assert_not_called()

    def test_crash_after_queue_return_recovers_without_repeating_boot(self):
        original = sim.apply

        def exit_after_commit(db, events, **kwargs):
            original(db, events, **kwargs)
            if isinstance(events, list):
                raise SystemExit(9)

        with patch.object(sim, "apply", side_effect=exit_after_commit), self.assertRaises(SystemExit):
            self.check()
        self.assertEqual(runqueue.replay(self.db).resources, {})
        with self.assertRaisesRegex(ValueError, "pending"):
            self.check()
        receipt = self.check(reconcile=True)
        self.assertEqual(receipt["outcome"], "verified")
        self.assertEqual(self.check(), receipt)
        self.assertEqual(len(list(runqueue.history(self.db))), 5)

    def test_host_lock_excludes_a_separate_process(self):
        child = """
import sys
from pathlib import Path
import sim_resource as sim
sim._device_dir = lambda: Path(sys.argv[1])
try:
    with sim._locked(sys.argv[2]):
        pass
except ValueError as error:
    print(error)
    sys.exit(2)
"""
        cmd = [sys.executable, "-c", child, str(self.registry), UDID]
        def probe():
            return subprocess.run(cmd, cwd=Path(sim.__file__).parent, timeout=8,
                                  capture_output=True, text=True)
        with sim._locked(UDID):
            denied = probe()
            self.assertEqual(denied.returncode, 2, denied.stderr)
            self.assertIn("another process", denied.stdout)
        accepted = probe()
        self.assertEqual(accepted.returncode, 0, accepted.stderr)


if __name__ == "__main__":
    unittest.main()
