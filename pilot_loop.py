"""Drive a bounded, restartable project plan using local observations and reviewer receipts."""

import argparse
import hashlib
import json
import os
import platform
import re
import tempfile
import time
import uuid
from pathlib import Path, PurePosixPath

import codex_dispatch
import review_packet
import sim_resource
from runqueue import QueueError, append_events, apply, history, queue_id, replay, require


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def parse_plan(path, *, knowledge=None, drafting=False):
    path = Path(path).expanduser().resolve()
    raw = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=review_packet._unique_fields)
    require(isinstance(raw, dict) and set(raw) == {"version", "projects"} and
            type(raw["version"]) is int and raw["version"] in (1, 2), "Expected version 1 or 2 and projects.")
    require(raw["version"] == 1 or knowledge or drafting, "Version 2 requires --knowledge DIR.")
    require(isinstance(raw["projects"], list) and raw["projects"], "Provide at least one project.")
    projects = {}
    required = {"id", "goal", "reviewer", "workspace", "task", "candidate_files"}
    optional = {"sandbox", "max_attempts", "timeout", "simulator", "token_budget"}
    for entry in raw["projects"]:
        require(isinstance(entry, dict) and required <= entry.keys() <= required | optional,
                "Check the project fields against the example manifest.")
        spec = dict(entry)
        for key in required - {"candidate_files"}:
            require(isinstance(spec[key], str) and spec[key].strip(), f"Provide a nonempty {key}.")
        name = spec["id"]
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", name) and name not in projects,
                "Project IDs must be distinct and use 1–64 letters, digits, dots, hyphens or underscores.")
        workspace = (path.parent / Path(spec["workspace"]).expanduser()).resolve()
        require(workspace.is_dir(), f"Create the workspace for {name} first: {workspace}")
        spec["workspace"] = str(workspace)
        if knowledge:
            archive = Path(knowledge).expanduser().resolve()
            if len(raw["projects"]) > 1:
                archive = archive / name
            require(archive != workspace and workspace not in archive.parents and archive not in workspace.parents,
                    "Keep the knowledge archive separate from the Codex workspace.")
            spec["_knowledge"] = str(archive)
        paths = spec["candidate_files"]
        require(isinstance(paths, list) and paths, "List the files a reviewer needs in candidate_files.")
        for rel in paths:
            require(isinstance(rel, str) and rel.strip() and "\\" not in rel and ":" not in rel
                    and not PurePosixPath(rel).is_absolute() and ".." not in PurePosixPath(rel).parts
                    and str(PurePosixPath(rel)) == rel and rel != ".",
                    "Use normalized relative candidate file paths inside the workspace.")
        require(len(paths) == len(set(paths)), "A candidate file is listed twice.")
        spec["candidate_files"] = sorted(paths)
        require(spec.setdefault("sandbox", "read-only") in ("read-only", "workspace-write"), "Unknown sandbox.")
        for key, default, limit in (("max_attempts", 3, 100), ("timeout", 600, 86400)):
            value = spec.setdefault(key, default)
            require(type(value) is int and 1 <= value <= limit, f"{key} must be between 1 and {limit}.")
        if "token_budget" in spec:
            require(type(spec["token_budget"]) is int and spec["token_budget"] >= 0,
                    "token_budget must be a nonnegative integer.")
        if "simulator" in spec:
            sim = spec["simulator"]
            require(isinstance(sim, dict) and set(sim) == {"udid", "mode"}
                    and isinstance(sim["udid"], str) and sim["mode"] in ("inventory", "boot"),
                    "simulator requires a UDID and mode inventory or boot.")
            sim["udid"] = str(uuid.UUID(sim["udid"])).upper()
        projects[name] = spec
    return projects


def register(db, projects):
    with db:
        db.execute("BEGIN IMMEDIATE")
        return register_in_transaction(db, projects)


