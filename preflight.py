"""Read-only comparison of a local draft, original goals, selected passages and receipts."""

import hashlib
import json
from pathlib import Path

from cli_views import View, publish
from discovery import read_object, related_rows
from handoff import SHA, check_files, digest, evidence_path, snapshot, text, validate_fields
from review_packet import _unique_fields
from runqueue import require


REASONS = {
    "goal_missing": ("Original goal missing from the checklist", "原目标未列入清单"),
    "goals_changed": ("Goal snapshot changed or newly supplied", "原目标快照已变或首次提供"),
    "draft_unavailable": ("Cannot check the draft", "无法核对交付稿"),
    "source_unavailable": ("Cannot check the original passage", "无法核对限制原文"),
    "source_changed": ("Source or scope changed", "来源或核对范围已变"),
    "receipt_missing": ("No current receipt", "未找到本次回执"),
    "receipt_arrived": ("Receipt since snapshot", "留存后有新回执"),
    "receipt_changed": ("Different submission", "提交已更换"),
    "evidence_missing": ("No evidence in receipt", "回执缺少依据"),
    "files_unverified": ("Receipt files not verified", "回执原件未核实"),
    "draft_changed": ("Different draft", "交付稿已变"),
    "passage_missing": ("Passage not located", "未找到对应原文"),
    "unassessed": ("No assessment for this version", "本版未评估"),
    "related_receipt": ("Related receipt outside the checklist", "发现清单外的相关回执"),
    "incomplete": ("Missing passage or reason", "缺少落点或理由"),
}
DISPOSITIONS = {"keep": ("Retained", "保留"), "replace": ("Replaced", "替代"), "defer": ("Deferred", "暂缓")}


def read_goals(name):
    data = read_object(name)
    goals = data.get("goals")
    require(set(data) == {"version", "source", "revision", "goals"}
            and text(data["source"]) and text(data["revision"])
            and isinstance(goals, dict) and goals
            and all(text(key) and key == key.strip() and text(value) for key, value in goals.items()),
            "Expected --goals source, revision and a nonempty map of goal IDs to requirements.")
    return data


def validate(spec, *, with_index=False, goals=None):
    require(with_index or not isinstance(spec, dict) or "related_project" not in spec,
            "Supply the current --related index for this checklist.")
    require(goals is not None or not isinstance(spec, dict) or "goals_sha256" not in spec,
            "Supply the current --goals snapshot for this checklist.")
    required = {"version", "delivery"}
    allowed = required | {"constraints", "topics", "sha256", "checks", "goals_sha256"}
    if with_index:
        allowed.update(("related_project", "related_topics"))
    require(isinstance(spec, dict) and required <= set(spec) <= allowed
            and type(spec["version"]) is int and spec["version"] == 1 and text(spec["delivery"]),
            "Expected version 1 and a delivery path.")
    constraints, topics, checks = (spec.get(field, {}) for field in ("constraints", "topics", "checks"))
    related = spec.get("related_topics", {})
    require(all(isinstance(group, dict) for group in (constraints, topics, checks, related))
            and ("related_topics" not in spec or text(spec.get("related_project")))
            and not topics.keys() & related.keys(), "Invalid related topic scope.")
    topics = {**topics, **related}
    # A removed selection may leave a check behind. It cannot cover the omitted goal.
    omitted = goals["goals"].keys() - constraints.keys() - topics.keys() if goals else set()
    require((constraints or topics or with_index or goals) and not constraints.keys() & topics.keys()
            and all(text(key) for key in (*constraints, *topics))
            and checks.keys() <= constraints.keys() | topics.keys() | omitted,
            "Expected distinct constraints and/or topics.")
    for item in constraints.values():
        validate_fields(item, ("source", "quote"))
    require(all(text(scope) for scope in topics.values()), "Describe the impact to check for each topic.")
    sha = spec.get("sha256")
    require(sha is None or text(sha) and SHA.fullmatch(sha), "Invalid delivery SHA-256.")
    if "goals_sha256" in spec:
        require(text(spec["goals_sha256"]) and SHA.fullmatch(spec["goals_sha256"]), "Invalid goals SHA-256.")
    for key, check in checks.items():
        require(isinstance(check, dict) and set(check) <= {"basis", "submission", "why", *DISPOSITIONS}
                and len(check.keys() & DISPOSITIONS.keys()) <= 1
                and all(isinstance(v, str) for v in check.values())
                and ("basis" not in check or SHA.fullmatch(check["basis"]))
                and ("submission" not in check or (key in topics or key in omitted) and text(check["submission"]))
                and ("why" not in check or "replace" in check), f"Invalid preflight check for {key}.")


