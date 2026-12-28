"""Deterministic routing over a plan, a capability snapshot and an explicit clock."""

from datetime import datetime, timezone
from pathlib import PurePosixPath

from capabilities import (ACTIONS, EFFORTS, digest, identifier, inventory, keys, known, natural,
                          read_json, strings, utc)
from runqueue import require


POLICY = "offline-1"


def file_name(value):
    p = PurePosixPath(value)
    return (bool(value) and str(p) == value and not p.is_absolute() and value != "." and
            ".." not in p.parts and "\\" not in value and ":" not in value)


def validate(plan):
    keys(plan, ("schema", "queue_id", "project_id", "plan_id", "revision", "snapshot_id", "snapshot_digest",
                "manifest_digest", "policy_rev", "accounts", "boundary", "budget", "steps"))
    require(plan["schema"] == "runslip.route-plan.v1" and plan["policy_rev"] == POLICY, "Unknown route policy.")
    require(all(identifier(plan[k]) for k in ("queue_id", "project_id", "plan_id", "snapshot_id"))
            and natural(plan["revision"]) and plan["revision"] > 0, "Invalid plan identity.")
    for key in ("snapshot_digest", "manifest_digest"):
        value = plan[key]
        require(isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value),
                "Expected a SHA-256 digest.")
    accounts = plan["accounts"]
    require(isinstance(accounts, dict) and all(identifier(k) and identifier(v) for k, v in accounts.items()),
            "List approved endpoint and account scopes.")
    b = plan["boundary"]
    keys(b, ("workspace", "read", "write", "actions", "egress", "resources", "local_only", "foreground", "ownership"))
    require(isinstance(b["workspace"], str) and b["workspace"].strip() and strings(b["read"], file_name)
            and strings(b["write"], file_name) and strings(b["actions"], ACTIONS.__contains__)
            and strings(b["egress"]) and strings(b["resources"]) and type(b["local_only"]) is bool
            and type(b["foreground"]) is bool and b["ownership"] in ("clear", "busy", "unknown"), "Invalid boundary.")
    budget = plan["budget"]
    keys(budget, ("kinds", "cap_minor", "currency"))
    require(strings(budget["kinds"], ("subscription", "credits", "api_metered", "local").__contains__)
            and natural(budget["cap_minor"]) and identifier(budget["currency"]), "Invalid budget.")
    require(isinstance(plan["steps"], list) and plan["steps"], "Give steps in dependency order.")
    seen = set()
    producers = set()
    reviewers = set()
    for step in plan["steps"]:
        keys(step, ("id", "role", "owner", "depends_on", "action", "endpoints", "model", "effort",
                    "hard_effort"), ("fallback_efforts", "effort_map"))
        require(identifier(step["id"]) and step["id"] not in seen and identifier(step["owner"])
                and strings(step["depends_on"]) and set(step["depends_on"]) <= seen, "Invalid step or dependency.")
        seen.add(step["id"])
        roles = {"planner": {"plan"}, "writer": {"draft"},
                 "implementer": {"inspect", "implement"}, "tester": {"inspect", "test"},
                 "ops": {"inspect", "test"}, "independent_reviewer": {"audit"}}
        role = step["role"]
        require(isinstance(role, str) and role in roles and isinstance(step["action"], str)
                and step["action"] in roles[role], "Action does not match role.")
        (reviewers if role == "independent_reviewer" else producers).add(step["owner"])
        endpoints = step["endpoints"]
        require(isinstance(endpoints, dict) and endpoints and all(identifier(k) and natural(v)
                for k, v in endpoints.items()), "Provide endpoint priorities.")
        require((step["model"] is None or identifier(step["model"])) and step["effort"] in ("low","medium","high","none")
                and type(step["hard_effort"]) is bool and strings(step.get("fallback_efforts", []), EFFORTS.__contains__),
                "Invalid model or effort policy.")
        maps = step.get("effort_map", {})
        require(isinstance(maps, dict) and all(k in endpoints and isinstance(v, dict) and
                all(i in EFFORTS and identifier(n) for i, n in v.items()) for k, v in maps.items()),
                "Invalid native effort mapping.")
    require(producers.isdisjoint(reviewers), "Independent reviewer cannot own implementation, tests or planning steps.")
    digest(plan)


