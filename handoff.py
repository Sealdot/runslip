"""Read-only outcome brief for a RunSlip ledger or a local relay snapshot."""

import hashlib
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from cli_views import View, publish
from review_packet import _unique_fields
from runqueue import Queue, history, queue_id, require


ACTIONS = {
    "continue": ("Continue within scope", "按原范围继续"),
    "review": ("Check with reviewer", "交指定审阅者判断"),
    "wait": ("Wait for a change", "等条件变化"),
    "stop": ("Stop this line of work", "停止这项投入"),
    "decide": ("User choice", "由用户取舍"),
    "authorize": ("Permission before action", "动作前需授权"),
    "reconcile": ("Reconcile first", "先对账"),
    "superseded": ("Previous goal", "旧目标，暂不续办"),
    "assess": ("Assess the outcome", "核对目标是否实现"),
}
IMPORTANCE = {"high": ("High", "高"), "normal": ("Normal", "中"), "low": ("Low", "低")}
USER_ACTIONS = ("decide", "authorize")
SHA = re.compile(r"[a-f0-9]{64}")


def digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def text(value):
    return isinstance(value, str) and bool(value.strip())


def retry_hold(db, name, project):
    """A queue summary must not advise retrying past a live run-plan stop."""
    if project["phase"] not in ("changes", "blocked"):
        return None
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pilot_plan'").fetchone():
        return None
    import managed_routes
    if managed_routes.enrolled(db):
        return None
    from pilot_loop import launch_hold
    row = db.execute("SELECT spec FROM pilot_plan WHERE slot=1").fetchone()
    spec = next((s for s in json.loads(row[0]) if s["id"] == name), None) if row else None
    if not spec:
        return None
    events = [r["event"] for r in history(db, name)]
    count = sum(e["type"] == "start" for e in events)
    granted = db.execute("SELECT count(*) FROM pilot_grants WHERE project=?", (name,)).fetchone()[0]
    return launch_hold(db, spec, events, project, count, granted, None)


def queue_rows(db):
    state, plans = Queue(), {}
    for record in history(db):
        event = record["event"]
        state.advance(event)
        if event["type"] == "plan":
            plans[event["project"]] = event["id"]
    for name, p in state.projects.items():
        sub = p["submission"]
        if sub and sub["run"] != p["run"]:
            sub = None
        review = p["last_review"]
        row = dict(project=name, original_goal=p["goal"], source=plans[name], phase=p["phase"],
                   head=state.head(), reviewer=p["reviewer"], worker=p["worker"], run=p["run"],
                   resources=[key for key, run in state.resources.items() if run == p["run"]],
                   candidate=sub["candidate"] if sub else None, submission=sub["id"] if sub else None,
                   evidence=sub["evidence"] if sub else None, last_review=review,
                   interruption=p.get("reason") if p["phase"] == "blocked" else None)
        hold = retry_hold(db, name, p)
        if hold:
            row["retry_hold"] = hold
        yield row


def relay_rows(db, names, *, allow_missing=False):
    # A shared relay database may include entirely unrelated work.
    require(names, "Select relay jobs with --project or --context.")
    for name in names:
        row = db.execute("SELECT rev,phase,body FROM jobs WHERE id=?", (name,)).fetchone()
        if not row and allow_missing:
            continue
        require(row, f"Unknown relay job {name}.")
        rev, phase, raw = row
        body = json.loads(raw, object_pairs_hook=_unique_fields)
        require(isinstance(body, dict) and isinstance(body.get("card"), dict), "Invalid relay card.")
        card, receipt = body["card"], body.get("receipt") or {}
        require(card.get("id") == name and text(card.get("goal")) and text(card.get("reviewer"))
                and isinstance(receipt, dict), f"Invalid relay job {name}.")
        checkpoint = card.get("checkpoint", {})
        require(isinstance(checkpoint, dict) and isinstance(receipt.get("open", []), list)
                and all(text(s) for s in receipt.get("open", [])), "Invalid relay checkpoint or receipt.")
        yield dict(project=name, source=f"{name}@{rev}", phase=phase, original_goal=card["goal"],
                   reviewer=card["reviewer"], candidate=receipt.get("candidate") or checkpoint.get("candidate"),
                   submission=f"{name}@{rev}" if receipt else None, evidence=receipt.get("summary"),
                   files=receipt.get("files", {}), open=receipt.get("open", []),
                   in_flight=checkpoint.get("in_flight", []), ready=checkpoint.get("safe_to_resume") is True)


