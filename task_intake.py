"""Draft an assignment from a brief. No file discovery, tool calls or grants."""

import re

from route_policy import file_name
from runqueue import require


# List numbers label tasks. Only explicit ordering words impose an order.
NUMBER = r"[0-9]{1,6}|[一二三四五六七八九十]"
LABEL = re.compile(rf"^\s*(?:[-*•]|[（(]?({NUMBER})[）)．、.]|第\s*({NUMBER})\s*[项步][：:])\s*")
SERIAL = r"按顺序|依次|依序|串行|\b(?:in order|sequentially)\b"
NEXT = r"然后|随后|接着|之后|最后|再(?!次)|\b(?:and then|then|next|finally|afterwards)\b"
PARALLEL = r"同时|并行|同步|\b(?:in parallel|meanwhile|concurrently|simultaneously)\b"
OTHER = r"另外|另行|独立|另一个|\b(?:separately|also|independently)\b"
LIMIT = (r"限制|约束|不(?!同(?:的)?\s*(?:AI|模型|智能体))|禁止|别|无需|严禁|只允许|仅限|跳过|"
         r"\bskip\s+(?:(?:independent|visual|UI|UX|design)\s+)*review\b|"
         r"\b(?:constraints?|restrictions?|do not|don't|never|no|without|read[- ]only|must not)\b")
ACCEPT = r"验收(?:条件|标准|要求|(?=\s*[:：]))|成功标准|\b(?:acceptance(?: criteria)?|done when|success criteria)\b"
WAIT = (r"等(?!级|等|待(?:时间|时长|队列|状态))(?:待|到)?|待(?!办|遇)|依赖|"
        r"\b(?:after|once(?=\s+\w)|depends? on|wait(?:ing)? for)\b")
COMPLETION = r"完成|结束|交付|就绪|通过|合并|写完|做好|确认|实现|修复|批准|准备好|返回"
NO_WAIT = re.compile(
    rf"(?:无需|不用|不必|不需要|不|别|不要)等(?:待)?[^,，。;；\n]*?(?:(?:{COMPLETION})后|(?=[,，。;；\n]|$))"
    r"|不依赖[^,，。;；\n]*|\b(?:without waiting for|(?:no need to|do not|don't) wait for|"
    r"does not depend on)\b[^,，.;\n]*", re.I)
SEPARATOR = re.compile(
    rf"(?<=[；;。!?！？\n])|(?<=\.)(?=\s|$)|(?<!task )(?<!step )(?<=[\s，,])(?=\d{{1,6}}[.)、](?!\d)\s*\S)|"
    r"(?<=(?:不要|不用|无需|禁止)同题多解[，,])|"
    rf"(?<=[,，])(?=\s*(?:{NEXT}|{PARALLEL}|{OTHER}|{LIMIT}|{ACCEPT}|{WAIT}|只|仅|先|only\b))|"
    rf"(?<!and )(?<=\s)(?=(?:and )?then\b)|(?<=[^\s，,])(?=然后|接着|同时|另外)|"
    rf"(?<=\s)(?=without (?!waiting)|but (?:do not|don't|never))|(?=但(?:不|别|禁止))", re.I)
GUARD = re.compile(
    rf"(?:^|(?<=[，,]))\s*(?:等(?:待|到)?|待|在)?(?P<zh>[^，,;；。\n]*?)(?:{COMPLETION})(?:之|以)?后|"
    rf"(?:(?:^|(?<=[，,。;；\s]))(?:{WAIT})|依赖|要等)\s*(?P<ref>[^，,;；。\n]*?)"
    rf"(?:后(?=再)|(?=[，,;；。\n]|$))", re.I)

