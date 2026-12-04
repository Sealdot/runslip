"""Opt-in ledger policy for a bounded offline worker and an independently returned v1 packet."""

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import fixture_adapter
import pilot_loop
import review_packet
from capabilities import canonical, digest, inventory, read_json, stamp, utc
from route_policy import preview, validate
from runqueue import append_events, history, queue_id, replay, require


def now():
    return datetime.now(timezone.utc)


def enrolled(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='route_scope'").fetchone() is not None


def root(db):
    path = db.execute("PRAGMA database_list").fetchone()[2]
    require(path, "A managed route requires a persistent ledger.")
    identity = queue_id(db, create=False)
    require(identity, "Ledger identity is missing; hold for reconciliation.")
    return Path(path + ".artifacts") / identity


def manifest_digest(projects):
    return hashlib.sha256(pilot_loop.encoded(list(projects.values()))).hexdigest()


def scope(db):
    require(enrolled(db), "Enroll the v1 manifest before approving or running a managed route.")
    row = db.execute("SELECT manifest_hash,receiver FROM route_scope WHERE slot=1").fetchone()
    require(row and all(row), "Managed queue identity is incomplete; hold dispatch.")
    return row


def enroll(db, projects):
    with db:
        db.execute("BEGIN IMMEDIATE")
        key = manifest_digest(projects)
        if enrolled(db):
            require(scope(db)[0] == key, "Managed ledger has a different manifest.")
        else:
            require(not db.execute("SELECT 1 FROM sqlite_master WHERE name='route_retirement'").fetchone(),
                    "This ledger retains a retired policy audit. Use a reconciled backup for re-enrollment.")
            state = replay(db)
            require(not state.resources and all(p["phase"] in ("queued", "accepted") for p in state.projects.values()),
                    "Reconcile existing work and resource ownership before enrollment.")
            require(set(state.projects) <= set(projects), "This queue has other projects.")
            # Preserve legacy ownership. Even an orphan reservation needs operator reconciliation.
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='codex_runs'").fetchone():
                import codex_dispatch
                for (run_id,) in db.execute("SELECT run_id FROM codex_runs"):
                    result = codex_dispatch.inspect_run(db, run_id)
                    require(result["status"] in ("failed", "succeeded"), "Prior Codex run ownership is unresolved.")
            pilot_loop.register_in_transaction(db, projects)
            receiver = digest(["runslip.fixture-receiver.v1", queue_id(db)])
            fixture_adapter.initialize(root(db) / "fixture-receiver.sqlite3", receiver)
            db.execute("CREATE TABLE route_scope(slot INTEGER PRIMARY KEY CHECK(slot=1), manifest_hash TEXT, receiver TEXT)")
            db.execute("INSERT INTO route_scope VALUES(1,?,?)", (key, receiver))
            db.execute("""CREATE TABLE route_approvals(project TEXT, revision INTEGER, plan_id TEXT, digest TEXT,
                       body TEXT, approver TEXT, source TEXT, approved_at TEXT, expires TEXT, revoked TEXT, reason TEXT,
                       PRIMARY KEY(project,revision))""")
            db.execute("""CREATE TABLE route_bindings(dispatch TEXT PRIMARY KEY, project TEXT, step TEXT, attempt INTEGER,
                       approval TEXT, request TEXT, receipt_hash TEXT, closed INTEGER DEFAULT 0,
                       UNIQUE(project,step,attempt,approval))""")
            # Historical CLIs don't register this connection-local function. Their writes fail before launch.
            db.execute("""CREATE TRIGGER route_event_gate BEFORE INSERT ON events BEGIN
                       SELECT CASE WHEN runslip_authorized_event(NEW.payload) IS NOT 1
                       THEN RAISE(ABORT,'managed event requires authorization') END; END""")
        return dict(queue_id=queue_id(db, create=False), manifest_digest=key, mode="managed-offline")


def insert_event(db, event_id, payload):
    db.create_function("runslip_authorized_event", 1, lambda proposed: int(proposed == payload))
    try:
        db.execute("INSERT INTO events (id,payload) VALUES(?,?)", (event_id, payload))
    finally:
        db.create_function("runslip_authorized_event", 1, None)


def current_approval(db, project):
    c = db.execute("SELECT * FROM route_approvals WHERE project=? ORDER BY revision DESC LIMIT 1", (project,))
    row = c.fetchone()
    return dict(zip((x[0] for x in c.description), row)) if row else None


def live_approval(db, plan, instant):
    a = current_approval(db, plan["project_id"])
    require(a and a["digest"] == digest(plan) and a["revoked"] is None, "Missing, superseded or revoked approval.")
    require(utc(a["approved_at"]) <= instant < utc(a["expires"]), "Approval expired or not yet active.")
    return a


def projects_for(db):
    row = db.execute("SELECT spec FROM pilot_plan WHERE slot=1").fetchone()
    require(row, "Frozen manifest is missing; hold dispatch.")
    return {p["id"]: p for p in json.loads(row[0])}


def contract(db, projects, plan, snapshot, manifest_path, instant):
    key, _ = scope(db)
    report = preview(plan, snapshot, instant)
    require(key == manifest_digest(projects) == plan["manifest_digest"]
            and queue_id(db, create=False) == plan["queue_id"], "Plan is for another manifest or queue.")
    project = plan["project_id"]
    require(project in projects and replay(db).head() == project, "Approval or dispatch requires the current head.")
    require(report["decision"] == "ready", "Route on hold: " + json.dumps(report["steps"], sort_keys=True))
    steps = plan["steps"]
    require(len(steps) == 2 and steps[0]["role"] == "implementer" and steps[0]["action"] == "inspect"
            and steps[1]["role"] == "independent_reviewer" and steps[1]["depends_on"] == [steps[0]["id"]]
            and steps[1]["owner"] == projects[project]["reviewer"], "Expected an inspection and its designated reviewer.")
    worker, audit = [s["selected"] for s in report["steps"]]
    require(worker["mode"] == "fixture" and worker["endpoint_id"] == "fixture-worker"
            and audit["mode"] == "manual" and audit["endpoint_id"] == "manual-packet", "Only the offline fixture and manual review are enabled.")
    b = plan["boundary"]
    spec = projects[project]
    workspace = (Path(manifest_path).resolve().parent / b["workspace"]).resolve()
    require(str(workspace) == spec["workspace"] and spec["sandbox"] == "read-only" and "simulator" not in spec,
            "Managed offline work requires the exact read-only workspace and no physical device.")
    require(set(spec["candidate_files"]) == set(b["read"]) and set(b["actions"]) == {"inspect", "audit"}
            and not b["write"] and not b["egress"] and not b["foreground"] and b["local_only"]
            and set(b["resources"]) <= {"fixture-device"} and plan["budget"]["cap_minor"] == 0
            and report["cost_minor"] == 0, "Boundary exceeds offline inspection permissions.")
    return worker


def approve(db, args):
    plan, snapshot = read_json(args.plan), read_json(args.snapshot)
    projects = pilot_loop.parse_plan(args.manifest)
    with db:
        db.execute("BEGIN IMMEDIATE")
        instant = now()
        contract(db, projects, plan, snapshot, args.manifest, instant)
        fingerprint = digest(plan)
        require(args.digest == fingerprint and args.by.strip() and args.source.strip()
                and utc(args.expires) > instant, "Confirm the preview digest, approver, source and future expiry.")
        project = plan["project_id"]
        old = current_approval(db, project)
        if old and old["digest"] == fingerprint:
            require(not old["revoked"] and (args.by, args.source, args.expires) ==
                    (old["approver"], old["source"], old["expires"]), "Approval conflict; use a new revision.")
            return dict(added=0, plan_digest=fingerprint)
        require(not old or plan["revision"] > old["revision"], "Approval revision must increase.")
        require(replay(db).projects[project]["phase"] in ("queued", "changes", "blocked"),
                "Resolve the current attempt before changing its approval.")
        db.execute("INSERT INTO route_approvals VALUES(?,?,?,?,?,?,?,?,?,NULL,NULL)",
                   (project, plan["revision"], plan["plan_id"], fingerprint, canonical(plan).decode(), args.by,
                    args.source, stamp(instant), args.expires))
        return dict(added=1, plan_digest=fingerprint)


def revoke(db, args):
    with db:
        db.execute("BEGIN IMMEDIATE")
        scope(db)
        approval = current_approval(db, args.project)
        require(approval and approval["digest"] == args.digest and args.by.strip() and args.reason.strip(),
                "Specify the current approval digest, operator and reason.")
        reason = canonical(dict(by=args.by, reason=args.reason)).decode()
        if approval["revoked"]:
            require(reason == approval["reason"], "Conflicting revocation.")
            return dict(added=0, state="hold")
        db.execute("UPDATE route_approvals SET revoked=?,reason=? WHERE project=? AND revision=?",
                   (stamp(now()), reason, args.project, approval["revision"]))
        return dict(added=1, state="hold")


def binding(db, dispatch):
    row = db.execute("SELECT request,receipt_hash,closed FROM route_bindings WHERE dispatch=?", (dispatch,)).fetchone()
    require(row, "Unknown managed run; reconcile ownership.")
    return json.loads(row[0]), row[1], row[2]


def guard_event(db, event, origin, state):
    kind = event["type"]
    if kind == "review":
        require(origin == "review_import", "Use the designated review packet.")
        current = state.projects.get(event["project"], {})
        sub = current.get("submission")
        require(current.get("phase") == "review" and sub and sub["id"] == event["submission"],
                "Review must reference the current submission and candidate.")
        detail = json.loads(event["receipt"])
        prefix = current["reviewer"] + "#"
        require(detail["source"].startswith(prefix) and detail["source"][len(prefix):].strip(),
                "Review source must locate the designated session and its message.")
        if event["decision"] == "accepted":
            verify(db, sub)
        return
    if kind == "note" and origin == "manual":
        require(len(event["id"]) == 32 and all(c in "0123456789abcdef" for c in event["id"]),
                "Use the note command for observations on a managed ledger.")
        return
    allowed = {"route_fixture": ("start", "acquire", "release", "submit"), "route_reconcile": ("release", "interrupt")}
    require(kind in allowed.get(origin, ()), "Use the approved managed run-plan entry point.")
    dispatch = event["id"] if kind == "start" else event["run"]
    req, _, closed = binding(db, dispatch)
    require(not closed and req["project"] == event["project"] and req["queue_id"] == queue_id(db, create=False),
            "Event has no current, owned reservation.")
    if origin == "route_fixture":
        a = current_approval(db, req["project"])
        require(a and a["digest"] == req["approval"], "Event is outside the approved revision.")
        live_approval(db, json.loads(a["body"]), now())
    if kind == "start":
        require(event["worker"] == req["owner"], "Worker differs from the approved binding.")
    if kind in ("acquire", "release"):
        require(event["resource"] in req["resources"], "Resource is outside the approved binding.")
    if kind == "release" and origin == "route_fixture":
        require(receipt_for(db, req), "Resource cannot return before receiver observation.")
    if kind == "submit":
        verify(db, event)


def check_prior_receipts(db):
    for raw, saved, closed in db.execute("SELECT request,receipt_hash,closed FROM route_bindings WHERE receipt_hash IS NOT NULL"):
        req = json.loads(raw)
        receipt = receipt_for(db, req)
        require(receipt and digest(receipt) == saved, "Historical acceptance evidence lost or changed; hold dispatch.")
        if not closed:
            row = db.execute("SELECT payload FROM events WHERE id=?", (req["dispatch_id"]+"-submit",)).fetchone()
            require(row, "Historical submission missing; hold dispatch.")
            verify_files(db, json.loads(row[0]), req, receipt)


def attempt_grants(db, project):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='route_attempt_grants'").fetchone():
        return []
    rows = db.execute("SELECT id,approval,attempt,operator,reason,at FROM route_attempt_grants "
                      "WHERE project=? ORDER BY attempt,at,id", (project,))
    columns = [col[0] for col in rows.description]
    return [dict(zip(columns, row)) for row in rows]


def next_attempt(db, project):
    return 1 + sum(row["event"]["type"] == "start" for row in history(db, project))


def grant_attempt(db, args):
    """Grant one numbered attempt under the current human approval in the caller's transaction."""
    require(args.by and args.by.strip() and args.digest, "Provide --by and --digest for a managed grant.")
    db.execute("""CREATE TABLE IF NOT EXISTS route_attempt_grants(
               id TEXT PRIMARY KEY, project TEXT NOT NULL, approval TEXT NOT NULL, attempt INTEGER NOT NULL,
               operator TEXT NOT NULL, reason TEXT NOT NULL, at TEXT NOT NULL, UNIQUE(project,approval,attempt))""")
    prior = db.execute("SELECT project,approval,operator,reason,attempt FROM route_attempt_grants WHERE id=?",
                       (args.id,)).fetchone()
    if prior:
        require(prior[:4] == (args.project, args.digest, args.by, args.reason), "Grant ID has different content.")
        return dict(added=0, project=args.project, attempt=prior[4])
    state = replay(db)
    require(state.head() == args.project and state.projects[args.project]["phase"] in ("changes", "blocked")
            and not state.resources, "Reconcile the current head and its resources before granting an attempt.")
    approval = current_approval(db, args.project)
    require(approval and approval["digest"] == args.digest and approval["approver"] == args.by,
            "Grant requires the operator and digest of the current approval.")
    live_approval(db, json.loads(approval["body"]), now())
    check_prior_receipts(db)
    number = next_attempt(db, args.project)
    require(number > projects_for(db)[args.project]["max_attempts"], "The manifest still has attempts available.")
    require(not any(g["attempt"] == number and g["approval"] == args.digest for g in attempt_grants(db, args.project)),
            "The next attempt already has a grant for this approval.")
    db.execute("INSERT INTO route_attempt_grants VALUES(?,?,?,?,?,?,?)",
               (args.id, args.project, args.digest, number, args.by, args.reason, stamp(now())))
    note_id = digest(["managed-attempt-grant", queue_id(db, create=False), args.id])[:32]
    append_events(db, dict(type="note", id=note_id, project=args.project,
                           text=f"Attempt {number} authorized by {args.by} for {args.digest} ({args.id}): {args.reason}"))
    return dict(added=1, project=args.project, attempt=number)


def reserve(db, projects, plan, snapshot, manifest):
    project = plan["project_id"]
    approval = live_approval(db, plan, now())
    worker = contract(db, projects, plan, snapshot, manifest, now())
    state = replay(db)
    current = state.projects[project]
    if current["phase"] == "working":
        request, _, closed = binding(db, current["run"])
        require(not closed and request["approval"] == approval["digest"] and request["selected"] == worker,
                "Existing run has different ownership or routing.")
        return request
    require(current["phase"] in ("queued", "changes", "blocked") and not state.resources,
            "Entry or resource ownership is not clear.")
    check_prior_receipts(db)
    count = next_attempt(db, project)
    if count > projects[project]["max_attempts"]:
        require(any(g["attempt"] == count and g["approval"] == approval["digest"] for g in attempt_grants(db, project)),
                "Managed attempt limit reached. Use grant-attempt for this approval and next attempt.")
    step = plan["steps"][0]
    identity = [plan["queue_id"], project, step["id"], count, approval["digest"]]
    dispatch = digest(identity)
    spec = projects[project]
    workspace = Path(spec["workspace"])
    for rel in spec["candidate_files"]:
        require((workspace / rel).resolve() == workspace / rel, "Candidate path traverses a symbolic link.")
    frozen = pilot_loop.freeze_files(spec, root(db))
    request = dict(dispatch_id=dispatch, queue_id=plan["queue_id"], project=project, step=step["id"], attempt=count,
                   approval=approval["digest"], selected=worker, workspace=projects[project]["workspace"],
                   owner=step["owner"], files=spec["candidate_files"], frozen_files=frozen, resources=plan["boundary"]["resources"])
    db.execute("INSERT INTO route_bindings(dispatch,project,step,attempt,approval,request) VALUES(?,?,?,?,?,?)",
               (dispatch, project, step["id"], count, approval["digest"], canonical(request).decode()))
    events = [dict(id=dispatch, type="start", project=project, worker=step["owner"])]
    for resource in request["resources"]:
        events.append(dict(id=dispatch+"-acquire", type="acquire", project=project, run=dispatch, resource=resource))
    append_events(db, events, origin="route_fixture")
    return request


def receipt_for(db, request, *, accept=False):
    return fixture_adapter.observe(root(db) / "fixture-receiver.sqlite3", scope(db)[1], request, accept=accept)


def header(req, receipt):
    return dict(project=req["project"], run=req["dispatch_id"], environment="RunSlip offline fixture v1",
                fixture=receipt, approval=req["approval"])


def verify(db, sub):
    req, saved_hash, closed = binding(db, sub["run"])
    a = current_approval(db, req["project"])
    require(a and a["digest"] == req["approval"] and not closed, "Submission approval differs from binding.")
    live_approval(db, json.loads(a["body"]), now())
    receipt = receipt_for(db, req)
    require(receipt and digest(receipt) == saved_hash, "Receiver or receipt missing; reconcile.")
    verify_files(db, sub, req, receipt)


def verify_files(db, sub, req, receipt):
    path = root(db) / "evidence" / (req["dispatch_id"] + ".json")
    require(path.is_file() and not path.is_symlink() and
            sub["evidence"] == str(path) + " sha256:" + pilot_loop.fingerprint(path), "Frozen evidence changed.")
    evidence = pilot_loop.check_evidence(root(db), path, projects_for(db)[req["project"]], header(req, receipt))
    require(evidence["files"] == req.get("frozen_files") and sub["candidate"] == evidence["candidate"] == receipt["candidate"]
            and sub["environment"] == evidence["environment"],
            "Frozen candidate or environment changed.")


def release_events(state, request):
    require(state.resources == {r: request["dispatch_id"] for r in request["resources"]},
            "Resource ownership differs from the reservation; hold for investigation.")
    return [dict(id=request["dispatch_id"]+"-release", type="release", project=request["project"],
                 run=request["dispatch_id"], resource=r) for r in request["resources"]]


def run(db, projects, args):
    plan, snapshot = read_json(args.route), read_json(args.snapshot)
    with db:
        db.execute("BEGIN IMMEDIATE")
        scope(db)
        validate(plan)
        project = plan["project_id"]
        state = replay(db)
        require(list(state.projects) == list(projects) and scope(db)[0] == manifest_digest(projects),
                "Queue history differs from the enrolled manifest; hold dispatch.")
        if state.head() is None:
            check_prior_receipts(db)
            return dict(state="complete")
        require(isinstance(project, str) and project == state.head(), "Route must match the current queue head.")
        if state.projects[project]["phase"] == "review":
            sub = state.projects[project]["submission"]
            inventory(snapshot)
            req, _, _ = binding(db, sub["run"])
            require(req["approval"] == digest(plan) and plan["snapshot_digest"] == digest(snapshot)
                    and plan["manifest_digest"] == manifest_digest(projects), "Pending submission has a different binding.")
            verify(db, sub)
            return dict(state="awaiting_review", packet=review_packet.make_packet(db, project))
        request = reserve(db, projects, plan, snapshot, args.manifest)
    # Intent is durable first. A receiver acceptance survives a coordinator rollback.
    with db:
        db.execute("BEGIN IMMEDIATE")
        state = replay(db)
        if state.projects[project]["phase"] == "review":
            sub = state.projects[project]["submission"]
            require(sub["run"] == request["dispatch_id"], "Current submission belongs to another attempt.")
            verify(db, sub)
            return dict(state="awaiting_review", packet=review_packet.make_packet(db, project))
        require(state.head() == project and state.projects[project]["phase"] == "working"
                and state.projects[project]["run"] == request["dispatch_id"], "Attempt changed; reconcile.")
        live_approval(db, plan, now())
        selected = contract(db, projects, plan, snapshot, args.manifest, now())
        require(selected == request["selected"], "Actual route differs from its approved reservation.")
        receipt = receipt_for(db, request, accept=True)
        location = root(db)
        path = location / "evidence" / (request["dispatch_id"] + ".json")
        fields = header(request, receipt)
        if not path.exists():
            pilot_loop.write_once(path, dict(fields, files=request["frozen_files"], candidate=receipt["candidate"]))
        evidence = pilot_loop.check_evidence(location, path, projects[project], fields)
        events = release_events(state, request)
        events.append(dict(type="submit", id=request["dispatch_id"]+"-submit", run=request["dispatch_id"],
                           project=project, candidate=evidence["candidate"], environment=fields["environment"],
                           evidence=str(path) + " sha256:" + pilot_loop.fingerprint(path)))
        db.execute("UPDATE route_bindings SET receipt_hash=? WHERE dispatch=?", (digest(receipt), request["dispatch_id"]))
        append_events(db, events, origin="route_fixture")
        return dict(state="awaiting_review", packet=review_packet.make_packet(db, project),
                    external_run_id=receipt["external_run_id"])


def reconcile(db, args):
    """Close only the synchronous fake receiver's known attempt; retain all evidence."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        scope(db)
        state = replay(db)
        require(state.head() == args.project and state.projects[args.project]["phase"] == "working"
                and state.projects[args.project]["run"] == args.run and args.reason.strip(), "Unknown attempt or reason.")
        req, _, closed = binding(db, args.run)
        require(not closed, "Attempt already closed.")
        received = receipt_for(db, req)
        events = release_events(state, req)
        events.append(dict(id=args.run+"-reconcile", type="interrupt", project=args.project, run=args.run, reason=args.reason))
        append_events(db, events, origin="route_reconcile")
        db.execute("UPDATE route_bindings SET closed=1,receipt_hash=? WHERE dispatch=?",
                   (digest(received) if received else None, args.run))
        return dict(state="blocked", accepted_by_receiver=bool(received), run=args.run)


def status(args):
    path = Path(args.db).expanduser().resolve()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        return project_status(db, args.project, replay(db), now())


def project_status(db, project, state, instant):
    scope(db)
    require(project in state.projects, "Unknown managed project.")
    approval = current_approval(db, project)
    bindings = []
    for raw, receipt_hash, closed in db.execute(
            "SELECT request,receipt_hash,closed FROM route_bindings WHERE project=? ORDER BY attempt", (project,)):
        req = json.loads(raw)
        bindings.append(dict(dispatch_id=req["dispatch_id"], step=req["step"], attempt=req["attempt"],
                             owner=req["owner"], selected=req["selected"], plan_digest=req["approval"],
                             receipt_hash=receipt_hash, closed=bool(closed)))
    if approval:
        approval.pop("body")
        approval["effective"] = not approval["revoked"] and utc(approval["approved_at"]) <= instant < utc(approval["expires"])
    return dict(queue_id=queue_id(db, create=False), head=state.head(), project=state.projects[project],
                resources=state.resources, approval=approval, bindings=bindings,
                attempt_grants=attempt_grants(db, project))


def retire(db, args):
    with db:
        db.execute("BEGIN IMMEDIATE")
        scope(db)
        require(args.confirm_v1 and args.queue_id == queue_id(db, create=False) and args.by.strip() and args.reason.strip(),
                "Confirm the queue, operator, reason and return to v1.")
        state = replay(db)
        require(not state.resources and all(p["phase"] in ("queued","accepted") for p in state.projects.values()),
                "Resolve active work, claims and reviews before retiring managed mode.")
        check_prior_receipts(db)
        db.execute("CREATE TABLE route_retirement(queue_id TEXT PRIMARY KEY, operator TEXT, reason TEXT, at TEXT, seq INTEGER)")
        db.execute("INSERT INTO route_retirement SELECT ?,?,?,?,COALESCE(MAX(seq),0) FROM events",
                   (args.queue_id,args.by,args.reason,stamp(now())))
        db.execute("ALTER TABLE route_scope RENAME TO retired_route_scope")
        db.execute("DROP TRIGGER route_event_gate")
        return dict(mode="v1", head=state.head(), audit_preserved=True)


def add_commands(commands):
    from cli_views import display_options
    p = commands.add_parser("route-status", help="inspect approval and bindings using a read-only ledger connection")
    display_options(p)
    p.add_argument("project")
    p.set_defaults(offline_handler=status)
    p = commands.add_parser("route-retire", help="explicitly return a reconciled managed ledger to v1")
    for name in ("queue-id", "by", "reason"):
        p.add_argument("--"+name, required=True)
    p.add_argument("--confirm-v1", action="store_true", required=True)
    p.set_defaults(pilot_handler=retire)
    from route_example import example
    p = commands.add_parser("route-example", help="create a fresh fictional enrolled queue for offline practice")
    p.add_argument("directory")
    p.set_defaults(offline_handler=example)
    p = commands.add_parser("route-enroll", help="enroll an idle v1 ledger in managed offline mode")
    p.add_argument("manifest")
    p.set_defaults(pilot_handler=lambda db, a: enroll(db, pilot_loop.parse_plan(a.manifest)))
    p = commands.add_parser("route-approve", help="record a human approval of a specific route digest")
    p.add_argument("manifest")
    p.add_argument("plan")
    for name in ("snapshot", "digest", "by", "source", "expires"):
        p.add_argument("--"+name, required=True)
    p.set_defaults(pilot_handler=approve)
    p = commands.add_parser("route-revoke", help="revoke the current approved revision")
    p.add_argument("project")
    for name in ("digest", "by", "reason"):
        p.add_argument("--"+name, required=True)
    p.set_defaults(pilot_handler=revoke)
    p = commands.add_parser("route-reconcile", help="reconcile an interrupted offline fixture attempt")
    p.add_argument("project")
    for name in ("run", "reason"):
        p.add_argument("--"+name, required=True)
    p.set_defaults(pilot_handler=reconcile)
