"""Private evidence snapshots and receiver diagnostics. Never send or accept work."""
import hashlib
import json
import os
import re
import tempfile
import sys
from datetime import datetime, timezone
from pathlib import Path

from capabilities import canonical, digest, read_json, utc
from runqueue import require

LIMIT = 128 * 1024 * 1024


def absolute(path):
    path = Path(path).expanduser().absolute()
    # Normalize the system temp aliases only, not user-provided links below them.
    if sys.platform == "darwin" and len(path.parts) > 1 and path.parts[1] in ("var", "tmp"):
        alias = Path("/") / path.parts[1]
        if alias.resolve() == Path("/private") / path.parts[1]:
            path = alias.resolve() / path.relative_to(alias)
    return path


def private(path):
    path = absolute(path)
    require(path.resolve() == path and path.parent != path, "Use a private directory without symlinks.")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    require(path.is_dir() and (os.name != "posix" or
            (not path.stat().st_mode & 0o077 and path.stat().st_uid == os.getuid())),
            "Use a directory owned by you with mode 0700.")
    return path


def fingerprint(path, stream=None):
    path = Path(path)
    require(path.is_absolute() and path.resolve(strict=True) == path and path.is_file(),
            "Expected a regular file without symlinks.")
    h = hashlib.sha256()
    with path.open("rb") as f:
        start = os.fstat(f.fileno())
        require(start.st_size <= LIMIT, "File exceeds the snapshot limit.")
        for block in iter(lambda: f.read(256 * 1024), b""):
            require(f.tell() <= LIMIT, "File grew during snapshot.")
            h.update(block)
            if stream is not None:
                stream.write(block)
        end = path.stat()
        require(os.path.samestat(start, end) and start.st_mtime_ns == end.st_mtime_ns
                and start.st_size == end.st_size, "File changed during snapshot.")
    return h.hexdigest()


def publish(folder, name, expected, *, source=None, data=None):
    """No overwrite, even when concurrent producers finish in a different order."""
    path = folder / name
    if not os.path.lexists(path):
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            staged = Path(temp) / "item"
            with staged.open("xb") as f:
                if source is None:
                    f.write(data)
                else:
                    require(fingerprint(source, f) == expected, "Source no longer matches the receipt.")
                f.flush()
                os.fsync(f.fileno())
            if os.name == "posix":
                staged.chmod(0o400)
            try:
                os.link(staged, path)
            except FileExistsError:
                pass
    require(fingerprint(path) == expected, "Conflicting snapshot or damaged object.")
    return path


def snapshot(vault, subject, files, roots):
    """Capture only explicitly authorized files, bound to one immutable revision."""
    base = private(vault)
    allowed = [Path(p).resolve(strict=True) for p in roots]
    require(allowed and all(p.is_dir() and p != p.parent for p in allowed), "Choose specific evidence roots.")
    require(isinstance(files, dict) and subject, "Missing snapshot identity.")
    objects = private(base / "objects")
    for name, expected in files.items():
        path = Path(name)
        require(path.is_absolute() and path.resolve(strict=True) == path and
                any(root in path.parents for root in allowed) and base not in path.parents
                and re.fullmatch("[a-f0-9]{64}", expected), "Invalid snapshot source.")
        publish(objects, expected, expected, source=path)
    for name, expected in files.items():
        require(fingerprint(name) == expected, "Source changed before publication.")
    content = canonical(dict(subject=subject, files=files))
    pin = hashlib.sha256(content).hexdigest()
    publish(private(base / "records"), digest(subject) + ".json", pin, data=content)
    return pin


