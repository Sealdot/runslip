"""Synthetic requirements only. No local discovery or worker activity."""
import unittest

import assignment
from runqueue import QueueError
from task_intake import decompose, dependency_gap


def intake(brief):
    plan = decompose(brief, "atlas", "r2", "lead", "editor")
    assignment.validate(plan)
    return plan


class IntakeTests(unittest.TestCase):
    def test_ui_brief_separates_static_review_and_preserves_final_signoff(self):
        main, review = intake("Implement the new UI in card.swift using ref.png.")["tasks"]
        self.assertEqual(main["write"], ["card.swift"])
        self.assertEqual((review["action"], review["read"], review["write"]), ("inspect", ["ref.png"], []))
        self.assertNotIn("owner", review)
        self.assertFalse(dependency_gap(review, [main, review]))
        main, review = intake("审阅并改善卡片页面的信息层级和决策反馈。")["tasks"]
        self.assertEqual([main["action"], review["action"]], ["implement", "inspect"])
        for brief in ("审阅这个页面的交互（信息展示）。", "Review the visual hierarchy of panel.png."):
            check, = intake(brief)["tasks"]
            self.assertEqual(check["action"], "inspect")
        check, = intake("请独立审阅并签收界面。")["tasks"]
        self.assertEqual(check["action"], "audit")

    def test_independent_ui_opinion_precedes_synthesis_and_does_not_claim_signoff(self):
        plan = intake("把交互设计交给专家独立审阅一轮，最后由主责汇总双方意见。")
        review, summary = plan["tasks"]
        self.assertEqual((review["action"], summary["action"]), ("inspect", "draft"))
        self.assertEqual(summary["depends_on"], [review["id"]])
        self.assertNotIn("owner", review)
        self.assertFalse(plan["workers"])
        self.assertEqual(intake("请独立审阅发布合规性。")["tasks"][0]["action"], "audit")

    def test_no_generic_review_or_order_bypass(self):
        for brief in ("更新接口交互协议。", "修改 api.py，不动界面交互。", "Fix ui.py.",
                      "Adjust the UI. Skip independent review.", "调整页面交互，不外发。"):
            self.assertEqual(len(intake(brief)["tasks"]), 1, brief)
        self.assertEqual(intake("等批准后再改善页面的信息层级。")["tasks"][-1]["state"], "waiting")
        tasks = intake("Implement the parser. Then change the UI using ref.png.")["tasks"]
        self.assertEqual(tasks[-1]["depends_on"], [tasks[0]["id"]])

    def test_inert_reproducible_plan_and_verbatim_limits(self):
        brief = "  先根据 spec.md 修改 src/reader.py 的阅读器；同时核对 legend.txt 和 source.txt。\n" \
                "等阅读器实现完成后，再运行 tests/reopen.py。验收：断网重开仍可读。不要外发。"
        plan = intake(brief)
        self.assertEqual(plan, intake(brief))
        self.assertEqual(plan["goal"], brief)
        self.assertEqual(plan["workers"], {})
        self.assertEqual((plan["lead"], plan["reviewer"]), ("lead", "editor"))
        main, legend, check = plan["tasks"]
        self.assertEqual([t["action"] for t in plan["tasks"]], ["implement", "inspect", "test"])
        self.assertEqual(main["write"], ["src/reader.py"])
        self.assertEqual(main["read"], ["spec.md", "src/reader.py"])
        self.assertEqual(legend["read"], ["legend.txt", "source.txt"])
        self.assertEqual(legend["depends_on"], [])
        self.assertEqual(check["depends_on"], [main["id"]])
        self.assertEqual(check["read"], ["tests/reopen.py"])
        self.assertEqual(check["accept"], ["验收：断网重开仍可读。", "不要外发。"])
        for task in plan["tasks"]:
            self.assertIn(task["work"], brief)
            self.assertIn("不要外发。", task["accept"])
            self.assertEqual(task["resources"], [])
            self.assertNotIn("owner", task)
            self.assertFalse(dependency_gap(task, plan["tasks"]))

    def test_after_number_or_subject_not_nearest(self):
        for when in ("After task 1, compare a.txt with b.txt.",
                     "Compare a.txt with b.txt after the reader is implemented.",
                     "After the reader implementation, compare a.txt with b.txt."):
            with self.subTest(when=when):
                tasks = intake("1. Implement reader.py. 2. Draft notes.md from data.csv. 3. " + when)["tasks"]
                first, second, last = tasks
                self.assertEqual(second["action"], "draft")
                self.assertEqual(second["read"], ["data.csv"])
                self.assertEqual(second["write"], ["notes.md"])
                self.assertEqual(last["action"], "inspect")
                self.assertEqual(last["depends_on"], [first["id"]])
                self.assertTrue(dependency_gap(dict(last, depends_on=[second["id"]]), tasks))

    def test_explicit_order_and_parallel_join(self):
        for brief in ("先修复接口，同时核对文档，然后再运行测试。", "修复接口；并行核对文档；等两项完成后再测试。",
                      "Fix the reader. Meanwhile check the notes. Then run tests.",
                      "1) Fix the reader. 2) Check the notes. 3) Run tests after task 1 and task 2.",
                      "一、修复接口\n二、核对文档\n三、等第一项和第二项完成后，再跑测试。"):
            with self.subTest(brief=brief):
                tasks = intake(brief)["tasks"]
                first, second, last = tasks
                self.assertFalse(second["depends_on"])
                self.assertEqual(last["depends_on"], [first["id"], second["id"]])
                self.assertTrue(dependency_gap(dict(last, depends_on=[second["id"]]), tasks))
                self.assertFalse(dependency_gap(last, tasks))

    def test_two_step_instructions(self):
        for brief in ("先实现阅读器再跑测试。", "先实现阅读器，然后再跑测试。", "实现阅读器后再跑测试。",
                      "按顺序完成：\n1. 实现阅读器\n2. 跑测试", "Implement the reader and then run tests."):
            with self.subTest(brief=brief):
                first, second = intake(brief)["tasks"]
                self.assertEqual(first["action"], "implement")
                self.assertEqual(second["action"], "test")
                self.assertEqual(second["depends_on"], [first["id"]])

    def test_wrong_missing_and_ambiguous_edges(self):
        first = dict(id="reader", work="实现阅读器", action="implement")
        second = dict(id="doc", work="检查说明", action="inspect")
        last = dict(id="legend", work="等阅读器实现完成后，再对照图例和源文件。")
        tasks = [first, second, last]
        self.assertTrue(dependency_gap(last, tasks))
        self.assertTrue(dependency_gap(dict(last, depends_on=["doc"]), tasks))
        self.assertFalse(dependency_gap(dict(last, depends_on=["reader"]), tasks))
        self.assertTrue(dependency_gap(dict(last, depends_on=["doc"]), [dict(second, work="检查阅读器"), last]))
        self.assertTrue(dependency_gap(dict(last, depends_on=["reader"]), [second, last, first]))
        for condition in ("待其完成后，再核对图例。", "等批准后再核对图例。", "After it is done, check labels.",
                          "Check labels after step 7.", "Once the editor approves, check labels."):
            with self.subTest(condition=condition):
                task = dict(last, work=condition, depends_on=["reader", "doc"])
                self.assertTrue(dependency_gap(task, tasks))
                self.assertEqual(intake(condition)["tasks"][0]["state"], "waiting")
        repeated = "实现阅读器原型。实现阅读器完整版。等阅读器实现完成后，再对照图例。"
        self.assertEqual(intake(repeated)["tasks"][-1]["state"], "waiting")

    def test_negation_does_not_create_work_or_a_prerequisite(self):
        for brief in ("不用等阅读器完成后，再核对图例。", "核对图例，不依赖阅读器。", "不改文件，只核对图例。",
                      "Check labels without waiting for approval.", "Do not wait for approval, inspect labels.",
                      "Inspect labels. Do not run tests or edit src/app.py."):
            with self.subTest(brief=brief):
                task, = intake(brief)["tasks"]
                self.assertEqual((task["action"], task["state"]), ("inspect", "open"))
                self.assertEqual(task["write"], [])
                self.assertEqual(task["depends_on"], [])
                self.assertFalse(dependency_gap(task, [task]))

    def test_scope_is_explicit_and_normalized(self):
        task, = intake("Inspect /private/a.txt ../b.txt C:\\tmp\\c.txt https://example.org/d.txt "
                       "a/../e.txt *.md `docs/notes.md` and docs/notes.md.")["tasks"]
        self.assertEqual(task["read"], ["docs/notes.md"])
        self.assertFalse(task["write"])
        task, = intake("独立审阅最终稿。")["tasks"]
        self.assertEqual(task["action"], "audit")
        self.assertEqual(task["read"], [])
        self.assertIn("建议验收", task["accept"][0])
        self.assertEqual(intake("某个事项。")["tasks"][0]["state"], "coupled")

    def test_limits_and_sources_do_not_expand_write_scope(self):
        for brief in ("请不要运行脚本，先修改 reader.py 但不要修改 schema.sql。",
                      "Modify reader.py, but do not edit schema.sql. Please do not run tests.",
                      "Modify reader.py without changing schema.sql."):
            with self.subTest(brief=brief):
                task, = intake(brief)["tasks"]
                self.assertEqual(task["write"], ["reader.py"])
                self.assertIn("schema.sql", "".join(task["accept"]))
        draft, = intake("Draft brief.md from data.csv and notes.md.")["tasks"]
        self.assertEqual(draft["read"], ["data.csv", "notes.md"])
        self.assertEqual(draft["write"], ["brief.md"])

    def test_non_conditions_and_oversized_number(self):
        for work in ("等待时间指标核对。", "核对 3.14 版的等级、等待时间、对等请求和期待结果。",
                     "核对图例等资料。", "检查" + "对等等级等待时间" * 1000):
            task, = intake(work)["tasks"]
            self.assertEqual(task["state"], "open")
            self.assertFalse(dependency_gap(task, [task]))
        huge = "等第" + "9" * 5000 + "项完成后，再核对记录。"
        task, = intake(huge)["tasks"]
        self.assertTrue(dependency_gap(task, [task]))
        self.assertEqual(task["state"], "waiting")

    def test_non_work_rejected(self):
        for invalid in ("", " ", None, "不要改文件。", "Acceptance: clear."):
            with self.subTest(invalid=invalid), self.assertRaises(QueueError):
                intake(invalid)


if __name__ == "__main__":
    unittest.main()
