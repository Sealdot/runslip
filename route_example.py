"""Materialize a new, isolated practice queue; never enroll an existing directory."""

import json
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from capabilities import digest, read_json, stamp
from managed_routes import enroll
from pilot_loop import parse_plan
from runqueue import connect


EXAMPLES = Path(__file__).resolve().parent / "examples"


def write(path, doc):
    with path.open("x", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
        f.write("\n")


def example(args):
    directory = Path(args.directory).expanduser().resolve()
    directory.mkdir(mode=0o700, parents=False, exist_ok=False)
    instant = datetime.now(timezone.utc)
    snapshot = read_json(EXAMPLES / "capabilities.json")
    for endpoint in snapshot["endpoints"]:
        endpoint["observed_at"] = stamp(instant)
        endpoint["expires_at"] = stamp(instant + timedelta(minutes=15))
    snapshot["snapshot_id"] = "example-" + digest(snapshot["endpoints"])[:16]
    write(directory / "capabilities.json", snapshot)
    template = read_json(EXAMPLES / "route-plan.json")
    projects = []
    for name in ("atlas", "birch"):
        workspace = directory / name
        workspace.mkdir()
        (workspace / "candidate.txt").write_text("fictional " + name + "\n", encoding="utf-8")
        projects.append(dict(id=name, workspace=name, goal="Inspect the frozen fictional candidate.",
                             reviewer=template["steps"][1]["owner"], task="Inspect candidate.txt.",
                             candidate_files=["candidate.txt"]))
    manifest = directory / "manifest.json"
    write(manifest, dict(version=1, projects=projects))
    with closing(connect(directory / "queue.sqlite3")) as db:
        identity = enroll(db, parse_plan(manifest))
    for project in projects:
        plan = dict(template, project_id=project["id"], queue_id=identity["queue_id"],
                    snapshot_id=snapshot["snapshot_id"], snapshot_digest=digest(snapshot),
                    manifest_digest=identity["manifest_digest"], boundary=dict(template["boundary"], workspace=project["workspace"]))
        write(directory / (project["id"] + "-route.json"), plan)
    return dict(directory=str(directory), queue=identity["queue_id"], approved=False,
                example_expiry=stamp(instant + timedelta(minutes=15)))
