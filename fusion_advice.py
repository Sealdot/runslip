"""Local recommendations only. No grant, plan mutation, routing or provider calls."""

import re
from pathlib import Path

from task_intake import ui_text


def pattern(source):
    return re.compile(source, re.I)


REQUEST = pattern(
    r"同题多解|择优融合|(?:不同的?|多个|多家|两[个家]|三[个家])\s*(?:AI|模型|智能体).{0,12}(?:各出|各做|分别|独立).{0,8}(?:版|稿|方案)|"
    r"\b(?:independent (?:variants|alternatives|drafts)|compare and merge (?:drafts|variants))\b")
SINGLE = pattern(
    r"(?:请勿|不必|不想|不用|不要|禁止|无需|不需要|不得)(?:再)?(?:派发|派单|分工|找其他|调用其他|使用其他|多个AI|多模型)|"
    r"不要(?:再)?(?:重做|重新设计|改动|改版)|只(?:做|需|要|给我)一份|仅限单|不做对比|不同意.{0,8}(?:多版|多方案)|"
    r"不要再?多做|(?:只|仅)(?:交给|用|让|由)\s*(?:一个|单个|1个|一位|Codex|Devin|Antigravity)|"
    r"(?:只|仅|就)(?:需|要|做|出|给我|给|保留|用|写|留|设计|提供|开发)*\s*(?:一|1|单)\s*(?:个)?(?:版|稿|方案|模型|AI)|"
    r"(?:不用|不要|无需|不必|不需要|禁止|跳过|不做|不允许|不得|别|取消|不再).{0,10}"
    r"(?:同题|多解|融合|多版|多稿|多个方案|多方案|其他\s*AI|多\s*AI|分派|转派|外发|并行|另.{0,3}版)|"
    r"已领(?:取)?的?子单|(?:只|仅)(?:让|由)?\s*(?:主责|你|Codex)(?:独自|自己|来做)|"
    r"\b(?:(?:only|just|exactly) (?:one|1|a single)|single (?:draft|version|option|agent)|"
    r"(?:no|without|skip|avoid|never|do not|don't) (?:\w+ ){0,3}(?:variants|alternatives|drafts|delegation|delegate|other agents|sharing|merge))\b")
FIXED = pattern(
    r"修复|修正|维护|小改|只调整|仅调整|修补|排查|调试|纠错|错别字|小改动|小调整|微调|只改|仅改|改个|像素级|照搬|原样|逐字|完全一致|"
    r"(?:按|照|沿用|用|已有|已定|已选|基于).{0,8}(?:定稿|定版|设计稿|已确认|现有方案|指定方案|指定样式|原型图|设计图|Figma)|"
    r"\b(?:fix(?:es|ing)?|bug(?:fix)?|debug|troubleshoot|typos?|pixel.perfect|verbatim|"
    r"exactly match|as specified|(?:from|using|following) (?:the )?(?:approved|provided|figma) (?:design|mockup))\b")
CHECK = pattern(
    r"^(?:请|帮我|先|只|仅|一下|再|执行|运行|做个|做一次|\s)*(?:查[看询]|检查|核验|看下|看看|核对|审阅|复核|复盘|评审|验收|签收|测试|回归|编译|构建(?:产物|项目|包)|跑测试|校验|发布|部署|上线|导出|翻译|总结|解释|介绍|了解|分析|讨论)|"
    r"\b(?:inspect|review|proofread|verify|check|reconcile|audit|summari[sz]e|translate|compile|debug|explain|deploy)\b|"
    r"\b(?:run|write|add) (?:the |a )?(?:tests?|build|unit tests?)\b")
BUILD = pattern(
    r"做|设计|规划|改版|开发|创作|制作|产出|构思|打造|实现|重构|搭建|优化|改善|改进|写|起草|探索|策划|生成|构建|立项|"
    r"\b(?:design|create|build|implement|draft|write|develop|improve|redesign|rethink|prototype|explore|make|revamp)\b")
