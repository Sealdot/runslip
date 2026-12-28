"""Join minimal references from explicitly selected conversations. Never fetch a chat."""

from handoff import text, validate_fields
from runqueue import require


STAGES = {
    "request": ("Requested", "已请求"),
    "reply": ("Replied", "已回复"),
    "read": ("Read back", "已读回"),
    "planned": ("Planned", "已计划采用"),
    "executed": ("Executed", "原项目已执行"),
}


def exchanges(snapshots):
    """Join by request ID, never by shared folder, matching words or proximity."""
    projects, items, turns = {}, {}, {}
    for snap in snapshots:
        require(isinstance(snap, dict) and set(snap) == {"version", "threads", "events"}
                and type(snap["version"]) is int and snap["version"] == 1
                and isinstance(snap["threads"], dict) and snap["threads"]
                and isinstance(snap["events"], list), "Expected selected threads and events.")
        for thread, project in snap["threads"].items():
            require(text(thread) and text(project) and thread == thread.strip() and project == project.strip()
                    and projects.setdefault(thread, project) == project, "Invalid or conflicting thread owner.")
        for event in snap["events"]:
            request = isinstance(event, dict) and event.get("stage") == "request"
            fields = ("target", "goal", "decision") if request else ("request",)
            validate_fields(event, ("stage", "thread", "turn", "item", *fields))
            require(event["stage"] in STAGES and all(s == s.strip() for s in event.values())
                    and event["thread"] in snap["threads"], "Unknown event stage or thread.")
            require(turns.setdefault(event["turn"], event["thread"]) == event["thread"],
                    "A turn cannot belong to two threads.")
            if request:
                require(event["target"] in snap["threads"] and event["target"] != event["thread"],
                        "Select two distinct threads for each request.")
            require(items.setdefault(event["item"], event) == event, "Conflicting event references.")

    requests = {key: event for key, event in items.items() if event["stage"] == "request"}
    evidence = {key: {} for key in requests}
    for event in items.values():
        stage = event["stage"]
        key = event["item"] if stage == "request" else event["request"]
        require(key in requests, "Missing the originating request.")
        owner = requests[key]["target" if stage == "reply" else "thread"]
        require(event["thread"] == owner, "Evidence belongs to the wrong thread.")
        ref = {k: event[k] for k in ("thread", "turn", "item")}
        evidence[key].setdefault(stage, []).append(ref)

    rows = []
    for key, req in requests.items():
        refs = evidence[key]
        require(("read" not in refs or "reply" in refs)
                and ("read" in refs or not ({"planned", "executed"} & refs.keys())),
                "Confirm the reply and read-back before reporting use.")
        rows.append(dict(project=projects[req["thread"]], goal=req["goal"], decision=req["decision"],
                         target_project=projects[req["target"]], target_thread=req["target"],
                         stage=next(k for k in reversed(STAGES) if k in refs),
                         evidence={k: refs[k] for k in STAGES if k in refs}))
    return rows


def render_exchanges(view, rows):
    view.line(view.t("Thread activity · one line per request", "跨对话记录 · 每次请求一行"))
    for row in rows:
        label = view.t(*STAGES[row["stage"]])
        view.line(f'{row["project"]} → {row["target_project"]} · {row["goal"]} · {row["decision"]} · {label}')
        if "read" not in row["evidence"]:
            view.line(view.t("Awaiting read-back. No decision added.", "读回待核，未新增决策记录。"))
    view.line(view.t("Execution alone cannot establish approval or benefit.",
                     "执行记录不能代替签收或证明用户收益。"))