def snapshot(path, relay, names, *, for_preflight=False):
    path = Path(path).expanduser().resolve()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        scope = ("relay", str(path)) if relay else ("queue", queue_id(db, create=False) or str(path))
        rows = relay_rows(db, names, allow_missing=for_preflight) if relay else queue_rows(db)
        result = {}
        for row in rows:
            if not names or row["project"] in names:
                # A later project advancing the queue doesn't change an accepted receipt.
                # Ordinary handoff advice still binds to the head for execution rights.
                if for_preflight and row["phase"] == "accepted":
                    row.pop("head", None)
                row["basis"] = digest([scope, row])
                result[row["project"]] = row
        require(for_preflight or not set(names).difference(result), "Unknown project in this ledger.")
        return result


def validate_fields(item, required, optional=()):
    require(isinstance(item, dict) and set(required) <= set(item) <= set(required).union(optional),
            f"Check fields. Required: {', '.join(required)}. Optional: {', '.join(optional)}.")
    for key, value in item.items():
        if key != "files":
            require(text(value), f"Expected nonempty {key}.")


def parse_context(raw):
    require(isinstance(raw, dict) and set(raw) == {"version", "goals", "work"}
            and type(raw["version"]) is int and raw["version"] == 1
            and isinstance(raw["goals"], list) and isinstance(raw["work"], list)
            and raw["goals"] and raw["work"], "Expected version 1, goals and work.")
    goals, successor, work = {}, {}, {}
    for g in raw["goals"]:
        validate_fields(g, ("id", "why", "success", "source"), ("defer", "supersedes"))
        require(g["id"] not in goals, "Duplicate goal ID.")
        if "supersedes" in g:
            old = g["supersedes"]
            require(old in goals and old not in successor, "Replace one current earlier goal.")
            successor[old] = g["id"]
        goals[g["id"]] = g

    for w in raw["work"]:
        require(isinstance(w, dict), "Expected a project assessment.")
        required = ["project", "goal", "basis"]
        if "action" in w:
            required.extend(("action", "change", "gap", "next"))
            require(text(w["action"]) and w["action"] in ("continue", "review", "stop", "wait", *USER_ACTIONS),
                    "Invalid action.")
            if w["action"] in USER_ACTIONS:
                required.extend(("question", "if_wait"))
            if w["action"] == "wait":
                required.append("trigger")
        optional = ["evidence", "files", "importance", "owner"]
        if "action" in w:
            optional.append("until")
        if w.get("action") in USER_ACTIONS:
            optional.append("group")
        if w.get("action") == "wait":
            optional.extend(("expect", "wake"))
        validate_fields(w, required, optional)
        require(w["goal"] in goals and SHA.fullmatch(w["basis"]), "Unknown goal or invalid basis.")
        require(w.get("importance", "normal") in IMPORTANCE, "Invalid importance.")
        require(w["project"] not in work, "One current brief per project.")
        work[w["project"]] = w
    return goals, successor, work


def evidence_path(name, roots):
    path = Path(name)
    require(path.is_absolute() and "\x00" not in name, "Evidence checks require absolute paths.")
    if not roots:
        return None, "unchecked"
    try:
        resolved = path.resolve()
        if not any(resolved == root or root in resolved.parents for root in roots):
            return None, "unchecked"
        if not resolved.is_file():
            return None, "missing"
        return resolved, "present"
    except (OSError, RuntimeError):
        return None, "unreadable"


