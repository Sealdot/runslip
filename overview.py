"""Read-only routing summary. Changes are compared with a caller-held, opaque local index."""

import json
import sqlite3
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import context_feedback
import handoff
from capabilities import read_json
from cli_views import View, publish
from runqueue import require


def archive(path, expected=None, focus=False):
    report = context_feedback.report(SimpleNamespace(knowledge=path))
    name, info = report["project"], report["integration"]
    require(not expected or expected == name, "Archive does not match the registered project.")
    packets = report["packets"]
    current = [p for p in packets.values() if p["current_edition"]]
    flags = Counter()
    for key in ("conflicts", "without_current_packet"):
        if info[key]:
            flags[key] = len(info[key])
    for item in info["pending"]:
        flags[item["reason"]] += 1
    for entry in packets.values():
        if not entry["current_edition"] and not entry["evidence_current"]:
            flags["invalid_prior"] += 1
        for version in entry["versions"].values():
            if version["frozen"] != "match":
                flags["unverified_snapshot"] += 1
            if version["live"] != "match":
                flags["live_" + version["live"]] += 1
    row = dict(project=name, edition=report["edition"], previous=len(packets)-len(current),
               stages=dict(Counter(p["stage"] for p in current)), checks=dict(flags))
    if focus:
        row.update(goal=info["goal"], revision=info["revision"], conflicts=info["conflicts"],
                   pending=info["pending"], without_current_packet=info["without_current_packet"])
    return row, handoff.digest(report)


def read_archives(args):
    if args.registry:
        registry = read_json(args.registry)
        require(isinstance(registry, dict) and registry.get("version") == 1 and
                isinstance(registry.get("projects"), dict) and registry["projects"], "Invalid registry.")
        sources = registry["projects"]
        require(all(handoff.text(k) and handoff.text(v) and Path(v).is_absolute() for k, v in sources.items()),
                "Registry needs project IDs and absolute knowledge paths.")
        require(not set(args.project or []) - sources.keys(), "Unknown project in registry.")
        sources = [(k, v) for k, v in sources.items() if not args.project or k in args.project]
    else:
        require(not args.project, "Filter a registry or ledger with --project.")
        sources = [(None, args.knowledge)]
    rows, hashes = [], {}
    for expected, path in sources:
        try:
            item, fingerprint = archive(path, expected, args.focus)
        except (ValueError, OSError, sqlite3.Error, KeyError, TypeError, AttributeError, IndexError):
            if not expected:
                raise ValueError("Could not verify the selected archive.") from None
            item = dict(project=expected, checks={"unavailable": 1})
            fingerprint = handoff.digest(item)
        rows.append(item)
        hashes[item["project"]] = handoff.digest([path, fingerprint])
    scope = ["knowledge", str(Path(args.registry or args.knowledge).expanduser().resolve()), args.project]
    return scope, rows, hashes, dict(acceptance="unknown", user_outcome="unknown",
                                    unavailable=sum("unavailable" in row["checks"] for row in rows))


def read_queue(args):
    projects = handoff.evaluated(args)
    rows, hashes = [], {}
    for r in projects:
        name = r["project"]
        item = dict(project=name, phase=r["phase"], action=r["action"])
        if r.get("reason"):
            item["reason"] = r["reason"]
        if r.get("head") and r["head"] != name and r["phase"] != "accepted":
            item["behind"] = r["head"]
        if args.focus:
            item.update(goal=r.get("goal", {}).get("why", r["original_goal"]), source=r["source"],
                        submission=r.get("submission"), candidate=r.get("candidate"), reviewer=r["reviewer"],
                        evidence=r.get("evidence"), open=r.get("open", []), resources=r.get("resources", []),
                        gap=r.get("gap") or r.get("interruption"), next=r.get("next"))
        rows.append(item)
        hashes[name] = handoff.digest(r)
    scope = ["relay" if args.relay else "queue", str(Path(args.db).expanduser().resolve()),
             args.project, args.context, args.check_root, args.lang]
    return scope, rows, hashes, dict(decisions=handoff.decisions(projects),
                                    recommendation=handoff.next_step(projects, args.lang))


def overview(args):
    require(not args.quiet or args.since, "Use --quiet with --since.")
    if args.registry or args.knowledge:
        require(not (args.relay or args.context or args.check_root), "Choose archive or queue scope.")
        scope, rows, hashes, details = read_archives(args)
    else:
        scope, rows, hashes, details = read_queue(args)
    signature = handoff.digest([scope, args.focus, args.format, args.lang])
    previous = {}
    if args.since:
        old = read_json(args.since)
        require(isinstance(old, dict) and old.get("scope") == signature and isinstance(old.get("items"), dict)
                and all(handoff.text(k) and isinstance(v, str) and handoff.SHA.fullmatch(v)
                        for k, v in old["items"].items())
                and old.get("digest") == handoff.digest([signature, old["items"]]),
                "Wrong or damaged baseline. Read the full overview again.")
        previous = old["items"]
    if args.save:
        index = dict(scope=signature, items=hashes, digest=handoff.digest([signature, hashes]))
        publish(json.dumps(index, ensure_ascii=False) + "\n", args.save)
    removed = sorted(previous.keys() - hashes.keys())
    changed = [r for r in rows if previous.get(r["project"]) != hashes[r["project"]]]
    if args.since and not changed and not removed:
        return None if args.quiet else {"unchanged": True}
    data = dict(advisory_only=True, total=len(rows), projects=changed, **details)
    if args.since:
        data.update(delta=True, removed=removed)
        if "decisions" in data:
            names = {r["project"] for r in changed}
            data["decision_count"] = len(data["decisions"])
            data["decisions"] = [d for d in data["decisions"] if names.intersection(d["projects"])]
            if (data["recommendation"] or {}).get("project") not in names:
                data.pop("recommendation")
    return data


