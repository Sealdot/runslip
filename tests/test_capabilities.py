import json
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from capabilities import canonical, digest, discover, effective, inventory, known, read_json, utc
from evaluation.route_benchmark import evaluate
from route_policy import preview


ROOT = Path(__file__).resolve().parents[1]
NOW = utc("2026-12-04T03:00:10Z")


class CapabilityTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = read_json(ROOT/"examples/capabilities.json")
        self.plan = read_json(ROOT/"examples/route-plan.json")

    def test_installation_does_not_infer_account_entitlements_or_model(self):
        with patch("capabilities.shutil.which", return_value="/private/not-exported"):
            doc = discover(NOW)
        self.assertNotIn("/private/", json.dumps(doc))
        for ep in doc["endpoints"]:
            self.assertIs(known(ep, "installed", NOW), True)
            self.assertIsNone(ep["account_scope"])
            self.assertIsNone(known(ep, "models", NOW))
            self.assertIsNone(known(ep, "headless", NOW))

    def test_unknown_fields_unverified_sources_and_native_units(self):
        ep = self.snapshot["endpoints"][0]
        quota = ep["facts"]["quota"]["value"]
        for unit, remaining in (("percent",78), ("credits",2400), ("requests",12)):
            quota.update(unit=unit, remaining=remaining)
            inventory(self.snapshot)
            self.assertEqual(known(ep, "quota", NOW)["unit"], unit)
        self.assertIsNone(known(ep, "quota", NOW+timedelta(minutes=1)))
        ep["facts"]["models"]["source"] = "catalog"
        self.assertIsNone(known(ep, "models", NOW))
        ep["facts"]["raw_token"] = {"value":"private","state":"verified","source":"fixture"}
        with self.assertRaisesRegex(ValueError, "private capability field"):
            inventory(self.snapshot)

    def test_authoritative_and_declared_conflicts_preserve_both_sources(self):
        ep = self.snapshot["endpoints"][3]
        f = ep["facts"]["models"]
        f.update(source="model/list", alternatives=[dict(value={"catalog-model":["high"]},
                                                         source="catalog", state="declared")])
        inventory(self.snapshot)
        result = effective(ep,"models",NOW)
        self.assertTrue(result["conflict"])
        self.assertEqual(result["value"], {"fictional-code":["low","medium"]})
        f["alternatives"][0].update(source="model/list", state="verified")
        self.assertIsNone(known(ep,"models",NOW))
        self.assertEqual(effective(ep,"quota",NOW+timedelta(minutes=2))["state"], "stale")

    def test_unknown_schema_duplicates_invalid_canonical_values(self):
        self.snapshot["schema"]="runslip.inventory.future"
        with self.assertRaises(ValueError):
            inventory(self.snapshot)
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"bad.json"
            path.write_text('{"a":1,"a":2}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                read_json(path)
        with self.assertRaises(ValueError):
            canonical({"n":1.2})
        self.assertEqual(canonical({"\ue000":1,"\U00010000":2}), '{"𐀀":2,"":1}'.encode())

    def test_self_review_and_dependency_cycle_are_rejected(self):
        self.plan["steps"][0]["owner"]=self.plan["steps"][1]["owner"]
        with self.assertRaisesRegex(ValueError,"reviewer"):
            preview(self.plan,self.snapshot,NOW)
        self.plan["steps"][0]["owner"]="worker"
        self.plan["steps"][0]["depends_on"]=["review"]
        with self.assertRaisesRegex(ValueError,"dependency"):
            preview(self.plan,self.snapshot,NOW)

    def test_native_effort_mapping_and_allowlisted_soft_fallback(self):
        step=self.plan["steps"][0]
        ep=self.snapshot["endpoints"][0]
        ep["facts"]["models"]["value"]["fictional-code"]=["deep","medium"]
        self.plan["snapshot_digest"]=digest(self.snapshot)
        step.update(effort="high",effort_map={"fixture-worker":{"high":"deep"}})
        result=preview(self.plan,self.snapshot,NOW)["steps"][0]
        self.assertEqual(result["selected"]["effort"],"deep")
        step.update(effort_map={},hard_effort=False)
        self.assertEqual(preview(self.plan,self.snapshot,NOW)["decision"],"hold")
        step["fallback_efforts"]=["medium"]
        self.assertEqual(preview(self.plan,self.snapshot,NOW)["steps"][0]["selected"]["effort"],"medium")

    def test_script_respects_foreground_permission_and_unknown_headless_capability(self):
        self.plan["steps"][0].update(endpoints={"local-script": 0}, model=None, effort="none", hard_effort=False)
        script = next(e for e in self.snapshot["endpoints"] if e["endpoint_id"] == "local-script")
        for state, value, reason in (("verified", False, "foreground_denied"), ("unknown", None, "headless_unknown")):
            with self.subTest(state=state):
                script["facts"]["headless"].update(state=state, value=value)
                self.plan["snapshot_digest"] = digest(self.snapshot)
                step = preview(self.plan, self.snapshot, NOW)["steps"][0]
                self.assertEqual(step["decision"], "hold")
                self.assertIn(reason, step["excluded"]["local-script"])
        self.plan["boundary"]["foreground"] = True
        self.assertEqual(preview(self.plan, self.snapshot, NOW)["decision"], "ready")

    def test_remaining_budget_filters_candidates_before_ranking(self):
        self.plan["boundary"].update(local_only=False, egress=["api.example", "provider.example"],
                                     actions=["inspect", "test", "audit"])
        self.plan["budget"].update(kinds=["api_metered", "subscription", "local"], cap_minor=4)
        first, review = self.plan["steps"]
        first["endpoints"] = {"example-api": 0}
        second = dict(first, id="verify", role="tester", action="test", depends_on=[first["id"]],
                      endpoints={"example-api": 0, "example-cli": 1})
        review["depends_on"] = [second["id"]]
        self.plan["steps"] = [first, second, review]

        result = preview(self.plan, self.snapshot, NOW)
        self.assertEqual((result["decision"], result["cost_minor"]), ("ready", 4))
        self.assertEqual(result["steps"][1]["selected"]["endpoint_id"], "example-cli")
        self.assertEqual(result["steps"][1]["excluded"]["example-api"], ["plan_budget_exceeded"])

        second["endpoints"] = {"example-api": 0}
        result = preview(self.plan, self.snapshot, NOW)
        self.assertEqual((result["decision"], result["cost_minor"]), ("hold", 4))
        self.assertEqual(result["steps"][1]["reason_codes"], ["plan_budget_exceeded"])
        self.assertIn("dependency_on_hold", result["steps"][2]["reason_codes"])

    def test_frozen_route_cases_and_shadow_counts(self):
        result = evaluate()
        self.assertEqual({k:v["total"] for k,v in result["groups"].items()},
                         {"development":16,"held-out":8,"shadow":10,"all":34})
        self.assertEqual(result["groups"]["all"]["hard_violations"], 0)
        self.assertTrue(all(r["passed"] for r in result["cases"]),
                        [r["case_id"] for r in result["cases"] if not r["passed"]])