TOPICS = (
    ("architecture", pattern(r"(?<!信息)架构|技术选型|技术方案|系统设计|方案权衡|\b(?:architecture|system design|technical approaches|technology selection)\b")),
    ("copy", pattern(r"营销文案|推广文案|广告文案|品牌(?:文案|命名|口号|标语)|宣传语|广告语|文案创意|slogan|tagline|\b(?:ad|marketing|campaign|landing page|brand) copy\b")),
    ("brand", pattern(r"品牌(?:设计|视觉|形象|标识|识别)|标志设计|海报|\b(?:logo|branding|brand identity|visual identity|poster)\b")),
    ("prototype", pattern(r"原型|游戏玩法|游戏机制|小游戏|首款游戏|新的?游戏|一个游戏|游戏\s*demo|可玩样机|首版|第一版|产品概念|新产品|\b(?:mvp|prototype|gameplay|new product|first (?:release|version)|(?:a |new )game)\b")),
    ("experience", pattern(r"首页|主页|首屏|落地页|注册页|登录页|引导页|新手引导|核心交互|交互设计|视觉设计|用户流程|信息架构|信息层级|"
                           r"\b(?:home ?page|home screen|landing page|onboarding|interaction design|user flow|visual design|sign.up page)\b")),
)
EXPERIENCE = dict(TOPICS)["experience"]
ROUTINE = pattern(
    r"(?:首页|主页|界面|页面).{0,10}(?:功能|搜索|加载|按钮点击|缓存|加个|添加|加上|新增)|接口|埋点|数据核对|(?:写|做|补|跑|加)测试|单元测试|自动化测试|编译|测试用例|性能测试|回归测试|构建脚本|依赖升级|日志|"
    r"\b(?:api|endpoint|unit tests?|telemetry|analytics|integration tests?|build script|data validation)\b")
HEAVY = pattern(
    r"迁移|跨端|全量|全栈|重构|多平台|生产环境|后端|数据库|合并成本高|融合成本高|集成成本高|"
    r"\b(?:migration|migrate|cross.platform|full.stack|refactor|database|production|backend|high integration cost)\b")
TRADEOFF = pattern(r"取舍|权衡|选型|对比|比较|利弊|挑选|多种|备选|替代|不同方案|\b(?:trade.offs?|alternatives?|compare|versus|vs)\b")
LIMIT = pattern(r"不增加(?:任何)?(?:成本|费用|调用)|零额外成本|预算不足|无额外预算|额度不足|\b(?:no extra (?:cost|calls|budget)|out of quota)\b")


def topic_for(work):
    for topic, signal in TOPICS:
        if signal.search(work):
            return topic
    if ui_text(work) or re.search(r"交互|界面|用户体验|易用性|可读性|上手|layout|usability", work, re.I):
        return "experience"


def history(directory, project, revision):
    """Use only rechecked, prospective snapshots in this project's fusion folder."""
    from discovery import read_object
    from fusion import verify
    folder = Path(directory).expanduser() / "fusion"
    if folder.is_symlink() or not folder.is_dir():
        return {}
    cases = {}
    for path in folder.glob("case-*.json"):
        try:
            if path.is_symlink() or not path.is_file():
                continue
            raw = read_object(path)
            brief = raw.get("brief")
            if (not isinstance(brief, dict) or brief.get("project") != project or
                    brief.get("revision") == revision or not isinstance(raw.get("observations"), dict)
                    or raw["observations"].get("kind") != "live"):
                continue
            case = verify(raw, folder.resolve())
        except (OSError, ValueError, RuntimeError):
            continue
        key = brief["revision"]
        # A follow-up is the same observation. Conflicting records have no vote.
        value = (case["brief"], case["observations"])
        if key in cases and cases[key] != value:
            cases[key] = None
        else:
            cases[key] = value
    counts = {}
    for item in cases.values():
        if not item:
            continue
        brief, obs = item
        topic = topic_for(brief["goal"])
        if not topic:
            continue
        sources = {s for row in obs["choices"] if row["decision"] == "use" for s in row["sources"]}
        workers = {obs["variants"][s]["worker"] for s in sources}
        row = counts.setdefault(topic, dict(cases=0, complementary=0))
        row["cases"] += 1
        row["complementary"] += int(len(workers) > 1)
    return counts