ACTIONS = (
    ("audit", r"独立审阅|审阅|复审|签收|验收|\b(?:review|audit|sign off)\b"),
    ("test", r"运行|执行测试|跑(?:一遍|一下)?(?:测试|回归|用例|脚本)|测试|实测|\b(?:run|execute|test)\b"),
    ("implement", r"实现|修改|更新|新增|新建|修复|开发|重构|编辑|改动|编写|补齐|完善|"
                  r"\b(?:implement|modify|edit|fix|change|update|create|refactor|add|patch)\b"),
    ("draft", r"撰写|起草|写(?:一份|一版|出|稿|建议|报告|文案)?|拟定|汇总(?:双方|审阅)意见|\b(?:write|draft|compose|summarize)\b"),
    ("plan", r"规划|制定|设计|梳理|拆解|\b(?:plan|design|outline)\b"),
    ("inspect", r"核对|对照|分析|检查|核实|核验|比较|比对|阅读(?!器)|查看|查阅|审查|"
                r"\b(?:check|inspect|read|compare|analyze|analyse|verify|examine)\b"),
)
ACTION = re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in ACTIONS), re.I)
SOURCE = re.compile(r"参考|根据|依据|使用|源自|\b(?:using|from|based on|with)\b", re.I)
# Look for a user-visible decision, not a file extension, an API or a generic code review.
UI = re.compile(
    r"信息(?:层级|架构|展示|层次)|视觉(?:层级|设计|审阅|走查|重心)|交互(?:设计|流程|体验|审阅|反馈|逻辑|优化)|"
    r"操作顺序.{0,16}(?:动作含义|返回路径)|用户体验(?:审阅|评审|走查)|"
    r"(?:页面|界面|弹窗|卡片|按钮|面板|菜单|表单|首屏).{0,18}(?:交互|布局|排版|层级|主次|反馈|动线|可读性|易用性)|"
    r"(?:审阅|评审|走查|优化|调整|重做|设计|改进|改善|重构).{0,12}(?:界面|页面交互|交互设计|按钮布局)|"
    r"(?<![a-z0-9_])(?:UI|UX)(?![a-z0-9_])|\b(?:interaction design|interaction flow|visual hierarchy|"
    r"information (?:architecture|hierarchy)|user (?:flow|experience)|screen layout|button hierarchy|visual review)\b", re.I)
NO_UI_REVIEW = re.compile(
    r"已领(?:取)?的?子单|(?:只|仅)(?:查|查询|核对).{0,12}状态|^\s*(?:请)?(?:只|仅)?复盘|"
    r"(?:只|仅)(?:由|让)?\s*(?:主责|Codex)\s*(?:自己|独自|自审|审阅)|"
    r"(?:不用|不要|无需|禁止)(?:再)?(?:交给|找|让|请)?(?:其他|别的)\s*AI|"
    r"\b(?:status only|self[- ]review only|no other (?:ai|agents?)|no delegation)\b|"
    r"(?:无需|不必|不做|不需要|不要|禁止|跳过|不涉及|不改|不动|仅做后端|只改后端).{0,12}"
    r"(?:交互|视觉|界面|信息层级|UI|UX|审阅|评审|复核|分派|外发)|"
    r"(?:禁止|不要|不得|不可|不允许|不)(?:外发|转派|分派)|"
    r"\b(?:skip|without|no|do not|don't|never)\s+(?:\w+\s+){0,3}(?:ui|ux|design review|review|delegate|share)\b", re.I)
IMAGE = re.compile(r"\.(?:png|jpe?g|webp|gif|heic|avif)$", re.I)
SIGN_OFF = re.compile(r"验收|签收|终审|批准|\b(?:audit|approve|sign[- ]?off|final review)\b", re.I)
UI_CHANGE = re.compile(r"(?:^|并且?|以及|同时|[，,]\s*)(?:优化|调整|改善|改进|重做|修改|重构|实现)|"
                       r"(?:^|\band\s+)(?:adjust|improve|redesign|implement|change|fix)\b", re.I)


def ui_text(value):
    return bool(UI.search(PATH.sub(" ", value)))


def ui_inspection(task):
    return task["action"] == "inspect" and (
        "ui-review" in task.get("skills", ()) or ui_text(task["work"]))


def ui_authors(plan):
    return {plan["lead"]} | {t["owner"] for t in plan["tasks"] if t["action"] == "implement" and "owner" in t}


