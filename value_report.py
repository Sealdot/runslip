"""Evaluate independent decisions against a prior plan, without changing any ledger."""

import json
from collections import Counter
from datetime import datetime, timezone

from cli_views import View, display_options, publish
from discovery import read_object
from handoff import text, validate_fields
from runqueue import require
from thread_evidence import exchanges, render_exchanges


COHORTS = {
    "cross_tool": ("Cross-tool", "跨工具接续"),
    "same_tool": ("Same tool", "同工具协作"),
    "replay": ("Replay", "历史回放"),
    "backfill": ("Retrospective entry", "事后补录"),
    "exercise": ("Exercise", "演练"),
}
EFFECTS = ("improved", "unchanged", "worse", "unknown")
CONTACTS = ("reminders", "repeated_explanations", "relays", "repeat_confirmations")
COUNTS = (*CONTACTS, "new_requests", "choices", "permissions", "constraints", "corrected",
          "user_found", "false_alarms", "related_topics", "related_projects", "avoided_runs",
          "duplicate_runs", "missed_checks", "baseline_contacts", "coordination_seconds",
          "baseline_seconds")
STAGES = ("proposed", "delivered", "taken")
RESULT_FIELDS = ("evidence", "found_by", "action", "proof", "reason", "review", "delivery", "acceptance",
                 "user_outcome")
KEY = ("project", "goal", "decision")


def timestamp(value):
    require(text(value), "Expected a timestamp with an offset.")
    parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    require(parsed.tzinfo is not None, "Timestamps need a UTC offset.")
    return parsed


def validate(item, register=False):
    require(isinstance(item, dict) and set(item) <= {*KEY, "cohort", "baseline", "result"}
            and all(text(item.get(k)) for k in KEY) and text(item.get("cohort"))
            and item["cohort"] in COHORTS, "Expected project, goal version, decision and cohort.")
    baseline = item.get("baseline")
    if register:
        require(item["cohort"] in ("cross_tool", "same_tool") and "result" not in item,
                "Only register live decisions before their result.")
        validate_fields(baseline, ("plan", "success", "source"))
        baseline["at"] = datetime.now(timezone.utc).isoformat()
    if "baseline" in item:
        validate_fields(baseline, ("plan", "success", "source", "at"))
        timestamp(baseline["at"])
    if "result" not in item:
        return
    result = item["result"]
    require(isinstance(result, dict) and set(result) <= {*RESULT_FIELDS, "at", "effect", "metrics",
            "safety", "milestones", "from_tool", "to_tool"}
            and result.get("effect", "unknown") in EFFECTS
            and result.get("safety", "unknown") in ("clear", "incident", "unknown")
            and all(text(result[k]) for k in (*RESULT_FIELDS, "from_tool", "to_tool") if k in result),
            "Invalid result fields.")
    observed = timestamp(result.get("at"))
    counts = result.get("metrics", {})
    require(isinstance(counts, dict) and set(counts) <= set(COUNTS)
            and all(type(v) is int and v >= 0 for v in counts.values()), "Expected nonnegative metric counts.")
    stages = result.get("milestones", {})
    require(isinstance(stages, dict) and set(stages) <= {*STAGES, "discovered", "prompt", "unprompted"}
            and ("unprompted" not in stages or stages["unprompted"] is True and "prompt" not in stages),
            "Specify an observed prompt time or explicit unprompted status.")
    times = [timestamp(stages[k]) for k in STAGES if k in stages]
    require(times == sorted(times) and all(timestamp(v) <= observed for k, v in stages.items()
            if k != "unprompted"), "Invalid milestone ordering.")