def evaluate_endpoint(ep, step, plan, now, *, remaining_budget=None):
    name = ep["endpoint_id"]
    fact = lambda key: known(ep, key, now)
    mode = ep["mode"]
    bound = plan["boundary"]
    reasons = []
    if not utc(ep["observed_at"]) <= now < utc(ep["expires_at"]):
        reasons.append("snapshot_stale")
    if plan["accounts"].get(name) is None or plan["accounts"][name] != ep["account_scope"]:
        reasons.append("account_scope_mismatch")
    if fact("installed") is not True:
        reasons.append("endpoint_unverified")
    if fact("run_owner") != "clear" or fact("resource_owner") != "clear" or bound["ownership"] != "clear":
        reasons.append("ownership_unresolved")
    if step["action"] not in bound["actions"] or step["action"] not in (fact("actions") or []):
        reasons.append("action_denied")
    if step["action"] == "implement" and (not bound["write"] or fact("workspace_write") is not True):
        reasons.append("workspace_write_denied")
    local = fact("local_only")
    if local is not True and (local is None or bound["local_only"] or fact("destination") not in bound["egress"]):
        reasons.append("egress_denied")
    cost = fact("cost_minor")
    budget = plan["budget"]
    billing = fact("billing")
    if (billing not in budget["kinds"] or cost is None or cost > budget["cap_minor"] or
            (cost and fact("cost_currency") != budget["currency"]) or
            (billing == "api_metered" and not budget["cap_minor"])):
        reasons.append("budget_unapproved")
    elif remaining_budget is not None and cost > remaining_budget:
        reasons.append("plan_budget_exceeded")
    model, effort = None, None
    preference = 0
    if mode in ("script", "manual"):
        if mode == "script" and not bound["foreground"]:
            headless = fact("headless")
            if headless is not True:
                reasons.append("foreground_denied" if headless is False else "headless_unknown")
        if step["model"] is not None or step["hard_effort"] and step["effort"] != "none":
            reasons.append("required_effort_unsupported")
    else:
        if fact("signed_in") is not True:
            reasons.append("entitlement_unverified")
        if fact("headless") is not True:
            reasons.append("headless_unknown")
        quota = fact("quota")
        needs_quota = mode != "fixture" or billing != "local"
        if needs_quota and (not quota or quota["remaining"] <= 0 or (quota["reset_at"] and utc(quota["reset_at"]) <= now)):
            reasons.append("quota_unavailable")
        models = fact("models") or {}
        model = step["model"]
        if model is None or model not in models or fact("model_pin") is not True:
            reasons.append("model_unverified")
        if step["effort"] != "none":
            intents = [step["effort"]]
            if not step["hard_effort"]:
                intents.extend(step.get("fallback_efforts", []))
            mapping = step.get("effort_map", {}).get(name, {})
            for index, intent in enumerate(intents):
                native = mapping.get(intent, intent)
                if fact("effort_pin") is True and native in models.get(model, []):
                    effort, preference = native, index
                    break
            if effort is None:
                reasons.append("required_effort_unsupported")
    if reasons:
        return None, reasons
    wait = fact("wait_seconds")
    ordering = (preference, step["endpoints"][name], cost, wait if wait is not None else float("inf"), name)
    choice = dict(endpoint_id=name, account_scope=ep["account_scope"], mode=mode, model=model, effort=effort,
                  cost_minor=cost, effort_fallback=preference > 0)
    return (ordering, choice), []


def preview(plan, snapshot, now, *, explain_alternatives=False):
    validate(plan)
    inventory(snapshot)
    require(plan["snapshot_id"] == snapshot["snapshot_id"] and plan["snapshot_digest"] == digest(snapshot),
            "Snapshot differs from the pinned plan.")
    endpoints = {e["endpoint_id"]: e for e in snapshot["endpoints"]}
    results = []
    held = set()
    total = 0
    for step in plan["steps"]:
        eligible, excluded = [], {}
        remaining = plan["budget"]["cap_minor"] - total
        for name in sorted(step["endpoints"]):
            if name not in endpoints:
                excluded[name] = ["endpoint_missing"]
                continue
            choice, why = evaluate_endpoint(endpoints[name], step, plan, now, remaining_budget=remaining)
            if why:
                excluded[name] = why
            else:
                eligible.append(choice)
        eligible.sort(key=lambda item: item[0])
        chosen = eligible[0][1] if eligible else None
        reasons = []
        if held.intersection(step["depends_on"]):
            reasons.append("dependency_on_hold")
        if not chosen:
            reasons.extend(sorted({code for codes in excluded.values() for code in codes}))
        if reasons:
            held.add(step["id"])
            decision, chosen = "hold", None
        else:
            total += chosen["cost_minor"]
            decision = "manual" if chosen["mode"] == "manual" else "select"
            reasons = ["manual_handoff" if decision == "manual" else "verified_access"]
            if chosen["effort"]:
                reasons.append("supported_effort")
                if chosen["effort_fallback"]:
                    reasons.append("approved_effort_fallback")
        results.append(dict(step=step["id"], role=step["role"], owner=step["owner"], depends_on=step["depends_on"],
                            action=step["action"], decision=decision, selected=chosen, excluded=excluded, reason_codes=reasons))
        if explain_alternatives:
            results[-1]["alternatives"] = [item[1] for item in eligible[1:]] if chosen else []
            results[-1]["remaining_minor"] = remaining
            if chosen and len(eligible) > 1:
                keys = ("effort", "priority", "cost", "wait", "id")
                results[-1]["ranked_by"] = next(k for k, a, b in zip(keys, eligible[0][0], eligible[1][0]) if a != b)
    return dict(queue_id=plan["queue_id"], project_id=plan["project_id"], plan_id=plan["plan_id"], revision=plan["revision"],
                manifest_digest=plan["manifest_digest"], boundary=plan["boundary"], budget=plan["budget"],
                plan_digest=digest(plan), snapshot_id=snapshot["snapshot_id"], snapshot_digest=digest(snapshot),
                policy_rev=POLICY, decision="hold" if held else "ready", steps=results, cost_minor=total)


def show(args):
    now = utc(args.at) if args.at else datetime.now(timezone.utc)
    from capabilities import has_fixture_facts
    snapshot = read_json(args.snapshot)
    human = args.format == "text"
    plan = read_json(args.plan)
    result = preview(plan, snapshot, now, explain_alternatives=human)
    if human:
        result["uses_fixture_facts"] = has_fixture_facts(snapshot)
        result["accounts"] = plan["accounts"]
    return result


def add_commands(commands):
    from cli_views import display_options
    p = commands.add_parser("route-preview", help="explain offline routing without opening a ledger")
    p.add_argument("plan")
    p.add_argument("--snapshot", required=True)
    p.add_argument("--at", help="fixed UTC clock for replay (preview only)")
    display_options(p)
    p.set_defaults(offline_handler=show)