def missing_ui_review(plan):
    """Propose one static check before the allocator short-circuits owned work.

    No inherited owner, grant, editable source, device, or guessed file path.
    A lead's own walkthrough leaves the independent check outstanding.
    """
    tasks = plan["tasks"]
    authors = ui_authors(plan)

    def walkthrough(t):
        if t["action"] != "inspect":
            return False
        # Unassigned, open inspections are already candidates for an independent review.
        return t["owner"] in authors if "owner" in t else t["state"] in ("owned", "coupled")

    if any((ui_inspection(t) and not walkthrough(t)) or
           (t["action"] == "audit" and ui_text(t["work"])) for t in tasks):
        return None
    targets = [t for t in tasks if (t["action"] in ("implement", "plan", "draft") or walkthrough(t))
               and t["state"] != "done"]
    if not targets or NO_UI_REVIEW.search(plan["goal"]):
        return None
    relevant = [t for t in targets if ui_text(t["work"]) or any(ui_text(a) for a in t.get("accept", ()))]
    if not relevant and ui_text(plan["goal"]):
        relevant = targets
    if not relevant or any(NO_UI_REVIEW.search(s) for t in relevant for s in [t["work"], *t.get("accept", ())]):
        return None
    zh = bool(re.search(r"[\u4e00-\u9fff]", plan["goal"]))
    ids = {t["id"] for t in tasks}
    tid = "ui-review"
    if tid in ids:
        tid = next(f"ui-review-{i}" for i in range(2, len(ids) + 3) if f"ui-review-{i}" not in ids)
    deps = list(dict.fromkeys(d for t in relevant for d in t.get("depends_on", ())))
    # A change in progress can be reviewed on frozen screens. An unresolved
    # prerequisite or a pause cannot be bypassed by creating a new task.
    paused = any(t["state"] == "waiting" or dependency_gap(t, tasks) for t in relevant)
    return dict(id=tid, action="inspect", state="waiting" if paused else "open",
                work=("独立静态审阅界面截图中的信息层级、操作选择和状态反馈。"
                      if zh else "Review UI hierarchy, action choices and state feedback on frozen screens."),
                why=("判断哪些误读会改变用户操作，供原负责人决定是否修改。"
                     if zh else "Identify misinterpretations that would change a user decision."),
                skills=["ui-review"], prefer=["visual-hierarchy", "interaction-design"],
                read=[], write=[], resources=[], depends_on=deps,
                accept=(["引用具体画面和文案，按影响说明误读风险、最小改法和复验步骤。",
                         "列明未读材料和需实测的行为，不代为签收。"] if zh else
                        ["Cite screens and labels, rank risks, suggest minimal fixes and checks.",
                         "List unread inputs and untested behavior. Do not sign off."]))


SUGGEST = {
    "plan": ("列出步骤、前提和待确认项。", "List steps, prerequisites and open questions."),
    "inspect": ("逐项给出结论、出处和未能核实的内容。", "Report findings, sources and unresolved checks."),
    "implement": ("交回改动清单及对应验证结果。", "Report changes and their verification results."),
    "test": ("记录用例、预期和实测结果。", "Record cases, expectations and actual results."),
    "draft": ("交回可对照要求核验的草稿。", "Return a draft for comparison with the brief."),
    "audit": ("给出审阅结论及依据。", "Report the review decision and its evidence."),
}

# Restrict bare filenames to recognizable extensions. Do not salvage a basename
# from an absolute path, traversal, URL, glob or Windows path.
PATH = re.compile(
    r"""(?:^|(?<=[\s，。、；：（(,\u4e00-\u9fff]))"""
    r"""(?P<quote>[`"']?)(?P<name>[A-Za-z0-9_][A-Za-z0-9_./-]*\."""
    r"""(?:md|txt|csv|json|jsonl|tsv|yaml|yml|toml|xml|html|pdf|docx|xlsx|png|jpg|svg|css|"""
    r"""py|sh|sql|js|jsx|ts|tsx|swift|go|java|kt|c|cpp|h|rs|rb|log))(?P=quote)"""
    r"""(?=$|[\s，。、；：！）（),;!?:\u4e00-\u9fff]|\.(?:\s|$))""", re.I)


def _starts(pattern, value):
    return re.match(rf"^(?:{pattern})", value, re.I)


def _body(work):
    return re.sub(r"^(?:请|但|please\s+|but\s+)\s*", "", LABEL.sub("", work.strip()), flags=re.I)


