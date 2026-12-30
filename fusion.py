"""Independent variants under a common brief and local, evidence-bound feature choices."""

import json
from pathlib import Path

import assignment
from capabilities import identifier, keys, strings
from cli_views import View, display_options, publish
from discovery import read_object
from handoff import digest, text, validate_fields
from recovery import fingerprint
from runqueue import require


KINDS = {"live": ("Prospective", "事前登记"), "retrospective": ("Retrospective", "事后复盘"),
         "demo": ("Fictional", "虚构示例")}
CHOICES = {"use": ("Used", "采用"), "skip": ("Skipped", "未采用"), "defer": ("Deferred", "暂缓")}
COMMON = ("version", "project", "revision", "goal", "lead", "reviewer")


def hashes(root, names):
    require(all(assignment.relative(n) for n in names), "Use normalized relative evidence paths.")
    try:
        return {name: fingerprint(root / name) for name in sorted(set(names))}
    except RuntimeError as error:
        raise ValueError("Cannot resolve evidence.") from error


def brief_plan(brief, root):
    keys(brief, (*COMMON, "inputs", "accept", "variants", "action"))
    variants = brief["variants"]
    require(strings(variants) and len(variants) >= 2 and
            len(set(v.casefold() for v in variants)) == len(variants), "Give distinct variant IDs.")
    require(strings(brief["accept"], text) and brief["accept"] and brief["action"] in ("draft", "implement"),
            "Specify common acceptance checks and draft or implement.")
    inputs = brief["inputs"]
    require(strings(inputs, assignment.relative) and inputs, "Supply common input files.")
    require(not any(assignment.normalized(name).startswith("variants/") for name in inputs),
            "Keep common inputs outside variants/.")
    files = hashes(root, inputs)
    plan = {k: brief[k] for k in COMMON}
    tasks = []
    for index, variant in enumerate(variants, 1):
        folder = f"variants/{index}"
        tasks.append(dict(id=variant, action=brief["action"], state="open", work=brief["goal"],
                          why="Independent alternative under the same acceptance checks.",
                          read=inputs, files=files, originals=files, write=[folder], resources=[], accept=brief["accept"]))
    require(not {"compare", "merge"}.intersection(v.casefold() for v in variants),
            "Reserve compare and merge for the coordinator.")
    outputs = [v["write"][0] for v in tasks]
    tasks.append(dict(id="compare", state="open", action="inspect", owner=brief["lead"], resources=[],
                      read=inputs + outputs, write=[], depends_on=variants, originals=files,
                      work="Compare every variant with the same checks. Record feature choices and reasons.",
                      why="Keep the original versions separate.", accept=brief["accept"]))
    tasks.append(dict(id="merge", state="open", action=brief["action"], owner=brief["lead"], resources=[],
                      read=inputs + outputs, write=["variants/merged"], depends_on=["compare"], originals=files,
                      work="Integrate selected features and repeat the shared checks.",
                      why="Verify the combined result before review.", accept=brief["accept"]))
    plan.update(tasks=tasks, workers={})
    assignment.validate(plan)
    return plan, digest([brief, files]), files


def check_cost(row):
    if "metrics" not in row:
        return []
    metrics = row["metrics"]
    keys(metrics, ("evidence",), ("elapsed_ms", "cost_minor", "rework"))
    require(len(metrics) > 1 and all(type(v) is int and v >= 0 for k, v in metrics.items() if k != "evidence"),
            "Measured costs, milliseconds and rework must be nonnegative integers.")
    return [metrics["evidence"]]