def register_in_transaction(db, projects):
    events = [dict(id="plan:" + name, type="plan", project=name, goal=spec["goal"], reviewer=spec["reviewer"])
              for name, spec in projects.items()]
    payload = encoded(list(projects.values())).decode("utf-8")
    db.execute("CREATE TABLE IF NOT EXISTS pilot_plan (slot INTEGER PRIMARY KEY CHECK(slot=1), spec TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS pilot_projects (name TEXT PRIMARY KEY)")
    db.execute("""CREATE TABLE IF NOT EXISTS pilot_grants (
               id TEXT PRIMARY KEY, project TEXT NOT NULL, reason TEXT NOT NULL)""")
    row = db.execute("SELECT spec FROM pilot_plan WHERE slot=1").fetchone()
    if row:
        require(row[0] == payload, "This queue already has a different manifest. Resume its original plan.")
    else:
        append_events(db, events)
        db.execute("INSERT INTO pilot_plan VALUES(1,?)", (payload,))
    db.executemany("INSERT OR IGNORE INTO pilot_projects VALUES(?)", [(name,) for name in projects])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def brief(state):
    head = state.head()
    project = state.projects.get(head, {})
    phase = project.get("phase", "complete")
    owner = project.get("reviewer") if phase == "review" else project.get("worker")
    return dict(head=head, phase=phase, owner=owner, resources=state.resources,
                queued=[name for name, p in state.projects.items() if p["phase"] == "queued"],
                accepted=[name for name, p in state.projects.items() if p["phase"] == "accepted"])


def fingerprint(path):
    digest = hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def publish_file(source, target):
    """Atomically publish an immutable file. Concurrent writers must agree on its bytes."""
    try:
        os.link(source, target)
    except FileExistsError:
        require(fingerprint(source) == fingerprint(target), "Stored evidence differs from the frozen copy.")


def write_once(target, value):
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=str(target.parent), delete=False) as tmp:
        path = Path(tmp.name)
        try:
            tmp.write(encoded(value))
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            publish_file(path, target)
        finally:
            path.unlink(missing_ok=True)


def freeze_files(spec, root):
    """Keep inspectable copies of exactly the declared files, hashed while copying."""
    workspace = Path(spec["workspace"])
    blobs = root / "objects"
    blobs.mkdir(mode=0o700, parents=True, exist_ok=True)
    files = []
    for rel in spec["candidate_files"]:
        source = (workspace / rel).resolve()
        require(workspace in source.parents and source.is_file(), f"Missing or out-of-workspace candidate: {rel}")
        digest = hashlib.sha256()
        size = 0
        with source.open("rb") as src, tempfile.NamedTemporaryFile(dir=str(blobs), delete=False) as tmp:
            path = Path(tmp.name)
            try:
                for chunk in iter(lambda: src.read(1024 * 1024), b""):
                    digest.update(chunk)
                    size += len(chunk)
                    tmp.write(chunk)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp.close()
                key = digest.hexdigest()
                publish_file(path, blobs / key)
            finally:
                path.unlink(missing_ok=True)
        files.append(dict(path=rel, sha256=key, bytes=size))
    return files


def device_receipts(records, run):
    receipts = []
    for event in records:
        if event["type"] == "note" and re.fullmatch(r"sim-[0-9a-f]{32}-receipt", event["id"]):
            try:
                receipt = json.loads(event["text"].removeprefix("simulator receipt "))
            except ValueError:
                continue
            if isinstance(receipt, dict) and receipt.get("run") == run:
                receipts.append(receipt)
    return receipts


def device_check(db, spec, run, records):
    if "simulator" not in spec:
        return None, None
    sim = spec["simulator"]
    reconciled = {r["request"] for r in device_receipts(records, run) if r.get("outcome") == "reconciled"}
    request = run + "-device-" + str(1 + len(reconciled))
    if len(reconciled) >= 3:
        return None, dict(state="device_attention", detail="Three checks needed reconciliation. Inspect device history.")
    args = argparse.Namespace(project=spec["id"], run=run, request=request, **sim)
    try:
        receipt = sim_resource.check(db, args)
    except sim_resource.ResourceDeferred as error:
        return None, dict(state="waiting_device", request=request, udid=sim["udid"], detail=str(error))
    except ValueError as error:
        return None, dict(state="device_attention", request=request, udid=sim["udid"], detail=str(error))
    require(receipt.get("outcome") == "verified", "Inspect simulator history before resubmitting.")
    return receipt, None


