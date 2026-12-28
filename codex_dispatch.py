"""Durable dispatch and local reconciliation for a single Codex CLI attempt."""

import hashlib
import json
import os
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from runqueue import require


def _posix():
    require(os.name == "posix", "Codex dispatch requires POSIX process groups and file locks.")
    import fcntl
    return fcntl


def _table(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='codex_runs'").fetchone()


def managed(db, run_id):
    """Identify a managed attempt without creating tables in older ledgers."""
    if not _table(db):
        return False
    return db.execute("SELECT 1 FROM codex_runs WHERE run_id=?", (run_id,)).fetchone() is not None


def belongs_to_plan(db, run_id, plan_key):
    """A standalone or legacy reservation has no verified manifest binding."""
    if not plan_key or not managed(db, run_id):
        return False
    return _record(db, run_id).get("plan_key") == plan_key


def _schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS codex_runs (
        run_id TEXT PRIMARY KEY, project TEXT NOT NULL, request TEXT NOT NULL,
        request_hash TEXT NOT NULL, directory TEXT NOT NULL, thread_id TEXT,
        status TEXT NOT NULL DEFAULT 'unknown', reason TEXT, receipt_hash TEXT,
        plan_key TEXT, lock_identity TEXT, manual_stop_reason TEXT)""")
    columns = {row[1] for row in db.execute("PRAGMA table_info(codex_runs)")}
    for column in ("plan_key", "lock_identity", "manual_stop_reason"):
        if column not in columns:
            db.execute(f"ALTER TABLE codex_runs ADD COLUMN {column} TEXT")


def _record(db, run_id):
    cursor = db.execute("SELECT * FROM codex_runs WHERE run_id=?", (run_id,))
    row = cursor.fetchone()
    require(row is not None, "Unknown Codex run ID.")
    return dict(zip([column[0] for column in cursor.description], row))


def _encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _digest(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _lock_identity(handle):
    info = os.fstat(handle.fileno())
    handle.seek(0)
    return f"{info.st_dev}:{info.st_ino}:" + handle.read(33).hex()


def _locked(path, identity=None):
    lock = _posix()
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            if identity is not None and identity != _lock_identity(handle):
                return None
            try:
                lock.flock(handle, lock.LOCK_SH | lock.LOCK_NB)
            except BlockingIOError:
                return True
    except FileNotFoundError:
        return None
    return False


def _events(path, initial=False):
    thread = None
    terminal = None
    try:
        with path.open("rb") as stream:
            for line in stream:
                # The live writer may still be filling the last line.
                if not line.endswith(b"\n"):
                    return thread, None
                event = json.loads(line)
                kind = event["type"]
                if kind == "thread.started":
                    value = event["thread_id"]
                    if not isinstance(value, str) or not value.strip() or (thread and thread != value):
                        return None, None
                    thread = value
                    if initial:
                        break
                elif kind == "turn.started":
                    terminal = None
                elif kind in ("turn.completed", "turn.failed"):
                    terminal = kind
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return thread, None
    return thread, terminal


def _write_receipt(row, status_name, reason, exit_code):
    directory = Path(row["directory"])
    log = directory / "events.jsonl"
    output = directory / "result.txt"
    thread, terminal = _events(log)
    result_hash = None
    if status_name == "succeeded":
        if thread and terminal == "turn.completed" and output.is_file() and output.stat().st_size:
            result_hash = _digest(output)
        else:
            status_name, reason = "unknown", "incomplete_completion_evidence"
    receipt = {
        "schema": 2, "run_id": row["run_id"], "request_sha256": row["request_hash"],
        "reservation": directory.name,
        "thread_id": thread, "status": status_name, "reason": reason, "exit_code": exit_code,
        "events_sha256": _digest(log) if log.is_file() else None, "result_sha256": result_hash,
    }
    # Only the holder of the reservation writes this receipt, once.
    pending = directory / "receipt.tmp"
    with pending.open("x", encoding="utf-8") as out:
        out.write(_encode(receipt) + "\n")
        out.flush()
        os.fsync(out.fileno())
    pending.replace(directory / "receipt.json")
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _observe(row):
    directory = Path(row["directory"])
    receipt = directory / "receipt.json"
    log = directory / "events.jsonl"
    output = directory / "result.txt"
    result = {
        "run_id": row["run_id"], "project": row["project"], "thread_id": row["thread_id"],
        "status": "unknown", "reason": "no_completion_receipt", "receipt": None,
        "result": None, "sha256": None,
    }
    if row.get("manual_stop_reason"):
        result.update(reason="operator_confirmed_stopped", recovery_reason=row["manual_stop_reason"])
        return result
    try:
        busy = _locked(directory / "owner.lock", row.get("lock_identity"))
        if busy is None:
            result.update(reason="evidence_unavailable")
            return result
        thread, _ = _events(log, initial=True)
        if thread and row["thread_id"] and thread != row["thread_id"]:
            result.update(reason="receipt_mismatch")
            return result
        result["thread_id"] = thread or row["thread_id"]
        if busy:
            result.update(status="running", reason="worker_active")
            return result
        if not receipt.is_file():
            return result
    except OSError:
        result.update(reason="evidence_unavailable")
        return result
    result["receipt"] = str(receipt)
    try:
        data = json.loads(receipt.read_bytes())
        if (data["schema"] not in (1, 2) or data["run_id"] != row["run_id"]
                or (data["schema"] == 2 and data["reservation"] != directory.name)
                or data["request_sha256"] != row["request_hash"]
                or data["thread_id"] != thread
                or (row["thread_id"] and row["thread_id"] != thread)
                or data["events_sha256"] != (_digest(log) if log.is_file() else None)
                or (row["receipt_hash"] and _digest(receipt) != row["receipt_hash"])):
            raise ValueError()
        state = data["status"]
        if state == "succeeded":
            _, terminal = _events(log)
            if (data["exit_code"] != 0 or not thread or terminal != "turn.completed"
                    or data["result_sha256"] != _digest(output) or not output.stat().st_size):
                raise ValueError()
            result.update(result=str(output), sha256=data["result_sha256"])
        elif state == "failed":
            why, code = data["reason"], data["exit_code"]
            if why in ("executable_not_found", "spawn_failed"):
                valid_failure = code is None
            elif why == "timed_out":
                valid_failure = type(code) is int
            else:
                valid_failure = why == "exit_nonzero" and type(code) is int and code != 0
            if not valid_failure:
                raise ValueError()
        elif state != "unknown":
            raise ValueError()
        result.update(status=state, reason=data["reason"])
    except (OSError, KeyError, ValueError, TypeError):
        result.update(status="unknown", reason="receipt_mismatch")
    return result


def inspect_run(db, run_id):
    """Verify a run in the caller's transaction without changing the ledger."""
    require(_table(db), "Unknown Codex run ID.")
    return _observe(_record(db, run_id))


def status(db, run_id):
    """Reconcile local evidence without starting or resuming any external session."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        require(_table(db), "Unknown Codex run ID.")
        row = _record(db, run_id)
        result = _observe(row)
        digest = None
        if result["receipt"] and result["reason"] != "receipt_mismatch":
            digest = _digest(Path(result["receipt"]))
        db.execute("""UPDATE codex_runs SET thread_id=COALESCE(thread_id,?), status=?, reason=?,
                      receipt_hash=COALESCE(receipt_hash,?) WHERE run_id=?""",
                   (result["thread_id"], result["status"], result["reason"], digest, run_id))
    return result


def guard_event(db, event, *, origin="manual"):
    """Inside the queue transaction, check current evidence before moving a managed run."""
    if event["type"] not in ("submit", "handoff", "interrupt") or not managed(db, event["run"]):
        return
    row = _record(db, event["run"])
    if (origin == "dispatch_recovery" and event["type"] == "interrupt"
            and row.get("manual_stop_reason") == event["reason"]):
        require(row.get("lock_identity") and
                _locked(Path(row["directory"]) / "owner.lock", row["lock_identity"]) is False,
                "Cannot confirm that the original Codex owner lock is idle.")
        return
    result = _observe(row)
    require(result["status"] in ("succeeded", "failed"),
            "Codex run is active or needs reconciliation. Check dispatch-status first.")
    if event["type"] == "submit":
        require(result["status"] == "succeeded", "Only a verified successful Codex run can submit.")


def dispatch(db, project, run_id, workspace, task, sandbox="read-only", timeout=600, background=False,
             *, plan_key=None, context_binding=None):
    """Reserve once. Repeating a request only returns its reconciled status."""
    from runqueue import append_events
    from managed_routes import enrolled
    require(not enrolled(db), "Direct Codex dispatch is disabled on this managed ledger.")
    lock = _posix()
    require(isinstance(task, str) and task.strip(), "Provide a nonempty task.")
    require(plan_key is None or (isinstance(plan_key, str) and plan_key.strip()), "Invalid plan key.")
    require(sandbox in ("read-only", "workspace-write"), "Unknown execution sandbox.")
    require(type(timeout) is int and 0 < timeout <= 2147483647, "Timeout must be a positive integer in seconds.")
    db_name = db.execute("PRAGMA database_list").fetchone()[2]
    require(db_name, "Codex dispatch requires a persistent local database.")
    workspace = str(Path(workspace).expanduser().resolve())
    params = dict(project=project, run_id=run_id, workspace=workspace, task=task, sandbox=sandbox, timeout=timeout)
    if plan_key is not None:
        params["plan_key"] = plan_key
    if context_binding:
        params["context_binding"] = context_binding
    request = _encode(params)
    key = hashlib.sha256(request.encode("utf-8")).hexdigest()
    owner = None
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            _schema(db)
            prior = db.execute("SELECT request,plan_key FROM codex_runs WHERE run_id=?", (run_id,)).fetchone()
            if prior:
                require(tuple(prior) == (request, plan_key), "Dispatch ID was already used with different content.")
            else:
                require(Path(workspace).is_dir(), "Workspace must be an existing directory.")
                event = {"id": run_id, "type": "start", "project": project, "worker": "codex"}
                added, _ = append_events(db, event, origin="manifest_dispatch" if plan_key else "dispatch")
                require(added == 1, "Dispatch ID already belongs to an existing event.")
                root = Path(db_name + ".dispatch")
                root.mkdir(mode=0o700, exist_ok=True)
                directory = root / uuid.uuid4().hex
                directory.mkdir(mode=0o700)
                owner = (directory / "owner.lock").open("x+b")
                lock.flock(owner, lock.LOCK_EX | lock.LOCK_NB)
                owner.write(uuid.uuid4().bytes)
                owner.flush()
                os.fsync(owner.fileno())
                db.execute("""INSERT INTO codex_runs(run_id,project,request,request_hash,directory,plan_key,lock_identity)
                              VALUES(?,?,?,?,?,?,?)""",
                           (run_id, project, request, key, str(directory), plan_key, _lock_identity(owner)))
        if owner:
            try:
                worker = subprocess.Popen(
                    [sys.executable, str(Path(__file__).resolve()), db_name, run_id, str(owner.fileno())],
                    pass_fds=(owner.fileno(),), start_new_session=True,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except OSError:
                _write_receipt(_record(db, run_id), "failed", "spawn_failed", None)
            else:
                owner.close()
                if background:
                    # Library callers may stay alive between runs. Reap the detached
                    # worker even when the host does not launch another subprocess.
                    threading.Thread(target=worker.wait, daemon=True).start()
                else:
                    worker.wait()
    finally:
        if owner:
            owner.close()
    return status(db, run_id)


def _stop_group(proc):
    # Keep the leader unreaped while sending signals so its PID cannot be reused.
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            break
        except PermissionError:
            # Darwin reports EPERM for a group containing only a zombie leader.
            # After reaping, probe without signalling any newly allocated group.
            code = proc.poll()
            if code is not None:
                try:
                    os.killpg(proc.pid, 0)
                except ProcessLookupError:
                    return code
            raise
        if sig == signal.SIGTERM:
            time.sleep(0.25)
    return proc.wait(timeout=2)


def _worker(db_name, run_id, owner_fd):
    from contextlib import closing
    from runqueue import connect
    with closing(connect(db_name)) as db:
        row = _record(db, run_id)
        request = json.loads(row["request"])
        directory = Path(row["directory"])
        if "context_binding" in request:
            from pilot_loop import verify_knowledge
            try:
                manifest = json.loads(db.execute("SELECT spec FROM pilot_plan WHERE slot=1").fetchone()[0])
                spec = next(s for s in manifest if s["id"] == request["project"])
                verify_knowledge(db, spec, run_id)
            except (ValueError, OSError, StopIteration, sqlite3.Error):
                _write_receipt(row, "failed", "spawn_failed", None)
                os.close(owner_fd)
                return
        with (directory / "events.jsonl").open("xb") as log, (directory / "stderr.log").open("xb") as err:
            with tempfile.TemporaryFile() as prompt:
                prompt.write(request["task"].encode("utf-8"))
                prompt.seek(0)
                args = ["codex", "exec", "--json", "--skip-git-repo-check", "--sandbox", request["sandbox"],
                        "-o", str(directory / "result.txt"), "-"]
                try:
                    proc = subprocess.Popen(args, cwd=request["workspace"], stdin=prompt, stdout=log,
                                            stderr=err, pass_fds=(owner_fd,), start_new_session=True)
                except FileNotFoundError as error:
                    reason = "executable_not_found" if error.filename == "codex" else "spawn_failed"
                    state, code = "failed", None
                except OSError:
                    state, reason, code = "failed", "spawn_failed", None
                else:
                    try:
                        code = proc.wait(timeout=request["timeout"])
                    except subprocess.TimeoutExpired:
                        try:
                            code = _stop_group(proc)
                        except (PermissionError, subprocess.TimeoutExpired):
                            state, reason, code = "unknown", "termination_unverified", proc.poll()
                        else:
                            state, reason = "failed", "timed_out"
                    else:
                        state, reason = ("succeeded", "completed") if code == 0 else ("failed", "exit_nonzero")
        _write_receipt(row, state, reason, code)
        os.close(owner_fd)
        status(db, run_id)


def recover(db, run_id, reason, *, confirm_stopped=False):
    """Close a failure or explicitly attest that an unverifiable attempt has stopped."""
    from runqueue import append_events
    require(isinstance(reason, str) and reason.strip(), "Provide a recovery reason.")
    require(type(confirm_stopped) is bool, "confirm_stopped must be a boolean.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        require(_table(db), "Unknown Codex run ID.")
        _schema(db)
        row = _record(db, run_id)
        observed = _observe(row)
        if observed["status"] == "unknown" and confirm_stopped:
            if row["manual_stop_reason"]:
                require(row["manual_stop_reason"] == reason, "Recovery was recorded with a different reason.")
            else:
                require(row["lock_identity"] and
                        _locked(Path(row["directory"]) / "owner.lock", row["lock_identity"]) is False,
                        "Cannot confirm that the original Codex owner lock is idle.")
                db.execute("UPDATE codex_runs SET manual_stop_reason=?,thread_id=COALESCE(thread_id,?) WHERE run_id=?",
                           (reason, observed["thread_id"], run_id))
        else:
            require(observed["status"] == "failed",
                    "Recovery requires verified failure, or --confirm-stopped for an investigated, idle unknown run.")
        event = {"id": "codex-interrupt:" + run_id, "type": "interrupt", "project": row["project"],
                 "run": run_id, "reason": reason}
        added, _ = append_events(db, event, origin="dispatch_recovery")
    return dict(run_id=run_id, interrupt_id=event["id"], added=added)


def add_commands(subparsers):
    send = subparsers.add_parser("dispatch", help="reserve and launch one Codex CLI attempt")
    send.add_argument("project")
    send.add_argument("--id", required=True)
    send.add_argument("--workspace", required=True)
    send.add_argument("--task", required=True)
    send.add_argument("--sandbox", choices=("read-only", "workspace-write"), default="read-only")
    send.add_argument("--timeout", type=int, default=600)
    send.add_argument("--background", action="store_true")
    send.set_defaults(pilot_handler=lambda db, a: dispatch(db, a.project, a.id, a.workspace, a.task,
                                                           a.sandbox, a.timeout, a.background))
    check = subparsers.add_parser("dispatch-status", help="reconcile an existing Codex run")
    check.add_argument("run")
    check.set_defaults(pilot_handler=lambda db, a: status(db, a.run))
    retry = subparsers.add_parser("dispatch-recover", help="close a failed or manually verified stopped attempt")
    retry.add_argument("run")
    retry.add_argument("--reason", required=True)
    retry.add_argument("--confirm-stopped", action="store_true",
                       help="attest that you verified this unknown attempt stopped; record the basis in --reason")
    retry.set_defaults(pilot_handler=lambda db, a: recover(db, a.run, a.reason, confirm_stopped=a.confirm_stopped))


if __name__ == "__main__":
    _worker(sys.argv[1], sys.argv[2], int(sys.argv[3]))
