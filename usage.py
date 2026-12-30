"""Read-only token accounting. Missing measurements never create budget headroom."""

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import codex_dispatch
from runqueue import history, replay, require


ROLES = ("execution", "retry", "coordination", "review")
COUNTS = ("input_tokens", "cached_input_tokens", "uncached_input_tokens", "output_tokens", "total_tokens")


def _counts(data):
    require(isinstance(data, dict), "Missing token counters.")
    inputs, outputs = data["input_tokens"], data["output_tokens"]
    cached = data.get("cached_input_tokens")
    require(all(type(n) is int and n >= 0 for n in (inputs, outputs)), "Invalid token counters.")
    require(cached is None or (type(cached) is int and 0 <= cached <= inputs), "Invalid cache counters.")
    total = data.get("total_tokens", inputs + outputs)
    require(type(total) is int and total == inputs + outputs, "Inconsistent token total.")
    # Input already includes cache hits. Reasoning is already included in output.
    return dict(input_tokens=inputs, output_tokens=outputs, total_tokens=total,
                cached_input_tokens=cached, uncached_input_tokens=None if cached is None else inputs - cached)


def _sum(rows):
    measured = [r for r in rows if r is not None]
    result = dict(attempts=len(rows), measured_attempts=len(measured))
    for key in COUNTS:
        values = [r[key] for r in measured if r[key] is not None]
        result[key] = sum(values) if len(values) == len(rows) else None
    return result


def _report(rows):
    result = _sum([counts for _, counts in rows])
    result["by_role"] = {role: _sum([counts for key, counts in rows if key == role])
                         for role in ROLES if any(key == role for key, _ in rows)}
    return result


def _unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "Ambiguous counters.")
    return data


def _read(path, *, cli_only=False):
    """Read an exec stream or a rollout. Never retain prompts or add cumulative snapshots."""
    require(path.is_file(), "Expected a regular JSONL file.")
    digest = hashlib.sha256()
    session = mode = previous = None
    completed = []
    pending = False
    with path.open("rb") as stream:
        for line in stream:
            require(line.endswith(b"\n"), "Incomplete log.")
            digest.update(line)
            event = json.loads(line, object_pairs_hook=_unique)
            kind = event["type"]
            if kind in ("thread.started", "session_meta"):
                require(session is None, "More than one session.")
                mode = kind
                session = event["thread_id"] if kind == "thread.started" else event["payload"]["id"]
                require(isinstance(session, str) and session.strip(), "Missing session identity.")
            elif kind in ("turn.started", "turn.completed", "turn.failed"):
                require(mode == "thread.started", "Unexpected turn.")
                if kind == "turn.started":
                    require(not pending, "Missing turn result.")
                    pending = True
                else:
                    require(pending or not completed, "Ambiguous turn result.")
                    completed.append(_counts(event["usage"]))
                    pending = False
            elif kind == "event_msg" and event["payload"]["type"] == "token_count":
                require(mode == "session_meta", "Unexpected snapshot.")
                info = event["payload"].get("info")
                if info is None:  # Rate-limit updates without new usage.
                    continue
                current = _counts(info["total_token_usage"])
                if current == previous:
                    continue
                latest = _counts(info["last_token_usage"])
                for key in COUNTS:
                    base = previous[key] if previous else 0
                    if None not in (base, current[key], latest[key]):
                        require(current[key] - base == latest[key], "Unreconciled usage snapshot.")
                previous = current
    if mode == "thread.started":
        require(completed and not pending, "Incomplete turn.")
        counts = _sum(completed)
        previous = {key: counts[key] for key in COUNTS}
    require(previous and (not cli_only or mode == "thread.started"), "No matching measurement.")
    return session, digest.hexdigest(), previous


