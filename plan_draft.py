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
    if getattr(args, "split", False):
        from task_intake import decompose
        from assignment import validate
        require(args.project and args.revision and args.lead and args.reviewer,
                "Use --split with --project, --revision, --lead and --reviewer.")
        require(not any((args.workspace, args.candidate, args.acceptance, args.why, args.defer)),
                "For --split include constraints and acceptance in the brief.")
        plan = decompose(args.requirement, args.project, args.revision, args.lead, args.reviewer)
        validate(plan)
        if args.out:
            import json
            from cli_views import publish
            return dict(approved=False, saved=publish(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", args.out))
        return plan
    require(not any(getattr(args, k, None) for k in ("out", "revision", "lead")), "Use these options with --split.")
    fields = dict(id=args.project, workspace=args.workspace, reviewer=args.reviewer, goal=args.acceptance,
                  candidate_files=args.candidate, task=args.requirement, sandbox="read-only")
    missing = [k for k, v in fields.items() if not v or isinstance(v, str) and not v.strip()]
    # Keep v1 manifests portable. Only explicitly shareable intent enters both destinations.
    if args.why is not None or args.defer is not None:
        require(args.why and args.why.strip() and (args.defer is None or args.defer.strip()),
                "Provide a nonempty --why and omit any empty --defer.")
        context = [f"Why: {args.why}"]
        if args.acceptance:
            context.append(f"Success: {args.acceptance}")
        if args.defer:
            context.append(f"Out of scope: {args.defer}")
        fields["goal"] = "\n".join(context)
        fields["task"] += "\n\n" + fields["goal"]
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
    p.add_argument("--split", action="store_true", help="draft tasks for assign, with no worker grants")
    p.add_argument("--revision")
    p.add_argument("--lead")
    p.add_argument("--out", help="save a new split plan without overwriting a file")
    p.add_argument("--workspace")
    p.add_argument("--reviewer")
    p.add_argument("--acceptance", help="observable result for the independent reviewer")
    p.add_argument("--why", help="share this user outcome with the worker and reviewer")
    p.add_argument("--defer", help="explicitly exclude work from this goal (requires --why)")
    p.add_argument("--candidate", action="append", default=[], help="candidate file, repeat as needed")
    p.set_defaults(offline_handler=draft)
