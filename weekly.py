"""Local, read-only rollups. Separate workflow activity, review and measured outcomes."""
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path
from statistics import median

import adaptive
import context_feedback
import context_store
import recovery
import value_report
from capabilities import identifier, keys, read_json, utc
from runqueue import require

ZONE = timezone(timedelta(hours=8))
TIME = value_report.timestamp
DAYS = timedelta(days=7)


def window(day=None, now=None):
    now = (now or datetime.now(ZONE)).astimezone(ZONE)
    start = date.fromisoformat(day) if day else now.date() - timedelta(days=now.weekday() + 7)
    require(start.weekday() == 0, "Supply the Monday of the reporting week.")
    begin = datetime.combine(start, datetime.min.time(), tzinfo=ZONE)
    require(begin <= now, "The reporting week has not started.")
    return begin, min(begin + DAYS, now)


def coordination(state, begin, end):
    # Cohort by last return in the window. An acknowledgment tomorrow cannot fix yesterday's rate.
    activity, outcomes, failures = Counter(), Counter(), Counter()
    delays, elapsed = [], []
    for r in state["runslip"]["runs"].values():
        if r["test"]:
            continue
        history = [e for e in r["history"] if TIME(e["at"]) < end]
        events = [e for e in history if TIME(e["at"]) >= begin]
        if events:
            activity["active"] += 1
        if begin <= TIME(r["started_at"]) < end:
            activity["opened"] += 1
        if events and history[-1]["phase"] == "closed":
            activity["closed_in_window"] += 1
        returned = [e for e in events if e["phase"] in ("returned", "blocked", "decide", "authorize")]
        if not returned:
            continue
        event = returned[-1]
        activity["returned"] += 1
        activity["repeat_returns"] += len(returned) - 1
        activity["frozen"] += bool(event.get("snapshot"))
        at = TIME(event["at"])
        notice = event.get("notice", {})
        if notice.get("wake") not in (None, "resume_requested", "active_writer"):
            failures[notice["wake"]] += 1
        if event.get("received") and TIME(event["received"]) < end:
            delay = (TIME(event["received"]) - at).total_seconds()
            require(delay >= 0, "Receipt predates return.")
            delays.append(delay)
        if history[-1]["phase"] == "closed":
            outcomes[history[-1].get("outcome", "unknown")] += 1
            elapsed.append((TIME(history[-1]["at"]) - at).total_seconds())
    return dict(**{k: activity[k] for k in ("active", "opened", "returned", "closed_in_window",
                                           "repeat_returns", "frozen")},
                received=len(delays), unreceived=activity["returned"] - len(delays),
                handled=len(elapsed), outcomes=dict(outcomes), wake_warnings=dict(failures),
                median_receipt_seconds=median(delays) if delays else None,
                median_resolution_seconds=median(elapsed) if elapsed else None)


def relay(path, begin, end):
    latest = {}
    events = 0
    with closing(sqlite3.connect(Path(path).resolve(strict=True).as_uri() + "?mode=ro", uri=True)) as db:
        for job, at, phase in db.execute("SELECT job,at,phase FROM events ORDER BY rowid"):
            if begin <= TIME(at) < end:
                events += 1
                latest[job] = phase
    return dict(events=events, jobs=len(latest), phases=dict(Counter(latest.values())))


def feedback(directory, project, begin, end):
    terminal, valid, chosen = {}, {}, Counter()
    measured = Counter()
    costs, seconds, rework = [], [], []
    comparisons = []
    with closing(context_store.connect(directory)) as db:
        db.execute("BEGIN")
        doc = context_store.head(db)
        require(doc and doc["project"] == project, "Knowledge scope mismatch.")
        editions = sum(begin <= utc(r[0]) < end for r in db.execute("SELECT created FROM editions"))
        for r in db.execute("SELECT * FROM feedback ORDER BY seq"):
            dt = utc(r["created"])
            if dt >= end:
                continue
            item = json.loads(r["data"])
            require(item["project"] == project, "Wrong project in feedback.")
            key = r["packet"]
            valid[key] = valid.get(key, True) and context_feedback.valid(directory, item)
            if dt >= begin:
                terminal[key] = item
    _, scored = context_feedback.history(directory, end - timedelta(microseconds=1))
    indexed = {r["run"]: r for r in scored}
    models = defaultdict(list)
    for key, data in terminal.items():
        r = data["receipt"]
        if not valid[key]:
            chosen["unverified"] += 1
            continue
        chosen[r["stage"]] += 1
        if r["stage"] not in ("adopted", "disputed"):
            continue
        row = indexed.get(r["run"])
        if row:
            measured["scoreable"] += 1
            models[tuple(row[k] for k in adaptive.FIELDS[:3])].append(row)
        # A reviewed receipt may have measured metrics but no verified model binding.
        values = row or r.get("metrics", {})
        for field, samples in (("cost", costs), ("seconds", seconds), ("rework", rework)):
            if field in values:
                samples.append(values[field])
    for a, b in combinations(sorted(models), 2):
        info = adaptive.comparison(models[a], models[b])
        if info["pairs"] or info["ambiguous"]:
            comparisons.append(dict(first=a, second=b, **info))
    runs = Path(directory).expanduser().resolve() / "runs"
    require(runs.resolve() == runs, "Check native records directory.")
    native = []
    for path in runs.glob("*.json"):
        require(path.is_file() and not path.is_symlink(), "Invalid native record.")
        event = read_json(path)
        if begin <= utc(event["received_at"]) < end:
            native.append(event)
    return dict(editions=editions, packets=len(terminal), stages=dict(chosen),
                native_returns=len(native), session_unknown=sum(not x["has_session"] for x in native),
                native_median_ms=median(x["elapsed_ms"] for x in native) if native else None,
                scoreable=measured["scoreable"], cost_samples=len(costs), timed=len(seconds),
                rework_samples=len(rework), measured_cost=sum(costs) if costs else None,
                median_seconds=median(seconds) if seconds else None, rework=sum(rework) if rework else None,
                comparisons=comparisons)


