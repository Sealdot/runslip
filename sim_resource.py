"""A host-wide, cooperative resource adapter for the default CoreSimulator device set."""

import json
import math
import os
import sqlite3
import subprocess
import sys
import time
import uuid
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

from runqueue import apply, queue_id, replay


SAMPLER = Path(__file__).resolve().parent / "skills/coordinate-project-runs/scripts/sample_macos.py"
LIMITS = {"max_load_per_cpu": 0.8, "max_swapout_mib_per_s": 1.0, "min_disk_free_gib": 10.0}
BOOT_READY_SECONDS = 420
RETURN_SECONDS = 120
_lock_fd = ContextVar("simulator_lock_fd")


class ResourceDeferred(ValueError):
    """No device action was started; the same request may safely retry."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _user_home():
    import pwd
    return Path(pwd.getpwuid(os.getuid()).pw_dir)


def _device_dir():
    if sys.platform != "darwin":
        raise ValueError("The simulator adapter requires macOS and Xcode simctl.")
    return _user_home() / "Library/Application Support/RunSlip/simulators"


@contextmanager
def _locked(udid):
    try:
        import fcntl
    except ImportError as error:
        raise ValueError("The simulator adapter requires macOS.") from error
    directory = _device_dir()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # A stable inode makes flock effective across queue DBs and process restarts.
    with (directory / (udid + ".lock")).open("a+b") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ResourceDeferred(f"Simulator {udid} is in use by another process.") from error
        with closing(sqlite3.connect(directory / (udid + ".sqlite3"))) as registry:
            registry.row_factory = sqlite3.Row
            registry.execute("""CREATE TABLE IF NOT EXISTS requests (
                token TEXT PRIMARY KEY, ledger TEXT NOT NULL, project TEXT NOT NULL,
                run TEXT NOT NULL, request TEXT NOT NULL, mode TEXT NOT NULL,
                receipt TEXT, error TEXT,
                UNIQUE(ledger, project, run, request))""")
            registry.execute("""CREATE UNIQUE INDEX IF NOT EXISTS one_pending
                ON requests((1)) WHERE receipt IS NULL""")
            marker = _lock_fd.set(handle.fileno())
            try:
                yield registry
            finally:
                _lock_fd.reset(marker)


def _simctl(*args, timeout=20):
    try:
        # Let a surviving simctl child retain the lock if the coordinator dies
        # between spawn and wait. Closing the parent's fd alone cannot release it.
        result = subprocess.run(["/usr/bin/xcrun", "simctl", *args], capture_output=True,
                                text=True, timeout=timeout, pass_fds=(_lock_fd.get(),))
    except subprocess.TimeoutExpired as error:
        output = error.stderr or error.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", errors="replace")
        lines = output.strip().splitlines()
        detail = " " + lines[-1][-280:] if lines else ""
        raise ValueError(f"simctl {args[0]} timed out after {timeout}s.{detail}") from error
    if result.returncode:
        raise ValueError(f"simctl {args[0]} failed ({result.returncode}): {result.stderr.strip()}")
    return result.stdout


def _observe(udid):
    payload = json.loads(_simctl("list", "devices", "--json"))
    groups = payload.get("devices") if isinstance(payload, dict) else None
    if isinstance(groups, dict):
        for runtime, devices in groups.items():
            if ".SimRuntime.iOS-" not in runtime or not isinstance(devices, list):
                continue
            for device in devices:
                if (isinstance(device, dict) and str(device.get("udid")).upper() == udid
                        and device.get("isAvailable") is True):
                    state = device.get("state")
                    if isinstance(state, str) and state:
                        return {"state": state, "name": device.get("name"),
                                "runtime": runtime, "observed_at": _now()}
    raise ValueError(f"Available iOS simulator {udid} was not found.")


def _host_sample():
    volume = _user_home() / "Library/Developer/CoreSimulator/Devices"
    try:
        result = subprocess.run([sys.executable, str(SAMPLER), "--path", str(volume)],
                                capture_output=True, text=True, timeout=22)
    except subprocess.TimeoutExpired as error:
        raise ResourceDeferred("Host sampling timed out. Retry before boot.") from error
    except OSError as error:
        raise ResourceDeferred(f"Host sampling unavailable: {error}") from error
    if result.returncode or not result.stdout.strip():
        raise ResourceDeferred(f"Host sampling unavailable: {result.stdout.strip() or result.stderr.strip()}")
    try:
        return json.loads(result.stdout)
    except ValueError as error:
        raise ResourceDeferred("Host sampler returned unreadable data.") from error


def _admit_boot(sample):
    def number(name):
        value = sample.get(name)
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ResourceDeferred(f"Host sample missing a valid {name}.")
        return value

    if not isinstance(sample, dict) or sample.get("status") != "ok":
        raise ResourceDeferred("Host sample is incomplete.")
    cpus = number("logical_cpus")
    if cpus < 1:
        raise ResourceDeferred("Host sample missing a valid logical CPU count.")
    if (sample.get("memory_pressure") != "normal"
            or number("load_1m") / cpus > LIMITS["max_load_per_cpu"]
            or number("swapout_mib_per_s") > LIMITS["max_swapout_mib_per_s"]
            or number("disk_free_gib") < LIMITS["min_disk_free_gib"]):
        raise ResourceDeferred(f"Host deferred boot. Sample: {json.dumps(sample)}. Limits: {LIMITS}; "
                               "memory pressure must be normal.")


def _shutdown_observation(udid, wait=False):
    deadline = time.monotonic() + (RETURN_SECONDS if wait else 0)
    while True:
        observation = _observe(udid)
        if observation["state"] == "Shutdown":
            return observation
        if time.monotonic() >= deadline:
            raise ValueError(f"Simulator {udid} reports {observation['state']}; Shutdown required.")
        time.sleep(1)


def _return_device(udid):
    warning = None
    try:
        _simctl("shutdown", udid, timeout=RETURN_SECONDS)
    except (OSError, ValueError) as error:
        warning = str(error)
    try:
        observation = _shutdown_observation(udid, wait=True)
    except (OSError, ValueError) as error:
        if warning:
            raise ValueError(f"{warning} Return observation: {error}") from error
        raise
    return observation, warning


def _run_check(udid, mode, sample):
    before = _shutdown_observation(udid)
    evidence = {"initial": before}
    if mode == "boot":
        evidence.update(sample=sample, limits=LIMITS)
        # Only a successful boot command authorizes our shutdown. Failed or
        # interrupted boot may have raced a non-cooperating client.
        _simctl("boot", udid, timeout=90)
        readiness_error = None
        try:
            _simctl("bootstatus", udid, timeout=BOOT_READY_SECONDS)
            ready = _observe(udid)
            if ready["state"] != "Booted":
                raise ValueError(f"Boot verification reported {ready['state']}.")
            evidence["booted"] = ready
        except (OSError, ValueError) as error:
            readiness_error = error
        finally:
            try:
                evidence["returned"], warning = _return_device(udid)
            except (OSError, ValueError) as error:
                if readiness_error is not None:
                    raise ValueError(f"Readiness: {readiness_error}. Return: {error}") from error
                raise
            if warning:
                evidence["shutdown_command_warning"] = warning
        if readiness_error is not None:
            raise readiness_error
    else:
        evidence["returned"] = _shutdown_observation(udid)
    return evidence


def _ledger_identity(db):
    path = next(row[2] for row in db.execute("PRAGMA database_list") if row[1] == "main")
    if not path:
        raise ValueError("Simulator checks require a persistent queue database.")
    return f"{Path(path).resolve()} (queue {queue_id(db)})"


def _device_id(raw):
    try:
        return str(uuid.UUID(raw)).upper()
    except ValueError as error:
        raise ValueError("Pass a specific simulator UUID as --udid.") from error


def _event(db, event_id):
    row = db.execute("SELECT payload FROM events WHERE id=?", (event_id,)).fetchone()
    return json.loads(row[0]) if row else None


def _finish(db, registry, row, udid, evidence, outcome):
    token = row["token"]
    note = _event(db, token + "-receipt")
    if note:
        # The queue committed both release and receipt before a crash prevented
        # updating the host registry. Preserve the original result.
        receipt = json.loads(note["text"].removeprefix("simulator receipt "))
    else:
        common = {"project": row["project"], "run": row["run"], "resource": "ios-simulator:" + udid}
        receipt = {key: row[key] for key in ("project", "run", "request", "mode")}
        receipt.update(udid=udid, outcome=outcome, **evidence)
        events = []
        if _event(db, token + "-acquire"):
            events.append(dict(common, id=token + "-release", type="release"))
        events.append({"type": "note", "id": token + "-receipt", "project": row["project"],
                       "text": "simulator receipt " + json.dumps(receipt, sort_keys=True)})
        apply(db, events, origin="simulator")
    with registry:
        registry.execute("UPDATE requests SET receipt=?, error=NULL WHERE token=?",
                         (json.dumps(receipt, sort_keys=True), token))
    return receipt


def _operate(db, args, reconcile):
    from managed_routes import enrolled
    if enrolled(db):
        raise ValueError("Physical device actions are outside this managed offline route.")
    udid = _device_id(args.udid)
    if not args.request.strip():
        raise ValueError("Supply a nonempty --request identifier.")
    ledger = _ledger_identity(db)
    key = (ledger, args.project, args.run, args.request)
    with _locked(udid) as registry:
        query = "SELECT * FROM requests WHERE ledger=? AND project=? AND run=? AND request=?"
        row = registry.execute(query, key).fetchone()
        if row and not reconcile and row["mode"] != args.mode:
            raise ValueError("Request identifier was already used with a different mode.")
        if row and row["receipt"]:
            if not _event(db, row["token"] + "-receipt"):
                raise ValueError("Host has a receipt missing from this copy of the queue; "
                                 "restore the original queue or use a fresh request.")
            return json.loads(row["receipt"])
        if reconcile and not row:
            raise ValueError("No matching request to reconcile in this queue.")
        if row and not reconcile:
            raise ValueError(f"Request {args.request} is pending. Use sim-reconcile. "
                             f"Last observation: {row['error'] or 'interrupted or in progress'}")
        if not row:
            pending = registry.execute("SELECT * FROM requests WHERE receipt IS NULL").fetchone()
            if pending:
                raise ValueError(f"Simulator pending reconciliation by {pending['project']}/"
                                 f"{pending['run']}, request {pending['request']} in {pending['ledger']}.")
            state = replay(db)
            project = state.projects.get(args.project, {})
            if (state.head() != args.project or project.get("phase") != "working"
                    or project.get("run") != args.run):
                raise ValueError("Simulator check requires the current project and active run.")
            sample = None
            if args.mode == "boot":
                sample = _host_sample()
                _admit_boot(sample)
            token = "sim-" + uuid.uuid4().hex
            with registry:
                registry.execute("""INSERT INTO requests(token,ledger,project,run,request,mode)
                                    VALUES(?,?,?,?,?,?)""", (token, *key, args.mode))
            row = registry.execute(query, key).fetchone()
            try:
                apply(db, {"type": "acquire", "id": token + "-acquire", "project": args.project,
                           "run": args.run, "resource": "ios-simulator:" + udid}, origin="simulator")
            except ValueError:
                # The queue rejected this claim atomically; no device call was made.
                with registry:
                    registry.execute("DELETE FROM requests WHERE token=?", (token,))
                raise
        try:
            if reconcile:
                evidence = {"returned": _shutdown_observation(udid), "prior_error": row["error"]}
                return _finish(db, registry, row, udid, evidence, "reconciled")
            evidence = _run_check(udid, args.mode, sample)
            return _finish(db, registry, row, udid, evidence, "verified")
        except (OSError, ValueError, KeyboardInterrupt) as error:
            reason = str(error) or type(error).__name__
            with registry:
                registry.execute("UPDATE requests SET error=? WHERE token=?", (reason, row["token"]))
            raise ValueError(f"{reason} Resource pending; use sim-reconcile with this request.") from error


def check(db, args):
    """Validate a new simulator request or recover its existing receipt."""
    return _handle(db, args, False)


_check = check


def _reconcile(db, args):
    return _handle(db, args, True)


def _handle(db, args, reconcile):
    try:
        return _operate(db, args, reconcile)
    except sqlite3.Error as error:
        raise ValueError(f"Simulator ledger error: {error}") from error


def add_commands(subparsers):
    for name, handler, help_text in (
        ("sim-check", check, "verify and return a shared iOS simulator"),
        ("sim-reconcile", _reconcile, "probe a pending simulator return without changing the device"),
    ):
        parser = subparsers.add_parser(name, help=help_text)
        parser.add_argument("project")
        parser.add_argument("--run", required=True)
        parser.add_argument("--udid", required=True)
        parser.add_argument("--request", required=True, help="stable ID for this check and its retries")
        if name == "sim-check":
            parser.add_argument("--mode", choices=("inventory", "boot"), required=True)
        parser.set_defaults(pilot_handler=handler)
