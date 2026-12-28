"""Offline, allowlisted capability facts. Importing this module never probes a provider."""

import hashlib
import json
import os
import re
import shutil
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from runqueue import require
from review_packet import _unique_fields


STATES = {"verified", "declared", "unknown", "unsupported", "stale"}
SOURCES = {"fixture", "path", "local", "operator", "account/read", "account/rateLimits/read",
           "model/list", "adapter-test", "catalog"}
ACTIONS = {"inspect", "implement", "test", "audit", "plan", "draft"}
EFFORTS = {"low", "medium", "high"}
FACTS = {"installed", "version", "signed_in", "billing", "quota", "models", "actions", "headless",
         "local_only", "model_pin", "effort_pin", "destination", "run_owner", "resource_owner",
         "cost_minor", "wait_seconds", "cost_currency"}
FACTS.update(("workspace_write", "observe", "resume", "cancel"))
BOOLS = {"workspace_write", "observe", "resume", "cancel", "installed", "signed_in", "headless", "local_only", "model_pin", "effort_pin"}
ENTRY_POINTS = {"codex-cli": "codex", "devin-cli": "devin", "claude-code": "claude"}
EXTRA_CLI = {"antigravity-cli": "agy", "gemini-cli": "gemini", "cursor-agent": "cursor-agent", "copilot-cli": "copilot",
             "aider": "aider", "opencode": "opencode", "ollama": "ollama", "doubao-cli": "doubao"}
# Never run a discovered program or include the installation path in the inventory.
BUNDLED_CLI = {
    "codex-cli": "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
    "devin-cli": "/Applications/Devin.app/Contents/Resources/app/extensions/windsurf/devin/bin/devin",
}
MAX_INT = 9007199254740991


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)


