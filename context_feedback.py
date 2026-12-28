"""Receipt evidence and explicit readback for file-based, continuing sessions."""

import hashlib
import json
from contextlib import closing
from pathlib import Path

import context_store as store
import recovery
from capabilities import canonical, digest, identifier, keys, natural, read_json, utc
from handoff import SHA, text
from review_packet import _unique_fields
from runqueue import require

STAGES = ("delivered", "understood", "adopted", "disputed")
BOUND = ("project", "task", "job", "edition", "knowledge_digest", "audience", "mode", "prior",
         "items", "supplied", "size_bytes", "prompt_sha256")


def verify(directory, data):
    receipt = data["receipt"]
    raw, _ = store.source(directory, receipt["evidence"], receipt["sha256"])
    if receipt["stage"] == "delivered":
        proof = json.loads(raw, object_pairs_hook=_unique_fields)
        require(isinstance(proof, dict), "Expected a delivery receipt.")
        if "context_binding" in proof:
            require(isinstance(proof["context_binding"], dict)
                    and proof["context_binding"].get("packet") == receipt["packet"]
                    and proof.get("worker") == receipt["worker"] and proof.get("session_id") == receipt["session"]
                    and proof.get("job") == receipt["run"] == data["job"]
                    and proof.get("prompt_sha256") == data["prompt_sha256"] and proof.get("phase") == "review",
                    "Mismatched adapter receipt.")
        else:
            require(all(proof.get(k) == receipt[k] for k in ("packet", "worker", "account", "session", "run")),
                    "Wrong session or delivery reference.")
        allocation = data["audience"].get("allocation")
        if allocation:
            # A worker ID or an echoed request is not proof of the model that actually ran.
            expected = {k: allocation[k] for k in ("model", "version")}
            expected.update(mode=allocation["session"]["mode"], parent=allocation["session"]["parent"])
            require(proof.get("actual") == expected, "Reconcile actual model, version and session mode.")
    else:
        require(text(receipt.get("quote")) and receipt["quote"] in raw and text(receipt.get("assessment"))
                and identifier(receipt.get("checked_by")), "Bind the judgment to an exact passage and reviewer.")


def valid(directory, data):
    try:
        verify(directory, data)
        return True
    except (ValueError, OSError):
        return False


def identity(worker, session):
    return digest([worker, session])


def record(args):
    packet, receipt = read_json(args.preview), read_json(args.receipt)
    require(isinstance(packet, dict) and all(k in packet for k in BOUND) and text(packet.get("body"))
            and packet.get("packet") == digest({k: packet[k] for k in BOUND})
            and packet["prompt_sha256"] == hashlib.sha256(packet["body"].encode()).hexdigest(),
            "Modified or incomplete preview.")
    return persist(args, packet, receipt)


