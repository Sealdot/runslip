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
        if not isinstance(account, dict):
            return None
        kind, plan = account.get("type"), account.get("planType")
        if kind not in ("apiKey", "chatgpt", "amazonBedrock", "gcp"):
            return None
        return dict(signed_in=True, account_type=kind, plan=plan if identifier(plan) else None)
    if method == "account/rateLimits/read":
        limits = result.get("rateLimits")
        if not isinstance(limits, dict):
            return None
        windows = {}
        for key in ("primary", "secondary"):
            window = limits.get(key)
            if not isinstance(window, dict):
                if key in limits and window is None:
                    windows[key] = None
                continue
            used = window.get("usedPercent")
            minutes, reset = window.get("windowDurationMins"), window.get("resetsAt")
            fields = dict(remaining_percent=100 - used if type(used) is int and 0 <= used <= 100 else None,
                          window_minutes=minutes if type(minutes) is int and minutes > 0 else None,
                          reset_unix=reset if type(reset) is int and reset >= 0 else None)
            if any(value is not None for value in fields.values()):
                windows[key] = fields
        return windows
    rows = result.get("data")
    cursor = result.get("nextCursor")
    more = None
    if "nextCursor" in result and cursor is None:
        more = False
    elif isinstance(cursor, str) and cursor.strip():
        more = True
    if not isinstance(rows, list):
        return None if more is None else dict(models=None, more_pages=more)
    models = {}
    unreadable_rows = 0
    partial_efforts = set()
    for item in rows:
        if not isinstance(item, dict) or not identifier(item.get("model")):
            unreadable_rows += 1
            continue
        name = item["model"]
        entries = item.get("supportedReasoningEfforts")
        efforts = None
        if isinstance(entries, list):
            valid = [v["reasoningEffort"] for v in entries if isinstance(v, dict) and identifier(v.get("reasoningEffort"))]
            if len(valid) != len(entries):
                partial_efforts.add(name)
            if valid or not entries:
                efforts = valid
        if name in models and (models[name] is None or efforts is None):
            partial_efforts.add(name)
        if efforts is None:
            models.setdefault(name, None)
        else:
            models[name] = list(dict.fromkeys((models.get(name) or []) + efforts))
    page = dict(models=models, entry_count=len(rows), more_pages=more)
    if unreadable_rows:
        page["unreadable_rows"] = unreadable_rows
    if partial_efforts:
        page["partial_efforts"] = sorted(partial_efforts)
    return page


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
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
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