def record(brief, observations, root):
    """Recompute the same binding on each read, including the shared inputs."""
    _, basis, files = brief_plan(brief, root)
    obs = observations
    keys(obs, ("version", "kind", "variants", "comparison", "choices", "result"), ("basis", "currency", "support"))
    require(text(obs["kind"]) and obs["kind"] in KINDS, "Specify the case origin.")
    if obs["kind"] == "live":
        require(obs.get("basis") == basis, "Live cases require the unchanged original plan basis.")
    else:
        require("basis" not in obs, "Keep retrospective and demo cases separate from planned work.")
    variants = obs["variants"]
    require(isinstance(variants, dict) and set(variants) == set(brief["variants"]), "Check variant coverage.")
    comparison = obs["comparison"]
    validate_fields(comparison, ("method", "evidence", "limits"))
    require(strings(obs.get("support", []), assignment.relative), "Check supporting files.")
    proof = [comparison["evidence"], *obs.get("support", [])]
    runs, artifacts = set(), set()
    for variant in variants.values():
        keys(variant, ("worker", "run", "artifact", "notes"), ("metrics", "model"))
        require(identifier(variant["worker"]) and text(variant["notes"]) and text(variant.get("model", "unknown"))
                and text(variant["run"]) and variant["run"] not in runs, "Check participant and unique run.")
        runs.add(variant["run"])
        path = variant["artifact"]
        require(assignment.relative(path) and assignment.normalized(path) not in artifacts,
                "Each alternative needs a separate original.")
        artifacts.add(assignment.normalized(path))
        proof.extend([path, *check_cost(variant)])

    result = obs["result"]
    keys(result, ("base", "artifact", "check", "next"), ("metrics",))
    require(text(result["base"]) and result["base"] in variants and text(result["next"])
            and assignment.relative(result["artifact"]) and assignment.normalized(result["artifact"]) not in artifacts,
            "Specify a known base, separate integrated file and next observation.")
    proof.extend([result["artifact"], result["check"], *check_cost(result)])
    if "currency" in obs:
        require(identifier(obs["currency"]), "Check the currency.")
    if any("cost_minor" in r.get("metrics", {}) for r in [*variants.values(), result]):
        require(identifier(obs.get("currency")), "Specify the common cost currency.")

    choices = obs["choices"]
    require(isinstance(choices, list) and choices, "Describe the feature choices.")
    seen = set()
    for row in choices:
        keys(row, ("feature", "sources", "decision", "why", "evidence"))
        require(text(row["feature"]) and row["feature"] not in seen and text(row["why"])
                and text(row["decision"]) and row["decision"] in CHOICES, "Check feature, decision and reason.")
        require(strings(row["sources"]) and row["sources"] and set(row["sources"]) <= set(variants),
                "Specify known variant sources once per feature.")
        seen.add(row["feature"])
        proof.append(row["evidence"])
    artifacts.add(assignment.normalized(result["artifact"]))
    require(not artifacts.intersection(assignment.normalized(n) for n in files),
            "Keep candidate outputs separate from the common inputs.")
    files.update(hashes(root, proof))
    return dict(version=1, brief=brief, observations=obs, files=files)


def follow_up(case, feedback, root):
    keys(feedback, ("version", "base_sha256", "result_sha256", "before", "after"))
    require(type(feedback["version"]) is int and feedback["version"] == 1, "Expected version 1 feedback.")
    result = case["observations"]["result"]
    base = case["observations"]["variants"][result["base"]]
    require(feedback["base_sha256"] == case["files"][base["artifact"]], "Feedback is for another base.")
    require(feedback["result_sha256"] == case["files"][result["artifact"]], "Feedback is for another build.")
    for stage in ("before", "after"):
        validate_fields(feedback[stage], ("observation", "evidence"))
    case["feedback"] = feedback
    case["files"].update(hashes(root, [feedback[k]["evidence"] for k in ("before", "after")]))


def verify(snapshot, root):
    keys(snapshot, ("version", "brief", "observations", "files", "digest"), ("feedback",))
    for field in ("brief", "observations"):
        require(isinstance(snapshot[field], dict) and type(snapshot[field].get("version")) is int
                and snapshot[field]["version"] == 1, "Expected a version 1 case component.")
    case = record(snapshot["brief"], snapshot["observations"], root)
    if "feedback" in snapshot:
        follow_up(case, snapshot["feedback"], root)
    require(snapshot["files"] == case["files"] and snapshot["digest"] == digest(case),
            "Evidence or case changed. Reconcile the original before using its conclusions.")
    return case


def summarize(cases):
    groups, seen = {}, set()
    for case in cases:
        brief, obs = case["brief"], case["observations"]
        key = (brief["project"], brief["revision"])
        require(key not in seen, "Use only one snapshot per project and revision.")
        seen.add(key)
        group = groups.setdefault(obs["kind"], dict(cases=0, contributions=[]))
        group["cases"] += 1
        for row in obs["choices"]:
            if row["decision"] == "use":
                group["contributions"].append(dict(project=key[0], revision=key[1], feature=row["feature"],
                                                   sources=row["sources"], workers=[
                                                       obs["variants"][s]["worker"] for s in row["sources"]]))
    return dict(schema="runslip.fusion.v1", advisory_only=True, acceptance="unknown", user_outcome="unknown",
                groups=groups, cases=cases)