def _parts(brief):
    # Keep "After X, then Y" together, including its original condition.
    pending = ""
    for raw in SEPARATOR.split(brief):
        part = (pending + raw).strip()
        if not part:
            continue
        pending = ""
        body = _body(part)
        if not body or (part.endswith(("，", ",")) and
                        (GUARD.fullmatch(body[:-1]) or NO_WAIT.fullmatch(body[:-1]))):
            pending = part
        else:
            sequence = re.search(r"(?<!然)(?<!最)(?<!随)后\s*(?=再)|(?<=\S)(?=再(?!次))", part)
            if (sequence and (body.startswith("先") or sequence[0]) and
                    not GUARD.search(body) and not NO_WAIT.search(body) and not _starts(LIMIT, body)):
                yield part[:sequence.end()].strip()
                part = part[sequence.end():].strip()
            yield part
    if pending:
        yield pending.strip()


def _condition(work):
    """Return action text and references. None means the previous phase."""
    body = _body(work)
    body, negated = NO_WAIT.subn("", body)
    refs = []
    for match in GUARD.finditer(body):
        ref = (match["zh"] if match["zh"] is not None else match["ref"]).strip()
        if ref:
            refs.extend(re.split(r"、|以及|和|与|及|\band\b|&", ref, flags=re.I))
        else:
            # "完成后" can refer to the preceding phase. "等批准后" cannot.
            refs.append(None if re.fullmatch(r"(?:完成|结束)(?:之|以)?后", match[0].strip()) else "")
    if not refs and not negated and _starts(NEXT, body):
        refs = [None]
    return GUARD.sub("", body).strip(" ，,。;；."), refs


def _number(value):
    return int(value) if value.isdigit() else "一二三四五六七八九十".index(value) + 1


def _index(task, index):
    label = LABEL.match(task["work"])
    return _number(label[1] or label[2]) if label and any(label.groups()) else index


def _resolve(ref, prior):
    if ref is None or re.fullmatch(r"上一(?:步|项)|上一步骤|(?:the )?previous (?:task|step)", ref, re.I):
        if not prior:
            return []
        # "A, meanwhile B, then C" waits for both A and B.
        start = len(prior) - 1
        while start and _starts(PARALLEL, _body(prior[start]["work"])):
            start -= 1
        return [t["id"] for t in prior[start:]]
    ref = ref.strip()
    if re.fullmatch(r"双方|两者|两项|全部|所有任务|both|all(?: tasks)?", ref, re.I):
        return [t["id"] for t in prior]
    implementation = re.search(r"实现|\b(?:implementation|implemented)\b", ref, re.I)
    ref = re.sub(r"\b(?:is |are |has |have )?(?:been )?(?:complete[d]?|done|ready|finished|passes?|"
                 r"implemented|merged|fixed)\b[. ]*$", "", ref, flags=re.I).strip(" .")
    number = re.fullmatch(rf"(?:第|任务|步骤|tasks?|steps?|#)?\s*({NUMBER})\s*(?:项|步)?", ref, re.I)
    if number:
        matches = [t for n, t in enumerate(prior, 1) if _index(t, n) == _number(number[1])]
    else:
        # Require a unique literal subject or ID. No guesses based on proximity.
        ref = re.sub(r"\b(?:the|a|an)\s+|\bimplementation(?: of)?\b|实现|的", "", ref, flags=re.I).strip()
        if not ref or re.fullmatch(r"其|它|这些|上述|前者|后者|它们|该项|it|them|this|that|they", ref, re.I):
            return []
        matches = [t for t in prior if t["id"].casefold() == ref.casefold()]
        if not matches:
            subject = re.compile(r"(?<![a-z0-9_])" + re.escape(ref) + r"(?![a-z0-9_])", re.I)
            matches = [t for t in prior if subject.search(_condition(t["work"])[0])]
        if implementation:
            matches = [t for t in matches if t.get("action", "implement") == "implement"]
    return [matches[0]["id"]] if len(matches) == 1 else []


def _dependencies(refs, prior):
    edges = []
    for ref in refs:
        matches = _resolve(ref, prior)
        if not matches:
            return [], True
        edges.extend(matches)
    return list(dict.fromkeys(edges)), False


