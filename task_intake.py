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
LIMIT = (r"限制|约束|不|禁止|别|无需|严禁|只允许|仅限|"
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
    ("draft", r"撰写|起草|写(?:一份|一版|出|稿|建议|报告|文案)?|拟定|\b(?:write|draft|compose|summarize)\b"),
    ("plan", r"规划|制定|设计|梳理|拆解|\b(?:plan|design|outline)\b"),
    ("inspect", r"核对|对照|分析|检查|核实|核验|比较|比对|阅读(?!器)|查看|查阅|审查|"
                r"\b(?:check|inspect|read|compare|analyze|analyse|verify|examine)\b"),
)
ACTION = re.compile("|".join(f"(?P<{name}>{pattern})" for name, pattern in ACTIONS), re.I)
SOURCE = re.compile(r"参考|根据|依据|使用|源自|\b(?:using|from|based on|with)\b", re.I)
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
    validate(plan)
    return plan
