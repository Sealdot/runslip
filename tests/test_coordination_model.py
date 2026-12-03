import json
import subprocess
import sys
import unittest
from pathlib import Path

from evaluation.coordination_model import (
    MANUAL_MINUTES, RUNSLIP_MINUTES, SCENARIOS, Milestone, Scenario, compare_batch, simulate,
)


SCRIPT = Path(__file__).resolve().parents[1] / "evaluation" / "coordination_model.py"


class CoordinationModelTests(unittest.TestCase):
    def test_manual_and_runslip_pay_for_the_same_attempts_including_unsigned_work(self):
        milestones = [Milestone(1, 0, 0, True), Milestone(2, 1, 1, False)]
        first = compare_batch(milestones, MANUAL_MINUTES, RUNSLIP_MINUTES, first_batch=True)
        later = compare_batch(milestones, MANUAL_MINUTES, RUNSLIP_MINUTES, first_batch=False)
        self.assertEqual(first["actions"], {
            "setup": 1, "plan": 2, "resource": 3, "review": 3, "handoff": 1, "recovery": 1, "extra_entry": 19,
        })
        self.assertEqual(first["signed_milestones"], 1)
        self.assertEqual(first["unsigned_milestones"], 1)
        self.assertAlmostEqual(first["manual_minutes"], 18.4)
        self.assertAlmostEqual(first["runslip_minutes"], 23.7)
        self.assertAlmostEqual(first["saved_minutes_per_signed_milestone"], -5.3)
        self.assertAlmostEqual(later["saved_minutes"], 3.7)

    def test_same_seed_and_tasks_can_reverse_result_with_entry_cost(self):
        def result(name):
            scenario = SCENARIOS[name]
            return simulate(scenario, 42, 5, MANUAL_MINUTES, {
                **RUNSLIP_MINUTES, "extra_entry": scenario.runslip_extra_entry,
            })

        standard, slow = result("standard"), result("slow-entry")
        self.assertEqual(standard, result("standard"))
        for standard_batch, slow_batch in zip(standard["batches"], slow["batches"]):
            self.assertEqual(standard_batch["actions"], slow_batch["actions"])
            self.assertEqual(standard_batch["manual_minutes"], slow_batch["manual_minutes"])
            self.assertEqual(standard_batch["signed_milestones"], slow_batch["signed_milestones"])
        self.assertAlmostEqual(standard["summary"]["mean_saved_minutes_per_batch"], 14.1)
        self.assertAlmostEqual(slow["summary"]["mean_saved_minutes_per_batch"], -30.81)
        self.assertIsNone(slow["summary"]["mean_workload_break_even_batches"])

    def test_break_even_and_no_signed_milestones(self):
        scenario = Scenario(1, 0, 0, 0, 1)
        zero_costs = dict.fromkeys(MANUAL_MINUTES, 0)
        manual = {**zero_costs, "review": 5}
        runslip = {**zero_costs, "setup": 3, "review": 2, "extra_entry": 0.25}
        output = simulate(scenario, 42, 3, manual, runslip)
        summary = output["summary"]
        self.assertEqual(summary["signed_milestones"], 0)
        self.assertIsNone(summary["saved_minutes_per_signed_milestone"])
        self.assertEqual(summary["mean_recurring_saved_minutes_per_batch"], 1.5)
        self.assertEqual(summary["mean_workload_break_even_batches"], 2)
        self.assertEqual(summary["break_even_runslip_entry_minutes_first_batch"], 0)
        self.assertEqual(summary["break_even_runslip_entry_minutes_recurring"], 0.5)

    def test_cli_accepts_cost_overrides_and_rejects_invalid_output_inputs(self):
        command = [sys.executable, str(SCRIPT), "--scenario", "standard", "--batches", "1", "--tasks", "2"]
        run = subprocess.run(command + ["--manual", "review=2.5", "--runslip", "extra_entry=0.6"],
                             capture_output=True, text=True, check=True, timeout=5)
        result = json.loads(run.stdout)["scenarios"]["standard"]
        self.assertEqual(result["scenario"]["tasks"], 2)
        self.assertEqual(result["minutes_per_action"]["manual"]["review"], 2.5)
        self.assertEqual(result["minutes_per_action"]["runslip"]["extra_entry"], 0.6)
        for invalid in (("--runslip", "extra_entry=nan"), ("--batches", "0"), ("--handoff-rate", "1.1")):
            with self.subTest(invalid=invalid):
                run = subprocess.run(command + list(invalid), capture_output=True, text=True, timeout=5)
                self.assertEqual(run.returncode, 2)


if __name__ == "__main__":
    unittest.main()