def compare(vault, subject, files, roots):
    """Snapshot integrity and current file status are independent."""
    base = absolute(vault)
    record = base / "records" / (digest(subject) + ".json")
    allowed = [Path(p).resolve() for p in roots]

    def status(path, expected):
        try:
            return "match" if fingerprint(path) == expected else "changed"
        except (ValueError, OSError):
            return "unavailable"

    manifest = status(record, digest(dict(subject=subject, files=files)))
    rows = {}
    for name, expected in files.items():
        require(re.fullmatch("[a-f0-9]{64}", expected), "Invalid reference.")
        p = Path(name)
        live = (status(p, expected) if any(root in p.parents and root != root.parent for root in allowed)
                else "outside")
        rows[name] = dict(live=live, frozen=status(base / "objects" / expected, expected)
                          if manifest == "match" else "unverified")
    return dict(manifest=manifest, files=rows)


def health(state, *, now=None, timeout=120, receiver_file=None, receiver_id=None):
    """Return only current, outstanding business revisions. Old queue entries cannot reopen them."""
    now = now or datetime.now(timezone.utc)
    require(isinstance(state, dict) and isinstance(state.get("runslip", {}).get("runs"), dict)
            and type(timeout) is int and timeout > 0, "Invalid handoff ledger or timeout.")
    receiver = state.get("coordinator_thread_id")
    require(isinstance(receiver, str) and receiver, "Missing receiver.")
    source = "unknown"
    if receiver_file:
        path = Path(receiver_file)
        source = "present" if path.is_file() and not path.is_symlink() and path.stat().st_size else "missing"
    if receiver_id and receiver != receiver_id:
        source = "binding_changed"
    due, waiting, acknowledged = [], 0, 0
    for key, r in state["runslip"]["runs"].items():
        if r.get("test") or r["phase"] == "closed":
            continue
        latest = r["history"][-1]
        require(latest["rev"] == r["rev"] and latest["phase"] == r["phase"], "Check ledger revision.")
        notice = r.get("notice") or {}
        age = max(0, int((now - utc(notice.get("at", latest["at"]).replace("+00:00", "Z"))).total_seconds()))
        reason = None
        if r.get("received") and latest.get("received") == r["received"] or latest.get("taken"):
            acknowledged += 1
            if r["phase"] not in ("running", "routed") and age >= timeout:
                reason = "review_pending"
            else:
                continue
        elif not notice and r["phase"] == "running" and source not in ("missing", "binding_changed"):
            continue
        elif notice.get("target") != (r["owner"] if r["phase"] == "routed" else receiver):
            reason = "check_target"
        elif source in ("missing", "binding_changed") and r["phase"] != "routed":
            reason = "receiver_unavailable"
        elif notice.get("state") not in ("reserved", "queued") or notice.get("wake") not in (
                None, "active_writer", "resume_requested"):
            reason = "wake_unconfirmed"
        elif age >= timeout:
            reason = "receipt_overdue"
        else:
            waiting += 1
            continue
        due.append(dict(key=key, rev=r["rev"], age_seconds=age, reason=reason))
    due.sort(key=lambda row: (-row["age_seconds"], row["key"]))
    return dict(receiver_source=source, pending=due, waiting=waiting, acknowledged=acknowledged,
                needs_check=bool(due or source in ("missing", "binding_changed")), resend=False)


def alert(state, directory, **options):
    """One local escalation per outstanding version, independent of the failed conversation."""
    view = health(state, **options)
    for row in view["pending"]:
        key = digest([state["coordinator_thread_id"], row["key"], row["rev"]])
        content = canonical(dict(key=row["key"], rev=row["rev"], action="reconcile", resend=False))
        publish(private(directory), key + ".json", hashlib.sha256(content).hexdigest(), data=content)
    return view


def command(args):
    data = read_json(args.state)
    opts = dict(receiver_file=args.receiver_file, receiver_id=args.receiver_id, timeout=args.timeout)
    return alert(data, args.alert_dir, **opts) if args.alert_dir else health(data, **opts)


def add_commands(commands):
    p = commands.add_parser("receipt-health", help="check current receipts without resending or accepting")
    p.add_argument("state")
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--alert-dir", help="save one private reconciliation marker per overdue revision")
    p.add_argument("--receiver-file")
    p.add_argument("--receiver-id")
    p.set_defaults(provider_handler=command)