def file_status(name, roots, expected=None):
    resolved, status = evidence_path(name, roots)
    if not resolved or expected is None:
        return status
    try:
        h = hashlib.sha256()
        with resolved.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(block)
        return "match" if h.hexdigest() == expected else "changed"
    except (OSError, RuntimeError):
        return "unreadable"


def check_files(files, roots):
    require(isinstance(files, dict), "Expected a path to SHA-256 map.")
    checked = {}
    for name, expected in files.items():
        require(text(name) and text(expected) and SHA.fullmatch(expected), "Invalid evidence path or SHA-256.")
        checked[name] = file_status(name, roots, expected)
    return checked


def draft(rows):
    return dict(version=1, goals=[dict(id=name, why=r["original_goal"], success=r["original_goal"],
                                       source=r["source"]) for name, r in rows.items()],
                work=[dict(project=name, goal=name, basis=r["basis"]) for name, r in rows.items()])


def default_action(row):
    phase = row["phase"]
    if phase == "review":
        return "review"
    if phase in ("accepted", "closed"):
        return "assess"
    if phase == "changes":
        return "continue"
    if phase == "cancelled":
        return "stop"
    if phase in ("working", "running", "attached", "watching", "queued"):
        return "wait"
    return "reconcile"


def evaluate(row, item, goals, successor, roots):
    files = row.pop("files", {})
    row["checks"] = check_files(files, roots)
    row["action"] = default_action(row)
    row["importance"] = "normal"
    if item:
        target = item["goal"]
        while target in successor:
            target = successor[target]
        row["goal"] = goals[target]
        if target != item["goal"]:
            row.update(action="superseded", previous_goal=goals[item["goal"]])
            return row
        if item["basis"] != row["basis"]:
            row.update(action="reconcile", reason="stale")
            return row
        extra = item.get("files", {})
        require(isinstance(extra, dict) and not set(extra).intersection(files),
                "Supplementary files cannot replace receipt files.")
        row["supplements"] = check_files(extra, roots)
        row["importance"] = item.get("importance", "normal")
        if "evidence" in item:
            row["supplement_ref"] = item["evidence"]
        if "action" in item:
            row.update(change=item["change"], gap=item["gap"])
        if "expect" in item:
            row.update(expect=item["expect"], arrival=file_status(item["expect"], roots))

    checks = {**row["checks"], **row.get("supplements", {})}
    if any(status not in ("match", "unchecked") for status in checks.values()):
        row.update(action="reconcile", reason="drift")
    elif "unchecked" in checks.values() and item and item.get("action") in (*USER_ACTIONS, "continue", "stop", "review"):
        row.update(action="reconcile", reason="unchecked")
    elif row.get("in_flight") or row.get("resources"):
        row.update(action="reconcile", reason="busy")
    elif row.get("arrival") == "present":
        row.update(action="reconcile", reason="arrived")
    elif row.get("arrival") in ("unchecked", "unreadable"):
        row.update(action="reconcile", reason="unchecked")
    elif row.get("retry_hold") and (not item or item.get("action", "continue") == "continue"):
        row.update(action="reconcile", reason=row["retry_hold"]["state"])
    elif item and "action" in item:
        if item["action"] == "continue" and (row["phase"] not in ("changes", "planned", "queued")
                or row.get("head", row["project"]) != row["project"] or not row.get("ready", True)
                or (row["phase"] == "queued" and "head" not in row)):
            row.update(action="reconcile", reason="ownership")
        else:
            row.update({k: item[k] for k in ("action", "next", "trigger", "owner", "until", "wake",
                                             "question", "if_wait", "group") if k in item})
    elif row["phase"] == "queued" and row.get("head") == row["project"]:
        # A plan at the head of a RunSlip queue has no worker yet. A queued
        # relay job, on the other hand, may already have an active dispatcher.
        row.update(action="reconcile", reason="unassigned")
    return row


