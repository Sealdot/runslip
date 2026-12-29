"""Private, append-only project knowledge. Sources are explicitly scoped to DIR/sources."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from capabilities import canonical, digest, identifier, keys, natural, read_json, stamp, strings
from handoff import SHA, text
from review_packet import _unique_fields
from route_policy import file_name
from runqueue import QueueError, require


class PlanMismatch(QueueError):
    """An intact archive for this project still refers to another plan."""


def connect(directory, write=False):
    root = Path(directory).expanduser().absolute()
    require(not root.is_symlink() and root.resolve() != Path(root.anchor), "Choose a private knowledge directory.")
    path = root / "knowledge.sqlite3"
    require(not path.is_symlink(), "Invalid knowledge database.")
    if write:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not path.exists():
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            except FileExistsError:
                pass
        con = sqlite3.connect(path)
        con.executescript("""
            CREATE TABLE IF NOT EXISTS editions (
              seq INTEGER PRIMARY KEY, hash TEXT UNIQUE, data BLOB NOT NULL, created TEXT);
            CREATE TABLE IF NOT EXISTS feedback (
              seq INTEGER PRIMARY KEY, packet TEXT, run TEXT, stage TEXT, identity TEXT, data BLOB, created TEXT,
              UNIQUE(packet,run,stage));
        """)
    else:
        require(path.is_file(), "Missing knowledge archive. Initialize and save it first.")
        con = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def now():
    return stamp(datetime.now(timezone.utc))


def head(db):
    row = db.execute("SELECT * FROM editions ORDER BY seq DESC LIMIT 1").fetchone()
    if not row:
        return None
    value = json.loads(row["data"])
    require(digest(value) == row["hash"] and value["edition"] == row["seq"], "Damaged knowledge edition.")
    return value


def latest(directory, plan=None):
    with closing(connect(directory)) as db:
        doc = head(db)
    require(doc, "Empty archive. Save a reviewed draft.")
    if plan:
        require(doc["project"] == plan["project"], "Knowledge belongs to another project. Check --knowledge.")
        if doc["revision"] != plan["revision"] or doc["plan_digest"] != digest(plan):
            raise PlanMismatch("Knowledge is bound to another plan. Review context-init, context-save and rerun assign.")
    return doc


def source(directory, name, expected=None):
    require(text(name) and file_name(name) and "\0" not in name, "Use a relative source name.")
    root = Path(directory).expanduser().resolve(strict=True) / "sources"
    path = root / name
    require(path.resolve(strict=True) == path and path.is_file(), "Use regular knowledge sources without symlinks.")
    with path.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    sha = hashlib.sha256(raw).hexdigest()
    require(len(raw) <= 1024 * 1024 and (expected is None or sha == expected),
            "Source changed or is too large. Recheck the original.")
    return raw.decode("utf-8-sig"), sha


def manifest_plan(spec):
    """Translate one Codex project to the same local task contract. No worker inference."""
    spec = {k: v for k, v in spec.items() if not k.startswith("_")}
    return dict(project=spec["id"], revision="manifest", goal=spec["goal"], reviewer=spec["reviewer"],
                manifest=digest(spec), tasks=[dict(id="main", action="implement", state="open",
                work=spec["task"], accept=[spec["goal"]], read=[], write=[], resources=[])])


def load_plan(name, project=None):
    import assignment
    plan = read_json(name)
    if isinstance(plan, dict) and "projects" in plan:
        from pilot_loop import parse_plan
        projects = parse_plan(name, drafting=True)
        require(project or len(projects) == 1, "Select the manifest project with --project.")
        project = project or next(iter(projects))
        require(project in projects, "Unknown Codex project.")
        return manifest_plan(projects[project])
    assignment.validate(plan)
    require(not project or project == plan["project"], "Wrong project.")
    return plan


def seed(plan, directory, fresh=False, handoff=None):
    old = None
    if (Path(directory).expanduser() / "knowledge.sqlite3").exists():
        old = latest(directory)
        require(old["project"] == plan["project"] and not fresh, "Use the original project and preserve history.")
    tasks = {}
    same = old and old["revision"] == plan["revision"]
    for task in plan["tasks"]:
        tid = task["id"]
        prior = old["tasks"].get(tid, {}) if same else {}
        tasks[tid] = dict(needs=list(prior.get("needs", [])), optional=list(prior.get("optional", [])),
                          dependencies={dep: prior.get("dependencies", {}).get(dep)
                                        for dep in task.get("depends_on", [])},
                          destinations=prior.get("destinations", {}) if same and old["plan_digest"] == digest(plan) else {})
    items = dict(old["items"]) if old else {}
    if old and not same:
        items = {k: dict(v, state="conflict") for k, v in items.items() if v["state"] != "withdrawn"}
    if not old or old["plan_digest"] != digest(plan):
        items["goal"] = dict(kind="goal", body=plan["goal"], source="plan", state="active")
    if handoff:
        data = read_json(handoff)
        require(isinstance(data, dict) and isinstance(data.get("work"), list)
                and isinstance(data.get("goals"), list), "Expected a handoff context.")
        matches = [w for w in data["work"] if isinstance(w, dict) and w.get("project") == plan["project"]]
        require(len(matches) == 1 and text(matches[0].get("goal")), "Select the exact handoff project.")
        work = matches[0]
        goals = [g for g in data["goals"] if isinstance(g, dict) and g.get("id") == work["goal"]]
        require(len(goals) == 1, "Select the exact handoff goal.")
        goal = goals[0]
        require(not any(g.get("supersedes") == goal["id"] for g in data["goals"]
                if isinstance(g, dict)),
                "Use the current handoff goal.")
        for group, fields in ((goal, ("why", "success", "defer")), (work, ("change", "gap"))):
            for key in fields:
                if text(group.get(key)):
                    items["handoff-" + key] = dict(kind="rule" if key in ("success", "defer") else "background",
                        body=group[key], source="handoff-" + digest(data), state="active")
                elif "handoff-" + key in items:
                    items["handoff-" + key] = dict(items["handoff-" + key], state="withdrawn")
        for spec in tasks.values():
            if text(goal.get("why")) and "handoff-why" not in spec["needs"] + spec["optional"]:
                spec["needs"].append("handoff-why")
            spec["destinations"] = {}
    return dict(version=1, project=plan["project"], revision=plan["revision"], plan_digest=digest(plan),
                parent=digest(old) if old else None, history=old["history"] if old else "new" if fresh else "unknown",
                items=items, tasks=tasks)


def result_info(plan, key, item, raw):
    """The coordinator imports a normalized receipt. Its conclusion is never inferred from done."""
    value = json.loads(raw, object_pairs_hook=_unique_fields)
    keys(value, ("project", "revision", "task", "receipt", "candidate", "summary", "limitations"),
         ("review", "artifact_sha256"))
    require(all(text(value[k]) for k in ("receipt", "candidate", "summary", "limitations"))
            and value["project"] == plan["project"] and value["revision"] == plan["revision"]
            and value["task"] == item["task"] and value["summary"] == item["body"],
            f"Wrong upstream result: {key}.")
    if item.get("signed"):
        review = value.get("review")
        keys(review, ("reviewer", "candidate", "decision", "reference"))
        require(review["reviewer"] == plan["reviewer"] and review["candidate"] == value["candidate"]
                and review["decision"] == "accepted" and text(review["reference"]), "Missing matching review.")
    if "original" in item:
        require(text(value.get("artifact_sha256")) and SHA.fullmatch(value["artifact_sha256"]),
                "Missing artifact fingerprint.")
    return value


def validate(plan, draft, directory):
    keys(draft, ("version", "project", "revision", "plan_digest", "parent", "history", "items", "tasks"))
    require(type(draft["version"]) is int and draft["version"] == 1
            and draft["project"] == plan["project"] and draft["revision"] == plan["revision"]
            and draft["plan_digest"] == digest(plan) and draft["history"] in ("new", "known", "unknown"),
            "Refresh this draft against the current project and plan.")
    tasks, items = draft["tasks"], draft["items"]
    require(isinstance(tasks, dict) and set(tasks) == {t["id"] for t in plan["tasks"]}
            and isinstance(items, dict) and "goal" in items, "Incomplete task or goal coverage.")
    pins = {}
    for key, item in items.items():
        keys(item, ("kind", "state", "source", "body"), ("file", "task", "original", "signed", "supersedes"))
        kind = item["kind"]
        require(identifier(key) and kind in ("goal", "rule", "background", "decision", "status", "result")
                and (key == "goal") == (kind == "goal") and item["state"] in ("active", "conflict", "withdrawn")
                and text(item["source"]) and text(item["body"]), "Invalid knowledge item.")
        if "supersedes" in item:
            previous = item["supersedes"]
            require(identifier(previous) and previous != key and previous in items and
                    items[previous]["state"] == "withdrawn", "Keep the superseded entry as withdrawn.")
        if kind == "result":
            require(identifier(item.get("task")) and "file" in item and type(item.get("signed", False)) is bool
                    and ("original" not in item or text(item["original"]) and file_name(item["original"])),
                    "Bind a result to the producing task and its receipt.")
        if "file" in item and item["state"] == "active":
            raw, pins[key] = source(directory, item["file"])
            if kind == "result":
                result_info(plan, key, item, raw)
            else:
                require(item["body"] in raw, f"Passage missing from source: {key}.")
    require(items["goal"]["state"] != "withdrawn", "A current goal is required.")
    for task in plan["tasks"]:
        spec = tasks[task["id"]]
        keys(spec, ("needs", "optional", "dependencies", "destinations"))
        required, optional = spec["needs"], spec["optional"]
        deps = spec["dependencies"]
        require(strings(required) and strings(optional) and set(required).isdisjoint(optional)
                and set(required + optional) <= items.keys() and isinstance(deps, dict)
                and set(deps) == set(task.get("depends_on", [])) and isinstance(spec["destinations"], dict),
                "Classify every dependency and use known item IDs.")
        require(all(items[k]["kind"] != "result" for k in required + optional), "Declare results via dependencies.")
        for dep, key in deps.items():
            require(key in (None, "order") or identifier(key) and key in items
                    and items[key]["kind"] == "result" and items[key]["task"] == dep,
                    "Bind the correct result or mark the dependency order-only.")
        for worker, auth in spec["destinations"].items():
            keys(auth, ("account", "scope", "allow", "budget", "reserve"), ("transport", "grant"))
            require(identifier(worker) and identifier(auth["account"]) and text(auth["scope"])
                    and ("grant" not in auth or identifier(auth["grant"]))
                    and auth.get("transport", "file") in ("file", "native")
                    and strings(auth["allow"]) and set(auth["allow"]) <= items.keys()
                    and natural(auth["budget"]) and natural(auth["reserve"]) and auth["budget"] > auth["reserve"],
                    "Supply scoped approval, allowed IDs and a byte budget with reply reserve.")
    return pins


def save(plan, draft, directory):
    pins = validate(plan, draft, directory)
    with closing(connect(directory, True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old = head(db)
        require(draft["parent"] == (digest(old) if old else None) and (not old or old["project"] == plan["project"]),
                "Concurrent edit or wrong project. Refresh from the latest edition.")
        edition = (old["edition"] if old else 0) + 1
        doc = dict(draft, edition=edition, pins=pins)
        db.execute("INSERT INTO editions VALUES (?,?,?,?)", (edition, digest(doc), canonical(doc), now()))
    return dict(project=doc["project"], edition=edition, knowledge_digest=digest(doc),
                awaiting_classification=[t for t, v in doc["tasks"].items() if None in v["dependencies"].values()])
