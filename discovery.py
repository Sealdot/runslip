"""Find local relay candidates and relate scoped receipt snapshots to a draft."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from cli_views import View, display_options, publish
from handoff import digest, text
from review_packet import _unique_fields
from runqueue import require


def read_object(name):
    data = json.loads(Path(name).expanduser().read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)
    require(isinstance(data, dict) and type(data.get("version")) is int and data["version"] == 1,
            "Expected a version 1 object.")
    return data


def strings(values):
    return isinstance(values, list) and all(text(v) for v in values) and len(values) == len(set(values))


def directory(value):
    require(text(value) and "\x00" not in value and Path(value).is_absolute(), "Expected an absolute directory.")
    try:
        return Path(value).resolve()
    except RuntimeError as error:
        raise ValueError("Cannot resolve directory.") from error


def scope(config):
    projects = config.get("projects")
    shared = config.get("shared", [])
    require(set(config) <= {"version", "projects", "shared"} and isinstance(projects, dict) and projects
            and strings(shared), "Select projects and optional shared directories.")
    shared = {directory(s) for s in shared}
    roots, threads = {}, {}
    for project, entry in projects.items():
        require(text(project) and isinstance(entry, dict) and set(entry) <= {"roots", "threads"}
                and strings(entry.get("roots")) and entry["roots"] and strings(entry.get("threads", [])),
                "Expected project roots and optional thread IDs.")
        for name in entry["roots"]:
            root = directory(name)
            require(root.parent != root and root not in roots and root not in shared,
                    "Project roots must be distinct and cannot be shared folders.")
            roots[root] = project
        for thread in entry.get("threads", []):
            require(thread not in threads, "A thread cannot belong to multiple projects.")
            threads[thread] = project
    return roots, threads, shared


def owning_project(path, roots):
    # Ambiguous nested scopes must never be resolved by config order.
    owners = {project for root, project in roots.items() if path == root or root in path.parents}
    return owners.pop() if len(owners) == 1 else None


def classify(job, path, raw, roots, threads, shared):
    direct = owning_project(path, roots)
    if path not in shared and direct is None:
        return None, "ambiguous_root"
    body = json.loads(raw, object_pairs_hook=_unique_fields)
    require(isinstance(body, dict), "Invalid relay job.")
    card, binding = body.get("card"), body.get("binding")
    if (not isinstance(card, dict) or card.get("id") != job or not text(card.get("project"))
            or directory(card.get("project")) != path):
        return None, "card_conflict"
    if binding is None:
        if path in shared:
            return None, "missing_binding"
        return direct, "exact" if path in roots else "descendant"
    if not isinstance(binding, dict) or not text(binding.get("thread")) or not text(binding.get("project")):
        return None, "missing_binding"
    owner = threads.get(binding["thread"])
    if not owner:
        return None, "unknown_thread"
    bound = owning_project(directory(binding["project"]), roots)
    if bound != owner or (path not in shared and direct != owner):
        return None, "binding_conflict"
    return owner, "binding"


def discover(path, config, after):
    roots, threads, shared = scope(config)
    require(type(after) is int and after >= 0, "Expected a non-negative event cursor.")
    matched, pending = [], []
    with closing(sqlite3.connect(Path(path).expanduser().resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        end = db.execute("SELECT coalesce(max(rowid),0) FROM events").fetchone()[0]
        require(after <= end, "Cursor is past this ledger. Check the source.")
        sql = """SELECT e.job, j.project, max(e.rowid)
                 FROM events e JOIN jobs j ON e.job = j.id
                 WHERE e.rowid > ? AND e.phase IN ('running','attached','review')
                   AND j.phase NOT IN ('cancelled','canceled')
                 GROUP BY e.job, j.project ORDER BY max(e.rowid)"""
        for job, name, event in db.execute(sql, (after,)):
            if not text(name) or not Path(name).is_absolute():
                continue
            folder = directory(name)
            if folder not in shared and not any(r == folder or r in folder.parents for r in roots):
                continue
            raw, = db.execute("SELECT body FROM jobs WHERE id=?", (job,)).fetchone()
            project, reason = classify(job, folder, raw, roots, threads, shared)
            if project is None:
                # A shared parent can contain unrelated work. Do not echo its identifiers or body.
                pending.append(dict(event=event, reason=reason))
            else:
                matched.append(dict(event=event, project=project, job=job, match=reason))
    return dict(schema="runslip.discovery.v1", advisory_only=True, after=after, through=end,
                candidates=matched, unresolved=pending)


def relay_report(args):
    data = discover(args.db, read_object(args.scope), args.after)
    if args.format == "json":
        return publish(json.dumps(data, ensure_ascii=False, indent=2) + "\n", args.out)
    view = View(args.lang)
    view.line(view.t("Relay candidates only. No dispatch or pilot credit.", "仅列接力候选，不派单、不计入试点。"))
    view.field("Through event", "截至事件", data["through"])
    view.field("Jobs", "候选单", len(data["candidates"]))
    for row in data["candidates"]:
        view.line("{event} · {project} · {job} · {match}".format(**row))
    view.field("Unresolved", "归属待核", len(data["unresolved"]))
    for row in data["unresolved"]:
        view.line("{event} · {reason}".format(**row))
    return publish("\n".join(view.lines) + "\n", args.out)


def add_commands(commands):
    p = commands.add_parser("relay-discover", help="find scoped relay candidates in an existing ledger")
    p.add_argument("scope", help="local project roots, shared directories and thread bindings")
    p.add_argument("--after", type=int, required=True, help="last inspected event rowid, exclusive")
    display_options(p)
    p.add_argument("--out", help="export to a new local file")
    p.set_defaults(offline_handler=relay_report)


def related_rows(index, spec):
    """One project's current snapshot. Never treat a receipt as a new grant of read access."""
    project = index.get("project")
    sections, receipts = index.get("sections"), index.get("receipts")
    require(set(index) == {"version", "project", "delivery", "sections", "receipts"}
            and text(project) and index["delivery"] == spec["delivery"]
            and isinstance(sections, dict) and sections and isinstance(receipts, list),
            "Expected a scoped receipt index for this draft.")
    require(project == spec.get("related_project", project), "Related project changed.")
    for label, rule in sections.items():
        require(text(label) and isinstance(rule, dict) and set(rule) <= {"topics", "terms"}
                and strings(rule.get("topics", [])) and strings(rule.get("terms", []))
                and (rule.get("topics") or rule.get("terms")), "Expected section topics or matching terms.")
    latest, revisions = {}, {}
    for rec in receipts:
        require(isinstance(rec, dict) and text(rec.get("project")), "Missing receipt project.")
        if rec["project"] != project:
            continue
        require(set(rec) <= {"project", "topic", "job", "rev", "phase", "summary", "files"}
                and all(text(rec.get(k)) for k in ("job", "topic", "phase"))
                and type(rec.get("rev")) is int and rec["rev"] > 0
                and rec["phase"] in ("running", "returned", "cancelled", "blocked", "superseded")
                and (rec["phase"] != "returned" or text(rec.get("summary"))),
                "Invalid receipt in related index.")
        key = rec["job"]
        version = key, rec["rev"]
        prior = latest.get(key)
        require((not prior or rec["topic"] == prior["topic"]) and revisions.get(version, rec) == rec,
                "Conflicting receipt revisions.")
        revisions[version] = rec
        if not prior or rec["rev"] > prior["rev"]:
            latest[key] = rec

    links, rows = {}, {}
    for job, rec in latest.items():
        if rec["phase"] != "returned" or job in spec.get("topics", {}):
            continue
        matches = []
        for label, rule in sections.items():
            hits = [t for t in rule.get("terms", []) if t.casefold() in rec["summary"].casefold()]
            if rec["topic"] in rule.get("topics", []):
                hits.insert(0, rec["topic"])
            if hits:
                matches.append(f"{label} ({', '.join(hits)})")
        if matches:
            require(job not in spec.get("constraints", {}), "Related job conflicts with constraint.")
            links[job] = " · ".join(matches)
            tag = f"{job}@{rec['rev']}"
            rows[job] = dict(phase="returned", source=tag, submission=tag, candidate=None,
                             evidence=rec["summary"], files=rec.get("files", {}), basis=digest(rec))
    return links, rows