def _verified(db, run, project):
    """Pin the parsed bytes to the same receipt as the existing dispatch verifier."""
    try:
        row = codex_dispatch._record(db, run)
        if row["project"] != project or not row["receipt_hash"] or not isinstance(row["request"], str):
            return None
        request = json.loads(row["request"], object_pairs_hook=_unique)
        if (request["run_id"] != run or request["project"] != project
                or hashlib.sha256(row["request"].encode()).hexdigest() != row["request_hash"]):
            return None
        observed = codex_dispatch.inspect_run(db, run)
        if observed["status"] not in ("succeeded", "failed"):
            return None
        raw = Path(observed["receipt"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != row["receipt_hash"]:
            return None
        receipt = json.loads(raw, object_pairs_hook=_unique)
        thread, digest, counts = _read(Path(row["directory"]) / "events.jsonl", cli_only=True)
        if thread == observed["thread_id"] and digest == receipt["events_sha256"]:
            return counts
    except (ValueError, KeyError, TypeError, OSError, RecursionError):
        pass
    return None


def project_usage(db, project):
    """A first Codex start counts as execution. Each further start counts as rework."""
    starts = [row["event"]["id"] for row in history(db, project)
              if row["event"]["type"] == "start" and row["event"]["worker"] == "codex"]
    reservations = set()
    if codex_dispatch._table(db):
        reservations = {r[0] for r in db.execute("SELECT run_id FROM codex_runs WHERE project=?", (project,))}
    rows = [("retry" if i else "execution", _verified(db, run, project) if run in reservations else None)
            for i, run in enumerate(starts)]
    # A missing reservation or orphaned dispatch must not silently reduce the total.
    rows.extend(("retry", None) for _ in reservations.difference(starts))
    return dict(project=project, **_report(rows))


def _sessions(logs):
    """Explicit whole-session measurements, never used to authorize dispatch."""
    sessions = {}
    for item in logs:
        role, _, name = item.partition("=")
        require(role in ROLES and name, "Provide ROLE=FILE using " + ", ".join(ROLES) + ".")
        try:
            session, digest, counts = _read(Path(name).expanduser())
        except (ValueError, KeyError, TypeError, OSError, RecursionError):
            raise ValueError("Missing, incomplete or inconsistent Codex usage log.") from None
        prior = sessions.setdefault(session, (role, digest, counts))
        require(prior == (role, digest, counts), "Conflicting content or roles for the same session.")
    return sessions


def _declared(sessions):
    return dict(source="declared_logs", **_report([(role, counts) for role, _, counts in sessions.values()]))


def log_usage(logs):
    return _declared(_sessions(logs))


def compare(before, after, scope):
    require(after and scope and scope.strip(), "Use --baseline-log with --log and --scope for comparable runs.")
    first, second = _sessions(before), _sessions(after)
    require(first.keys().isdisjoint(second), "A session cannot occur on both sides.")
    old, new = _declared(first), _declared(second)
    delta = {k: new[k] - old[k] if None not in (old[k], new[k]) else None for k in COUNTS}
    return dict(scope=scope, before=old, after=new, delta=delta,
                changed_roles=set(old["by_role"]) != set(new["by_role"]),
                comparable="operator_check_required")


def command(args):
    if args.baseline_log:
        return compare(args.baseline_log, args.log, args.scope)
    require(not args.scope, "Use --scope only with --baseline-log.")
    if args.log:
        return log_usage(args.log)
    uri = Path(args.db).expanduser().resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute("BEGIN")
        projects = replay(db).projects
        if args.project is not None:
            require(args.project in projects, "Unknown project.")
            return project_usage(db, args.project)
        return {"projects": [project_usage(db, name) for name in projects]}


def add_commands(commands):
    parser = commands.add_parser("usage", help="inspect measured Codex tokens without launching a model")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--project", help="limit ledger accounting to one project")
    source.add_argument("--log", action="append", metavar="ROLE=FILE",
                        help="count a whole Codex JSONL session instead of ledger runs (repeatable): " +
                             ", ".join(ROLES))
    parser.add_argument("--baseline-log", action="append", metavar="ROLE=FILE",
                        help="compare separate baseline logs against --log")
    parser.add_argument("--scope", help="operator reference for the same goal and acceptance scope")
    parser.set_defaults(provider_handler=command)