def document(name, roots):
    path, status = evidence_path(name, roots)
    if path:
        try:
            raw = path.read_bytes()
            body = raw.decode("utf-8")
            if not body.strip():
                return "", None, "empty"
            return body, hashlib.sha256(raw).hexdigest(), "present"
        except (OSError, UnicodeError):
            status = "unreadable"
    return "", None, status


def topic(key, scope, row, previous, roots):
    item = dict(key=key, kind="topic", scope=scope, reasons=[])
    if not row or not row["submission"]:
        item["reasons"].append("receipt_missing")
        return item, None
    item.update(source=row["source"], submission=row["submission"], candidate=row["candidate"],
                phase=row["phase"], evidence=row["evidence"], files=check_files(row.get("files", {}), roots))
    review = row.get("last_review")
    if review and review["submission"] == row["submission"]:
        item["review"] = review
    if row.get("open"):
        item["open"] = row["open"]
    if previous.get("basis") and previous.get("submission") != row["submission"]:
        item["reasons"].append("receipt_changed" if previous.get("submission") else "receipt_arrived")
    if not text(item["evidence"]) and not item["files"]:
        item["reasons"].append("evidence_missing")
    if any(status != "match" for status in item["files"].values()):
        item["reasons"].append("files_unverified")
    return item, [row["basis"], item["files"]]


def follow_up(item, t):
    reasons = item["reasons"]
    if "goal_missing" in reasons:
        return t("Check the original requirement. Add this ID to constraints or topics and record a current decision.",
                 "核对原始要求，用此标识补入限制或专题，再记录本版处理方式。")
    if "goals_changed" in reasons:
        return t("Compare this selection with the current goal snapshot before recording a new assessment.",
                 "对照本版原目标重新核对所选范围，再记录判断。")
    if "draft_unavailable" in reasons:
        return t("Locate the current UTF-8 draft within the allowed paths.", "在允许的路径内核对本版 UTF-8 稿件。")
    if "source_unavailable" in reasons:
        return t("Check the original file and exact wording.", "核对限制的来源文件和原句。")
    if "receipt_missing" in reasons:
        return t("Verify the job and check again on receipt.", "核对专题单号，收到本次回执后再评估。")
    if "files_unverified" in reasons or "evidence_missing" in reasons:
        return t("Verify the original receipt and its evidence.", "核对本次回执，找齐可验证的原件。")
    if item["kind"] == "topic":
        return t("Check the receipt's impact on this section and record the passage or reason to defer.",
                 "对照本次回执评估该处影响，记录本版落点或暂缓理由。")
    return t("Compare the constraint with this draft. Record its passage or explain replacement or deferral.",
             "对照本版核实限制，记录保留原文或说明替代、暂缓理由。")


def check_basis(inputs, sha, goals_sha):
    # Keep the original binding for checklists that never supplied a goal snapshot.
    return digest([inputs, sha, goals_sha] if goals_sha else [inputs, sha])