def evaluate(task, goal, prior=None):
    """A design-only recommendation never suggests parallel production implementations."""
    work = task["work"]
    scope = " ".join([goal, work, *task.get("accept", [])])
    topic = topic_for(work)
    facts = (prior or {}).get(topic)

    def answer(strategy, reason):
        result = dict(task=task["id"], strategy=strategy, reason=reason, topic=topic)
        if facts:
            result["history"] = facts
        return result

    if SINGLE.search(scope):
        return answer("single", "user_scope")
    if LIMIT.search(scope) or ("cost" in task and task["benefit"] <= task["cost"]):
        return answer("single", "cost")
    requested = REQUEST.search(work)
    compare_designs = topic == "architecture" and TRADEOFF.search(work)
    if (task["action"] in ("audit", "test") or CHECK.search(work.strip()) or
            task["action"] == "inspect" and not (requested or compare_designs)):
        return answer("single", "verification")
    if not requested and (FIXED.search(work) or (ROUTINE.search(work) and topic != "architecture")):
        return answer("single", "fixed")
    if not requested and (not topic or not (BUILD.search(work) or TRADEOFF.search(work))):
        return answer("single", "routine")
    if topic == "architecture":
        if not (requested or TRADEOFF.search(work) or re.search(r"架构设计|设计.{0,12}架构|系统设计|design.{0,20}architecture|system design", work, re.I)):
            return answer("single", "routine")
        return answer("design_only", "tradeoffs")
    if HEAVY.search(work) or re.search(r"只实现一个方案|只落地一版|implement only one", scope, re.I):
        return answer("design_only", "integration")
    if requested:
        return answer("variants", "requested")
    if facts and facts["complementary"] and topic == "experience":
        return answer("variants", "prior_contribution")
    if topic == "experience" and not EXPERIENCE.search(work) and not ui_text(work):
        return answer("single", "weak_signal")
    if facts and facts["cases"] >= 2 and not facts["complementary"]:
        return answer("design_only", "limited_history")
    if topic == "prototype" and not re.search(r"原型|小游戏|游戏\s*demo|玩法|可玩|prototype|gameplay", work, re.I):
        return answer("design_only", "product_scope")
    return answer("variants", "open_ended")


def assess(plan, *, report=None, knowledge=None):
    """Raw intake covers tentative work. A real allocation protects ownership and dependencies."""
    tasks = plan["tasks"]
    if any(t["id"] == "merge" and t["write"] == ["variants/merged"] for t in tasks):
        return []
    if report is not None:
        if report.get("blocked"):
            return []
        rows = {row["id"]: row for row in report["tasks"]}
        tasks = [t for t in tasks if t["state"] == "open" and not t.get("owner")
                 and rows[t["id"]]["decision"] in ("offer", "keep")
                 and set(rows[t["id"]]["reasons"]) <= {"no_match"}]
    else:
        tasks = [t for t in tasks if t["state"] != "waiting" and not t.get("depends_on")]
    advice = [evaluate(t, plan["goal"]) for t in tasks]
    if knowledge and any(a["topic"] and a["reason"] in ("weak_signal", "open_ended", "product_scope") for a in advice):
        prior = history(knowledge, plan["project"], plan["revision"])
        if prior:
            advice = [evaluate(t, plan["goal"], prior) for t in tasks]
    return advice


def describe(item, zh):
    reasons = {
        "requested": ("Explicit request", "用户要求多版"),
        "tradeoffs": ("Architecture trade-offs", "技术路线有取舍"),
        "integration": ("Costly integration", "多份实现的整合成本较高"),
        "prior_contribution": ("Past complementary contributions", "本项目同类任务曾组合多方贡献"),
        "limited_history": ("No complementary use in past cases", "同类历史暂无互补采用"),
        "product_scope": ("Whole product", "涉及完整产品"),
        "open_ended": ("Open design choices", "存在多种可行设计"),
    }
    if item["strategy"] == "single":
        return "沿用常规分工" if zh else "Keep the ordinary workflow"
    reason = reasons[item["reason"]][int(zh)]
    if item["strategy"] == "design_only":
        step = "先比较设计方案，选定后只实现一份" if zh else "Compare designs, then implement once"
    else:
        step = "独立出稿，按功能取舍并复验" if zh else "Compare independent variants and verify the merge"
    return reason + " · " + step