def evidence_header(spec, run, result, device):
    return dict(project=spec["id"], run=run,
                environment=f"{platform.system()} {platform.machine()} / Codex CLI ({spec['sandbox']})",
                codex=dict(thread_id=result["thread_id"], receipt=result["receipt"],
                           final_message=result["result"], message_sha256=result["sha256"]), simulator=device)


def check_frozen_files(root, expected_paths, files):
    """Read the immutable objects and return the fingerprint of those exact bytes and paths."""
    require(isinstance(files, list) and all(isinstance(item, dict) and set(item) == {"path", "bytes", "sha256"}
            and isinstance(item["sha256"], str) and re.fullmatch("[a-f0-9]{64}", item["sha256"])
            and type(item["bytes"]) is int for item in files), "Invalid frozen object list.")
    require([entry["path"] for entry in files] == expected_paths, "Frozen file set differs from the plan.")
    for item in files:
        blob = root / "objects" / item["sha256"]
        require(blob.is_file() and not blob.is_symlink() and blob.stat().st_size == item["bytes"]
                and fingerprint(blob) == item["sha256"], "Frozen candidate changed or is missing.")
    return "sha256:" + hashlib.sha256(encoded(files)).hexdigest()


def check_evidence(root, path, spec, header):
    evidence = json.loads(path.read_bytes())
    require(isinstance(evidence, dict) and set(evidence) == set(header) | {"candidate", "files"}
            and all(evidence[key] == value for key, value in header.items()),
            "Evidence does not match this plan, verified run, environment or device receipt.")
    candidate = check_frozen_files(root, spec["candidate_files"], evidence["files"])
    require(evidence["candidate"] == candidate, "Frozen candidate fingerprint differs from the plan.")
    return evidence


def knowledge_request(spec, suffix):
    import context_store
    import context_sync
    packet = context_sync.build(context_store.manifest_plan(spec), "main", "codex-cli",
                                spec["_knowledge"], suffix=suffix, native=True)
    return packet["body"], dict(context_sync.metadata(packet), suffix=suffix)


def verify_knowledge(db, spec, run):
    if "_knowledge" in spec:
        request = json.loads(db.execute("SELECT request FROM codex_runs WHERE run_id=?", (run,)).fetchone()[0])
        prior = request.get("context_binding")
        require(prior and knowledge_request(spec, prior["suffix"]) == (request["task"], prior),
                "Knowledge changed after dispatch. Reconcile the original and review the new edition.")


def verify_submission(db, project, submission):
    """Verify the ledger's pinned candidate, private evidence and artifact copies at acceptance."""
    payload = db.execute("SELECT spec FROM pilot_plan WHERE slot=1").fetchone()[0]
    key = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    spec = next(p for p in json.loads(payload) if p["id"] == project)
    run = submission["run"]
    require(codex_dispatch.belongs_to_plan(db, run, key) and re.fullmatch(r"pilot-[A-Za-z0-9_.-]+-\d+", run),
            "The execution is not bound to this plan.")
    root = Path(db.execute("PRAGMA database_list").fetchone()[2] + ".artifacts") / queue_id(db)
    path = root / "evidence" / (run + ".json")
    require(path.is_file() and not path.is_symlink() and submission["evidence"] == str(path) + " sha256:" + fingerprint(path),
            "Submitted evidence is missing or has changed.")
    result = codex_dispatch.inspect_run(db, run)
    require(result["status"] == "succeeded", "The execution receipt no longer verifies.")
    verify_knowledge(db, spec, run)
    device = None
    if "simulator" in spec:
        receipts = device_receipts([r["event"] for r in history(db, project)], run)
        matches = [r for r in receipts if r.get("outcome") == "verified" and r.get("udid") == spec["simulator"]["udid"]
                   and r.get("mode") == spec["simulator"]["mode"] and r.get("project") == project]
        require(matches, "Verified receipt for the required device is missing.")
        device = next((r for r in matches if r["request"].startswith(run + "-device-")), None)
        require(device, "Verified receipt for this plan's device request is missing.")
    evidence = check_evidence(root, path, spec, evidence_header(spec, run, result, device))
    require(submission["candidate"] == evidence["candidate"] and submission["environment"] == evidence["environment"],
            "Submission differs from its verified candidate or environment.")