def decisions(rows):
    groups = {}
    for r in rows:
        if r["action"] not in USER_ACTIONS:
            continue
        # Different scopes or consequences must never be collapsed into one permission.
        group = ("group", r["group"]) if "group" in r else ("only", r["project"])
        key = (group, r["goal"]["id"], r["action"], r["question"], r["next"], r["if_wait"])
        item = groups.setdefault(key, dict(goal=r["goal"], action=r["action"], question=r["question"],
                                           recommendation=r["next"], if_wait=r["if_wait"],
                                           importance=r["importance"], projects=[], gaps=[]))
        item["projects"].append(r["project"])
        if r["gap"] not in item["gaps"]:
            item["gaps"].append(r["gap"])
        if list(IMPORTANCE).index(r["importance"]) < list(IMPORTANCE).index(item["importance"]):
            item["importance"] = r["importance"]
    return sorted(groups.values(), key=lambda item: list(IMPORTANCE).index(item["importance"]))


REASONS = {
    "token_limit": ("Token budget reached. Hold new attempts.", "已达 Token 预算，停止新增尝试。"),
    "usage_unknown": ("Check missing token evidence before retrying.", "缺少有效用量，核实前不重试。"),
    "stalled": ("Repeated outcome. Check the evidence and change strategy before retrying.",
                "连续两轮结果相同，先核对证据并调整方案。"),
    "attempt_limit": ("Attempt limit reached. Check the original scope.", "已达尝试次数上限，核对原范围。"),
    "stale": ("The source changed. Refresh the comparison before reusing advice.",
              "原单或候选已变，先按新状态重做判断。"),
    "drift": ("Check changed or unavailable receipt files before relying on them.",
              "有文件变化或无法读取，先找原件或核对新版范围。"),
    "unchecked": ("Check the referenced files before relying on this assessment.",
                  "有文件尚未核对，请先确认依据。"),
    "busy": ("Check recorded work in flight against actual ownership and return receipts.",
             "记录中列有在途动作或资源占用，先与实际归还凭证核对。"),
    "arrived": ("Expected file found. Check the candidate and scope before retrying.",
                "已发现预期文件，先核版本和覆盖范围，勿直接重做。"),
    "ownership": ("Check the active run, queue and review before resuming.",
                  "先核对在途执行、队首和待审状态，勿直接重派。"),
    "unassigned": ("Check scope, ownership and resource availability for the first run.",
                   "队首尚未开工，先核对授权、执行者归属及资源条件。"),
}