def compare(spec, rows, roots, lang, index=None, goals=None):
    t = View(lang).t
    body, sha, status = document(spec["delivery"], roots)
    fresh = dict(spec, sha256=sha, checks={})
    topics = spec.get("topics", {})
    selected = {**spec.get("constraints", {}), **topics}
    goals_sha = digest(goals) if goals is not None else None
    old_goals_sha = spec.get("goals_sha256")
    require(goals is not None or not old_goals_sha, "Supply the current --goals snapshot for this checklist.")
    requirements = goals["goals"] if goals is not None else {}
    matched = requirements.keys() & selected.keys()
    missing = [key for key in requirements if key not in selected]
    if goals is not None:
        fresh["goals_sha256"] = goals_sha
    related = {}
    require(index is not None or "related_project" not in spec, "Supply the current related receipt index.")
    if index is not None:
        links, external = related_rows(index, spec)
        # A vanished link must not silently erase a previous check or reuse its judgment.
        related = {**spec.get("related_topics", {}), **links}
        fresh.update(related_project=index["project"], related_topics=related)
        rows = {**rows, **external}
    sources = {}
    items = []
    # Never manufacture a selection (or a judgment) from a goal or a related receipt.
    for key in missing:
        item = dict(key=key, kind="goal", scope=requirements[key], reasons=["goal_missing"],
                    owner=t("Coordinator", "协调者"))
        if sha is None:
            item["reasons"].append("draft_unavailable")
        item["next"] = follow_up(item, t)
        items.append(item)
    for key, selection in {**selected, **related}.items():
        old = spec.get("checks", {}).get(key, {})
        if key in topics or key in related:
            item, source = topic(key, selection, rows.get(key), old, roots)
            if key in related:
                item["related"] = True
                if key not in spec.get("related_topics", {}):
                    item["reasons"].append("related_receipt")
        else:
            name = selection["source"]
            if name not in sources:
                sources[name] = document(name, roots)
            original, source, state = sources[name]
            item = dict(key=key, kind="constraint", scope=selection["quote"], source=selection["source"],
                        source_status=state, reasons=[])
            if selection["quote"] not in original:
                item["reasons"].append("source_unavailable")
        if key in matched:
            item["requirement"] = requirements[key]
        items.append(item)
        reasons = item["reasons"]
        # Bind each judgment separately. A new draft must not hide a concurrent source change.
        inputs = [spec["delivery"], key, selection, source]
        binding = dict(basis=check_basis(inputs, sha, goals_sha))
        if item.get("submission"):
            binding["submission"] = item["submission"]
        fresh["checks"][key] = binding
        if old.get("basis"):
            if not reasons and old["basis"] != check_basis(inputs, spec.get("sha256"), old_goals_sha):
                reasons.append("source_changed")
            if goals_sha != old_goals_sha:
                reasons.append("goals_changed")
        if sha is None:
            reasons.append("draft_unavailable")
        elif old.get("basis") and spec.get("sha256") != sha:
            reasons.append("draft_changed")

        action = next((name for name in DISPOSITIONS if name in old), None)
        if not action or not old.get("basis"):
            if not reasons:
                reasons.append("unassessed")
        elif not text(old[action]) or action == "replace" and not text(old.get("why")):
            reasons.append("incomplete")
        # Absence is a prompt for human review. Presence alone never closes an item.
        passages = [old.get("replace") or old.get("keep")]
        if item["kind"] == "constraint" and action not in ("replace", "defer"):
            passages.append(item["scope"])
        if sha and any(p and p not in body for p in passages):
            reasons.append("passage_missing")
        if not reasons:
            binding[action] = old[action]
            item.update(disposition=action, detail=old[action])
            if action == "replace":
                binding["why"] = item["why"] = old["why"]
        else:
            item.update(owner=t("Coordinator", "协调者"), next=follow_up(item, t))
    report = dict(schema="runslip.preflight.v1", advisory_only=True, delivery=spec["delivery"],
                  sha256=sha, delivery_status=status, items=items,
                  review_count=sum(bool(i["reasons"]) for i in items))
    if goals is not None:
        report["goal_coverage"] = dict(
            source=goals["source"], revision=goals["revision"], sha256=goals_sha,
            total=len(requirements), matched=len(matched), missing=missing,
            deferred=sum("defer" in fresh["checks"][key] for key in matched))
    if index is not None:
        require(sha or items, "Cannot check the draft. Verify the path and --check-root.")
        report["coverage"] = dict(project=index["project"], selected=len(selected),
                                  related=len(related), unresolved=sum(1 for i in items
                                  if i.get("related") and i["reasons"]))
    return fresh, report