def repeated_outcome(events):
    """Two consecutive attempts returned the same objection or interruption."""
    outcomes = []
    for event in events:
        kind = event["type"]
        if kind == "start":
            outcomes.append(None)
        elif outcomes and kind == "review" and event["decision"] == "changes":
            feedback = review_packet._feedback(event)
            outcomes[-1] = ("review", event["candidate"], feedback["receipt"].strip())
        elif outcomes and kind == "interrupt":
            outcomes[-1] = ("interrupt", event["reason"].strip())
    return len(outcomes) >= 2 and outcomes[-1] and outcomes[-2] == outcomes[-1]


def launch_hold(db, spec, records, project, count, granted, strategy):
    name = spec["id"]
    if count >= spec["max_attempts"] + granted:
        return dict(state="attempt_limit", project=name, attempts=count,
                    detail="Inspect history, then use grant-attempt with a reason to authorize one more run.")
    if "token_budget" in spec:
        from usage import project_usage
        usage = project_usage(db, name)
        spent = usage["total_tokens"]
        if spent is None or usage["attempts"] != count or spent >= spec["token_budget"]:
            return dict(state="usage_unknown" if spent is None or usage["attempts"] != count else "token_limit",
                        project=name, observed_tokens=spent, token_budget=spec["token_budget"], attempts=count)
    if repeated_outcome(records):
        if not strategy:
            return dict(state="stalled", project=name, attempts=count, run=project["run"],
                        next="Check evidence and supply --change-strategy RUN TEXT for this retry only.")
        require(strategy[0] == project["run"] and strategy[1].strip(),
                "The strategy must name the last stalled run and a specific change.")
    elif strategy:
        raise QueueError("A strategy change only applies to a stalled run.")
    return None


