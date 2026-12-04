"""Optional metadata-only Codex app-server client. Do not retain raw responses."""

import json
import queue
import subprocess
import threading
import time
from datetime import datetime, timezone

from capabilities import identifier, stamp


METHODS = ("account/read", "account/rateLimits/read", "model/list")


def project(method, result):
    """Copy only fields intended for display. Provider identities never enter inventory."""
    if method == "account/read":
        account = result.get("account")
        if account is None:
            # A custom provider can work without OpenAI authentication.
            if "account" in result and result.get("requiresOpenaiAuth") is True:
                return {"signed_in": False}
            return None
        kind, plan = account.get("type"), account.get("planType")
        if kind not in ("apiKey", "chatgpt", "amazonBedrock", "gcp"):
            return None
        return dict(signed_in=True, account_type=kind, plan=plan if identifier(plan) else None)
    if method == "account/rateLimits/read":
        limits = result.get("rateLimits") or {}
        windows = {}
        for key in ("primary", "secondary"):
            window = limits.get(key) or {}
            used = window.get("usedPercent")
            if type(used) is int and 0 <= used <= 100:
                minutes, reset = window.get("windowDurationMins"), window.get("resetsAt")
                windows[key] = dict(remaining_percent=100 - used,
                                    window_minutes=minutes if type(minutes) is int and minutes > 0 else None,
                                    reset_unix=reset if type(reset) is int and reset > 0 else None)
        return windows or None
    rows = result.get("data")
    if not isinstance(rows, list):
        return None
    models = {}
    for item in rows:
        name = item.get("model")
        if identifier(name):
            models[name] = [v["reasoningEffort"] for v in item.get("supportedReasoningEfforts", [])
                            if identifier(v.get("reasoningEffort"))]
    return dict(models=models, more_pages=bool(result.get("nextCursor")))


def read_metadata(timeout=15, binary="codex"):
    observed = {"observed_at": stamp(datetime.now(timezone.utc)),
                "methods": {key: {"state": "unknown"} for key in METHODS}}
    reports = observed["methods"]
    try:
        proc = subprocess.Popen([binary, "app-server", "--listen", "stdio://"], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8")
    except OSError:
        return observed
    messages = queue.Queue()

    def read_lines():
        try:
            for line in proc.stdout:
                message = json.loads(line)
                if isinstance(message, dict) and type(message.get("id")) is int:
                    messages.put(message)
        except (ValueError, OSError):
            pass
        finally:
            messages.put(None)

    def send(payload):
        proc.stdin.write(json.dumps(payload) + "\n")
        proc.stdin.flush()

    reader = threading.Thread(target=read_lines, daemon=True)
    reader.start()
    try:
        deadline = time.monotonic() + timeout
        send(dict(id=0, method="initialize", params=dict(clientInfo=dict(name="runslip", version="0.2"))))
        pending = {}
        while True:
            msg = messages.get(timeout=max(0, deadline - time.monotonic()))
            if msg is None:
                break
            if msg["id"] == 0:
                if "result" not in msg or pending:
                    break
                send(dict(method="initialized"))
                for i, (method, params) in enumerate(zip(METHODS, ({"refreshToken": False}, {}, {"limit": 100})), 1):
                    send(dict(id=i, method=method, params=params))
                    pending[i] = method
                continue
            method = pending.pop(msg["id"], None)
            if method and isinstance(msg.get("result"), dict):
                try:
                    data = project(method, msg["result"])
                except (AttributeError, TypeError, KeyError):
                    data = None
                if data is not None:
                    reports[method] = dict(state="observed", value=data)
            if not pending:
                break
    except (OSError, ValueError, queue.Empty):
        pass
    finally:
        proc.kill()
        proc.wait()
        reader.join(timeout=1)
        proc.stdin.close()
        proc.stdout.close()
    return observed