def evaluate(item):
    result = item.get("result", {})
    stages = result.get("milestones", {})
    baseline = item.get("baseline")
    live = item["cohort"] in ("same_tool", "cross_tool")
    prior = bool(baseline) and (not result or timestamp(baseline["at"]) < timestamp(result["at"]))
    # Logging the outcome late cannot turn an after-the-fact plan into a prior comparison.
    if prior and "discovered" in stages:
        prior = timestamp(baseline["at"]) < timestamp(stages["discovered"])
    proactive = {}
    for key in STAGES:
        if key in stages:
            if baseline and timestamp(stages[key]) <= timestamp(baseline["at"]):
                prior = False
            if "prompt" in stages:
                proactive[key] = timestamp(stages[key]) < timestamp(stages["prompt"])
            elif stages.get("unprompted"):
                proactive[key] = True
    missing = [k for k in ("evidence", "action", "proof", "reason", "review") if not result.get(k)]
    if item["cohort"] == "cross_tool":
        if not (result.get("from_tool") and result.get("to_tool")
                and result["from_tool"].strip().casefold() != result["to_tool"].strip().casefold()
                and "taken" in stages):
            missing.append("cross_tool_takeover")
    if not prior:
        missing.append("prior_baseline")
    effect = result.get("effect", "unknown") if not missing and live else "unknown"
    if effect == "improved" and baseline["plan"].strip() == result["action"].strip():
        effect = "unchanged"
    if effect == "improved":
        if result.get("safety") != "clear":
            missing.append("safety_check")
        if "discovered" not in stages or "found_by" not in result:
            missing.append("discovery_source")
        if missing:
            effect = "unknown"
    metrics = result.get("metrics", {})
    contacts = sum(metrics[k] for k in CONTACTS) if all(k in metrics for k in CONTACTS) else None
    return dict(**item, eligible=live and prior, verified_effect=effect, missing=missing,
                before_prompt=proactive, contacts=contacts)


def report(records, snapshots=()):
    # A frozen registration can be paired with its completed copy. Never silently
    # combine two different baselines, outcomes or cohort labels for one decision.
    unique = {}
    for item in records:
        validate(item)
        key = tuple(item[k].strip() for k in KEY)
        if key in unique:
            old = unique[key]
            require(old["cohort"] == item["cohort"] and old.get("baseline") == item.get("baseline")
                    and ("result" not in old or "result" not in item or old["result"] == item["result"]),
                    "Conflicting decision records.")
            if "result" in old:
                continue
        unique[key] = item
    # A two-sided exchange can document use without a relay job. Never fabricate a
    # baseline, overwrite the author's outcome, or count the same decision twice.
    links = exchanges(snapshots)
    for link in links:
        if "read" not in link["evidence"]:
            continue
        key = tuple(link[k] for k in KEY)
        original = unique.setdefault(key, dict(zip(KEY, key), cohort="same_tool"))
        require(original["cohort"] in ("same_tool", "cross_tool"),
                "Do not merge live exchanges with replays, backfills or exercises.")
    rows = [evaluate(item) for item in unique.values()]
    groups = {}
    for name in COHORTS:
        group = [row for row in rows if row["cohort"] == name]
        if not group:
            continue
        eligible = [row for row in group if row["eligible"]]
        effects = Counter(row["verified_effect"] for row in eligible)
        results = [row.get("result", {}) for row in group]
        metrics = [result.get("metrics", {}) for result in results]
        totals = {}
        for key in COUNTS:
            values = [m[key] for m in metrics if key in m]
            if values:
                totals[key] = dict(total=sum(values), measured=len(values))
        pairs = [(r["contacts"], r["result"]["metrics"]["baseline_contacts"]) for r in eligible
                 if r["contacts"] is not None and "baseline_contacts" in r["result"]["metrics"]]
        timing = [r.get("result", {}).get("metrics", {}) for r in eligible]
        seconds = [m["coordination_seconds"] - m["baseline_seconds"] for m in timing
                   if "coordination_seconds" in m and "baseline_seconds" in m]
        groups[name] = dict(records=len(group), registered=len(eligible), excluded=len(group)-len(eligible),
                            effects={k: effects[k] for k in EFFECTS}, metrics=totals,
                            incidents=sum(r.get("safety") == "incident" for r in results),
                            safety_unknown=sum(r.get("safety", "unknown") == "unknown" for r in results),
                            before_prompt={key: dict(observed=sum(key in r["before_prompt"] for r in group),
                                                     count=sum(r["before_prompt"].get(key, False) for r in group))
                                           for key in STAGES},
                            contact_pairs=len(pairs), contact_delta=sum(a-b for a, b in pairs) if pairs else None,
                            time_pairs=len(seconds), coordination_delta_seconds=sum(seconds) if seconds else None)
    output = dict(schema="runslip.value.v1", advisory_only=True, cohorts=groups, decisions=rows)
    if snapshots:
        output["exchanges"] = links
    return output