def canonical(value):
    """JCS for this schema's strings, booleans, null and safe integers. No floats."""
    def normalize(obj):
        if isinstance(obj, dict):
            return {k: normalize(obj[k]) for k in sorted(obj, key=lambda k: k.encode("utf-16-be"))}
        if isinstance(obj, list):
            return [normalize(item) for item in obj]
        require(obj is None or isinstance(obj, (str, bool)) or type(obj) is int and abs(obj) <= MAX_INT,
                "Expected a string, boolean, null or safe integer.")
        return obj
    return json.dumps(normalize(value), separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def identifier(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", value) is not None


def keys(obj, required, optional=()):
    require(isinstance(obj, dict) and set(required) <= set(obj) <= set(required) | set(optional),
            "Missing or unexpected contract fields.")


def strings(value, predicate=identifier):
    return (isinstance(value, list) and all(isinstance(v, str) and predicate(v) for v in value)
            and len(value) == len(set(value)))


def utc(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", value),
            "Expected an RFC 3339 UTC time ending in Z.")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def stamp(now):
    return now.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def natural(n):
    return type(n) is int and 0 <= n <= MAX_INT


def valid_value(name, value):
    if name in BOOLS:
        return type(value) is bool
    if name in ("version", "destination", "cost_currency"):
        return identifier(value)
    if name in ("cost_minor", "wait_seconds"):
        return natural(value)
    if name in ("run_owner", "resource_owner"):
        return value in ("clear", "busy", "unknown")
    if name == "billing":
        return value in ("subscription", "api_metered", "credits", "local", "unknown")
    if name == "actions":
        return strings(value, ACTIONS.__contains__)
    if name == "models":
        return isinstance(value, dict) and all(identifier(k) and strings(v, identifier) for k, v in value.items())
    keys(value, ("unit", "remaining", "window_seconds", "reset_at"))
    return (identifier(value["unit"]) and natural(value["remaining"]) and
            natural(value["window_seconds"]) and (value["reset_at"] is None or bool(utc(value["reset_at"])))
            and (value["unit"] != "percent" or value["remaining"] <= 100))


def inventory(doc):
    keys(doc, ("schema", "snapshot_id", "endpoints"))
    require(doc["schema"] == "runslip.inventory.v1" and identifier(doc["snapshot_id"]), "Unknown inventory.")
    require(isinstance(doc["endpoints"], list) and doc["endpoints"], "Provide endpoint snapshots.")
    seen = set()
    for ep in doc["endpoints"]:
        keys(ep, ("schema", "endpoint_id", "host_scope", "adapter_version", "account_scope", "mode",
                  "observed_at", "expires_at", "facts"))
        name = ep["endpoint_id"]
        require(ep["schema"] == "runslip.capability.v1" and all(identifier(ep[k]) for k in
                ("endpoint_id", "host_scope", "adapter_version")) and name not in seen, "Invalid endpoint identity.")
        seen.add(name)
        require(ep["account_scope"] is None or identifier(ep["account_scope"]), "Use an opaque account scope.")
        require(ep["mode"] in ("provider", "manual", "script", "fixture"), "Unknown adapter mode.")
        require(utc(ep["observed_at"]) < utc(ep["expires_at"]), "Invalid snapshot lifetime.")
        facts = ep["facts"]
        require(isinstance(facts, dict) and set(facts) <= FACTS, "Unexpected or private capability field.")
        for key, fact in facts.items():
            keys(fact, ("value", "source", "state"), ("observed_at", "expires_at", "alternatives"))
            alternatives = fact.get("alternatives", [])
            require(isinstance(alternatives, list), "Invalid alternative observations.")
            for observation in [dict((k, v) for k, v in fact.items() if k != "alternatives"), *alternatives]:
                keys(observation, ("value", "source", "state"), ("observed_at", "expires_at"))
                require(isinstance(observation["source"], str) and observation["source"] in SOURCES and
                        isinstance(observation["state"], str) and observation["state"] in STATES,
                        "Unknown fact source or state.")
                for field in ("observed_at", "expires_at"):
                    if field in observation:
                        utc(observation[field])
                val = observation["value"]
                require((val is None and observation["state"] in ("unknown", "unsupported", "stale"))
                        or val is not None and valid_value(key, val), "Invalid capability value.")
    canonical(doc)
    return doc


def effective(ep, field, now):
    fact = ep["facts"].get(field, {"state": "unknown", "source":"local", "value":None})
    observations = [fact, *fact.get("alternatives", [])]
    authority = {"installed": {"path", "local"}, "version": {"local", "adapter-test"},
                 "signed_in": {"account/read"}, "billing": {"account/read"}, "quota": {"account/rateLimits/read"},
                 "models": {"model/list"}}.get(field, {"adapter-test", "local", "model/list", "account/read"})
    verified = [f for f in observations if f["source"] in authority | {"fixture"}]
    if not verified:
        state = "declared" if fact["value"] is not None else "unknown"
        return dict(state=state, value=None, source=fact["source"], conflict=False)
    latest = max(utc(f.get("observed_at", ep["observed_at"])) for f in verified)
    peers = [f for f in verified if utc(f.get("observed_at", ep["observed_at"])) == latest]
    fact = peers[0]
    conflict = any(f["value"] is not None and f["value"] != fact["value"] for f in observations)
    if any(f["value"] != fact["value"] or f["state"] != fact["state"] for f in peers):
        return dict(state="unknown", value=None, source=fact["source"], conflict=True)
    lifetime = 60 if field == "quota" else (86400 if field in ("installed", "version") else 900)
    expires = min(utc(ep["expires_at"]), utc(fact.get("expires_at", ep["expires_at"])),
                  latest + timedelta(seconds=lifetime))
    state = fact["state"]
    if not (utc(ep["observed_at"]) <= now and latest <= now < expires):
        state = "stale"
    return dict(state=state, value=fact["value"] if state == "verified" else None,
                source=fact["source"], conflict=conflict)


def known(ep, field, now):
    return effective(ep, field, now)["value"]


def has_fixture_facts(snapshot):
    return any(obs["source"] == "fixture" for ep in snapshot["endpoints"]
               for fact in ep["facts"].values() for obs in (fact, *fact.get("alternatives", [])))


def discover(now, *, local=False, tools=None):
    endpoints = []
    entries = {**ENTRY_POINTS, **EXTRA_CLI} if local else ENTRY_POINTS
    if tools:
        extra = read_json(tools)
        require(local and isinstance(extra, dict) and extra and set(extra).isdisjoint(entries)
                and all(identifier(k) and identifier(v) for k, v in extra.items()),
                "Use a mapping of additional unique endpoint IDs to PATH executable names.")
        entries = {**entries, **extra}
    for name, binary in sorted(entries.items()):
        facts = {k: {"value": None, "state": "unknown", "source": "local"} for k in sorted(FACTS)}
        installed, source = shutil.which(binary) is not None, "path"
        if local and not installed and name in BUNDLED_CLI:
            path = Path(BUNDLED_CLI[name])
            installed, source = path.is_file() and os.access(path, os.X_OK), "local"
        facts["installed"] = {"value": installed, "state": "verified", "source": source}
        endpoints.append(dict(schema="runslip.capability.v1", endpoint_id=name, host_scope=sys.platform + "-" + (os.uname().machine if hasattr(os, "uname") else
                              os.environ.get("PROCESSOR_ARCHITECTURE", "unknown")),
                              adapter_version="inventory-1", account_scope=None, mode="provider",
                              observed_at=stamp(now), expires_at=stamp(now + timedelta(hours=24)), facts=facts))
    return inventory(dict(schema="runslip.inventory.v1", snapshot_id="local-" + digest(endpoints)[:16],
                          endpoints=endpoints))


def doctor(args):
    instant = datetime.now(timezone.utc)
    if args.at:
        require(args.snapshot, "--at requires an offline --snapshot.")
        instant = utc(args.at)
    tools = getattr(args, "local_tools", None)
    require(not tools or args.local, "Use --local with --local-tools.")
    doc = inventory(read_json(args.snapshot)) if args.snapshot else discover(
        instant, local=getattr(args, "local", False), tools=tools)
    observations = {ep["endpoint_id"]: {field: effective(ep, field, instant) for field in sorted(ep["facts"])}
                    for ep in doc["endpoints"]}
    result = dict(inventory=doc, snapshot_digest=digest(doc), effective=observations)
    if getattr(args, "codex_wake", False):
        from codex_wake import check
        result["codex_wake"] = check()
    if args.codex_metadata:
        from codex_metadata import read_metadata
        result["codex_metadata"] = read_metadata()
    return result


def add_commands(commands):
    from cli_views import display_options
    parser = commands.add_parser("doctor", help="inspect allowlisted PATH entries or a supplied offline inventory")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--snapshot", help="validate a sanitized inventory without calling any endpoint")
    source.add_argument("--local", action="store_true", help="also check additional CLIs and known macOS app bundles")
    parser.add_argument("--local-tools", metavar="FILE", help="additional worker ID to binary name mapping")
    source.add_argument("--codex-wake", action="store_true",
                        help="check the local Codex daemon without starting it or sending a message")
    source.add_argument("--codex-metadata", action="store_true", help="read account, limit and model metadata via Codex app-server")
    parser.add_argument("--at", help="fixed UTC clock for an offline snapshot")
    display_options(parser)
    parser.set_defaults(offline_handler=doctor)
