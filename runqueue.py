#!/usr/bin/env python3
"""RunSlip: a local project queue with shared resources and independent review."""

import argparse
import json
import re
import sqlite3
import sys
import uuid
from contextlib import closing
from pathlib import Path


class QueueError(ValueError):
    pass


FIELDS = {
    "plan": ("goal", "reviewer"),
    "start": ("worker",),
    "acquire": ("run", "resource"),
    "release": ("run", "resource"),
    "handoff": ("run", "worker"),
    "interrupt": ("run", "reason"),
    "submit": ("run", "candidate", "environment", "evidence"),
    "review": ("submission", "candidate", "reviewer", "decision", "receipt"),
    "note": ("text",),
}


def require(condition, message):
    if not condition:
        raise QueueError(message)


def validate(event):
    require(isinstance(event, dict), "An event must be a JSON object.")
    kind = event.get("type")
    require(isinstance(kind, str) and kind in FIELDS, "Unknown event type.")
    keys = {"id", "type", "project", *FIELDS[kind]}
    require(set(event) == keys, f"{kind}: expected fields {', '.join(sorted(keys))}.")
    for key in keys:
        value = event[key]
        require(isinstance(value, str) and value.strip(), f"{kind}: empty {key}.")


class Queue:
    def __init__(self):
        self.projects = {}
        self.resources = {}

    def head(self):
        return next((name for name, p in self.projects.items() if p["phase"] != "accepted"), None)

    def advance(self, event):
        kind, name, event_id = event["type"], event["project"], event["id"]
        if kind == "plan":
            require(name not in self.projects, f"{name} already exists in this queue.")
            self.projects[name] = {
                "phase": "queued", "goal": event["goal"], "reviewer": event["reviewer"],
                "run": None, "worker": None, "submission": None, "last_review": None,
            }
            return

        require(name in self.projects, f"Unknown project {name}.")
        project = self.projects[name]
        if kind == "note":
            return
        require(self.head() == name, f"Cannot advance {name}. Current queue head: {self.head()}.")
        if kind == "start":
            require(project["phase"] in ("queued", "changes", "blocked"), "Project is not ready for a new attempt.")
            project.update(phase="working", run=event_id, worker=event["worker"])
            return
        if kind == "review":
            require(project["phase"] == "review", "No submission awaits review.")
            submitted = project["submission"]
            require(event["submission"] == submitted["id"] and event["candidate"] == submitted["candidate"],
                    "Review must reference the current submission and candidate.")
            require(event["reviewer"] == project["reviewer"], "Reviewer differs from the plan.")
            require(event["decision"] in ("accepted", "changes"), "Decision must be accepted or changes.")
            project.update(phase=event["decision"], last_review=event.copy())
            return

        require(project["phase"] == "working" and project["run"] == event["run"],
                "This worker attempt is no longer active.")
        if kind == "acquire":
            resource = event["resource"]
            require(resource not in self.resources, f"Resource {resource} is already held.")
            self.resources[resource] = event["run"]
            return
        if kind == "release":
            resource = event["resource"]
            require(self.resources.get(resource) == event["run"], f"This run does not hold {resource}.")
            del self.resources[resource]
            return

        require(event["run"] not in self.resources.values(), "Record resource return first.")
        if kind == "handoff":
            require(event["worker"] != project["worker"], "Set a different worker for handoff.")
            project.update(run=event_id, worker=event["worker"])
        elif kind == "interrupt":
            project.update(phase="blocked", reason=event["reason"])
        elif kind == "submit":
            project.update(phase="review", submission=event.copy())

    def snapshot(self):
        return {"head": self.head(), "resources": self.resources, "projects": self.projects}


def connect(path):
    if str(path) != ":memory:":
        path = Path(path).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=5)
    db.execute("""CREATE TABLE IF NOT EXISTS events (
        seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, payload TEXT NOT NULL,
        recorded_utc TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
    )""")
    return db


def replay(db):
    state = Queue()
    for (payload,) in db.execute("SELECT payload FROM events ORDER BY seq"):
        state.advance(json.loads(payload))
    return state


def queue_id(db, *, create=True):
    """Identify a ledger across restarts. Preserve a transaction owned by the caller."""
    table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='queue_identity'").fetchone()
    if table:
        row = db.execute("SELECT value FROM queue_identity WHERE slot=1").fetchone()
        if row:
            return row[0]
    if not create:
        return None
    own = not db.in_transaction
    try:
        if own:
            db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS queue_identity (slot INTEGER PRIMARY KEY CHECK(slot=1), value TEXT NOT NULL)")
        db.execute("INSERT OR IGNORE INTO queue_identity(slot,value) VALUES(1,?)", (uuid.uuid4().hex,))
        value = db.execute("SELECT value FROM queue_identity WHERE slot=1").fetchone()[0]
        if own:
            db.commit()
        return value
    except BaseException:
        if own:
            db.rollback()
        raise