def persist(args, packet, receipt):
    audience = packet["audience"]
    keys(receipt, ("packet", "worker", "account", "session", "run", "stage", "evidence", "sha256"),
         ("assessment", "checked_by", "quote", "metrics", "case"))
    if "case" in receipt:
        require(receipt["stage"] in ("adopted", "disputed") and identifier(receipt["case"]),
                "Identify a comparable reviewed case.")
    if "metrics" in receipt:
        metrics = receipt["metrics"]
        keys(metrics, (), ("seconds", "cost", "rework", "parallel"))
        require(receipt["stage"] in ("adopted", "disputed")
                and all(natural(v) if k != "parallel" else type(v) is bool for k, v in metrics.items()),
                "Only measured cost, seconds, rework and concurrency at outcome time.")
    stage, token, run = receipt["stage"], receipt["packet"], receipt["run"]
    require(stage in STAGES and token == packet["packet"] and identifier(run) and text(receipt["session"])
            and text(receipt["sha256"]) and SHA.fullmatch(receipt["sha256"])
            and receipt["worker"] == audience["worker"] and receipt["account"] == audience["account"]
            and audience["session"] in (None, receipt["session"]), "Wrong stage, run or recipient.")
    data = dict(receipt=receipt, **{k: packet[k] for k in BOUND})
    verify(args.knowledge, data)
    with closing(store.connect(args.knowledge)) as db:
        archived = db.execute("SELECT data FROM editions WHERE hash=?", (packet["knowledge_digest"],)).fetchone()
    require(archived, "Preview belongs to another archive.")
    doc = json.loads(archived["data"])
    require(doc["project"] == packet["project"] and doc["edition"] == packet["edition"]
            and doc["revision"] == audience["revision"], "Wrong project or knowledge version.")
    grant = doc["tasks"].get(packet["task"], {}).get("destinations", {}).get(receipt["worker"])
    require(grant and grant["account"] == receipt["account"] and digest(grant["scope"]) == audience["scope"]
            and set(packet["items"]) <= set(grant["allow"]), "Receipt outside the archived disclosure scope.")
    require(grant.get("grant") == audience.get("grant"), "Wrong grant identity.")
    for key in packet["items"]:
        item = doc["items"].get(key)
        require(item and item["state"] == "active", "Unresolved knowledge.")
        if "file" in item:
            store.source(args.knowledge, item["file"], doc["pins"][key])
    who = identity(receipt["worker"], receipt["session"])
    with closing(store.connect(args.knowledge, True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute("SELECT * FROM feedback WHERE packet=? OR run=? ORDER BY seq", (token, run)).fetchall()
        for row in rows:
            require(row["identity"] == who and row["packet"] == token and row["run"] == run,
                    "Another session, packet or run is already recorded.")
            if row["stage"] == stage:
                require(row["data"] == canonical(data), "Conflicting duplicate receipt.")
                return dict(added=0, stage=stage)
        if stage == "delivered":
            seen = [json.loads(r["data"]) for r in db.execute(
                "SELECT data FROM feedback WHERE identity=? AND stage='delivered'", (who,))]
            strategy = audience.get("allocation", {}).get("session")
            if strategy and strategy["mode"] != "continue":
                require(not seen and strategy["parent"] != receipt["session"],
                        "Expected a new session. Reconcile the original run before proceeding.")
            if seen:
                require(permitted(seen, grant), "Unexpected reuse outside approved scope. Reconcile the original run.")
                require(audience["session"] is not None,
                        "Unplanned session reuse. Reconcile the original run, do not resend.")
        required = {"delivered":None, "understood":"delivered", "adopted":"understood", "disputed":"delivered"}
        require((not rows if stage == "delivered" else
                 rows and rows[-1]["stage"] != "disputed" and required[stage] in {r["stage"] for r in rows}),
                "Missing earlier evidence or a disputed assessment.")
        for row in rows:
            verify(args.knowledge, json.loads(row["data"]))
        base = Path(args.knowledge).expanduser().resolve()
        original = base / "sources" / receipt["evidence"]
        recovery.snapshot(base / "vault", [token, run, stage], {str(original): receipt["sha256"]},
                          [base / "sources"])
        db.execute("INSERT INTO feedback(packet,run,stage,identity,data,created) VALUES(?,?,?,?,?,?)",
                   (token, run, stage, who, canonical(data), store.now()))
        current = digest(store.head(db)) == packet["knowledge_digest"]
    return dict(added=1, stage=stage, current=current, acceptance="unknown", user_outcome="unknown")


def capture(directory, packet, proof):
    """A verified native response records delivery only, never a reviewer decision."""
    from types import SimpleNamespace
    base = Path(directory).expanduser().resolve()
    folder = base / "sources"
    folder.mkdir(mode=0o700, exist_ok=True)
    require(folder.resolve(strict=True) == folder, "Invalid source directory.")
    payload = canonical(proof)
    sha = hashlib.sha256(payload).hexdigest()
    name = "native-" + sha + ".json"
    recovery.publish(folder, name, sha, data=payload)
    r = dict(packet=packet["packet"], run=proof["job"], account=packet["audience"]["account"],
             worker=proof["worker"], session=proof["session_id"], stage="delivered",
             evidence=name, sha256=sha)
    return persist(SimpleNamespace(knowledge=base), packet, r)


def measured(directory, data):
    """Read measurements only from a verified delivery, never a planned duration or budget."""
    r = data["receipt"]
    raw, _ = store.source(directory, r["evidence"], r["sha256"])
    proof = json.loads(raw, object_pairs_hook=_unique_fields)
    metrics = {}
    if natural(proof.get("elapsed_ms")):
        metrics["seconds"] = (proof["elapsed_ms"] + 999) // 1000
    observed = proof.get("measurements", {})
    if isinstance(observed, dict):
        for field in ("seconds", "cost", "rework"):
            if natural(observed.get(field)):
                metrics[field] = observed[field]
    actual = proof.get("actual")
    audience = data["audience"]
    policy = audience.get("allocation")
    if (not policy and isinstance(actual, dict) and identifier(actual.get("model"))
            and identifier(actual.get("version")) and actual.get("mode") == "fresh"
            and actual.get("parent") is None and not audience["session"] and audience.get("action")):
        policy = dict(model=actual["model"], version=actual["version"], action=audience["action"],
                      topic=audience["action"], session=dict(mode="fresh"))
    return policy, metrics


def permitted(seen, auth):
    """A stable, reviewed grant may outlive wording changes, never a loss of access."""
    for entry in seen:
        old = entry["audience"]
        same_scope = (old["grant"] == auth.get("grant") if "grant" in old
                      else "grant" not in auth and old["scope"] == digest(auth["scope"]))
        if (old["account"] != auth["account"] or not same_scope
                or not (set(entry["items"]) | set(old.get("inherited", []))) <= set(auth["allow"])):
            return False
    return True


def history(directory, as_of=None):
    """Rebuild a bounded-purpose view from receipts. One terminal outcome per actual run."""
    sessions, results, packets, readings = {}, [], {}, {}
    with closing(store.connect(directory)) as db:
        for row in db.execute("SELECT data,created FROM feedback ORDER BY seq"):
            if as_of is not None and utc(row["created"]) > as_of:
                continue
            data = json.loads(row["data"])
            r = data["receipt"]
            packet = r["packet"]
            previous = packets.get(packet)
            checked = valid(directory, data) and (previous is None or previous[2])
            packets[packet] = (data, row["created"], checked)
            if r["stage"] == "delivered":
                if checked:
                    readings[packet] = measured(directory, data)
                session = sessions.setdefault((r["worker"], r["session"]), dict(seen=[], reconcile=False))
                if session["seen"] and not data["audience"]["session"]:
                    session["reconcile"] = True
                session["seen"].append(data)
                session["packet"] = packet
    for session in sessions.values():
        latest, _, checked = packets[session["packet"]]
        dest = latest["audience"]
        allocation = dest.get("allocation", {})
        session.update(usable=checked and not session["reconcile"]
                       and latest["receipt"]["stage"] in ("understood", "adopted"),
                       model=allocation.get("model"), version=allocation.get("version"),
                       goal=latest["items"].get("goal"), revision=dest["revision"],
                       topic=allocation.get("topic"), role=dest["role"])
    for data, at, checked in packets.values():
        r = data["receipt"]
        allocation, metrics = readings.get(r["packet"], (None, {}))
        if (not allocation or not checked or r["stage"] not in ("adopted", "disputed")
                or sessions[(r["worker"], r["session"])]["reconcile"]):
            continue
        # An incompatible manual measurement cannot silently overwrite the native source.
        if any(k in metrics and metrics[k] != v for k, v in r.get("metrics", {}).items()):
            continue
        results.append(dict(worker=r["worker"], run=r["run"], model=allocation["model"],
                            version=allocation["version"], topic=allocation["topic"], action=allocation["action"],
                            mode=allocation["session"]["mode"], at=at, evidence=r["sha256"],
                            ok=r["stage"] == "adopted", **dict(metrics, **r.get("metrics", {}))))
        case = r.get("case", data["audience"].get("case"))
        if case:
            results[-1]["case"] = case
    return sessions, results


def comparable(audience):
    # A score or a different batch is not by itself a change in retained knowledge.
    allocation = audience.get("allocation", {})
    return ([audience.get(k) for k in ("project", "revision", "worker", "role", "account", "transport")],
            allocation.get("model"), allocation.get("version"))


def continuity(directory, doc, audience, auth, retained):
    """Require a matching independent acknowledgment and an exact readback, never just a session ID."""
    session = audience["session"]
    if not session:
        require(retained is None, "Supply the actual file handoff session for readback.")
        return {}, "fresh_session"
    who = identity(audience["worker"], session)
    with closing(store.connect(directory)) as db:
        rows = db.execute("SELECT * FROM feedback WHERE identity=? ORDER BY seq", (who,)).fetchall()
    if not rows:
        return {}, "no_receipt"
    logs = [json.loads(r["data"]) for r in rows]
    require(permitted(logs, auth), "Access narrowed or identity changed. Use a clean session.")
    # A late judgment about an older packet must never move the session cursor.
    deliveries = [d for d in logs if d["receipt"]["stage"] == "delivered"]
    latest = max(enumerate(deliveries), key=lambda pair: (pair[1]["edition"], pair[0]))[1]
    token = latest["receipt"]["packet"]
    matching = [d for d in logs if d["receipt"]["packet"] == token]
    if (not retained or comparable(latest["audience"]) != comparable(audience) or latest["edition"] > doc["edition"]
            or matching[-1]["receipt"]["stage"] not in ("understood", "adopted")
            or not all(valid(directory, d) for d in matching)):
        return {}, "continuity_unverified"
    try:
        copy = read_json(retained)
        keys(copy, ("packet", "session", "run", "items"))
        if (copy["packet"] == token and copy["session"] == session and copy["run"] == latest["receipt"]["run"]
                and isinstance(copy["items"], dict)
                and {k: digest(v) for k, v in copy["items"].items()} == latest["items"]):
            return dict(packet=token, items=latest["items"]), "verified_readback"
    except (OSError, ValueError):
        pass
    return {}, "readback_lost"


def report(args):
    with closing(store.connect(args.knowledge)) as db:
        doc = store.head(db)
        rows = db.execute("SELECT * FROM feedback ORDER BY seq").fetchall()
    require(doc, "No saved knowledge edition.")
    current = digest(doc)
    packets, seen = {}, set()
    for row in rows:
        data = json.loads(row["data"])
        entry = packets.setdefault(row["packet"], dict(task=data["task"], run=row["run"], edition=data["edition"],
            worker=data["audience"]["worker"], size_bytes=data["size_bytes"], evidence_current=True,
            current_edition=data["knowledge_digest"] == current))
        if row["stage"] == "delivered":
            recipient, receipt = data["audience"], data["receipt"]
            strategy = recipient.get("allocation", {}).get("session")
            reused = row["identity"] in seen
            entry.update(session=receipt["session"], seen_before=reused, payload=data["mode"],
                         planned=strategy["mode"] if strategy else
                         ("bound" if recipient["session"] else "unknown" if recipient["transport"] == "file" else "fresh"),
                         reconcile=reused and not recipient["session"])
            seen.add(row["identity"])
        base = Path(args.knowledge).expanduser().resolve()
        r = data["receipt"]
        original = str(base / "sources" / r["evidence"])
        evidence = recovery.compare(base / "vault", [r["packet"], r["run"], r["stage"]],
                                    {original: r["sha256"]}, [base / "sources"])
        entry.setdefault("versions", {})[r["stage"]] = evidence["files"][original]
        entry.update(stage=row["stage"], evidence_current=entry["evidence_current"] and valid(args.knowledge, data))
    result = dict(project=doc["project"], edition=doc["edition"], knowledge_digest=current, packets=packets,
                  acceptance="unknown", user_outcome="unknown")
    result["integration"] = integration(doc, packets, args)
    return result


def integration(doc, packets, args):
    import preflight
    delivery, goals = getattr(args, "delivery", None), getattr(args, "goals", None)
    roots = getattr(args, "check_root", None)
    require(bool(delivery) == bool(roots) and (not goals or delivery), "Use --delivery with --check-root.")
    constraints = {key: item["body"] for key, item in doc["items"].items()
                   if item["kind"] in ("goal", "rule") and item["state"] == "active"}
    pending = [key for key, item in doc["items"].items() if item["state"] == "conflict"]
    view = dict(revision=doc["revision"], goal=constraints.get("goal"), conflicts=pending,
                scope="registered_requirements", checks=[], pending=[], previous_editions=[])
    if delivery:
        roots = [Path(p).expanduser().resolve(strict=True) for p in roots]
        body, sha, state = preflight.document(delivery, roots)
        require(state == "present", "Check delivery and its trusted root.")
        view["delivery_sha256"] = sha
        if goals:
            original = preflight.read_goals(goals)
            require(original["revision"] == doc["revision"], "Wrong original goal revision.")
            view["goals_sha256"] = digest(original)
            constraints.update({"original/" + k: value for k, value in original["goals"].items()})
        for key, phrase in constraints.items():
            view["checks"].append(dict(id=key, requirement=phrase, present=phrase in body))
    current = set()
    for key, packet in packets.items():
        if not packet["current_edition"]:
            view["previous_editions"].append(key)
            continue
        current.add(packet["task"])
        if not packet["evidence_current"] or packet["reconcile"] or packet["stage"] != "adopted":
            view["pending"].append(dict(task=packet["task"], packet=key,
                                        reason="invalid_evidence" if not packet["evidence_current"] else
                                        "session_reconciliation" if packet["reconcile"] else packet["stage"]))
    view["without_current_packet"] = sorted(doc["tasks"].keys() - current)
    view["missing"] = [item["id"] for item in view["checks"] if not item["present"]]
    return view