def render(data, lang):
    view = View(lang)
    t = view.t
    view.line(t("Feature choices · file checks passed", "同题多解，择优融合 · 文件指纹已核对"))
    for kind, group in data["groups"].items():
        view.field(*KINDS[kind], f'{group["cases"]} ' + t("case(s)", "个案例") +
                   f' · {len(group["contributions"])} ' + t("selected feature(s)", "项采用"))
    for case in data["cases"]:
        b, o = case["brief"], case["observations"]
        view.line(f'{b["project"]} · {b["revision"]} · {t(*KINDS[o["kind"]])}')
        view.field("Goal", "目标", b["goal"])
        view.field("Comparison", "对照", o["comparison"]["method"])
        view.field("Limits", "局限", o["comparison"]["limits"])
        for variant, v in o["variants"].items():
            view.field(variant, variant, f'{v["worker"]} · {v.get("model", "?")} · {v["notes"]}')
        view.field("Base", "底版", o["result"]["base"])
        for row in o["choices"]:
            view.field(*CHOICES[row["decision"]], f'{row["feature"]} ← {view.items(row["sources"])} · {row["why"]}')
        for label, stage in [*o["variants"].items(), (t("Integration", "融合"), o["result"])]:
            m = stage.get("metrics", {})
            if m:
                cost = str(m.get("cost_minor", "?"))
                if "cost_minor" in m:
                    cost += " " + o["currency"]
                view.field("Milliseconds / cost (minor units) / rework", "毫秒 / 最小货币单位 / 返工次数",
                           f'{label} · {m.get("elapsed_ms", "?")} / {cost} / {m.get("rework", "?")}')
        if "feedback" in case:
            for name, zh in (("before", "融合前"), ("after", "融合后")):
                view.field(name, zh, case["feedback"][name]["observation"])
        view.field("Next check", "下一步", o["result"]["next"])
    view.line(t("Unmeasured costs are unknown. Acceptance and user benefit require separate evidence.",
                "未测成本保留未知。签收和用户收益另行核实。"))
    return "\n".join(view.lines)


def command(args):
    root = Path(args.check_root).expanduser().resolve()
    require(root.is_dir() and root != root.parent, "Choose a trusted evidence directory.")
    require(bool(args.out) == bool(args.plan or args.record or args.feedback),
            "Use --out with exactly one of --plan, --record or --feedback.")
    require(not args.out or len(args.case) == 1, "Write one case at a time.")
    inputs = [read_object(path) for path in args.case]
    if args.plan:
        plan, basis, _ = brief_plan(inputs[0], root)
        publish(json.dumps(plan, ensure_ascii=False, indent=2), args.out)
        return json.dumps(dict(plan=args.out, basis=basis, approved=False), ensure_ascii=False)
    if args.record:
        cases = [record(inputs[0], read_object(args.record), root)]
    else:
        cases = [verify(snapshot, root) for snapshot in inputs]
    if args.feedback:
        require("feedback" not in cases[0], "Use the original case for a separate follow-up.")
        follow_up(cases[0], read_object(args.feedback), root)
    data = summarize(cases)
    if args.out:
        snapshot = dict(cases[0], digest=digest(cases[0]))
        publish(json.dumps(snapshot, ensure_ascii=False, indent=2), args.out)
    return render(data, args.lang) if args.format == "text" else json.dumps(data, ensure_ascii=False, indent=2)


def add_commands(commands):
    p = commands.add_parser("fusion", help="plan independent variants or verify feature-level decisions")
    p.add_argument("case", nargs="+", help="brief for --plan/--record, otherwise saved snapshot(s)")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="create an unapproved assign plan")
    mode.add_argument("--record", metavar="OBSERVATIONS", help="bind choices to original and integrated files")
    mode.add_argument("--feedback", metavar="FOLLOWUP", help="attach observations to an existing result")
    p.add_argument("--check-root", required=True, help="trusted directory for all relative evidence paths")
    p.add_argument("--out", help="new private file only")
    display_options(p)
    p.set_defaults(offline_handler=command)