def render(data, lang):
    view = View(lang)
    t = view.t
    view.line(t("Decision evidence · no approval or dispatch", "决策依据 · 不代签、不派单"))
    if "exchanges" in data:
        render_exchanges(view, data["exchanges"])
    for name, group in data["cohorts"].items():
        view.line(t(*COHORTS[name]))
        view.field("Records", "独立记录", group["records"])
        view.field("Verified improvements / prior decisions", "已核实改善／事前登记",
                   f'{group["effects"]["improved"]}/{group["registered"]}' if group["registered"] else "—")
        view.field("Unchanged / worse / unknown", "无变化／恶化／未知",
                   " / ".join(str(group["effects"][k]) for k in EFFECTS[1:]))
        view.field("Excluded", "未计入", group["excluded"])
        view.field("Incidents / unchecked", "异常／安全性未核", f'{group["incidents"]} / {group["safety_unknown"]}')
        view.field("Before prompt / known (proposed, delivered, taken)", "追问前／已知（提出、送达、接手）",
                   " · ".join(f'{v["count"]}/{v["observed"]}' if v["observed"] else "—"
                              for v in group["before_prompt"].values()))
        view.field("Contacts vs baseline (pairs)", "协调次数变化（配对数）",
                   f'{group["contact_delta"]:+d} ({group["contact_pairs"]})' if group["contact_pairs"] else "—")
        view.field("Coordination seconds vs baseline (pairs)", "人工协调秒数变化（配对数）",
                   f'{group["coordination_delta_seconds"]:+d} ({group["time_pairs"]})' if group["time_pairs"] else "—")
    for row in data["decisions"]:
        r = row.get("result", {})
        effect = row["verified_effect"]
        view.line(" · ".join([*(row[k] for k in KEY), t(effect, {
            "unchanged": "无变化", "worse": "恶化", "improved": "改善", "unknown": "未知"}[effect])]))
        for key, en, zh in (("plan", "Baseline", "原计划"), ("action", "Action", "实做"),
                            ("evidence", "Evidence", "新增证据"), ("proof", "Action record", "行动记录"),
                            ("reason", "Reason", "判断依据"), ("delivery", "Delivery", "交付"),
                            ("acceptance", "Review", "签收"), ("user_outcome", "User outcome", "用户收益")):
            source = row.get("baseline", {}) if key == "plan" else r
            view.field(en, zh, source.get(key, "—"))
    return "\n".join(view.lines)


def command(args):
    require(args.files or args.threads, "Supply decisions or --threads FILE.")
    require(not (args.register and args.threads), "Register decisions before consulting thread evidence.")
    records = []
    for path in args.files:
        data = read_object(path)
        require(set(data) == {"version", "decisions"} and isinstance(data["decisions"], list),
                "Expected version 1 and a decisions array.")
        records.extend(data["decisions"])
    if args.register:
        require(records and args.out and args.format == "json", "Use --register with --out and JSON output.")
        for item in records:
            validate(item, register=True)
        report(records)
        output = dict(version=1, decisions=records)
    else:
        output = report(records, [read_object(path) for path in args.threads])
    body = render(output, args.lang) if args.format == "text" else json.dumps(output, ensure_ascii=False, indent=2)
    return publish(body + "\n", args.out)


def add_commands(commands):
    p = commands.add_parser("value-report", help="compare recorded decisions with pre-registered alternatives")
    p.add_argument("files", nargs="*", help="private decision observations")
    p.add_argument("--threads", action="append", default=[], metavar="FILE",
                   help="join references from selected conversations (repeat for updates)")
    p.add_argument("--register", action="store_true", help="timestamp new baselines before reading results")
    p.add_argument("--out", help="export to a new local file")
    display_options(p)
    p.set_defaults(offline_handler=command)
