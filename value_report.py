"""Evaluate independent decisions against a prior plan, without changing any ledger."""

import json
import re
from collections import Counter
from datetime import datetime, timezone

from cli_views import View, display_options, publish
from discovery import read_object
from handoff import ACTIONS, USER_ACTIONS, text, validate_fields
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
TOKEN_METRICS = ("cached_input_tokens", "uncached_input_tokens", "output_tokens")
COUNTS = (*CONTACTS, *TOKEN_METRICS, *("baseline_" + key for key in TOKEN_METRICS), "new_requests", "choices", "permissions", "constraints", "corrected",
          "user_found", "false_alarms", "related_topics", "related_projects", "avoided_runs",
          "duplicate_runs", "missed_checks", "baseline_contacts", "coordination_seconds",
          "baseline_seconds")
STAGES = ("proposed", "delivered", "taken")
RESULT_FIELDS = ("evidence", "found_by", "action", "proof", "reason", "review", "delivery", "acceptance",
                 "user_outcome")
KEY = ("project", "goal", "decision")
SIGNAL_FIELDS = {
    "gap": ("next",),
    "authorize": ("question", "if_wait"),
    "decide": ("question", "if_wait"),
    "running": ("proof",),
    "handled": ("proof",),
    "wait": ("trigger",),
    "stop": ("trigger",),
}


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
        measured = [row["result"]["metrics"] for row in eligible
                    if not row["missing"] and row["result"].get("safety") == "clear"
                    and all(k in row["result"].get("metrics", {}) and "baseline_" + k in row["result"]["metrics"]
                            for k in TOKEN_METRICS)]
        token_delta = {k: sum(m[k] - m["baseline_" + k] for m in measured) for k in TOKEN_METRICS}
        groups[name] = dict(token_pairs=len(measured), token_delta=token_delta if measured else None,
                            records=len(group), registered=len(eligible), excluded=len(group)-len(eligible),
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
        if group["token_pairs"]:
            view.field("Token change (cached / uncached / output)", "Token 变化（缓存输入／非缓存输入／输出）",
                       " / ".join(f'{v:+d}' for v in group["token_delta"].values()) + f' ({group["token_pairs"]})')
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


def next_view(records, signals):
    """Match one current judgment per registration, independently of outcome scoring."""
    baselines = {}
    for item in records:
        validate(item)
        require(item["cohort"] in ("same_tool", "cross_tool") and "baseline" in item and "result" not in item,
                "Use only live registrations without results for --next.")
        key = tuple(item[k] for k in KEY)
        require(all(s == s.strip() for s in key) and key not in baselines,
                "Expected unique, unpadded registration keys.")
        baselines[key] = item["baseline"]
    require(baselines, "Supply at least one registered baseline for --next.")

    matched = {}
    for signal in signals:
        state = signal.get("state") if isinstance(signal, dict) else None
        require(text(state) and state in SIGNAL_FIELDS, "Unknown decision signal state.")
        validate_fields(signal, (*KEY, "evidence", "basis", "owner", "state", "reason", *SIGNAL_FIELDS[state]))
        key = tuple(signal[k] for k in KEY)
        require(key in baselines, "No registration for this project, goal version and decision.")
        require(key not in matched, "Duplicate or conflicting signals for one decision.")
        require(re.fullmatch(r"[\w./:-]+@[\w.:-]+", signal["evidence"])
                and signal["basis"] == signal["evidence"],
                "Check the current evidence ID@revision and reassess stale judgments.")
        if state == "running":
            require(re.fullmatch(r"run:[\w./@:-]+", signal["proof"]), "Expected a run:ID execution record.")
        if state == "handled":
            require(re.fullmatch(r"(action|decision):[\w./@:-]+", signal["proof"]),
                    "Expected an action:ID or decision:ID record.")
        matched[key] = signal

    # Keep registration order within each group. A user question must not hide
    # an independent check already within the original owner's authority.
    gaps, questions, inactive = [], [], []
    for key, baseline in baselines.items():
        if key not in matched:
            continue
        signal = matched[key]
        if signal["state"] in USER_ACTIONS or signal["state"] == "gap":
            target = gaps if signal["state"] == "gap" else questions
            target.append(dict(signal, plan=baseline["plan"], source=baseline["source"], until=baseline["success"]))
        else:
            inactive.append(signal)
    return dict(schema="runslip.value.next.v1", advisory_only=True,
                recommendation=next(iter(gaps or questions), None), user_decisions=questions,
                gap_count=len(gaps), unverified_count=len(baselines) - len(matched), inactive=inactive)


def render_next(data, lang):
    view = View(lang)
    t = view.t
    first = data["recommendation"]
    missing = data["unverified_count"]
    if missing:
        view.line(t(f"{missing} unverified. Without current signals, the need for action remains unknown.",
                    f"未核实 {missing} 项。缺少当前信号，尚不能判断这些事项是否需要接续。"))
    if not first:
        if not missing:
            view.line(t("No additional action. Revisit on new evidence.", "暂无需追加的行动，有新证据再看。"))
        rows = [s for s in data["inactive"] if s["state"] in ("wait", "stop")][:1]
    else:
        rows = ([first] if first["state"] == "gap" else []) + data["user_decisions"]
    for row in rows:
        state = row["state"]
        if state in USER_ACTIONS and row == data["user_decisions"][0]:
            view.line(t("For the user to decide", "需用户决定"))
        label = t("Verify the missing evidence", "补核原成功条件") if state == "gap" else t(*ACTIONS[state])
        if row == first:
            label = t("First recommendation", "首选建议") + " · " + label
        view.line(" · ".join([label, *(row[k] for k in KEY)]))
        for key, en, zh in (("plan", "Original plan", "原计划"), ("source", "Source", "原出处"),
                            ("evidence", "Evidence", "证据版本"), ("reason", "Reason", "依据"),
                            ("owner", "Original owner", "原负责人"), ("next", "Next step", "下一步"),
                            ("question", "Question", "待决定"), ("if_wait", "If deferred", "暂不决定的影响"),
                            ("until", "Success criterion", "原成功条件"), ("trigger", "Revisit when", "再看条件")):
            if key in row:
                view.field(en, zh, row[key])
    return "\n".join(view.lines)


def command(args):
    require(args.files or args.threads, "Supply decisions or --threads FILE.")
    require(not (args.register and args.threads), "Register decisions before consulting thread evidence.")
    require(not (args.next and args.threads), "Use --next with registrations only, without --threads.")
    require(not args.signals or (args.next and len(args.signals) == 1), "Use one --signals FILE with --next.")
    records = []
    for path in args.files:
        data = read_object(path)
        require(set(data) == {"version", "decisions"} and isinstance(data["decisions"], list),
                "Expected version 1 and a decisions array.")
        records.extend(data["decisions"])
    if args.next:
        snapshot = read_object(args.signals[0]) if args.signals else {"version": 1, "signals": []}
        require(set(snapshot) == {"version", "signals"} and isinstance(snapshot["signals"], list),
                "Expected version 1 and a signals array.")
        output = next_view(records, snapshot["signals"])
    elif args.register:
        require(records and args.out and args.format == "json", "Use --register with --out and JSON output.")
        for item in records:
            validate(item, register=True)
        report(records)
        output = dict(version=1, decisions=records)
    else:
        output = report(records, [read_object(path) for path in args.threads])
    renderer = render_next if args.next else render
    body = renderer(output, args.lang) if args.format == "text" else json.dumps(output, ensure_ascii=False, indent=2)
    return publish(body + "\n", args.out)


def add_commands(commands):
    p = commands.add_parser("value-report", help="compare recorded decisions with pre-registered alternatives")
    p.add_argument("files", nargs="*", help="private decision observations")
    p.add_argument("--threads", action="append", default=[], metavar="FILE",
                   help="join references from selected conversations (repeat for updates)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--register", action="store_true", help="timestamp new baselines before reading results")
    mode.add_argument("--next", action="store_true", help="show one pre-delivery recommendation and user decisions")
    p.add_argument("--signals", action="append", metavar="FILE", help="current verified facts for --next")
    p.add_argument("--out", help="export to a new local file")
    display_options(p)
    p.set_defaults(offline_handler=command)