def next_step(rows, lang):
    """Choose one advisory step from current rows. Never resurrect a suppressed action."""
    t = View(lang).t
    coordinator = t("Coordinator", "协调者")
    eligible = [r for r in rows if r["action"] != "superseded"
                and (not r.get("head") or r["head"] == r["project"] or r["phase"] == "accepted")]
    if not eligible:
        return None

    def priority(r):
        # Newly arrived evidence requires a fresh judgment. Routine holds must
        # not hide independent work. Preserve input order for equivalent choices.
        action = r["action"]
        if action == "wait":
            tier = 3
        elif action == "stop":
            tier = 2
        elif action == "reconcile" and r.get("reason") not in ("arrived", "unassigned"):
            tier = 1
        else:
            tier = 0
        return tier, list(IMPORTANCE).index(r["importance"]), "next" not in r

    r = min(eligible, key=priority)
    action = r["action"]
    goal = r.get("goal", {})
    result = dict(project=r["project"], source=r["source"], action=action, importance=r["importance"],
                  why=goal.get("why", r["original_goal"]), owner=coordinator,
                  until=r.get("until", goal.get("success", r["original_goal"])))
    if action == "reconcile":
        result.update(next=t(*REASONS[r["reason"]]) if r.get("reason") else
                      t("Check the current assignment and the last verified step.",
                        "核对当前归属和最后一次实测，再判断能否接续。"),
                      until=t("Identify the current evidence and who can act on it.",
                              "明确可用的证据及有权继续处理的人。"))
        if r.get("reason") == "unassigned":
            result["until"] = t("Identify an eligible worker or a concrete blocker.",
                                "明确可接手的执行者或具体阻塞原因。")
        if r.get("interruption"):
            result["gap"] = r["interruption"]
        return result
    for key in ("change", "gap", "next", "question", "if_wait", "trigger", "wake"):
        if key in r:
            result[key] = r[key]
    if action in USER_ACTIONS:
        result["owner"] = t("User", "用户")
    elif action == "wait":
        result.update(owner=r.get("owner") or r.get("worker") or coordinator,
                      trigger=r.get("trigger") or t("An outcome or a confirmed interruption",
                                                    "本次结果回传或确认中断"),
                      next=r.get("next") or t("Check what changed before resuming.", "核对新增结果后再接续。"))
        if not r.get("wake"):
            result["follow_up"] = t("Coordinator to verify receipt routing. No wake-up recorded.",
                                    "协调者先核实谁能收到回传并接续。未登记唤醒方式。")
    elif action == "review":
        result.update(owner=r["reviewer"], next=r.get("next") or
                      t("Compare the submission with the original acceptance criteria.",
                        "对照原验收项核对本次提交，列明已验和仍缺部分。"))
    elif action == "continue":
        result.update(owner=r.get("owner") or coordinator, next=r.get("next") or
                      t("Check the latest review and limit changes to the remaining gap.",
                        "按最近一次退回意见核实范围，只补仍缺的部分。"))
        if "gap" not in result and r.get("last_review"):
            result["gap"] = r["last_review"]["receipt"]
    elif action == "assess":
        result["next"] = t("Check the user outcome against the reviewed delivery before adding work.",
                           "先核对已签收的交付是否解决用户问题，再决定是否追加工作。")
    elif action == "stop":
        result.update(owner=r.get("owner") or coordinator, next=r.get("next") or
                      t("Keep this task closed.", "保留停办状态。"))
    return result


def render_step(view, step):
    if not step:
        view.line(view.t("No current work selected. Check the active goal and queue head before restarting.",
                         "所选范围没有可接续的当前任务。先看现目标和队首，暂不重启旧单。"))
        return
    view.line(" · ".join((view.t("First recommendation", "首选建议"), step["project"],
                          view.t(*ACTIONS[step["action"]]))))
    view.field("Source", "依据单号", step["source"])
    view.field("User goal", "用户目标", step["why"])
    for key, en, zh in (("change", "What changed", "新增结果"), ("gap", "Gap", "待核实"),
                        ("question", "Decision", "需要决定"), ("owner", "Owner", "负责人"),
                        ("trigger", "Resume when", "恢复条件"), ("wake", "Reported route", "登记的唤醒方式"),
                        ("follow_up", "Check now", "现在先做")):
        if key in step:
            view.field(en, zh, step[key])
    if step["action"] == "wait":
        view.field("After the trigger", "条件满足后", step["next"])
    else:
        view.field("Recommendation", "建议", step["next"])
    if "if_wait" in step:
        view.field("If deferred", "暂不决定", step["if_wait"])
    view.field("Check against", "判断标准", step["until"])


