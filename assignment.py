"""Assess one project's next independent handoffs. No provider or queue writes."""

import sqlite3
import unicodedata
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from capabilities import (digest, discover, effective, identifier, inventory, keys, read_json,
                          strings, utc)
from cli_views import View, display_options
from handoff import SHA, check_files, text
from route_policy import file_name
from runqueue import require


# A successful read is not evidence of permission to edit files or run a test.
ROLES = {"plan": ("planner", "read"), "inspect": ("analyst", "read"), "draft": ("writer", "read"),
         "implement": ("implementer", "read", "write"), "test": ("tester", "read", "run"),
         "audit": ("independent_reviewer", "read")}
STATES = ("open", "owned", "coupled", "waiting", "done")


def relative(value):
    return text(value) and "\0" not in value and file_name(value)


def validate(plan):
    keys(plan, ("version", "project", "revision", "goal", "lead", "reviewer", "workers", "tasks"))
    require(type(plan["version"]) is int and plan["version"] in (1, 2) and text(plan["goal"])
            and all(identifier(plan[k]) for k in ("project", "revision", "lead", "reviewer")),
            "Expected a version 1 or 2 project, revision, goal, lead and designated reviewer.")
    workers = plan["workers"]
    require(isinstance(workers, dict) and all(identifier(k) for k in workers), "Invalid worker inventory.")
    for worker in workers.values():
        keys(worker, ("observed_at", "expires_at", "ready", "proof", "blocked", "allow"))
        require(utc(worker["observed_at"]) < utc(worker["expires_at"]) and type(worker["ready"]) is bool,
                "Check worker availability and expiry.")
        for field in ("proof", "blocked", "allow"):
            items = worker[field]
            require(isinstance(items, dict) and all(identifier(k) and text(v) for k, v in items.items()),
                    "Supply evidence or scope references indexed by skill or task ID.")
    require(isinstance(plan["tasks"], list) and plan["tasks"], "List the actual work in priority order.")
    seen = set()
    for task in plan["tasks"]:
        keys(task, ("id", "action", "work", "state", "why", "read", "write", "resources"),
             ("accept", "depends_on", "skills", "prefer", "files", "originals", "owner", "benefit", "cost"))
        require(("benefit" in task) == ("cost" in task)
                and all(type(task[k]) is int and task[k] >= 0 for k in ("benefit", "cost") if k in task),
                "Provide both benefit and cost as nonnegative integers in the same unit.")
        require("owner" not in task or identifier(task["owner"]), "Invalid task owner.")
        require(identifier(task["id"]) and task["id"] not in seen and text(task["work"]) and text(task["why"])
                and task["state"] in STATES and text(task["action"]) and task["action"] in ROLES,
                "Invalid task, reason, action or state.")
        require(all(strings(task.get(k, [])) for k in ("resources", "depends_on", "skills", "prefer"))
                and set(task.get("depends_on", [])) <= seen, "Invalid skills, resources or dependency order.")
        require(all(strings(task[k], relative) for k in ("read", "write")), "Use relative, normalized paths.")
        require(strings(task.get("accept", []), text), "Give observable acceptance conditions.")
        for field in ("files", "originals"):
            if field in task:
                hashes = task[field]
                require(isinstance(hashes, dict) and hashes and all(relative(k) and text(v)
                        and SHA.fullmatch(v) for k, v in hashes.items()), "Invalid file binding or SHA-256.")
                if field == "files":
                    require(set(hashes) == set(task["read"]), "Bind all and only this task's inputs.")
        seen.add(task["id"])
    require(all(set(w["allow"]) <= seen for w in workers.values()), "Unknown task in permission scope.")


def normalized(path):
    return unicodedata.normalize("NFC", path).casefold() + "/"


def overlap(a, b):
    if set(a["resources"]) & set(b["resources"]):
        return True
    for first, other in ((a, b), (b, a)):
        for w in first["write"]:
            for f in other["read"] + other["write"]:
                x, y = normalized(w), normalized(f)
                if x.startswith(y) or y.startswith(x):
                    return True
    return False