LABELS = {
    "previous": ("prior packets", "旧版交接"),
    "delivered": ("delivered", "送达"), "understood": ("understood", "理解"),
    "adopted": ("adopted", "采纳"), "disputed": ("disputed", "争议"),
    "without_current_packet": ("no current packet", "本版无回执任务"),
    "conflicts": ("conflicts", "档案冲突"), "invalid_prior": ("prior invalid", "旧证据失效"),
    "unverified_snapshot": ("unverified snapshots", "缺可核冻结件"),
    "session_reconciliation": ("session check", "会话待核"),
    "invalid_evidence": ("invalid evidence", "证据失效"),
    "live_unavailable": ("file unavailable", "原件不可读"), "live_changed": ("file changed", "原件变化"),
    "live_outside": ("outside scope", "超出范围"), "unavailable": ("unavailable", "不可核"),
}


def render(data, lang):
    view = View(lang)
    t = view.t
    if data.get("unchanged"):
        return t("Unchanged", "无变化")
    changed = data.get("delta")
    view.line(t("Changes only" if changed else "Projects", "仅列变化" if changed else "项目概览")
              + f" / {data['total']}")
    if data.get("removed"):
        view.field("Removed", "移出范围", view.items(data["removed"]))
    if "acceptance" in data:
        view.line(t("Review and user outcomes unknown", "签收与用户收益未知"))
        rows = data["projects"]
        stages = [k for k in ("delivered", "understood", "adopted", "disputed")
                  if any(k in r.get("stages", {}) for r in rows)]
        flags = sorted(set().union(*(r["checks"] for r in rows)))
        columns = [t("Project", "项目"), t("Edition", "版本"), t(*LABELS["previous"])]
        columns.extend(t(*LABELS.get(k, (k, k))) for k in stages)
        # A pending stage is a check, distinct from a count of current deliveries.
        columns.extend(t("check ", "待核") + t(*LABELS[k]) if k in stages else
                       t(*LABELS.get(k, (k, k))) for k in flags)
        if rows:
            view.line(" | ".join(columns))
        for r in rows:
            missing = "edition" not in r
            cells = [r["project"], str(r.get("edition", "?")), str(r.get("previous", "?"))]
            cells.extend("?" if missing else str(r["stages"].get(k, 0)) for k in stages)
            cells.extend(str(r["checks"].get(k, "?" if missing else 0)) for k in flags)
            view.line(" | ".join(cells))
    else:
        view.field("Recorded decisions", "已登记待决定", data.get("decision_count", len(data["decisions"])))
        for d in data["decisions"]:
            view.line(view.items(d["projects"]) + " · " + d["question"])
            view.field("Recommendation", "建议", d["recommendation"])
            view.field("If deferred", "暂缓影响", d["if_wait"])
        for row in data["projects"]:
            view.line(row["project"] + " · " + t(*handoff.ACTIONS[row["action"]]) +
                      (" · " + row["reason"] if "reason" in row else ""))
        if data.get("recommendation"):
            handoff.render_step(view, data["recommendation"])
    return "\n".join(view.lines)


def command(args):
    require(not args.focus or args.format == "json", "Use --focus with JSON for complete local details.")
    data = overview(args)
    if data is None:
        return None
    if args.format == "text":
        return render(data, args.lang)
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def add_commands(commands):
    p = commands.add_parser("overview", help="check project changes without reprinting complete histories")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--registry", help="existing local weekly registry (projects only)")
    src.add_argument("--knowledge", help="one knowledge archive")
    p.add_argument("--project", action="append")
    p.add_argument("--relay", action="store_true")
    p.add_argument("--context", help="existing handoff context")
    p.add_argument("--check-root", action="append", default=[])
    p.add_argument("--lang", choices=("en", "zh"), default="en")
    p.add_argument("--focus", action="store_true", help="include the original goal and specific evidence gaps")
    p.add_argument("--quiet", action="store_true", help="emit no output if --since found no changes")
    p.add_argument("--save", help="save a fresh private comparison index")
    p.add_argument("--since", help="show changes against a previous index")
    p.add_argument("--format", choices=("json", "text"), default="json")
    p.set_defaults(offline_handler=command)
