"""Collect publishable field availability from read-only CLI metadata commands."""

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from codex_metadata import read_metadata


def cli(binary, *args):
    try:
        child = subprocess.run([binary, *args], capture_output=True, encoding="utf-8", timeout=30)
        return child.stdout + child.stderr if child.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def version(binary):
    match = re.search(r"\b\d+\.\d+\.\d+(?:[-.][\w.-]+)?", cli(binary, "--version"))
    return match[0] if match else None


def codex_summary(meta, cli_version):
    methods = meta["methods"]
    account = methods["account/read"].get("value", {})
    limits = methods["account/rateLimits/read"].get("value", {})
    page = methods["model/list"].get("value", {})
    models = page.get("models")
    known_lists = [efforts for efforts in (models or {}).values() if efforts is not None]
    efforts_observed = bool(known_lists) or page.get("entry_count") == 0
    windows = {}
    for name in ("primary", "secondary"):
        if name not in limits:
            windows[name] = "unknown"
        elif limits[name] is None:
            windows[name] = "empty"
        else:
            windows[name] = "partial" if limits[name]["remaining_percent"] is None else "observed"
    incomplete_efforts = None if models is None else sum(efforts is None or name in page.get("partial_efforts", ())
                                                         for name, efforts in models.items())
    return dict(version=cli_version, methods={k: v["state"] for k, v in methods.items()},
                signed_in=account.get("signed_in"), account_type_returned=bool(account.get("account_type")),
                plan_returned=bool(account.get("plan")),
                available_default_quota_windows=[k for k in windows if windows[k] == "observed"],
                quota_window_states=windows, model_count_on_page=page.get("entry_count"), more_pages=page.get("more_pages"),
                unreadable_model_entries=page.get("unreadable_rows", 0) if models is not None else None,
                models_with_incomplete_efforts=incomplete_efforts,
                reported_native_efforts=sorted({e for efforts in known_lists for e in efforts}) if efforts_observed else None)


def observe(devin):
    meta = read_metadata()
    codex = codex_summary(meta, version("codex"))
    cli_status = cli(devin, "auth", "status")
    signed_in = True if re.search(r"^\s*logged in\b", cli_status, re.I | re.M) else None
    catalog = cli(devin, "models", "list", "--format", "json", "--process-model", "in-process")
    try:
        families = json.loads(catalog)["families"]
        variants = [v for f in families for v in f["variants"]]
    except (ValueError, KeyError, TypeError):
        families = variants = None
    trusted = None
    registry = Path.home() / ".local/share/devin/cli/trusted_workspaces.json"
    if registry.is_file():
        paths = json.loads(registry.read_text(encoding="utf-8")).get("trusted_paths")
        if isinstance(paths, list) and all(isinstance(p, str) for p in paths):
            trusted = any(Path(p).expanduser().resolve() == ROOT for p in paths)
    return dict(observed_utc=meta["observed_at"], evidence="real CLI metadata reads", provider_tasks_started=0,
                codex=codex, devin=dict(version=version(devin), on_path=shutil.which("devin") is not None,
                    login_reported=signed_in, families=None if families is None else len(families),
                    variants=None if variants is None else len(variants),
                    variant_fields=None if variants is None else sorted(set().union(*(v.keys() for v in variants))),
                    explicit_project_trust=trusted, plan_verified=None, remaining_quota_verified=None,
                    execution_or_effort_pin_verified=None))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--devin", default="devin", help="optional full path to the installed Devin CLI")
    print(json.dumps(observe(p.parse_args().devin), ensure_ascii=False, indent=2))