def outcomes(paths, begin, end):
    items = []
    for path in paths:
        doc = read_json(path)
        require(doc["version"] == 1 and isinstance(doc["decisions"], list), "Expected decision records.")
        for item in doc["decisions"]:
            value_report.validate(item)
            if "result" in item and TIME(item["result"]["at"]) >= end:
                item = {k: v for k, v in item.items() if k != "result"}
            event = item.get("result", item.get("baseline", {}))
            if "at" in event and TIME(event["at"]) < end:
                items.append(item)
    combined = value_report.report(items)
    rows = []
    for item in combined["decisions"]:
        entry = item.get("result", item.get("baseline", {}))
        if "at" in entry and TIME(entry["at"]) >= begin:
            rows.append({k: item[k] for k in (*value_report.KEY, "cohort", "baseline", "result") if k in item})
    report = value_report.report(rows)
    live = [r.get("result", {}) for r in report["decisions"] if r["eligible"]]
    return dict(cohorts=report["cohorts"], accepted=sum(bool(r.get("acceptance")) for r in live),
                user_evidence=sum(bool(r.get("user_outcome")) for r in live))


def summarize(config, begin, end):
    errors = []
    result = dict(begin=begin.isoformat(), end_exclusive=end.isoformat(), errors=errors)
    def collect(label, action, *args):
        try:
            return action(*args, begin, end)
        except (KeyError, TypeError, ValueError, OSError, IndexError, sqlite3.Error) as error:
            errors.append(dict(source=label, error=type(error).__name__))
            return None
    if "coordination" in config:
        result["coordination"] = collect("coordination", lambda p, a, b: coordination(read_json(p), a, b),
                                         config["coordination"])
    if "relay" in config:
        result["relay"] = collect("relay", relay, config["relay"])
    result["projects"] = {name: collect(name, feedback, folder, name)
                          for name, folder in config["projects"].items()}
    result["outcomes"] = collect("decisions", outcomes, config.get("decisions", []))
    total = Counter()
    for row in result["projects"].values():
        if row:
            total.update(row["stages"])
            total.update({k: row[k] for k in ("native_returns", "session_unknown", "packets", "editions", "scoreable", "timed", "cost_samples",
                                              "rework_samples")})
    result["totals"] = {k: total[k] for k in ("native_returns", "session_unknown", "packets", "editions", "adopted", "disputed", "unverified",
                                               "scoreable", "timed", "cost_samples", "rework_samples")}
    return result


def build(config, day=None, now=None):
    keys(config, ("version", "projects"), ("coordination", "receiver_file", "receiver_id", "relay", "decisions"))
    require(config["version"] == 1 and isinstance(config["projects"], dict)
            and all(identifier(k) and isinstance(v, str) for k, v in config["projects"].items())
            and isinstance(config.get("decisions", []), list), "Check the local scope.")
    begin, end = window(day, now)
    previous = summarize(config, begin - DAYS, end - DAYS)
    current = summarize(config, begin, end)
    health = None
    if "coordination" in config:
        try:
            health = recovery.health(read_json(config["coordination"]), now=now,
                                     receiver_file=config.get("receiver_file"), receiver_id=config.get("receiver_id"))
        except (KeyError, TypeError, IndexError, ValueError, OSError):
            current["errors"].append(dict(source="live_receipts", error="unavailable"))
    advice = []
    if health and health["needs_check"]:
        advice.append("reconcile_receiver")
    if current["errors"] or previous["errors"]:
        advice.append("repair_coverage")
    flow = current.get("coordination")
    if flow and flow["unreceived"]:
        advice.append("inspect_delayed_receipts")
    totals = current["totals"]
    if totals["session_unknown"]:
        advice.append("reconcile_sessions")
    if totals["unverified"]:
        advice.append("verify_originals")
    reviewed = totals["adopted"] + totals["disputed"]
    if reviewed > totals["scoreable"]:
        advice.append("bind_measured_versions")
    if reviewed > min(totals[k] for k in ("cost_samples", "timed", "rework_samples")):
        advice.append("measure_missing_fields")
    if not (current["outcomes"] or {}).get("user_evidence"):
        advice.append("observe_user_outcomes")
    return dict(schema="runslip.weekly.v1", current=current, previous=previous, live=health, priorities=advice,
                advisory_only=True)


def command(args):
    report = build(read_json(args.config), args.week)
    if args.save_dir:
        raw = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
        sha = hashlib.sha256(raw).hexdigest()
        name = report["current"]["begin"][:10] + "-" + sha[:16] + ".json"
        report["saved"] = str(recovery.publish(recovery.private(args.save_dir), name, sha, data=raw))
    return report


def add_commands(commands):
    p = commands.add_parser("weekly", help="compare two local weekly windows and check outstanding receipts")
    p.add_argument("config", help="explicitly scoped private archive paths")
    p.add_argument("--week", help="Monday YYYY-MM-DD, UTC+08, default last complete week")
    p.add_argument("--save-dir", help="publish a private, content-addressed summary")
    p.set_defaults(provider_handler=command)
