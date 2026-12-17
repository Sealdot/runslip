"""Receipt evidence and explicit readback for file-based, continuing sessions."""

import hashlib
import json
from contextlib import closing

import context_store as store
from capabilities import canonical, digest, identifier, keys, read_json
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
    audience = packet["audience"]
    keys(receipt, ("packet", "worker", "account", "session", "run", "stage", "evidence", "sha256"),
         ("assessment", "checked_by", "quote"))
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
        required = {"delivered":None, "understood":"delivered", "adopted":"understood", "disputed":"delivered"}
        require((not rows if stage == "delivered" else
                 rows and rows[-1]["stage"] != "disputed" and required[stage] in {r["stage"] for r in rows}),
                "Missing earlier evidence or a disputed assessment.")
        for row in rows:
            verify(args.knowledge, json.loads(row["data"]))
        db.execute("INSERT INTO feedback(packet,run,stage,identity,data,created) VALUES(?,?,?,?,?,?)",
                   (token, run, stage, who, canonical(data), store.now()))
        current = digest(store.head(db)) == packet["knowledge_digest"]
    return dict(added=1, stage=stage, current=current, acceptance="unknown", user_outcome="unknown")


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
    for entry in logs:
        old = entry["audience"]
        require(old["account"] == audience["account"] and old["scope"] == audience["scope"]
                and set(entry["items"]) <= set(auth["allow"]),
                "Access narrowed or identity changed. Use a clean session.")
    # A late judgment about an older packet must never move the session cursor.
    deliveries = [d for d in logs if d["receipt"]["stage"] == "delivered"]
    latest = max(enumerate(deliveries), key=lambda pair: (pair[1]["edition"], pair[0]))[1]
    token = latest["receipt"]["packet"]
    matching = [d for d in logs if d["receipt"]["packet"] == token]
    if (not retained or latest["audience"] != audience or latest["edition"] > doc["edition"]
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
    packets = {}
    for row in rows:
        data = json.loads(row["data"])
        entry = packets.setdefault(row["packet"], dict(task=data["task"], run=row["run"], edition=data["edition"],
            worker=data["audience"]["worker"], size_bytes=data["size_bytes"], evidence_current=True,
            current_edition=data["knowledge_digest"] == current))
        entry.update(stage=row["stage"], evidence_current=entry["evidence_current"] and valid(args.knowledge, data))
    return dict(project=doc["project"], edition=doc["edition"], knowledge_digest=current, packets=packets,
                acceptance="unknown", user_outcome="unknown")