def match(worker, task, needs, endpoint, now):
    if not worker:
        return ["unverified"]
    reasons = []
    start = utc(worker["observed_at"])
    if not start <= now < min(utc(worker["expires_at"]), start + timedelta(minutes=15)):
        reasons.append("stale")
    if not worker["ready"]:
        reasons.append("unavailable")
    if task["id"] not in worker["allow"]:
        reasons.append("unauthorized")
    checks = {"signed_in": bool, "headless": bool, "actions": lambda v: task["action"] in v,
              "run_owner": lambda v: v == "clear", "resource_owner": lambda v: v == "clear",
              "quota": lambda v: v["remaining"] > 0 and (not v["reset_at"] or utc(v["reset_at"]) > now)}
    if "write" in needs:
        checks["workspace_write"] = bool
    # Local discovery supplies installation only. Explicit negative observations win
    # over a coordinator's scoped assessment; never infer access from PATH.
    for key, accepts in checks.items():
        fact = effective(endpoint, key, now)
        if (fact["conflict"] or fact["state"] in ("unsupported", "stale")
                or fact["value"] is not None and not accepts(fact["value"])):
            reasons.append("inventory:" + key)
    for skill in sorted(needs):
        if skill in worker["blocked"]:
            reasons.append("blocked:" + skill)
        elif skill not in worker["proof"]:
            reasons.append("unproven:" + skill)
    return reasons


def job_id(plan, task):
    return "rs-" + digest([plan["project"], plan["revision"], task])[:24]


