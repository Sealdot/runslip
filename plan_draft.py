"""Turn a free-text brief and explicit operator fields into an inert proposal."""

import re
from route_policy import file_name
from runqueue import require


def draft(args):
    require(args.requirement.strip(), "Supply a nonempty requirement.")
    require(not args.project or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", args.project),
            "Use a manifest-compatible project ID.")
    require(all(path.strip() and file_name(path) for path in args.candidate)
            and len(set(args.candidate)) == len(args.candidate), "Use distinct relative candidate paths.")
    fields = dict(id=args.project, workspace=args.workspace, reviewer=args.reviewer, goal=args.acceptance,
                  candidate_files=args.candidate, task=args.requirement, sandbox="read-only")
    missing = [k for k, v in fields.items() if not v or isinstance(v, str) and not v.strip()]
    return dict(schema="runslip.plan-draft.v1", state="needs_input" if missing else "ready_for_review",
                requirement=args.requirement, missing=missing, proposed_project=fields,
                steps=[dict(id="inspect", role="implementer", action="inspect", owner=None, depends_on=[]),
                       dict(id="review", role="independent_reviewer", action="audit",
                            owner=args.reviewer, depends_on=["inspect"])],
                approved=False)


def add_commands(commands):
    p = commands.add_parser("plan-draft", help="structure a free-text inspection brief for manual review")
    p.add_argument("requirement")
    p.add_argument("--project")
    p.add_argument("--workspace")
    p.add_argument("--reviewer")
    p.add_argument("--acceptance", help="observable result for the independent reviewer")
    p.add_argument("--candidate", action="append", default=[], help="candidate file, repeat as needed")
    p.set_defaults(offline_handler=draft)
