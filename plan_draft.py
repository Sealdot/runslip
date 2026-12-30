"""Turn a free-text brief and explicit operator fields into an inert proposal."""

import re
from route_policy import file_name
from runqueue import require


def automatic(args):
    """Suggest the lightest intake path. This is never an authorization or a dispatch."""
    from task_intake import decompose, ui_text
    require(not any((args.split, args.workspace, args.out, args.why, args.acceptance, args.defer, args.candidate)),
            "Use --auto for a brief only. Use --split or the explicit draft for detailed configuration.")
    brief = args.requirement
    plan = decompose(brief, args.project or "draft", args.revision or "draft",
                     args.lead or "lead", args.reviewer or "unassigned")
    tasks = plan["tasks"]
    critical = re.search(r"发布|上线|生产环境|删除|付款|迁移|授权|验收|签收|部署|对外发送|"
                         r"\b(?:release|deploy|production|publish|delete|payment|migrate|approval|sign.off)\b",
                         brief, re.I)
    collaboration = re.search(r"交接|换手|接手|接力|分工|协作|另一个|跨工具|并行|复核|审阅|"
                              r"\b(?:hand.?off|delegate|parallel|collaborate|review|another agent)\b", brief, re.I)
    import fusion_advice
    knowledge = getattr(args, "knowledge", None)
    if knowledge:
        import context_store
        require(args.project and context_store.latest(knowledge)["project"] == args.project,
                "Use --project and its own --knowledge directory.")
    advice = fusion_advice.assess(plan, knowledge=knowledge)
    fusion = any(item["strategy"] != "single" for item in advice)
    if critical or args.reviewer or any(t["action"] == "audit" for t in tasks):
        mode = "strict"
    elif fusion or collaboration or ui_text(brief) or len(tasks) > 1:
        mode = "collaborate"
    elif (tasks[0]["state"] == "open" and tasks[0]["action"] in ("inspect", "draft")
          and not tasks[0]["write"] and not re.search(r"持续|定时|监控|每天|\b(?:watch|monitor|daily)\b", brief, re.I)):
        mode = "direct"
    else:
        mode = "track"
    result = dict(mode=mode, approved=False, goal=brief, owner=args.lead,
                  reviewer=args.reviewer, preserve_existing_checks=True)
    result["fusion_advice"] = advice
    if fusion:
        result["suggested_workflow"] = "fusion"
    if mode != "direct":
        result["tasks"] = tasks
    return result


def draft(args):
    require(args.requirement.strip(), "Supply a nonempty requirement.")
    require(not args.project or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", args.project),
            "Use a manifest-compatible project ID.")
    require(all(path.strip() and file_name(path) for path in args.candidate)
            and len(set(args.candidate)) == len(args.candidate), "Use distinct relative candidate paths.")
    if getattr(args, "auto", False):
        return automatic(args)
    require(not getattr(args, "knowledge", None), "Use --knowledge with --auto and --project.")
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
    p.add_argument("--auto", action="store_true", help="suggest direct, track, collaborate or strict handling")
    p.add_argument("--knowledge", help="project archive for verified fusion history with --auto --project")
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