def render(data, lang, brief=False):
    view = View(lang)
    view.line(view.t("RunSlip · local advice only", "RunSlip · 本地建议，不派单、不代签"))
    if "recommendation" in data:
        render_step(view, data["recommendation"])
    if "decisions" not in data:
        view.field("Recorded questions for you", "已登记待你决定", data["decision_count"])
        return "\n".join(view.lines)
    view.field("Recorded questions for you", "已登记待你决定", len(data["decisions"]))
    if data["reconcile"]:
        view.field("Coordinator to check", "协调方待核对", view.items(data["reconcile"]))
    for item in data["decisions"]:
        view.line("")
        view.line(" · ".join([view.t(*IMPORTANCE[item["importance"]]), view.t(*ACTIONS[item["action"]]),
                             view.items(item["projects"])]))
        view.field("Why", "初衷", item["goal"]["why"])
        view.field("Remaining gap", "仍缺", view.items(item["gaps"]))
        view.field("Question", "取舍", item["question"])
        view.field("Recommendation", "建议", item["recommendation"])
        view.field("If deferred", "暂不决定", item["if_wait"])
    for r in data.get("projects", []):
        view.line("")
        view.line(f'{r["project"]} · {view.t(*ACTIONS[r["action"]])}')
        g = r.get("goal")
        if g:
            view.field("Why", "初衷", g["why"])
            if not brief:
                view.field("Success", "成功标准", g["success"])
                if g.get("defer"):
                    view.field("Set aside", "暂不投入", g["defer"])
                view.field("Goal source", "目标依据", g["source"])
        if not g or (not brief and g["why"] != r["original_goal"]):
            view.field("Original task", "原单目标", r["original_goal"])
        if r.get("reason"):
            view.field("Before resuming", "接续前", view.t(*REASONS[r["reason"]]))
        for key, en, zh in (("change", "What changed", "新增结果"), ("gap", "Remaining gap", "仍缺"),
                            ("next", "Proposed next step", "建议下一步"), ("trigger", "Resume when", "恢复条件"),
                            ("wake", "Reported route", "登记的唤醒方式"), ("until", "Check against", "判断标准"),
                            ("interruption", "Interrupted", "中断原因")):
            if r.get(key):
                view.field(en, zh, r[key])
        if r["action"] == "assess":
            view.line(view.t("  Delivery reviewed. User outcome still unverified.",
                             "  交付已审，用户目标是否达成仍需核实。"))
        owner = r.get("owner")
        if r["action"] == "review":
            owner = r["reviewer"]
        elif r["action"] in USER_ACTIONS:
            owner = view.t("User", "用户")
        elif r["action"] == "reconcile":
            owner = view.t("Coordinator", "协调者")
        if owner:
            view.field("Owner", "下一负责人", owner)
        if brief:
            continue
        view.field("Task / state / reviewer", "原单／状态／审阅者",
                   f'{r["source"]} · {view.phase(r["phase"])} · {r["reviewer"]}')
        for key, en, zh in (("run", "Run", "运行号"), ("worker", "Worker", "原执行者"),
                            ("submission", "Submission", "提交号"), ("candidate", "Candidate", "候选"),
                            ("evidence", "Reported evidence", "原回执证据"), ("supplement_ref", "Supplement", "补证引用"),
                            ("expect", "Expected file", "预期文件")):
            if r.get(key):
                view.field(en, zh, r[key])
        if r.get("last_review"):
            review = r["last_review"]
            view.field("Last review", "上次审阅", f'{review["id"]} · {review["candidate"]} · {review["receipt"]}')
        if r.get("open") and "gap" not in r and r["action"] != "superseded":
            view.field("Open in original receipt", "原回执未决项", view.items(r["open"]))
        for key, en, zh in (("checks", "Receipt files", "原件"), ("supplements", "Supplementary files", "补证")):
            counts = Counter(r.get(key, {}).values())
            if counts:
                names = dict(match="一致", missing="缺失", changed="已变", unchecked="未核", unreadable="不可读")
                view.field(en, zh, view.items(f"{view.t(k, names[k])} {v}" for k, v in counts.items()))
                for path, status in r[key].items():
                    if status not in ("match", "unchecked"):
                        view.line(f"    {view.t(status, names[status])} · {path}")
    return "\n".join(view.lines)


def inputs(args):
    goals, successor, work = {}, {}, {}
    if args.context:
        raw = Path(args.context).expanduser().read_text(encoding="utf-8")
        goals, successor, work = parse_context(json.loads(raw, object_pairs_hook=_unique_fields))
    names = list(dict.fromkeys(args.project or work))
    require(not work or set(names) <= set(work), "Project missing from context.")
    rows = snapshot(args.db, args.relay, names)
    return goals, successor, work, rows