def dependency_gap(task, tasks):
    """Check text against earlier tasks, independently of their completion state."""
    _, refs = _condition(task["work"])
    if not refs:
        return False
    prior = []
    for other in tasks:
        if other["id"] == task["id"]:
            break
        prior.append(other)
    expected, unknown = _dependencies(refs, prior)
    return unknown or not set(expected).issubset(task.get("depends_on", ()))


def _scope(body):
    # A file used as a source is not automatically a write target.
    masked = PATH.sub(lambda m: " " * len(m[0]), body)
    verb = ACTION.search(masked)
    action = verb.lastgroup if verb else None
    source = SOURCE.search(masked, verb.end()) if verb else None
    read, write = [], []
    for match in PATH.finditer(body):
        name = match["name"]
        if not file_name(name):
            continue
        output = (action in ("implement", "draft") and verb.end() <= match.start()
                  and (not source or match.start() < source.start()))
        if output:
            write.append(name)
        if not output or action == "implement" and verb[0].lower() not in ("新建", "新增", "create", "add"):
            read.append(name)
    return action, list(dict.fromkeys(read)), list(dict.fromkeys(write))


def decompose(requirement, project, revision, lead, reviewer):
    """Produce a deterministic, reviewable v1 plan with no worker inventory."""
    from assignment import validate

    require(isinstance(requirement, str) and requirement.strip(), "Supply a nonempty requirement.")
    zh = bool(re.search(r"[\u4e00-\u9fff]", requirement))
    tasks, limits, acceptance = [], [], []
    serial = False
    for part in _parts(requirement):
        body = _body(part)
        if _starts(ACCEPT, body):
            (tasks[-1]["accept"] if tasks else acceptance).append(part)
            continue
        if _starts(SERIAL, body):
            serial = True
            if re.fullmatch(rf"(?:{SERIAL})(?:完成|执行)?[：:\s]*", body, re.I):
                continue
        body, refs = _condition(part)
        if _starts(LIMIT, body) or not body and NO_WAIT.search(part):
            limits.append(part)
            continue
        action, read, write = _scope(body)
        if ui_text(body) and not SIGN_OFF.search(body):
            if action in (None, "plan", "audit", "inspect") and UI_CHANGE.search(body):
                action = "implement"
            elif action == "audit" or "独立审阅" in body or re.match(r"(?:评审|走查|复核|看看)", body):
                action = "inspect"
        if serial and tasks and not refs and not _starts(PARALLEL + "|" + OTHER, body):
            refs = [None]
        edges, unknown = _dependencies(refs, tasks)
        if unknown:
            state, why = "waiting", ("原文前置条件未唯一对应到已列事项。", "Unresolved prerequisite in the brief.")
        elif not action:
            state, why = "coupled", ("需主责核实动作和交付范围。", "The lead must confirm the work and scope.")
        elif edges:
            state, why = "open", ("按原文等待前置交付。", "Wait for the stated prerequisites.")
        else:
            state, why = "open", ("按原文单列，范围和授权待核实。", "Separate request, pending scope and permission checks.")
        tasks.append(dict(id=f"task-{len(tasks) + 1}", work=part, why=why[0 if zh else 1],
                          action=action or "plan", state=state, read=read, write=write,
                          resources=[], accept=[], depends_on=edges))

    require(tasks, "Supply an actionable requirement in addition to limits or acceptance criteria.")
    for task in tasks:
        criteria = task["accept"] + acceptance
        if not criteria:
            suggested = SUGGEST[task["action"]]
            criteria = ["建议验收：" + suggested[0] if zh else "Proposed check: " + suggested[1]]
        task["accept"] = list(dict.fromkeys(criteria + limits))
    plan = dict(version=1, project=project, revision=revision, goal=requirement, lead=lead, reviewer=reviewer,
                workers={}, tasks=tasks)
    review = missing_ui_review(plan)
    if review:
        review["read"] = list(dict.fromkeys(name for t in tasks for name in t["read"]
                                             if IMAGE.search(name) and ui_text(t["work"])))
        review["accept"].extend(limits)
        tasks.append(review)
    validate(plan)
    return plan