def advance(db, projects, root, retry, plan_key, strategy=None):
    state = replay(db)
    name = state.head()
    if name is None:
        return dict(state="complete", accepted=list(state.projects))
    require(name in projects, f"A separate queued project is ahead of this plan: {name}")
    project = state.projects[name]
    spec = projects[name]
    phase = project["phase"]
    records = [record["event"] for record in history(db, name)]
    count = sum(event["type"] == "start" for event in records)
    if phase == "review":
        try:
            verify_submission(db, name, project["submission"])
        except (OSError, ValueError) as error:
            return dict(state="evidence_attention", project=name, detail=str(error),
                        next="Inspect the evidence. The reviewer can return changes to request a fresh submission.")
        packet = review_packet.make_packet(db, name)
        path = root / "reviews" / (packet["packet_id"].split(":")[1] + ".json")
        write_once(path, packet)
        return dict(state="awaiting_review", project=name, reviewer=spec["reviewer"], packet_id=packet["packet_id"],
                    review_packet=str(path), evidence=project["submission"]["evidence"],
                    next="Copy the review packet, obtain the reviewer's response and run review-import on the copy.")
    if phase in ("queued", "changes", "blocked"):
        granted = db.execute("SELECT count(*) FROM pilot_grants WHERE project=?", (name,)).fetchone()[0]
        hold = launch_hold(db, spec, records, project, count, granted, strategy)
        if hold:
            return hold
        if phase == "blocked" and not retry:
            return dict(state="awaiting_retry", project=name, detail=project.get("reason"),
                        next="Inspect the workspace and receipts, then rerun with --retry-blocked.")
        suffix = ""
        if project["last_review"]:
            suffix += "\n\nThe independent reviewer requested changes. Their feedback follows:\n" + project["last_review"]["receipt"]
        if phase == "blocked":
            suffix += "\n\nPrevious interruption: " + project.get("reason", "")
        if strategy:
            suffix += "\n\nChange of approach for this attempt: " + strategy[1].strip()
        task, binding = spec["task"] + suffix, None
        if "_knowledge" in spec:
            task, binding = knowledge_request(spec, suffix)
        run = f"pilot-{name}-{count + 1}"
        result = codex_dispatch.dispatch(db, name, run, spec["workspace"], task, spec["sandbox"],
                                         spec["timeout"], background=True, plan_key=plan_key, context_binding=binding)
    else:
        run = project["run"]
        if project["worker"] != "codex" or not codex_dispatch.belongs_to_plan(db, run, plan_key):
            return dict(state="manual_work", project=name, run=run, worker=project["worker"])
        result = codex_dispatch.status(db, run)
    if result["status"] != "succeeded":
        return dict(state="running" if result["status"] == "running" else "dispatch_attention",
                    project=name, run=run, dispatch_status=result["status"], detail=result["reason"],
                    thread_id=result["thread_id"])
    try:
        verify_knowledge(db, spec, run)
    except (ValueError, OSError) as error:
        apply(db, dict(id=run + "-knowledge", type="interrupt", project=name, run=run,
                       reason="Source or knowledge changed. Recheck the task before retrying."),
              origin="manifest_evidence")
        return dict(state="awaiting_retry", project=name, run=run, detail=str(error))
    device, pending = device_check(db, spec, run, records)
    if pending:
        return dict(pending, project=name, run=run)
    path = root / "evidence" / (run + ".json")
    if not path.exists():
        try:
            files = freeze_files(spec, root)
        except (QueueError, FileNotFoundError) as error:
            apply(db, dict(id=run + "-missing", project=name, type="interrupt", run=run, reason=str(error)),
                  origin="manifest_evidence")
            return dict(state="awaiting_retry", project=name, run=run, detail=str(error),
                        next="Inspect the workspace and rerun with --retry-blocked.")
        evidence = dict(evidence_header(spec, run, result, device), files=files,
                        candidate="sha256:" + hashlib.sha256(encoded(files)).hexdigest())
        write_once(path, evidence)
    evidence = check_evidence(root, path, spec, evidence_header(spec, run, result, device))
    apply(db, dict(id=run + "-submit", type="submit", project=name, run=run, candidate=evidence["candidate"],
                   environment=evidence["environment"], evidence=str(path) + " sha256:" + fingerprint(path)),
          origin="manifest_evidence")
    return dict(state="submitted", project=name, run=run)


def run_plan(db, args):
    require(0 <= args.watch_seconds <= 86400, "--watch-seconds must be between 0 and 86400.")
    knowledge = getattr(args, "knowledge", None)
    projects = parse_plan(args.manifest, knowledge=knowledge)
    name = db.execute("PRAGMA database_list").fetchone()[2]
    require(name, "Use an on-disk database for a resumable plan.")
    import managed_routes
    import inbox
    channel = getattr(args, "review_inbox", None)
    if channel:
        require(not args.route and not args.snapshot and not managed_routes.enrolled(db),
                "Managed routes require the original review path.")
        directory = inbox.validate(channel, projects)
        info = directory.stat()
        identity = (info.st_dev, info.st_ino)
    if args.route or args.snapshot or managed_routes.enrolled(db):
        require(not getattr(args, "change_strategy", None) and
                not any("token_budget" in spec for spec in projects.values()),
                "Use the approved managed route policy for the offline fixture.")
        require(not knowledge, "Managed routes only accept their approved frozen inputs.")
        require(args.route and args.snapshot, "A managed run requires --route and --snapshot.")
        require(args.watch_seconds == 0 and not args.follow_reviews and not args.retry_blocked,
                "Use an explicit managed step or route-reconcile.")
        return managed_routes.run(db, projects, args)
    plan_key = register(db, projects)
    root = Path(name + ".artifacts") / queue_id(db)
    deadline = time.monotonic() + args.watch_seconds
    retry = args.retry_blocked
    strategy = getattr(args, "change_strategy", None)
    while True:
        version = db.execute("PRAGMA data_version").fetchone()[0]
        result = advance(db, projects, root, retry, plan_key, strategy)
        strategy = None
        retry = False
        if result["state"] == "submitted":
            continue
        if channel and result["state"] == "awaiting_review":
            receipt = inbox.collect(db, directory, projects, result["project"], identity=identity)
            if not receipt["pending"]:
                if args.follow_reviews:
                    continue
                return dict(state="review_recorded", project=result["project"], packet_id=result["packet_id"],
                            **receipt)
            result["expected_receipt"] = str(directory / receipt["filename"])
        remaining = deadline - time.monotonic()
        waitable = result["state"] in ("running", "waiting_device") or (
            args.follow_reviews and result["state"] == "awaiting_review")
        if not waitable or remaining <= 0:
            return result
        if result["state"] == "awaiting_review":
            while db.execute("PRAGMA data_version").fetchone()[0] == version:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return result
                time.sleep(min(remaining, 1))
                if channel and (os.path.lexists(result["expected_receipt"])
                                or not directory.is_dir() or not os.path.samestat(info, directory.stat())):
                    break  # a new receipt need not change SQLite
            continue
        time.sleep(min(remaining, 5 if result["state"] == "waiting_device" else 1))