def existing(path, plan):
    # Query just the stable IDs for this project revision. No event bodies or notes.
    with closing(sqlite3.connect(Path(path).expanduser().resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        result = {}
        for task in plan["tasks"]:
            key = job_id(plan, task["id"])
            row = db.execute("SELECT phase FROM jobs WHERE id=?", (key,)).fetchone()
            if row:
                result[task["id"]] = dict(id=key, phase=row[0])
        return result


def verify_inputs(files, directory):
    root = Path(directory).expanduser().resolve(strict=True)
    require(root.is_dir() and root != root.parent, "Select a specific directory.")
    paths = {str(root / k): v for k, v in files.items()}
    return all(s == "match" for s in check_files(paths, [root]).values())


def seats(candidate):
    name = candidate["worker"]
    for n in range(candidate.get("capacity", 1)):
        yield name if not n else (name, n)


def weight(candidate):
    return candidate.get("weight", len(candidate["preferred"]))


def offer(row, taken):
    """Add a task without dropping an earlier one. Maximize total match weight.

    Each edge goes from a task to a qualified worker. Replacing a provisional
    match costs its score and moves its task to the next edge. At most one
    edge per worker is useful. Strict improvements keep equal matches stable.
    """
    frontier = [(row, [], 0)]
    best, winner = {}, None
    for _ in range(len(taken) + 1):
        following = []
        for task, path, score in frontier:
            for candidate, name in ((c, seat) for c in task["eligible"] for seat in seats(c)):
                gain = score + weight(candidate)
                if name in best and best[name] >= gain:
                    continue
                best[name] = gain
                chain = path + [(task, candidate, name)]
                if name in taken:
                    previous, old = taken[name]
                    following.append((previous, chain, gain - weight(old)))
                elif winner is None or gain > winner[0]:
                    winner = gain, chain
        if not following:
            break
        frontier = following
    if not winner:
        return False
    for task, candidate, name in winner[1]:
        taken[name] = task, candidate
        task.update(decision="offer", selected=candidate["worker"])
    return True


def assess(plan, snapshot, now, relay=None, source_root=None, receipts=None, *, knowledge=None, check_root=None,
           adaptive=None, draft_review=False):
    import context_store
    import context_sync
    from adaptive import Policy
    from task_intake import IMAGE, dependency_gap, missing_ui_review, ui_authors, ui_inspection
    validate(plan)
    review = missing_ui_review(plan)
    tasks = plan["tasks"] + ([review] if review else [])
    # A structural draft may be needed before the coordinator can rebind the
    # archive. Never use another edition to match workers or authorize a card.
    refresh = False
    try:
        access = context_sync.eligibility(knowledge, plan, check_root)
    except context_store.PlanMismatch:
        if not review:
            raise
        refresh = True
        access = None
    inventory(snapshot)
    policy = Policy(adaptive, plan, now, knowledge) if adaptive is not None and not refresh else None
    local = {}
    for ep in snapshot["endpoints"]:
        fact = effective(ep, "installed", now)
        if fact["value"] is True and not fact["conflict"] and ep["mode"] in ("provider", "fixture"):
            local[ep["endpoint_id"]] = ep
    prior = existing(relay, dict(plan, tasks=tasks)) if relay else {}
    for key, receipt in (receipts or {}).items():
        prior.setdefault(key, receipt)
    if refresh:
        import context_feedback
        sessions, _ = context_feedback.history(knowledge, now)
        job = job_id(plan, review["id"])
        require(review["id"] not in prior and not any(
            data["job"] == job for session in sessions.values() for data in session["seen"]),
            f"Reconcile the existing UI review {job} before refreshing the plan. Do not resend.")
        require(draft_review, "Knowledge is bound to another plan. Independent UI review pending. "
                "Use assign with --review-plan NEW.json, check inputs and permissions, "
                "then context-init, context-save and rerun assign. No offers made.")
    if policy:
        for item in tasks:
            key = job_id(plan, item["id"])
            if key in policy.registered and item["state"] != "done":
                prior.setdefault(item["id"], dict(id=key, phase="review", worker=policy.registered[key]))
    lead, reviewer, workers = plan["lead"], plan["reviewer"], plan["workers"]
    active = [t for t in plan["tasks"] if t["state"] in ("owned", "coupled") or t["id"] in prior
              and prior[t["id"]]["phase"] not in ("closed", "cancelled")]
    completed = {t["id"] for t in plan["tasks"] if t["state"] == "done"
                 and (t["id"] not in prior or prior[t["id"]]["phase"] == "closed")}
    busy = {job["worker"] for job in prior.values() if "worker" in job
            and job["phase"] not in ("closed", "cancelled", "review")}
    reserved = {t["owner"] for t in active if "owner" in t}
    authors = ui_authors(plan)
    # A second model session must not let a worker take both sides of a review.
    implementing = {t["id"] for t in tasks if t["action"] == "implement" and t["state"] == "open"}
    inspecting = {t["id"] for t in tasks if ui_inspection(t) and t["state"] == "open"}
    taken = {}
    occupied = Counter(prior.get(t["id"], {}).get("worker", t.get("owner", lead)) for t in active)
    parents = set()
    rows = []
    for task in tasks:
        action, state = task["action"], task["state"]
        visual = ui_inspection(task)
        role, *require_ops = ROLES[action]
        needs = {action, *require_ops, *task.get("skills", [])}
        if visual:
            needs.add("ui-review")
            if any(IMAGE.search(path) for path in task["read"]):
                needs.add("image-read")
        if task["write"]:
            needs.add("write")
        row = dict(id=task["id"], role=role, work=task["work"], why=task["why"],
                   required=sorted(needs), owner=task.get("owner"),
                   decision="keep", reasons=[], selected=None, excluded={}, eligible=[])
        rows.append(row)
        if task["id"] in prior:
            job = prior[task["id"]]
            terminal = job["phase"] in ("closed", "cancelled")
            row.update(decision="stop" if terminal else "wait", reasons=["registered"], relay=job)
            continue
        if task is review:
            row["proposed_task"] = review
        if state != "open":
            row.update(decision={"waiting": "wait", "done": "stop"}.get(state, "keep"), reasons=[state])
            continue
        if refresh:
            row.update(decision="wait", reasons=["refresh_knowledge"])
            continue
        if visual and (task["write"] or task["resources"] or needs & {"write", "run"}):
            row["reasons"].append("review_scope")
        if visual and not task.get("files"):
            row["reasons"].append("review_inputs")
        elif not task.get("accept") or not task["read"] or action == "implement" and not task["write"]:
            row["reasons"].append("incomplete_scope")
        if dependency_gap(task, plan["tasks"]):
            row["reasons"].append("dependency_unclear")
        if set(task.get("depends_on", [])) - completed:
            row["reasons"].append("dependency")
        if task.get("originals"):
            if not source_root:
                row["reasons"].append("source_unchecked")
            elif not verify_inputs(task["originals"], source_root):
                row["reasons"].append("source_changed")
        for held in active:
            if overlap(task, held):
                row["reasons"].append("overlap:" + held["id"])
        # For an unbound inspection report evidence gaps without creating an
        # offer, changing the plan digest or treating the implementation as a grant.
        pending_inputs = "review_inputs" in row["reasons"]
        if row["reasons"] and not pending_inputs:
            row["decision"] = "wait"
            continue
        # Never optimize away designated or independent reviews.
        if not visual and action != "audit" and not task.get("owner") and (
                ("benefit" in task and task["benefit"] <= task["cost"]) or (policy and policy.hold(task))):
            row["reasons"].append("handoff_cost")
            active.append(task)
            continue
        if policy and len(taken) >= policy.limit:
            row.update(decision="wait", reasons=["parallel_limit"])
            continue
        if lead not in local:
            row["reasons"].append("lead_unverified")
            row["decision"] = "wait"
            continue
        candidates = set(local) | set(workers)
        if visual:
            candidates.add("devin-cli")
        for name in sorted(candidates):
            if name == lead and not policy and not visual:
                continue
            worker = workers.get(name)
            rejected = match(worker, task, needs, local[name], now) if name in local else ["not_local"]
            if (name == reviewer) != (action == "audit") or action == "audit" and name == lead:
                rejected.append("reviewer_boundary")
            if "owner" in task and task["owner"] != name:
                rejected.append("other_owner")
            if visual and name in authors:
                rejected.append("self_review")
            if name in busy or name in reserved and not policy:
                rejected.append("busy")
            if not rejected and access and not pending_inputs:
                failure = access(task, name, local[name].get("account_scope"))
                if failure:
                    rejected.append(failure)
            if rejected:
                row["excluded"][name] = rejected
                continue
            if pending_inputs:
                continue
            extra = set(task.get("prefer", [])) & (set(worker["proof"]) - set(worker["blocked"]))
            candidate = dict(worker=name, preferred=sorted(extra),
                             evidence={k: worker["proof"][k] for k in sorted(needs | extra)},
                             scope=worker["allow"][task["id"]])
            if not policy:
                row["eligible"].append(candidate)
                continue
            options, cause = policy.expand(candidate, task, local[name])
            for option in options:
                option["capacity"] -= occupied[name]
                if ((visual and implementing.intersection(worker["allow"])) or
                        (action == "implement" and inspecting.intersection(worker["allow"]))):
                    option["capacity"] = min(1, option["capacity"])
                parent = option["session"]["parent"]
                if option["capacity"] <= 0 or parent and (name, parent) in parents:
                    cause = "busy"
                    continue
                row["eligible"].append(option)
            if not any(c["worker"] == name for c in row["eligible"]):
                row["excluded"][name] = [cause]
        if pending_inputs:
            row["decision"] = "wait"
            continue
        if policy:
            if "control" in policy.tasks.get(task["id"], {}):
                row["eligible"], row["comparisons"] = policy.paired_options(task, row["eligible"])
                if not row["eligible"]:
                    row.update(decision="wait", reasons=["control_ineligible"])
                    continue
            else:
                row["eligible"] = policy.prioritize(row["eligible"])
        else:
            row["eligible"].sort(key=lambda c: (-len(c["preferred"]), c["worker"]))
        if not offer(row, taken):
            row["reasons"].append("no_match")
            if visual or action == "audit" or policy and (row["eligible"] or "owner" in task):
                row["decision"] = "wait"
            else:
                active.append(task)
            continue
        if policy:
            # Only a task with a fixed owner can refer to an existing session.
            for c in row["eligible"]:
                if c["session"]["parent"]:
                    parents.add((c["worker"], c["session"]["parent"]))
        active.append(task)
    # Keep the selected evidence first. Don't suggest another task's worker as idle.
    for row in rows:
        available = []
        for candidate in row["eligible"]:
            name = candidate["worker"]
            if name != row["selected"] and all(key in taken for key in seats(candidate)):
                row["excluded"][name] = ["already_selected"]
            else:
                available.append(candidate)
        row["eligible"] = sorted(available, key=lambda c: c["worker"] != row["selected"])
    if policy:
        for row in rows:
            if row["selected"]:
                pick = row["eligible"][0]
                row["allocation"] = dict(worker=pick["worker"], model=pick["model"], version=pick["version"],
                                         action=next(t["action"] for t in plan["tasks"] if t["id"] == row["id"]),
                                         topic=pick["topic"], session=pick["session"], parallel=len(taken) > 1,
                                         policy=policy.fingerprint)
    report = dict(schema="runslip.assignment.v1", advisory_only=True, project=plan["project"],
                  revision=plan["revision"], goal=plan["goal"], lead=lead, reviewer=reviewer,
                  local=sorted(local), tasks=rows, plan_digest=digest(plan), snapshot_digest=digest(snapshot))
    if refresh:
        report["blocked"] = "refresh_knowledge"
    return report


def relay_card(plan, report, task_id, workspace, source_root=None, knowledge=None):
    """Materialize only a read-only Devin proposal, scoped to an explicit frozen directory."""
    row = next((r for r in report["tasks"] if r["id"] == task_id), None)
    require(report["plan_digest"] == digest(plan) and row and row["selected"] == "devin-cli"
            and row["decision"] == "offer",
            "No eligible Devin offer for this task.")
    task = next(t for t in plan["tasks"] if t["id"] == task_id)
    require(task["action"] == "inspect" and task.get("files") and not task["write"] and not task["resources"]
            and set(task.get("skills", [])).isdisjoint({"write", "run"}), "Only frozen read-only inspections.")
    root = Path(workspace).expanduser().resolve(strict=True)
    require(verify_inputs(task["files"], root), "Check frozen files and directory.")
    if task.get("originals"):
        require(source_root and verify_inputs(task["originals"], source_root), "Source changed after assessment.")
    require(knowledge or plan["version"] == 1, "Missing knowledge archive.")
    goal = task["work"]
    verified = ["SHA-256 checked"]
    if knowledge:
        import context_sync
        packet = context_sync.build(plan, task_id, "devin-cli", knowledge, workspace, native=True,
                                    allocation=row.get("allocation"))
        goal = packet["body"]
        verified.append("Context packet sha256:" + packet["packet"])
    return dict(id=job_id(plan, task_id), project=str(root), reviewer=plan["reviewer"], goal=goal,
                scope="Read only the listed files. No writes, commands, network or other tools. "
                      "Return a static assessment in the receipt.",
                acceptance=task["accept"], resources="Background, read-only. No device or UI.",
                checkpoint=dict(candidate=digest(task["files"]), fixed_candidate=True,
                                next=task["work"], evidence=sorted(task["files"]), verified=verified,
                                in_flight=[], safe_to_resume=False))


REASONS_ZH = {
    "refresh_knowledge": "档案绑定旧计划，当前只生成草稿，未匹配执行者",
    "review_inputs": "独立审阅待补充已核准的同版截图或界面文案及摘要，不能沿用实现权限",
    "review_scope": "静态审阅不得包含写入、执行或设备占用，请拆回主线",
    "self_review": "需由主责和实现者以外的人员独立审阅",
    "fresh": "新开", "continue": "接续", "fork": "分支", "restart": "重启",
    "boundary_changed": "目标或范围变化", "explicit_choice": "已指定", "stalled_or_drift": "停滞或偏离目标",
    "independent": "独立工作", "no_session": "没有唯一可接续会话", "unverified_history": "历史无法核实",
    "model_or_goal_changed": "模型或目标已变", "alternative": "探索其他方案", "same_goal": "继续同一目标",
    "continuation_underperformed": "同版接续效果偏低", "noisy_unproven": "有干扰且缺少接续实测",
    "cannot_inherit": "无法继承原会话",
    "dependency_unclear": "正文前置条件未对应已声明的依赖",
    "handoff_cost": "交接开销不低于预期收益", "parallel_limit": "已达本批并行上限",
    "model_unverified": "模型未核实或不在本任务范围", "profile_missing": "缺少模型档案",
    "session_unverified": "无法确认指定会话或继承范围", "budget": "费用未知或超出本项预算",
    "knowledge": "知识交接条件未满足",
    "owned": "已有执行者", "waiting": "等待外部条件", "done": "已完成", "coupled": "需要一起处理",
    "incomplete_scope": "缺少输入、写入范围或验收条件", "dependency": "前置工作未完成",
    "overlap": "文件或资源冲突", "registered": "沿用原任务单", "lead_unverified": "未核实主责入口",
    "no_match": "没有符合条件的其他执行者", "not_local": "未核实本机安装", "stale": "核验已过期",
    "unavailable": "当前不可用", "unverified": "缺少可用性记录", "unauthorized": "本项未授权",
    "inventory": "能力快照不支持", "blocked": "已受阻", "unproven": "缺少能力证据",
    "reviewer_boundary": "与指定审阅职责冲突", "already_selected": "本轮已有安排",
    "other_owner": "已指定其他执行者", "busy": "已有在途工作",
    "source_unchecked": "需指定原文件目录", "source_changed": "原文件已变化或无法核对，先重看当前版本",
}


def reasons(view, codes):
    def label(code):
        key, _, detail = code.partition(":")
        return view.t(code, REASONS_ZH[key] + (" " + detail if detail else ""))
    return view.items(label(code) for code in codes)


def run(args):
    require(not args.at or args.snapshot, "--at requires an offline snapshot.")
    now = utc(args.at) if args.at else datetime.now(timezone.utc)
    require(not (args.snapshot and args.local_tools), "Do not mix a replay inventory and local tools.")
    snap = read_json(args.snapshot) if args.snapshot else discover(now, local=True, tools=args.local_tools)
    plan = read_json(args.plan)
    require(not (args.snapshot and (args.relay or args.source_root)), "Keep replay and live checks separate.")
    import adaptive
    from text_handoff import prior_jobs
    from task_intake import missing_ui_review
    validate(plan)
    review = missing_ui_review(plan)
    expanded = dict(plan, tasks=plan["tasks"] + [review]) if review else plan
    report = assess(plan, snap, now, args.db if args.relay else None, args.source_root,
                    None if args.snapshot else prior_jobs(expanded), knowledge=args.knowledge, check_root=args.check_root,
                    adaptive=adaptive.load(args), draft_review=bool(args.review_plan and not args.relay_card))
    require((not args.relay_card or args.check_root) and (not args.check_root or args.relay_card or args.knowledge),
            "Use --relay-card TASK or --knowledge with --check-root DIR.")
    if args.review_plan:
        import json
        from cli_views import publish
        require(not args.relay_card and review and "relay" not in report["tasks"][-1],
                "No missing UI review to draft, or an existing review must be reconciled.")
        validate(expanded)
        report["draft"] = publish(json.dumps(expanded, ensure_ascii=False, indent=2) + "\n", args.review_plan)
        if args.knowledge:
            report["next"] = "Check inputs and permissions on the new plan, then context-init, context-save and rerun assign."
    if args.relay_card:
        require(not args.adaptive, "Adaptive file proposals require model and session reconciliation. Do not use an unbound relay card.")
        require(args.relay and args.format == "json", "Use --db RELAY_DB assign PLAN --relay in JSON mode.")
        return relay_card(plan, report, args.relay_card, args.check_root, args.source_root, args.knowledge)
    import fusion_advice
    advice = fusion_advice.assess(plan, report=report, knowledge=None if args.snapshot else args.knowledge)
    report["fusion_advice"] = [a for a in advice if a["strategy"] != "single"]
    report["replay"] = bool(args.snapshot)
    if args.format == "json":
        return report
    view = View(args.lang)
    view.line(view.t("Work allocation · proposal only", "主动分工 · 仅建议"))
    view.field("Project", "项目", report["project"] + " / " + report["revision"])
    view.field("Goal", "目标", report["goal"])
    view.field("Snapshot" if args.snapshot else "Local tools", "离线快照" if args.snapshot else "本机入口",
               view.items(report["local"]))
    view.field("Lead / reviewer", "主责／审阅", report["lead"] + " / " + report["reviewer"])
    for item in report["fusion_advice"]:
        view.field("Consider fusion", "考虑同题多解", item["task"] + " · " +
                   fusion_advice.describe(item, args.lang == "zh"))
    if "draft" in report:
        view.field("Review draft", "独立审阅草稿", report["draft"])
    if "next" in report:
        view.field("Next", "下一步", view.t(report["next"],
                   "按新计划核准同版输入和权限，使用 context-init 起草、context-save 保存后重跑 assign。"))
    for row in report["tasks"]:
        state = row["decision"]
        view.line(f'{row["id"]} · {row["role"]} · ' + view.t(state, {"offer":"建议分派", "wait":"等待",
                  "keep":"保留原归属", "stop":"结束"}[state]) + " · " + row["work"])
        view.field("Basis", "依据", row["why"])
        if "proposed_task" in row and "relay" not in row and "draft" not in report:
            view.line(view.t("  Save the proposed inspection with --review-plan NEW.json.",
                             "  用 --review-plan NEW.json 另存含审阅项的计划，再核对输入和授权。"))
        view.field("Required", "必需能力", view.items(row["required"]))
        if row["owner"]:
            view.field("Owner", "指定执行者", row["owner"])
        if "relay" in row:
            view.field("Original job", "原单", row["relay"]["id"] + " / " + row["relay"]["phase"])
        if row["selected"]:
            view.field("Proposed worker", "建议执行者", row["selected"])
            if "allocation" in row:
                a, opt = row["allocation"], row["eligible"][0]
                view.field("Model / version", "模型与版本", a["model"] + " / " + a["version"])
                session = a["session"]
                view.field("Session", "会话", reasons(view, [session["mode"]]) + " · " + reasons(view, session["reasons"]))
                if session["parent"]:
                    view.field("Original session", "原会话", session["parent"])
                view.field("Samples / similar", "同版本样本／同类", str(opt["profile"]["samples"]) + " / " + str(opt["profile"]["similar"]))
                if opt["profile"]["quality_bp"] is not None:
                    view.field("Estimated success", "历史效果估计", f'{opt["profile"]["quality_bp"] / 100:.2f}%')
                view.field("Capacity", "可分配会话数", opt["capacity"])
                if opt["throttled"]:
                    view.line(view.t("Lowered after weaker parallel results", "并行效果较差，已限制为单会话"))
                view.field("Model evidence", "模型依据", opt["proof"])
            if len(row["eligible"]) > 1:
                view.field("Preferred skills matched", "匹配的优先能力", view.items(row["eligible"][0]["preferred"]))
                view.field("Alternatives", "其他合格执行者", view.items(w["worker"] for w in row["eligible"][1:]))
            for k, v in row["eligible"][0]["evidence"].items():
                view.field(k, k, v)
        if row["reasons"]:
            view.field("Reason", "原因", reasons(view, row["reasons"]))
        for k, v in row["excluded"].items():
            view.field("Excluded " + k, "排除 " + k, reasons(view, v))
    return "\n".join(view.lines)


def add_commands(commands):
    cmd = commands.add_parser("assign", help="evaluate independent work against locally available AI tools")
    cmd.add_argument("plan")
    cmd.add_argument("--adaptive", metavar="POLICY", help="reassess models, capacity and session choices")
    cmd.add_argument("--knowledge", metavar="DIR", help="check scoped inputs before matching workers")
    cmd.add_argument("--local-tools", metavar="FILE", help="additional worker ID to binary name mapping")
    cmd.add_argument("--snapshot", help="replay an offline inventory without local discovery")
    cmd.add_argument("--at", help="UTC instant for offline replay")
    cmd.add_argument("--relay", action="store_true", help="check existing proposal IDs in --db read-only")
    cmd.add_argument("--relay-card", metavar="TASK", help="draft a disabled read-only inspection card")
    cmd.add_argument("--review-plan", metavar="NEW", help="save a new plan including a missing static UI review")
    cmd.add_argument("--check-root", metavar="DIR", help="explicit root of frozen inputs")
    cmd.add_argument("--source-root", metavar="DIR", help="check pinned originals against the live project")
    display_options(cmd)
    cmd.set_defaults(offline_handler=run)
