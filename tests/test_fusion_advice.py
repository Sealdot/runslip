import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import fusion
from discovery import read_object
from fusion_advice import assess, history
from handoff import digest
from task_intake import decompose

ROOT = Path(__file__).resolve().parents[1]


class AdviceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.folder = self.root / "fusion"

    def cli(self, *args):
        p = subprocess.run([sys.executable, "-BS", ROOT / "runqueue.py", "--db", "unused/state.db", *args],
                           capture_output=True, encoding="utf-8", timeout=15, cwd=self.root)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertFalse((self.root / "unused").exists())
        return p.stdout

    def plan(self, brief):
        return decompose(brief, "atlas", "new", "example-cli", "reviewer")

    def test_plain_requests(self):
        for strategy, briefs in {
            "variants": ["帮我开发这个产品的首页", "为新品写营销文案", "设计新手引导", "制作游戏 Demo",
                         "开发游戏原型", "设计一个品牌 Logo", "设计核心交互", "改进界面布局", "设计首页信息架构", "不同 AI 各出一版",
                         "Create a landing page", "Write ad copy", "Design the UI", "Build a game prototype"],
            "design_only": ["做一个 App 的 MVP", "开发产品首版", "比较数据库架构的取舍", "做一个新产品",
                            "重构产品首页", "Design the system architecture", "Compare architecture trade-offs"],
            "single": ["按现有设计稿开发首页", "修复首页闪退", "实现首页搜索功能", "首页做个小改动",
                       "核对首版数据", "开发导出功能", "编译游戏原型", "审阅 UI 设计", "为首页写测试",
                       "开发首页，只做一版", "设计首页，禁止外发", "开发首页，不增加成本", "设计首页，不要同题多解", "不要同题多解，设计首页", "设计首页，只给我一个版本",
                       "Create a homepage using the approved mockup", "Fix the landing page", "Run tests",
                       "Design a homepage, only one version", "Review the UI"]
        }.items():
            for brief in briefs:
                with self.subTest(brief=brief):
                    advice = assess(self.plan(brief))
                    self.assertEqual(advice[0]["strategy"], strategy)
                    self.assertTrue(all(a["strategy"] == "single" for a in advice[1:]))

    def test_strict_mixed_task_intake(self):
        result = json.loads(self.cli("plan-draft", "设计首页。修复导出错误。发布。", "--auto"))
        self.assertEqual(result["mode"], "strict")
        self.assertTrue(result["preserve_existing_checks"])
        self.assertFalse(result["approved"])
        self.assertEqual(result["suggested_workflow"], "fusion")
        self.assertEqual([a["task"] for a in result["fusion_advice"] if a["strategy"] != "single"], ["task-1"])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_assignment_filters_cost_waits_owners_and_registered_work(self):
        plan = read_object(ROOT / "examples/assignment.json")
        t = plan["tasks"][1]
        t.update(work="Write marketing copy", action="draft", cost=5, benefit=6)

        def run(*args):
            (self.root / "plan.json").write_text(json.dumps(plan))
            return self.cli("assign", "plan.json", "--snapshot", ROOT / "examples/capabilities.json",
                            "--at", "2026-12-04T03:00:10Z", *args)

        report = json.loads(run())
        self.assertEqual([a["task"] for a in report["fusion_advice"]], ["legend"])
        self.assertIn("考虑同题多解", run("--format", "text", "--lang", "zh"))
        self.assertTrue(report["advisory_only"])
        self.assertEqual(report["tasks"][1]["decision"], "keep")
        report["tasks"][1].update(decision="wait", reasons=["registered"])
        self.assertEqual(assess(plan, report=report), [])
        for change in (dict(benefit=5), dict(owner="fixture-worker"), dict(state="owned"), dict(state="done"),
                       dict(depends_on=["export"]), dict(state="waiting"), dict(state="coupled")):
            with self.subTest(change=change):
                plan["tasks"][1] = dict(t, **change)
                self.assertEqual(json.loads(run())["fusion_advice"], [])

    def test_low_complementarity_limits_scope_and_conflicts_do_not_vote(self):
        shutil.copytree(ROOT / "examples/fusion", self.folder)
        records = read_object(self.folder / "choices.json")
        records["choices"][1]["decision"] = "skip"
        for revision in ("first", "second"):
            brief = dict(read_object(self.folder / "brief.json"), revision=revision, goal="Design the home page")
            _, basis, _ = fusion.brief_plan(brief, self.folder)
            case = fusion.record(brief, dict(records, kind="live", basis=basis), self.folder)
            path = self.folder / ("case-" + revision + ".json")
            path.write_text(json.dumps(dict(case, digest=digest(case))))
        opening = self.plan("设计首页")
        self.assertEqual(assess(opening, knowledge=self.root)[0]["reason"], "limited_history")
        case["observations"]["choices"][1]["decision"] = "use"
        (self.folder / "case-conflict.json").write_text(json.dumps(dict(case, digest=digest(case))))
        self.assertEqual(history(self.root, "atlas", "new"), {"experience": dict(cases=1, complementary=0)})
        self.assertEqual(assess(opening, knowledge=self.root)[0]["strategy"], "variants")

    def test_verified_project_history_only_and_no_recursion(self):
        shutil.copytree(ROOT / "examples/fusion", self.folder)
        brief = dict(read_object(self.folder / "brief.json"), goal="Design the home page")
        records = read_object(self.folder / "choices.json")
        plan, basis, _ = fusion.brief_plan(brief, self.folder)
        self.assertEqual(assess(plan), [])
        current = self.plan("改善用户体验")
        self.assertEqual(assess(current)[0]["strategy"], "single")

        def save(name, kind, **extra):
            obs = dict(records, kind=kind, **extra)
            case = fusion.record(brief, obs, self.folder)
            path = self.folder / ("case-" + name + ".json")
            path.write_text(json.dumps(dict(case, digest=digest(case))))

        save("demo", "demo")
        save("old", "retrospective")
        self.assertEqual(history(self.root, "atlas", "new"), {})
        save("live", "live", basis=basis)
        save("repeat", "live", basis=basis)
        self.assertEqual(history(self.root, "atlas", brief["revision"]), {})
        self.assertEqual(history(self.root, "other", "new"), {})
        item = assess(current, knowledge=self.root)[0]
        self.assertEqual(item["reason"], "prior_contribution")
        self.assertEqual(item["history"], dict(cases=1, complementary=1))
        self.assertEqual(assess(self.plan("修复首页闪退"), knowledge=self.root)[0]["strategy"], "single")
        (self.folder / "west.txt").write_text("a different file")
        self.assertEqual(history(self.root, "atlas", "new"), {})
        self.assertEqual(assess(current, knowledge=self.root)[0]["strategy"], "single")
