"""Opt-in local Codex queue transport. Never retry queue/add or infer a receipt.

Callers own approval, per-event reservation and the receiver's acknowledgment.
Only a confirmed absent local daemon can trigger an on-demand start.
"""

import json
import re
import shutil
import subprocess
from uuid import UUID


def _call(command, timeout, cwd):
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, errors="replace",
                          stdin=subprocess.DEVNULL, timeout=timeout)


def _health(binary, cwd):
    if not binary:
        return "cli_missing"
    try:
        proc = _call([binary, "app-server", "daemon", "version"], 5, cwd)
    except subprocess.TimeoutExpired:
        return "timeout"
    except OSError:
        return "unavailable"
    if proc.returncode:
        err = proc.stderr.lower()
        if "failed to connect" in err and "app-server-control.sock" in err and (
                "no such file or directory" in err or "connection refused" in err):
            return "daemon_absent"
        return "unavailable"
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        return "unknown"
    return "running" if isinstance(data, dict) and data.get("status") == "running" else "unknown"


def check():
    """No start, session operations or queue writes."""
    return dict(daemon=_health(shutil.which("codex"), None))


def notify(target, message, *, cwd, start_if_missing=False, binary=None):
    """Submit exactly once. Diagnostics intentionally exclude message, paths and raw stderr."""
    if str(UUID(target)) != target or not message.strip():
        raise ValueError("Provide a canonical target UUID and nonempty notice.")
    binary = binary or shutil.which("codex")
    before = _health(binary, cwd)
    result = dict(state="unknown", queue_id=None, daemon_before=before, daemon=before,
                  start_attempted=False, resume_warning=None, wake="unknown")
    if not binary:
        return dict(result, state="not_sent", wake="cli_missing")
    if before == "daemon_absent" and start_if_missing:
        result["start_attempted"] = True
        try:
            _call([binary, "app-server", "daemon", "start"], 30, cwd)
        except (OSError, subprocess.TimeoutExpired):
            # A concurrent starter can still have succeeded. Re-probe without restarting.
            pass
        result["daemon"] = _health(binary, cwd)
    # Even if startup failed, retain the original durable queue path for a loaded
    # desktop session or the project's existing fallback. Never enqueue again.
    try:
        proc = _call([binary, "queue", "--thread", target, "--resume", "--message", message], 20, cwd)
    except subprocess.TimeoutExpired:
        return dict(result, wake="queue_timeout")
    except OSError:
        return dict(result, wake="queue_unavailable")
    output = proc.stdout + "\n" + proc.stderr
    messages = re.findall(r"(?im)^Queued message ([0-9a-f-]{36}) for thread ([0-9a-f-]{36})\.?\s*$", output)
    if proc.returncode or len(messages) != 1 or messages[0][1] != target:
        return dict(result, wake="queue_unconfirmed")
    try:
        queue_id = str(UUID(messages[0][0]))
    except ValueError:
        return dict(result, wake="queue_unconfirmed")
    warning = "could not resume thread" in output.lower()
    if warning and "already has an active writer" in output.lower():
        # A desktop session may consume the queued item itself. Never seize its writer.
        wake = "active_writer"
    elif warning:
        wake = "daemon_absent" if "start a local daemon" in output.lower() else "resume_failed"
    elif "warning" in proc.stderr.lower():
        wake = "warning_unclassified"
    else:
        wake = "resume_requested" if result["daemon"] == "running" else "resume_unverified"
    return dict(result, state="queued", queue_id=queue_id, resume_warning=warning, wake=wake)


def delivery(notice, *, received=None, taken=False):
    """Derive status for the exact revision, including the instant before queue returns."""
    if taken:
        return "taken"
    if received:
        return "received"
    if not notice:
        return "no_notice"
    state = notice.get("state")
    if state == "reserved":
        return "reserved"
    if state != "queued":
        return "not_sent" if state == "not_sent" else "queue_unconfirmed"
    if notice.get("wake") == "active_writer":
        return "awaiting_receipt"
    if notice.get("resume_warning") or notice.get("wake") != "resume_requested":
        return "wake_unconfirmed"
    return "awaiting_receipt"
