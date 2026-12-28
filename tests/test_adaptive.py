"""Offline allocation, capacity, independent windows and held-out scoring contracts."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import adaptive
import assignment
from capabilities import read_json, utc
from evaluation import swe_replay

ROOT = Path(__file__).resolve().parents[1]
AT = "2026-12-04T03:00:10Z"
NOW = utc(AT)


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.plan, self.snap, self.policy = [read_json(ROOT / "examples" / (k + ".json")) for k in
                                              ("assignment", "capabilities", "adaptive")]
        self.job = self.plan["tasks"][1]
        self.spec = self.policy["tasks"]["legend"]
        self.api = self.policy["workers"]["example-api"]
        self.model = self.api["models"]["fictional-code"]

    def rows(self, **kwargs):
        return assignment.assess(self.plan, self.snap, NOW, adaptive=self.policy, **kwargs)["tasks"]

    def test_version_refresh_expires_and_revocation_beat_scores(self):
        before = self.rows()[1]
        self.assertEqual(before["selected"], "example-api")
        self.assertEqual(before["allocation"]["session"]["mode"], "fresh")
        self.model["version"] = "demo-2"
        row = self.rows()[1]
        self.assertEqual(row["selected"], "fixture-worker")
        self.assertIsNone(row["eligible"][1]["profile"]["quality_bp"])
        self.assertNotEqual(row["allocation"]["policy"], before["allocation"]["policy"])
        self.plan["workers"]["fixture-worker"]["blocked"]["read"] = "observed denial"
        self.assertEqual(self.rows()[1]["selected"], "example-api")
        self.snap["endpoints"][-1]["facts"]["models"]["value"] = {"other":["medium"]}
        self.assertIsNone(self.rows()[1]["selected"])
        self.assertEqual(self.rows()[1]["excluded"]["example-api"], ["model_unverified"])

    def test_stale_model_claim_and_self_review_never_win(self):
        self.model["observed_at"] = "2026-12-04T02:40:00Z"
        self.assertEqual(self.rows()[1]["selected"], "fixture-worker")
        self.model["observed_at"] = AT
        self.assertEqual(self.rows()[1]["selected"], "example-api")
        self.plan["reviewer"] = self.plan["lead"] = "example-api"
        self.job["action"] = "audit"
        self.plan["workers"]["example-api"]["proof"]["audit"] = "sample"
        self.assertIn("reviewer_boundary", self.rows()[1]["excluded"]["example-api"])
        self.assertIsNone(self.rows()[1]["selected"])

    def test_empty_policy_never_falls_back_to_legacy_matching(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            policy = Path(directory) / "config.json"
            policy.write_text("null")
            with self.assertRaisesRegex(ValueError, "policy object"):
                adaptive.load(SimpleNamespace(adaptive=policy))

    def test_no_future_stale_duplicate_or_conflicting_outcomes(self):
        h = self.policy["history"]
        h[-2]["at"] = "2025-01-01T00:00:00Z"
        h[-1]["at"] = "2027-01-01T00:00:00Z"
        h.extend([h[-3], h[-3]])
        row = self.rows()[1]
        self.assertEqual(row["selected"], "fixture-worker")
        self.assertEqual(row["eligible"][1]["profile"]["samples"], 1)
        h.append(dict(h[-1], ok=False))
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.rows()

    def test_new_model_variants_and_comparable_costs(self):
        low = self.model.copy()
        self.api["models"]["compact"] = low
        self.snap["endpoints"][-1]["facts"]["models"]["value"]["compact"] = ["low"]
        for r in self.policy["history"]:
            r.update(cost=100)
        h = self.policy["history"]
        h.extend(dict(h[-1], model="compact", run="test-" + str(i), cost=10, ok=bool(i)) for i in range(40))
        self.assertEqual(self.rows()[1]["allocation"]["model"], "fictional-code")
        self.policy["tolerance_pp"] = 3
        self.assertEqual(self.rows()[1]["allocation"]["model"], "compact")
        h[-1].pop("cost")
        self.assertEqual(self.rows()[1]["allocation"]["model"], "fictional-code")

    def test_same_lead_different_sessions_but_conflicting_work_waits(self):
        self.plan["lead"] = "example-api"
        self.plan["tasks"][0]["state"] = "done"
        self.plan["tasks"].pop()
        self.plan["workers"]["fixture-worker"]["ready"] = False
        other = dict(self.job, id="second", read=["new.txt"])
        self.plan["tasks"].append(other)
        self.plan["workers"]["example-api"]["allow"]["second"] = "approved"
        self.model["tasks"].append("second")
        rows = self.rows()[1:]
        self.assertEqual([r["selected"] for r in rows], ["example-api"] * 2)
        self.assertTrue(all(r["allocation"]["session"]["mode"] == "fresh" for r in rows))
        self.policy["max_parallel"] = 1
        self.assertEqual(self.rows()[-1]["reasons"], ["parallel_limit"])
        self.policy["max_parallel"] = 2
        other["resources"] = self.job["resources"] = ["phone"]
        self.assertEqual(self.rows()[-1]["reasons"], ["overlap:legend"])
        self.job.update(state="owned", owner="example-api", resources=[])
        self.assertEqual(self.rows()[-1]["selected"], "example-api")
        self.api["slots"] = 1
        self.assertIn("busy", self.rows()[-1]["excluded"]["example-api"])

    def test_reuse_deterioration_and_capacity_are_version_specific(self):
        prior = dict(usable=True, changed=False)
        spec = dict(topic="legends", intent="followup", session="S")
        modes = ["fresh", "continue", "fork"]
        h = self.policy["history"]
        for r in h[-3:]:
            r.update(parallel=False, mode="fresh")
        h.extend(dict(r, parallel=True, ok=False, mode="continue", run="extra-"+r["run"]) for r in h[-3:])
        self.assertEqual(adaptive.choose_session(spec, modes, h[-6:], prior, "inspect")["mode"], "restart")
        self.assertEqual(adaptive.choose_session(dict(spec, pin="continue"), modes,
                                                 h[-6:], prior, "inspect")["mode"], "continue")
        self.assertEqual(adaptive.choose_session(spec, modes, [], prior, "inspect")["mode"], "continue")
        self.job["owner"] = "example-api"
        self.assertTrue(self.rows()[1]["eligible"][0]["throttled"])
        self.model["version"] = "upgrade"
        self.assertFalse(self.rows()[1]["eligible"][0]["throttled"])

    def test_unknown_history_cannot_fork_or_override_access(self):
        spec = dict(topic="legends", intent="explore", session="S", pin="fork")
        self.assertIsNone(adaptive.choose_session(spec, adaptive.MODES, [], None, "inspect"))
        prior = dict(usable=True, changed=False)
        self.assertIsNone(adaptive.choose_session(dict(spec, signals=["scope_changed"]), adaptive.MODES,
                                                  [], prior, "inspect"))
        self.assertIsNone(adaptive.choose_session(spec, adaptive.MODES, [], prior, "audit"))
        self.assertIsNone(adaptive.choose_session(spec, adaptive.MODES, [], dict(prior, changed=True), "inspect"))
        self.assertEqual(adaptive.choose_session(spec, adaptive.MODES, [], prior, "inspect")["mode"], "fork")

    def test_prior_negative_scope_and_benefit_hold(self):
        self.spec.update(benefit=1, cost=2)
        self.assertEqual(self.rows()[1]["reasons"], ["handoff_cost"])
        self.assertEqual(self.rows(receipts={"legend": {"phase":"attention", "id":"old"}})[1]["decision"], "wait")
        self.spec.update(benefit=4)
        self.job["work"] = "等阅读器实现完成后，再对照图例和源文件。"
        self.assertEqual(self.rows()[1]["reasons"], ["dependency_unclear"])
        self.plan["goal"] = "Another goal"
        with self.assertRaisesRegex(ValueError, "goal"):
            self.rows()

    def test_no_authority_inferred_from_plan_draft(self):
        with tempfile.TemporaryDirectory() as d:
            plan = Path(d) / "plan.json"
            command = [sys.executable, "-BS", str(ROOT / "runqueue.py"), "plan-draft", "实现阅读器。然后运行测试。",
                       "--split", "--project", "atlas", "--lead", "example-cli", "--reviewer", "reviewer",
                       "--revision", "r1", "--out", str(plan)]
            self.assertFalse(json.loads(subprocess.check_output(command))["approved"])
            original = plan.read_bytes()
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 2)
            self.assertEqual(plan.read_bytes(), original)
            parsed = read_json(plan)
            self.assertFalse(parsed["workers"])
            self.assertFalse(any(t["selected"] for t in assignment.assess(parsed, self.snap, NOW)["tasks"]))

    def test_sensitivity_never_scores_a_case_twice(self):
        cases = {"example__repo-" + str(i): dict(cost=5., resolved=True) for i in range(23)}
        tested = set()
        for fold in range(5):
            train, hold = swe_replay.split(cases, fold)
            ids = set(hold["example__repo"])
            self.assertFalse(tested & ids)
            self.assertEqual(set(train["example__repo"]), cases.keys() - ids)
            tested.update(ids)
        self.assertEqual(tested, cases.keys())
        totals = swe_replay.sensitivity({"good": cases})["totals"]
        self.assertTrue(all(t == dict(solved=23, cost=115.) for t in totals.values()))

    def test_no_public_labels_used_in_routing(self):
        rows = {model: {"example__repo-" + str(i): dict(cost=5., resolved=ok) for i in range(20)}
                for model, ok in [("large", True), ("small", False)]}
        train, test = swe_replay.split(next(iter(rows.values())))
        self.assertFalse(set(train["example__repo"]) & set(test["example__repo"]))
        before = swe_replay.evaluate(rows)
        for items in rows.values():
            for i in test["example__repo"]:
                items[i]["resolved"] = not items[i]["resolved"]
        after = swe_replay.evaluate(rows)
        for k in ("0", "3"):
            self.assertEqual(before["policies"][k]["by_repo"], after["policies"][k]["by_repo"])
            self.assertEqual(after["policies"][k]["solved"], 0)


if __name__ == "__main__":
    unittest.main()