def append_events(db, batch, *, origin="manual"):
    """Append to the caller's write transaction, including managed-run checks."""
    from codex_dispatch import guard_event
    import managed_routes

    require(db.in_transaction, "An active write transaction is required.")
    if isinstance(batch, dict):
        batch = [batch]
    require(isinstance(batch, list) and batch, "Provide an event or a nonempty event array.")
    state = replay(db)
    added = 0
    for event in batch:
        validate(event)
        payload = json.dumps(event, ensure_ascii=False, sort_keys=True)
        prior = db.execute("SELECT payload FROM events WHERE id = ?", (event["id"],)).fetchone()
        if prior:
            require(prior[0] == payload, "Event ID was already used with different content.")
            continue
        kind = event["type"]
        if re.fullmatch(r"sim-[0-9a-f]{32}-(?:receipt|acquire|release)", event["id"]):
            require(origin == "simulator", "This event ID is reserved for observed simulator operations.")
        if kind in ("acquire", "release") and event["resource"].casefold().startswith("ios-simulator:"):
            require(origin == "simulator", "Use sim-check or sim-reconcile for a managed iOS simulator.")
        governed = managed_routes.enrolled(db)
        if governed:
            managed_routes.guard_event(db, event, origin, state)
        elif kind in ("start", "handoff", "interrupt", "submit", "review"):
            has_plans = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pilot_projects'").fetchone()
            if has_plans and db.execute("SELECT 1 FROM pilot_projects WHERE name=?", (event["project"],)).fetchone():
                allowed = {"start": ("manifest_dispatch",), "handoff": (), "submit": ("manifest_evidence",),
                           "interrupt": ("manifest_evidence", "dispatch_recovery"), "review": ("review_import",)}
                require(origin in allowed[kind],
                        "This project is managed by run-plan. Use its dispatch, recovery or review-import entry point.")
                if kind == "review" and event["decision"] == "accepted":
                    from pilot_loop import verify_submission
                    require(state.projects[event["project"]]["phase"] == "review", "No submission awaits review.")
                    verify_submission(db, event["project"], state.projects[event["project"]]["submission"])
        guard_event(db, event, origin=origin)
        state.advance(event)
        if governed:
            managed_routes.insert_event(db, event["id"], payload)
        else:
            db.execute("INSERT INTO events (id, payload) VALUES (?, ?)", (event["id"], payload))
        added += 1
    return added, state


def apply(db, batch, *, origin="manual"):
    with db:
        db.execute("BEGIN IMMEDIATE")
        return append_events(db, batch, origin=origin)


def history(db, name=None):
    for seq, timestamp, raw in db.execute("SELECT seq, recorded_utc, payload FROM events ORDER BY seq"):
        event = json.loads(raw)
        if name is None or name == event["project"]:
            yield {"seq": seq, "recorded_utc": timestamp, "event": event}


def print_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def main():
    import cli_views
    import handoff
    import assignment
    import context_sync
    import doubao_adapter
    import antigravity_adapter
    import fusion
    import overview
    import usage
    import weekly
    import recovery
    import devin_adapter
    import discovery
    import value_report
    import plan_draft
    import codex_dispatch
    import review_packet
    import sim_resource
    import pilot_loop
    import capabilities
    import route_policy
    import managed_routes
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db", default=".runqueue/state.sqlite3", help="shared local queue file")
    commands = cli.add_subparsers(dest="action", required=True)
    demo = commands.add_parser("demo", help="walk through the bundled fictional example in memory")
    demo.add_argument("--lang", choices=("en", "zh"), help="narrate the fictional events")
    status = commands.add_parser("status", help="show queue head, resource claims and review state")
    status.add_argument("--brief", action="store_true", help="show the current blocker and next owner")
    cli_views.display_options(status)
    ingest = commands.add_parser("apply", help="record one event or an atomic batch of events")
    ingest.add_argument("file", help="JSON file, or - for stdin")
    log = commands.add_parser("history", help="show local event and note history")
    log.add_argument("--project")
    note = commands.add_parser("note", help="append a private observation or progress note")
    note.add_argument("project")
    note.add_argument("text")
    for module in (codex_dispatch, review_packet, sim_resource, pilot_loop, capabilities, route_policy,
                   managed_routes, plan_draft, cli_views, handoff, discovery, value_report, assignment,
                   doubao_adapter, antigravity_adapter, devin_adapter, recovery, weekly, context_sync, usage, overview, fusion):
        module.add_commands(commands)
    args = cli.parse_args()
    try:
        if hasattr(args, "provider_handler"):
            print_json(args.provider_handler(args))
            return 0
        if hasattr(args, "offline_handler"):
            result = args.offline_handler(args)
            if args.action != "overview" or result is not None:
                cli_views.output(args, result)
            return 0
        with closing(connect(":memory:" if args.action == "demo" else args.db)) as db:
            if hasattr(args, "pilot_handler"):
                print_json(args.pilot_handler(db, args))
            elif args.action == "demo":
                example = Path(__file__).resolve().parent / "examples" / "two-projects.json"
                view = cli_views.View(args.lang)
                for event in json.loads(example.read_text(encoding="utf-8")):
                    _, state = apply(db, event)
                    if args.lang:
                        print(view.demo_event(event, state))
                        continue
                    phase = state.projects[event["project"]]["phase"]
                    print(f"{event['id']:12} {event['type']:8} {event['project']:6} {phase:9} "
                          f"head={state.head()} resources={','.join(state.resources) or '-'}")
            elif args.action == "apply":
                raw = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
                batch = json.loads(raw)
                added, state = apply(db, batch)
                print_json({"added": added, "head": state.head()})
            elif args.action == "note":
                event = {"id": uuid.uuid4().hex, "type": "note", "project": args.project, "text": args.text}
                apply(db, event)
                print_json({"note_id": event["id"]})
            elif args.action == "status":
                state = replay(db)
                data = pilot_loop.brief(state) if args.brief else state.snapshot()
                if args.brief and args.format == "text":
                    data["head_project"] = state.projects.get(data["head"])
                cli_views.output(args, data)
            elif args.action == "history":
                print_json(list(history(db, args.project)))
    except (OSError, sqlite3.Error, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.exit(main())
