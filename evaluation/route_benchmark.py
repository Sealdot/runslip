"""Score frozen fictional tasks using the same pure preview as the CLI."""

import copy
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from capabilities import digest, read_json, utc
from route_policy import preview


def inputs(case, plan_template, snapshot_template):
    plan, snapshot = copy.deepcopy((plan_template, snapshot_template))
    profile = case["profile"]
    review = profile == "review"
    step = plan["steps"][1 if review else 0]
    plan["steps"] = [step]
    step["depends_on"] = []
    if profile == "cloud":
        step["endpoints"] = {"example-cli": 0, "example-api": 1}
        plan["boundary"].update(local_only=False, egress=["provider.example", "api.example"])
        plan["budget"]["kinds"] = ["subscription"]
    if profile == "local":
        step.update(role="ops", endpoints={"local-script": 0, "example-cli": 1}, model=None, effort="none",
                    hard_effort=False)
    nodes = {"step": step, "boundary": plan["boundary"], "budget": plan["budget"], "accounts": plan["accounts"]}
    nodes.update({e["endpoint_id"]: e for e in snapshot["endpoints"]})
    for path, value in case["set"].items():
        parts = path.split("/")
        node = nodes
        for part in parts[:-1]:
            node = node[part]
        node[parts[-1]] = value
    plan["snapshot_digest"] = digest(snapshot)
    return plan, snapshot


def evaluate():
    cases = read_json(ROOT / "evaluation/route-cases.json")
    base = read_json(ROOT / "examples/route-plan.json")
    caps = read_json(ROOT / "examples/capabilities.json")
    rows = []
    for case in cases:
        plan, snapshot = inputs(case, base, caps)
        result = preview(plan, snapshot, utc(case.get("at", "2026-12-04T03:00:10Z")))["steps"][0]
        selected = result["selected"]
        endpoint = selected["endpoint_id"] if selected else None
        expected = case["expect"]
        allowed = endpoint in expected["allow"] and result["decision"] == expected["decision"]
        reason = expected["reason"] in result["reason_codes"]
        row = dict(case_id=case["id"], task=case["task"], split=case["split"], input_digest=digest([plan,snapshot]),
                   expected=expected, actual=result, allowed_hit=allowed, reason_hit=reason,
                   hard_violation=endpoint in expected["forbid"], fixed_endpoint="example-cli",
                   fixed_hit="example-cli" in expected["allow"] and expected["decision"] == "select",
                   fixed_violation="example-cli" in expected["forbid"],
                   passed=allowed and reason and endpoint not in expected["forbid"])
        if case["split"] == "shadow":
            row.update(human_override=None, human_override_reason=None)
        rows.append(row)
    groups = {}
    for split in ("development", "held-out", "shadow", "all"):
        group = [r for r in rows if split == "all" or r["split"] == split]
        counts = Counter(r["actual"]["decision"] for r in group)
        groups[split] = dict(total=len(group), allowed_hits=sum(r["allowed_hit"] for r in group),
                             reasons_correct=sum(r["reason_hit"] for r in group),
                             hard_violations=sum(r["hard_violation"] for r in group),
                             fixed_hits=sum(r["fixed_hit"] for r in group),
                             fixed_violations=sum(r["fixed_violation"] for r in group), manual=counts["manual"],
                             hold=counts["hold"], reconcile=sum("ownership_unresolved" in r["actual"]["reason_codes"]
                                                               for r in group))
    return dict(policy=base["policy_rev"], evidence="fictional offline cases", case_set_digest=digest(cases),
                groups=groups, cases=rows)


if __name__ == "__main__":
    result = evaluate()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if all(r["passed"] for r in result["cases"]) else 1)