def render(data, lang, brief):
    view = View(lang)
    t = view.t
    view.line(t("RunSlip · preflight advice only", "RunSlip · 交付前对照，不派单、不代签"))
    view.field("Draft SHA-256", "稿件 SHA-256", data["sha256"] or data["delivery_status"])
    view.field("Coordinator to check", "协调者待复核", data["review_count"])
    if "goal_coverage" in data:
        goals = data["goal_coverage"]
        view.field("Goal source and revision", "原目标来源与版本", f'{goals["source"]} · {goals["revision"]}')
        view.field("Original goals selected", "原目标已选", f'{goals["matched"]}/{goals["total"]}')
        view.field("Missing goals", "原目标漏选", len(goals["missing"]))
        view.field("Deferred goals", "原目标暂缓", goals["deferred"])
    if "coverage" in data:
        coverage = data["coverage"]
        view.field("Selected", "原清单", coverage["selected"])
        view.field("Related", "清单外关联", coverage["related"])
        view.field("Pending related checks", "关联待核", coverage["unresolved"])
    for item in data["items"]:
        if brief and not item["reasons"]:
            continue
        view.line("")
        view.line(f'{item["key"]} · {item["scope"]}')
        if "requirement" in item:
            view.field("Original requirement", "原始要求", item["requirement"])
        if item.get("related"):
            view.line(t("Related candidate only. Verify the connection.", "清单外候选，需核实关联。"))
        if item.get("submission"):
            view.field("Submission", "提交", f'{item["submission"]} · {view.phase(item["phase"])}')
        if not brief:
            if item.get("source"):
                view.field("Source", "来源", item["source"])
            if item.get("evidence"):
                view.field("Evidence", "回执依据", item["evidence"])
            if item.get("review"):
                review = item["review"]
                view.field("Review", "本次审阅", f'{review["id"]} · {review["receipt"]}')
            if item.get("open"):
                view.field("Open in receipt", "回执未决项", view.items(item["open"]))
            for name, status in item.get("files", {}).items():
                view.field("Receipt file", "回执原件", f"{status} · {name}")
        if item["reasons"]:
            view.field("Check", "需复核", view.items(t(*REASONS[k]) for k in item["reasons"]))
            view.field("Owner", "负责人", item["owner"])
            view.field("Next", "下一步", item["next"])
        else:
            view.field(*DISPOSITIONS[item["disposition"]], item["detail"])
            if "why" in item:
                view.field("Reason", "理由", item["why"])
    if not data["review_count"] and "goal_coverage" in data:
        view.line(t("No pending checks for these inputs. Recorded decisions do not establish success or acceptance.",
                    "本次输入无待核项。处理记录不代表目标已实现或通过签收。"))
    elif not data["review_count"] and "coverage" in data:
        view.line(t("No pending checks in this snapshot. Coverage is limited to the configured rules.",
                    "本次快照无待核项。仅覆盖登记的范围和关联规则。"))
    elif not data["review_count"]:
        view.line(t("No outstanding checks. Stop here unless the inputs change.",
                    "所选项均有本版记录。无变化就停止核对。"))
    return "\n".join(view.lines)


def preflight(args):
    require(not args.context and not args.project and not args.decisions,
            "Preflight uses its own checklist. Use --context, --project or --decisions separately.")
    require(not args.draft or args.format == "json" and not args.next_only,
            "Draft requires unfiltered JSON output.")
    spec = json.loads(Path(args.preflight).expanduser().read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)
    index = read_object(args.related) if args.related else None
    goals = read_goals(args.goals) if args.goals is not None else None
    validate(spec, with_index=index is not None, goals=goals)
    names = list(spec.get("topics", {}))
    rows = snapshot(args.db, args.relay, names, for_preflight=True) if names else {}
    roots = [Path(p).expanduser().resolve(strict=True) for p in args.check_root]
    fresh, report = compare(spec, rows, roots, args.lang, index, goals)
    if args.next_only:
        # Missing goals come first, then changed evidence before routine rechecks.
        changes = {"passage_missing", "receipt_arrived", "receipt_changed", "source_changed", "related_receipt",
                   "goals_changed", "goal_missing"}
        pending = [i for i in report["items"] if i["reasons"]]
        report["items"] = sorted(pending, key=lambda i: changes.isdisjoint(i["reasons"]))[:1]
    body = render(report, args.lang, args.brief) if args.format == "text" else json.dumps(
        fresh if args.draft else report, ensure_ascii=False, indent=2)
    return publish(body + "\n", args.out)
