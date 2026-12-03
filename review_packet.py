"""Export a pending review and record its manually returned response."""

import hashlib
import json
import sys
from pathlib import Path

from runqueue import QueueError, apply, history, queue_id, replay, require


SCHEMA = "runslip-review-v1"
REVIEW_PREFIX = "review-packet:"
RESPONSE_FIELDS = ("packet_id", "reviewer", "source", "receipt", "decision")


def _feedback(review):
    feedback = {key: review[key] for key in ("submission", "candidate", "receipt")}
    if review["id"].startswith(REVIEW_PREFIX):
        try:
            detail = json.loads(review["receipt"])
        except json.JSONDecodeError:
            return feedback
        if isinstance(detail, dict) and set(detail) == {"source", "receipt"}:
            feedback.update(detail)
    return feedback


def _context(db, project, submission):
    previous_changes = []
    for record in history(db, project):
        event = record["event"]
        if event["type"] == "plan":
            goal, reviewer = event["goal"], event["reviewer"]
        elif event["type"] == "review" and event["decision"] == "changes":
            previous_changes.append(_feedback(event))
        elif event["type"] == "submit" and event["id"] == submission:
            return {
                "project": project,
                "goal": goal,
                "reviewer": reviewer,
                "submission": submission,
                "candidate": event["candidate"],
                "environment": event["environment"],
                "evidence": event["evidence"],
                "previous_changes": previous_changes,
            }
    raise QueueError("This queue has no such submission for the project.")


def _packet_id(scope, context):
    payload = json.dumps([scope, SCHEMA, context], sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def make_packet(db, project):
    """Return a deterministic template for this queue's pending submission."""
    current = replay(db).projects.get(project)
    require(current is not None, f"Unknown project {project}.")
    require(current["phase"] == "review", "No submission awaits review.")
    context = _context(db, project, current["submission"]["id"])
    return {
        "schema": SCHEMA,
        "packet_id": _packet_id(queue_id(db), context),
        "context": context,
        "response": dict.fromkeys(RESPONSE_FIELDS, ""),
    }


def record_response(db, packet):
    """Validate and record a returned packet as one queue review event."""
    require(isinstance(packet, dict) and set(packet) == {"schema", "packet_id", "context", "response"},
            "Expected a review packet with schema, packet_id, context and response.")
    require(packet["schema"] == SCHEMA, "Unsupported review packet schema.")
    context, response = packet["context"], packet["response"]
    require(isinstance(context, dict), "Expected an unchanged review context.")
    for field in ("project", "submission"):
        require(isinstance(context.get(field), str) and context[field].strip(),
                f"Review context needs {field}.")
    saved = _context(db, context["project"], context["submission"])
    scope = queue_id(db, create=False)
    require(scope is not None and context == saved and packet["packet_id"] == _packet_id(scope, saved),
            "Packet ID or context differs from the review packet for this queue and submission.")
    require(isinstance(response, dict) and set(response) == set(RESPONSE_FIELDS),
            "Review response needs packet_id, reviewer, source, receipt and decision.")
    for field in RESPONSE_FIELDS:
        require(isinstance(response[field], str) and response[field].strip(),
                f"Review response needs {field}.")
    require(response["packet_id"] == packet["packet_id"], "The response is for a different review packet.")
    require(response["reviewer"] == saved["reviewer"], "Reviewer differs from the plan.")
    require(response["decision"] in ("accepted", "changes"), "Decision must be accepted or changes.")

    event = {
        "id": REVIEW_PREFIX + packet["packet_id"],
        "type": "review",
        "project": saved["project"],
        "submission": saved["submission"],
        "candidate": saved["candidate"],
        "reviewer": response["reviewer"],
        "decision": response["decision"],
        "receipt": json.dumps({key: response[key] for key in ("source", "receipt")}, ensure_ascii=False),
    }
    added, state = apply(db, event, origin="review_import")
    return {"added": added, "review_id": event["id"], "head": state.head()}


def _export(db, args):
    packet = make_packet(db, args.project)
    if args.out is None or args.out == "-":
        return packet
    path = Path(args.out).expanduser()
    with path.open("x", encoding="utf-8") as output:
        json.dump(packet, output, ensure_ascii=False, indent=2)
        output.write("\n")
    return {"packet_id": packet["packet_id"], "path": str(path)}


def _unique_fields(fields):
    result = {}
    for field, value in fields:
        require(field not in result, f"Duplicate review packet field {field}.")
        result[field] = value
    return result


def _import(db, args):
    raw = sys.stdin.read() if args.file == "-" else Path(args.file).expanduser().read_text(encoding="utf-8")
    return record_response(db, json.loads(raw, object_pairs_hook=_unique_fields))


def add_commands(subparsers):
    export_cmd = subparsers.add_parser("review-export", help="prepare an offline review packet")
    export_cmd.add_argument("project", help="project with a pending submission")
    export_cmd.add_argument("--out", help="new JSON file (default: stdout)")
    export_cmd.set_defaults(pilot_handler=_export)

    import_cmd = subparsers.add_parser("review-import", help="record a manually returned review")
    import_cmd.add_argument("file", help="completed JSON review packet, or - for stdin")
    import_cmd.set_defaults(pilot_handler=_import)