def evaluated(args):
    goals, successor, work, rows = inputs(args)
    return evaluate_rows(args, goals, successor, work, rows)


def evaluate_rows(args, goals, successor, work, rows):
    roots = [Path(p).expanduser().resolve(strict=True) for p in args.check_root]
    return [evaluate(r, work.get(name), goals, successor, roots) for name, r in rows.items()]


def handoff(args):
    since = getattr(args, "since", None)
    if since is not None:
        require(not args.draft and not args.preflight and args.format == "json"
                and (since == "start" or SHA.fullmatch(since)), "Use --since start or a JSON handoff cursor.")
    require(not args.brief or args.format == "text", "--brief requires --format text.")
    require(not getattr(args, "related", None) or args.preflight, "--related requires --preflight.")
    require(getattr(args, "goals", None) is None or args.preflight, "--goals requires --preflight.")
    if getattr(args, "preflight", None) is not None:
        from preflight import preflight
        return preflight(args)
    goals, successor, work, rows = inputs(args)
    if args.draft:
        require(rows and not args.decisions and not args.next_only and args.format == "json",
                "Draft requires projects and unfiltered JSON output.")
        data = draft(rows)
    else:
        projects = evaluate_rows(args, goals, successor, work, rows)
        data = dict(schema="runslip.handoff.v1", advisory_only=True, decisions=decisions(projects),
                    reconcile=[r["project"] for r in projects if r["action"] == "reconcile"])
        if not args.decisions:
            data["recommendation"] = next_step(projects, args.lang)
        if args.next_only:
            data["decision_count"] = len(data.pop("decisions"))
            del data["reconcile"]
        elif not args.decisions:
            data["projects"] = projects
        if since is not None:
            # Include ALL evaluated evidence, even when showing only one recommendation.
            cursor = digest([str(Path(args.db).expanduser().resolve()), args.relay, args.lang,
                             args.next_only, args.decisions, projects])
            if cursor == since:
                data = dict(unchanged=True)
            else:
                data["cursor"] = cursor
    body = render(data, args.lang, args.brief) if args.format == "text" else json.dumps(data, ensure_ascii=False, indent=2)
    return publish(body + "\n", args.out)


def add_commands(commands):
    cmd = commands.add_parser("handoff", help="read goals, evidence and user decisions without dispatch")
    cmd.add_argument("--since", help="start or previous cursor. Suppress identical verified JSON reports.")
    cmd.add_argument("--project", action="append", help="select a project or relay job (repeatable)")
    cmd.add_argument("--relay", action="store_true", help="read a CodexDevinRelay jobs database instead")
    source = cmd.add_mutually_exclusive_group()
    source.add_argument("--context", help="local versioned goals and assessments, JSON")
    source.add_argument("--draft", action="store_true", help="prepare editable context from the selected tasks")
    cmd.add_argument("--preflight", metavar="FILE",
                     help="compare a local delivery checklist with named receipts, or bind it with --draft")
    cmd.add_argument("--goals", metavar="FILE", help="check explicit selections against an original goal snapshot")
    cmd.add_argument("--related", metavar="INDEX", help="also check related receipts from a scoped local snapshot")
    cmd.add_argument("--check-root", action="append", default=[], help="verify referenced files under this path only")
    focus = cmd.add_mutually_exclusive_group()
    focus.add_argument("--decisions", action="store_true", help="only show questions that need the user")
    focus.add_argument("--next", dest="next_only", action="store_true", help="only show the first recommended step")
    cmd.add_argument("--brief", action="store_true", help="compact text without the evidence index")
    cmd.add_argument("--format", choices=("json", "text"), default="json")
    cmd.add_argument("--lang", choices=("en", "zh"), default="en")
    cmd.add_argument("--out", help="publish to a new local file")
    cmd.set_defaults(offline_handler=handoff)