def grant_attempt(db, args):
    require(args.reason.strip() and args.id.strip(), "A reason and stable request ID are required.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        import managed_routes
        if managed_routes.enrolled(db):
            return managed_routes.grant_attempt(db, args)
        row = db.execute("SELECT 1 FROM sqlite_master WHERE name='pilot_grants'").fetchone()
        require(row, "Register a manifest with run-plan first.")
        prior = db.execute("SELECT project,reason FROM pilot_grants WHERE id=?", (args.id,)).fetchone()
        if prior:
            require(prior == (args.project, args.reason), "This grant ID already has different content.")
            return dict(added=0, project=args.project)
        state = replay(db)
        require(state.head() == args.project and state.projects[args.project]["phase"] in ("changes", "blocked")
                and db.execute("SELECT 1 FROM pilot_projects WHERE name=?", (args.project,)).fetchone(),
                "Only the current manifest project awaiting rework or recovery may receive an extra attempt.")
        db.execute("INSERT INTO pilot_grants VALUES(?,?,?)", (args.id, args.project, args.reason))
        append_events(db, dict(id="grant:" + args.id, type="note", project=args.project,
                               text="One additional implementation attempt authorized: " + args.reason))
    return dict(added=1, project=args.project)


def add_commands(commands):
    grant = commands.add_parser("grant-attempt", help="allow one additional attempt after inspecting a blocked project")
    grant.add_argument("project")
    grant.add_argument("--id", required=True, help="stable request identifier")
    grant.add_argument("--reason", required=True)
    grant.add_argument("--by", help="operator authorizing a managed attempt")
    grant.add_argument("--digest", help="live approved route digest for a managed attempt")
    grant.set_defaults(pilot_handler=grant_attempt)
    parser = commands.add_parser("run-plan", help="drive a FIFO project manifest and prepare independent reviews")
    parser.add_argument("manifest")
    parser.add_argument("--knowledge", metavar="DIR", help="bind local knowledge to each Codex task")
    parser.add_argument("--route", help="approved offline route plan")
    parser.add_argument("--snapshot", help="capability snapshot pinned by the approved route")
    parser.add_argument("--watch-seconds", type=int, default=0, help="bounded local wait, up to one day")
    parser.add_argument("--follow-reviews", action="store_true", help="also wait for imported decisions")
    parser.add_argument("--review-inbox", metavar="DIR",
                        help="trust this private local review channel for current packet replies only")
    parser.add_argument("--change-strategy", nargs=2, metavar=("RUN", "TEXT"),
                        help="new approach for a specific stalled run, within existing limits")
    parser.add_argument("--retry-blocked", action="store_true", help="start a fresh attempt after checking an interruption")
    parser.set_defaults(pilot_handler=run_plan)
