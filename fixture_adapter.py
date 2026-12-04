"""An offline receiver with its own durable acceptance record. It cannot invoke a provider."""

import json
import sqlite3
from contextlib import closing

from pilot_loop import check_frozen_files
from capabilities import canonical, digest
from runqueue import require


def initialize(path, receiver_id):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS identity (id TEXT PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS receipts (dispatch TEXT PRIMARY KEY, request_hash TEXT, body TEXT)")
        row = db.execute("SELECT id FROM identity").fetchone()
        if row:
            require(row[0] == receiver_id and not db.execute("SELECT 1 FROM receipts LIMIT 1").fetchone(),
                    "Existing fixture receiver has a different owner or prior acceptances; reconcile.")
        else:
            db.execute("INSERT INTO identity VALUES(?)", (receiver_id,))


def observe(path, receiver_id, request, *, accept=False):
    """Idempotent, synchronous acceptance. No result without a matching receiver identity."""
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE" if accept else "BEGIN")
        require(db.execute("SELECT id FROM identity").fetchall() == [(receiver_id,)],
                "Fixture receiver identity is unknown; reconcile.")
        key = request["dispatch_id"]
        fingerprint = digest(request)
        found = db.execute("SELECT request_hash,body FROM receipts WHERE dispatch=?", (key,)).fetchone()
        if not found and not accept:
            return None
        candidate = check_frozen_files(path.parent, request["files"], request.get("frozen_files"))
        if found:
            require(found[0] == fingerprint, "Dispatch key reused with different content.")
            receipt = json.loads(found[1])
            require(isinstance(receipt, dict) and receipt.get("schema") == "runslip.fixture-receipt.v2"
                    and receipt.get("candidate") == candidate
                    and receipt.get("request_digest") == fingerprint and receipt.get("dispatch_id") == key
                    and receipt.get("actual") == request["selected"] and type(receipt.get("exit_code")) is int
                    and receipt["exit_code"] == 0 and receipt.get("status") == "succeeded"
                    and receipt.get("external_run_id") == "fixture-" + key,
                    "Fixture acceptance evidence differs from its binding.")
            return receipt
        receipt = dict(schema="runslip.fixture-receipt.v2", candidate=candidate, dispatch_id=key, external_run_id="fixture-" + key,
                       status="succeeded", exit_code=0, request_digest=fingerprint, actual=request["selected"])
        db.execute("INSERT INTO receipts VALUES(?,?,?)", (key, fingerprint, canonical(receipt).decode()))
        return receipt
