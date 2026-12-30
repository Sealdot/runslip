"""Only synthetic inventories, work scopes and relay records."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import assignment
from capabilities import discover, read_json, utc

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
AT = "2026-12-04T03:00:10Z"
NOW = utc(AT)


class AssignmentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = self.root / "ledger.sqlite"
        self.plan = read_json(EXAMPLES / "assignment.json")
        self.snap = read_json(EXAMPLES / "capabilities.json")
        self.main, self.job, self.test = self.plan["tasks"]
        self.workers = self.plan["workers"]
        self.worker = self.workers["fixture-worker"]
        self.other = self.workers["example-api"]

    def rows(self, relay=None):
        return assignment.assess(self.plan, self.snap, NOW, relay)["tasks"]

    def test_cost_before_offer_does_not_override_required_review(self):
        self.job.update(benefit=1, cost=1)
        self.assertEqual(self.rows()[1]["reasons"], ["handoff_cost"])
        self.job.update(benefit=2)
        self.assertEqual(self.rows()[1]["decision"], "offer")
        self.job.update(action="audit", benefit=0)
        self.assertNotIn("handoff_cost", self.rows()[1]["reasons"])
        self.job.pop("cost")
        with self.assertRaises(ValueError):
            assignment.validate(self.plan)

    def test_lead_walkthrough_is_not_an_independent_review(self):
        self.main.update(action="inspect", work="采集画面并核对失败和恢复路径", write=[],
                         resources=["device"], owner=self.plan["lead"])
        self.plan.update(goal="复核各功能的操作顺序、动作含义和返回路径，交付只读审阅。",
                         tasks=[self.main], workers={})
        main, gap = self.rows()
        self.assertEqual((main["decision"], gap["reasons"]), ("keep", ["review_inputs"]))
        review = gap["proposed_task"]
        self.assertEqual(review["skills"], ["ui-review"])
        self.assertFalse(review["resources"] or review["read"])
        self.main.update(work="审阅各功能的交互体验")
        self.assertEqual(len(self.rows()), 2)
        self.plan["tasks"].append(review)
        self.assertEqual(len(self.rows()), 2)
        self.plan["tasks"].pop()
        self.main["owner"] = "fixture-worker"
        self.assertEqual(len(self.rows()), 1)
        self.main["owner"] = self.plan["lead"]
        for goal in ("只查交互审阅状态", "复盘上次交互设计审阅", "仅由主责自审界面交互",
                     "交互体验审阅，不要交给其他 AI", "已领子单，审阅交互设计"):
            self.plan["goal"] = goal
            self.assertEqual(len(self.rows()), 1, goal)

    def test_stale_knowledge_allows_only_a_checked_review_draft(self):
        import context_store
        knowledge = self.root / "knowledge"
        self.plan["version"] = 2
        context_store.save(self.plan, context_store.seed(self.plan, knowledge), knowledge)
        original = context_store.latest(knowledge)
        self.main.update(action="inspect", work="检查交互体验", owner=self.plan["lead"], write=[])
        self.plan.update(revision="r4", goal="审阅交互设计", tasks=[self.main], workers={})
        source, draft = self.root / "plan.json", self.root / "review.json"
        source.write_text(json.dumps(self.plan))
        args = [sys.executable, "-BS", ROOT / "runqueue.py", "--db", self.db, "assign", source,
                "--knowledge", knowledge, "--relay"]
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TABLE jobs(id PRIMARY KEY, phase)")
            def invoke(*extra):
                return subprocess.run([*args, *extra], capture_output=True, text=True)
            blocked = invoke()
            self.assertEqual(blocked.returncode, 2)
            self.assertIn("--review-plan", blocked.stderr)
            result = invoke("--review-plan", draft)
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertIn("context-init", report["next"])
            self.assertFalse(any(t["selected"] for t in report["tasks"]))
            self.assertEqual(read_json(draft)["tasks"][-1]["id"], "ui-review")
            self.assertEqual(context_store.latest(knowledge), original)
            self.assertEqual(read_json(source), self.plan)
            self.assertNotEqual(invoke("--relay-card", "export", "--check-root", self.root).returncode, 0)
            db.execute("INSERT INTO jobs VALUES(?, 'review')", (assignment.job_id(self.plan, "ui-review"),))
            db.commit()
            other = self.root / "other.json"
            self.assertNotEqual(invoke("--review-plan", other).returncode, 0)
            self.assertFalse(other.exists())
            self.plan["project"] = "another"
            source.write_text(json.dumps(self.plan))
            self.assertNotEqual(invoke("--review-plan", other).returncode, 0)
            self.assertFalse(other.exists())

    def test_recovered_inspection_needs_fresh_grant_before_selection(self):
        import context_store
        archive = self.root / "knowledge"
        self.main.update(action="inspect", work="Review the UI", owner=self.plan["lead"], write=[])
        self.plan.update(version=2, tasks=[self.main], workers={})
        context_store.save(self.plan, context_store.seed(self.plan, archive), archive)
        self.plan["revision"] = "next"
        def assess(**options):
            return assignment.assess(self.plan, self.snap, NOW, knowledge=archive, check_root=self.root, **options)
        proposal = assess(draft_review=True)["tasks"][-1]["proposed_task"]
        (self.root / "card.png").write_bytes(b"fixture")
        proposal.update(read=["card.png"], files={"card.png": hashlib.sha256(b"fixture").hexdigest()})
        self.plan["tasks"].append(proposal)
        self.plan["workers"]["fixture-worker"] = self.worker
        self.worker.update(allow={"ui-review": "current offline screens"})
        self.worker["proof"].update({"ui-review": "prior report", "image-read": "prior image"})
        with self.assertRaisesRegex(ValueError, "another plan"):
            assess()
        context_store.save(self.plan, context_store.seed(self.plan, archive), archive)
        self.assertEqual(assess()["tasks"][-1]["decision"], "wait")
        draft = context_store.seed(self.plan, archive)
        draft["tasks"]["ui-review"]["destinations"]["fixture-worker"] = dict(
            account="acct-fixture", scope="fixture", allow=["goal"], budget=8192, reserve=500)
        context_store.save(self.plan, draft, archive)
        main, review = assess()["tasks"]
        self.assertEqual((main["decision"], review["selected"]), ("keep", "fixture-worker"))

    def test_ui_gap_found_before_owned_shortcut_and_replay_does_not_dispatch(self):
        self.plan.update(goal="审阅卡片交互及信息层级", tasks=[self.main], workers={})
        source = self.root / "original.json"
        source.write_text(json.dumps(self.plan))
        original = source.read_bytes()
        main, gap = self.rows()
        self.assertEqual([main["decision"], gap["decision"]], ["keep", "wait"])
        self.assertEqual(gap["reasons"], ["review_inputs"])
        self.assertEqual(gap["excluded"]["devin-cli"], ["not_local"])
        proposal = gap["proposed_task"]
        self.assertFalse(proposal["read"] or proposal["write"] or proposal["resources"])
        self.assertNotIn("owner", proposal)
        self.assertEqual(self.plan, read_json(source))
        draft = self.root / "draft.json"
        args = [sys.executable, "-BS", ROOT / "runqueue.py", "assign", source, "--review-plan", draft,
                "--snapshot", EXAMPLES / "capabilities.json", "--at", AT, "--format", "text", "--lang", "zh"]
        result = subprocess.run(args, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("独立审阅", result.stdout)
        self.assertEqual(read_json(draft), dict(self.plan, tasks=[self.main, proposal]))
        self.assertEqual(source.read_bytes(), original)
        self.assertNotEqual(subprocess.run(args, capture_output=True).returncode, 0)
        self.main["state"] = "done"
        self.assertEqual(len(self.rows()), 1)

    def test_ui_review_uses_evidence_not_brand_and_never_inherits_rights(self):
        self.plan.update(goal="Improve UI hierarchy", tasks=[self.main], workers={})
        gap = self.rows()[-1]["proposed_task"]
        gap.update(read=["card.png"], files={"card.png": "a"*64})
        self.plan["tasks"].append(gap)
        self.plan["workers"] = {"devin-cli": self.worker, "another-cli": self.other}
        tools = self.root / "tools.json"
        tools.write_text(json.dumps({"another-cli": "another"}))
        with patch("capabilities.shutil.which", return_value="/fake"):
            self.snap = discover(NOW, local=True, tools=tools)
        self.plan["lead"] = self.main["owner"] = "codex-cli"
        for worker in self.workers.values():
            worker["allow"] = {"ui-review": "approved screen only"}
            worker["proof"].update({"ui-review": "UX receipt", "image-read": "PNG receipt"})
        self.worker["proof"]["visual-hierarchy"] = "similar"
        main, review = self.rows()
        self.assertEqual((main["decision"], review["selected"]), ("keep", "devin-cli"))
        self.worker["blocked"]["image-read"] = "recent failure"
        self.assertEqual(self.rows()[-1]["selected"], "another-cli")
        self.other["allow"].clear()
        self.assertEqual(self.rows()[-1]["decision"], "wait")
        self.assertIn("unauthorized", self.rows()[-1]["excluded"]["another-cli"])
        self.worker["blocked"].clear()
        self.main["owner"] = "devin-cli"
        self.assertIn("self_review", self.rows()[-1]["excluded"]["devin-cli"])
        self.main["owner"] = "codex-cli"
        gap["resources"] = ["device"]
        self.assertIn("review_scope", self.rows()[-1]["reasons"])
        gap.update(resources=[], state="done")
        self.assertEqual([r["decision"] for r in self.rows()], ["keep", "stop"])

    def test_ui_review_reuses_existing_job_even_when_missing_from_plan(self):
        self.plan.update(goal="优化页面信息层级", tasks=[self.main], workers={})
        key = assignment.job_id(self.plan, "ui-review")
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TABLE jobs(id PRIMARY KEY, phase)")
            db.execute("INSERT INTO jobs VALUES(?, 'review')", (key,))
            db.commit()
        main, review = self.rows(self.db)
        self.assertEqual((main["decision"], review["relay"]["id"]), ("keep", key))
        self.assertIsNone(review["selected"])
        self.assertNotIn("proposed_task", review)

    def test_multiple_sessions_cannot_review_the_same_workers_implementation(self):
        self.main.update(state="open", accept=["A working screen"], work="Implement the UI")
        self.main.pop("owner", None)
        self.worker["allow"].clear()
        self.plan.update(lead="codex-cli", tasks=[self.main], workers={"devin-cli":self.worker})
        with patch("capabilities.shutil.which", return_value="/fake"):
            self.snap = discover(NOW)
        gap = self.rows()[-1]["proposed_task"]
        gap.update(read=["panel.png"], files={"panel.png":"b"*64})
        self.plan["tasks"].append(gap)
        self.worker["allow"] = {"export":"allowed", "ui-review":"allowed"}
        self.worker["proof"].update({"ui-review":"review", "image-read":"read", "implement":"app", "write":"app"})
        model = dict(version="demo", proof="fixture", modes=["fresh"], tasks=["export","ui-review"])
        policy = dict(version=1, project=self.plan["project"], revision=self.plan["revision"],
                      goal=self.plan["goal"], tasks={}, workers={"devin-cli":dict(slots=2, models={"demo":model})})
        main, check = assignment.assess(self.plan, self.snap, NOW, adaptive=policy)["tasks"]
        self.assertEqual((main["selected"], check["decision"]), ("devin-cli", "wait"))
        self.assertIsNone(check["selected"])

    def cli(self, *args, ok=True):
        p = subprocess.run([sys.executable, "-BS", ROOT / "runqueue.py", "--db", self.db,
                            "assign", EXAMPLES / "assignment.json", *args], cwd=self.root,
                           timeout=12, encoding="utf8", capture_output=True)
        self.assertEqual(p.returncode, 0 if ok else 2, p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout

    def test_bundled_cli_absent_from_path_never_runs(self):
        binary = self.root / "fake executable"
        binary.write_text("#!/bin/sh\nexit 1\n")
        with patch("capabilities.shutil.which", return_value=None), \
             patch("capabilities.BUNDLED_CLI", {"devin-cli": str(binary)}), \
             patch("subprocess.Popen", side_effect=AssertionError("must not run")):
            def installed(local):
                doc = discover(NOW, local=local)
                self.assertNotIn(str(binary), json.dumps(doc))
                return [e["endpoint_id"] for e in doc["endpoints"] if e["facts"]["installed"]["value"]]
            if os.name == "posix":
                self.assertEqual(installed(True), [])
            binary.chmod(0o700)
            self.assertEqual(installed(False), [])
            self.assertEqual(installed(True), ["devin-cli"])

    def test_active_work_stays_and_earned_skill_beats_name_order(self):
        rows = self.rows()
        self.assertEqual([r["decision"] for r in rows], ["keep", "offer", "wait"])
        self.assertEqual(rows[1]["selected"], "fixture-worker")
        self.assertEqual(rows[1]["eligible"][0]["preferred"], ["legends"])
        self.assertEqual(set(rows[2]["reasons"]), {"dependency", "overlap:export"})
        self.worker["blocked"]["legends"] = "recent denial"
        self.other["proof"]["legends"] = "sample-12"
        self.assertEqual(self.rows()[1]["selected"], "example-api")
        self.job["skills"] = ["translation"]
        self.assertEqual(self.rows()[1]["decision"], "keep")

    def test_presence_alone_single_tool_or_missing_lead_cannot_split(self):
        self.workers.clear()
        self.assertIn("unverified", self.rows()[1]["excluded"]["fixture-worker"])
        self.snap["endpoints"] = self.snap["endpoints"][3:4]
        self.assertEqual(self.rows()[1]["decision"], "keep")
        self.plan["lead"] = "elsewhere"
        self.assertEqual(self.rows()[1]["reasons"], ["lead_unverified"])

    def test_permission_expiry_denied_action_and_ownership(self):
        self.other["allow"].clear()
        for field, value in [("ready", False), ("expires_at", AT), ("allow", {}), ("proof", {}),
                             ("blocked", {"read":"recent decline"})]:
            with self.subTest(field=field), patch.dict(self.worker, {field:value}):
                self.assertIsNone(self.rows()[1]["selected"])
        facts = self.snap["endpoints"][0]["facts"]
        for k, v in [("signed_in", False), ("headless", False), ("actions", ["audit"]),
                     ("run_owner", "busy"), ("resource_owner", "unknown"),
                     ("quota", dict(facts["quota"]["value"], remaining=0))]:
            with self.subTest(field=k), patch.dict(facts[k], value=v):
                self.assertIn("inventory:" + k, self.rows()[1]["excluded"]["fixture-worker"])

    def test_read_is_not_a_write_or_test_receipt(self):
        self.other["ready"] = False
        self.job.update(action="implement", write=["legend"])
        self.worker["proof"].update(implement="work-2", write="old")
        self.worker["blocked"]["write"] = "new"
        self.assertIn("blocked:write", self.rows()[1]["excluded"]["fixture-worker"])
        self.job.update(action="test", write=[])
        self.worker["proof"].update(test="test-2")
        self.assertIn("blocked:run", self.rows()[1]["excluded"]["fixture-worker"])
        self.job.update(action="inspect")
        self.assertEqual(self.rows()[1]["selected"], "fixture-worker")

    def test_dependencies_collisions_and_dedicated_review(self):
        self.job["read"] = ["READER/view.md"]
        self.assertEqual(self.rows()[1]["reasons"], ["overlap:export"])
        self.job.update(read=["reader-two/view.md"], resources=["display"])
        self.main["resources"] = ["display"]
        self.assertEqual(self.rows()[1]["decision"], "wait")
        self.main["state"] = "done"
        self.plan["reviewer"] = "fixture-worker"
        self.assertIn("reviewer_boundary", self.rows()[1]["excluded"]["fixture-worker"])
        self.job.update(action="audit")
        self.worker["proof"].update(audit="review-2")
        self.assertEqual(self.rows()[1]["decision"], "wait")
        self.snap["endpoints"][0]["facts"]["actions"]["value"] = ["audit"]
        self.assertEqual(self.rows()[1]["selected"], "fixture-worker")
        self.plan["reviewer"] = self.plan["lead"]
        self.assertIsNone(self.rows()[1]["selected"])

    def test_one_assignment_per_worker_and_no_concurrent_file_conflicts(self):
        self.test.update(action="inspect", depends_on=[], read=["reference"])
        for worker in self.workers.values():
            worker["allow"]["reopen"] = "permitted"
        self.assertEqual(self.rows()[2]["selected"], "example-api")
        self.assertIn("already_selected", self.rows()[2]["excluded"]["fixture-worker"])
        self.test["write"] = ["sample"]
        self.assertEqual(self.rows()[2]["reasons"], ["overlap:legend"])
        self.test.update(write=[], depends_on=["legend"])
        self.assertEqual(self.rows()[2]["reasons"], ["dependency"])

    def test_non_splittable_and_malformed_scope(self):
        for state, decision in (("done", "stop"), ("coupled", "keep"), ("waiting", "wait"), ("owned", "keep")):
            self.job["state"] = state
            self.assertEqual(self.rows()[1]["decision"], decision)
        self.job.update(state="open", accept=[])
        self.assertEqual(self.rows()[1]["decision"], "wait")
        for change in (dict(id="export"), dict(read=["../outside"]), dict(depends_on=["reopen"]),
                       dict(action=[]), dict(accept=[1]), dict(files={"not-in-scope":"hash"})):
            with patch.dict(self.job, change), self.assertRaises(ValueError):
                self.rows()

    def test_relay_duplicate_does_not_create_or_reoffer(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.rows(self.db)
        self.assertFalse(self.db.exists())
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TABLE jobs(id PRIMARY KEY, phase)")
            key = assignment.job_id(self.plan, self.job["id"])
            for phase in ("running", "review", "attention", "closed", "cancelled"):
                db.execute("INSERT OR REPLACE INTO jobs VALUES(?, ?)", (key, phase))
                db.commit()
                before = self.db.read_bytes()
                row = self.rows(self.db)[1]
                self.assertIsNone(row["selected"])
                self.assertEqual(row["relay"]["phase"], phase)
                self.assertEqual(self.db.read_bytes(), before)
            self.plan["revision"] = "new"
            self.assertNotEqual(assignment.job_id(self.plan, self.job["id"]), key)

    def test_devin_card_uses_scoped_knowledge_and_stays_disabled(self):
        import context_store
        import context_sync
        archive = self.root / "knowledge"
        frozen = self.root / "review"
        frozen.mkdir()
        (frozen / "sample").write_bytes(b"map")
        self.plan.update(lead="codex-cli", version=2, workers={"devin-cli":self.worker})
        self.job.update(read=["sample"], files={"sample":hashlib.sha256(b"map").hexdigest()})
        draft = context_store.seed(self.plan, archive)
        draft["tasks"]["legend"]["destinations"]["devin-cli"] = dict(
            account="local", scope="private authorization", allow=["goal"], budget=4096, reserve=500)
        context_store.save(self.plan, draft, archive)
        with patch("capabilities.shutil.which", return_value="/fake"):
            report = assignment.assess(self.plan, discover(NOW), NOW, knowledge=archive, check_root=frozen)
        card = assignment.relay_card(self.plan, report, "legend", frozen, knowledge=archive)
        self.assertEqual(card["goal"], context_sync.build(self.plan, "legend", "devin-cli", archive, frozen)["body"])
        self.assertIn(self.plan["goal"], card["goal"])
        self.assertNotIn("private authorization", str(card))
        self.assertFalse(card["checkpoint"]["safe_to_resume"])

    def test_bound_inspection_card_is_inert_and_scope_limited(self):
        self.plan["lead"] = "codex-cli"
        self.plan["workers"] = {"devin-cli": self.worker}
        self.job["why"] = "PRIVATE"
        work = self.root / "review"
        work.mkdir()
        source = work / "data"
        source.write_bytes(b"sample")
        self.job.update(read=["data"], files={"data": hashlib.sha256(b"sample").hexdigest()})
        with patch("capabilities.shutil.which", return_value="/fake"):
            snap = discover(NOW)
        preview = assignment.assess(self.plan, snap, NOW)
        def make():
            return assignment.relay_card(self.plan, preview, "legend", work)
        card = make()
        self.assertEqual(card, make())
        self.assertNotIn("PRIVATE", str(card))
        self.assertNotIn("review_thread", card)
        self.assertFalse(card["checkpoint"]["safe_to_resume"])
        self.assertTrue(card["checkpoint"]["fixed_candidate"])
        source.write_bytes(b"different")
        with self.assertRaises(ValueError):
            make()
        if os.name=="posix":
            outside = self.root / "outside"
            outside.write_bytes(b"sample")
            source.unlink()
            source.symlink_to(outside)
            with self.assertRaises(ValueError):
                make()

    def test_fixed_clock_is_replay_only_no_empty_ledger_or_dispatch(self):
        args = ["--snapshot", EXAMPLES / "capabilities.json", "--at", AT]
        body = json.loads(self.cli(*args))
        self.assertTrue(body["advisory_only"] and body["replay"])
        for lang, token in [("zh", "前置工作未完成"), ("en", "dependency")]:
            self.assertIn(token, self.cli(*args, "--format", "text", "--lang", lang))
        self.cli("--at", AT, ok=False)
        self.cli(*args, "--relay", ok=False)
        self.cli(*args, "--relay-card", "legend", "--check-root", self.root, ok=False)
        self.assertFalse(self.db.exists())

    def test_source_drift_blocks_an_unchanged_review_copy_even_after_selection(self):
        live = self.root / "live"
        live.mkdir()
        original = live / "legend"
        original.write_bytes(b"v1")
        self.plan["lead"] = "codex-cli"
        self.plan["workers"] = {"devin-cli": self.worker}
        sha = hashlib.sha256(b"v1").hexdigest()
        (self.root / "sample").write_bytes(b"v1")
        self.job.update(read=["sample"], files={"sample": sha}, originals={"legend": sha})
        with patch("capabilities.shutil.which", return_value="/fake"):
            snap = discover(NOW)
        self.assertIn("source_unchecked", assignment.assess(self.plan, snap, NOW)["tasks"][1]["reasons"])
        preview = assignment.assess(self.plan, snap, NOW, source_root=live)
        self.assertEqual(preview["tasks"][1]["selected"], "devin-cli")
        original.write_bytes(b"v2")
        with self.assertRaisesRegex(ValueError, "Source changed"):
            assignment.relay_card(self.plan, preview, "legend", self.root, live)
        row = assignment.assess(self.plan, snap, NOW, source_root=live)["tasks"][1]
        self.assertEqual(row["decision"], "wait")
        self.assertIn("source_changed", row["reasons"])


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.plan = read_json(EXAMPLES / "writing.json")
        self.snapshot = read_json(EXAMPLES / "writing-inventory.json")
        self.devin = self.plan["workers"]["devin-cli"]
        self.doubao = self.plan["workers"]["doubao-cli"]
        self.agenda, self.brief, self.totals, self.audit = self.plan["tasks"]

    def rows(self):
        return assignment.assess(self.plan, self.snapshot, NOW)["tasks"]

    def test_keep_a_specialist_for_the_only_job_that_needs_it(self):
        self.assertEqual([r["selected"] for r in self.rows()], [None, "doubao-cli", "devin-cli", None])
        self.assertEqual(self.rows()[-1]["decision"], "wait")
        self.doubao["blocked"]["draft"] = "failure"
        self.assertEqual([r["selected"] for r in self.rows()], [None, "devin-cli", None, None])
        self.assertEqual(self.rows()[1]["eligible"][0]["evidence"]["draft"], "demo-2")
        self.brief["owner"] = "doubao-cli"
        self.assertIsNone(self.rows()[1]["selected"])
        self.assertEqual(self.rows()[2]["selected"], "devin-cli")

    def test_no_displacement_of_owner_reviewer_or_live_job(self):
        self.brief["owner"] = "devin-cli"
        self.assertEqual(self.rows()[1]["selected"], "devin-cli")
        self.assertIsNone(self.rows()[2]["selected"])
        self.brief.update(state="owned")
        self.assertIn("busy", self.rows()[2]["excluded"]["devin-cli"])
        self.brief.update(owner="doubao-cli", state="open")
        self.plan["reviewer"] = "doubao-cli"
        self.assertEqual(self.rows()[1]["decision"], "keep")
        self.brief.update(owner=[])
        with self.assertRaises(ValueError):
            self.rows()

    def test_priority_and_weight_across_multiple_reassignments(self):
        def row(weights):
            return dict(eligible=[dict(worker=k, preferred=list(range(n))) for k,n in weights.items()])
        a,b,c,d = (row(x) for x in ({"x":2,"y":1},{"y":3,"z":2},{"x":6,"z":1},{"x":20}))
        taken = {}
        for task in (a,b,c):
            self.assertTrue(assignment.offer(task,taken))
        self.assertFalse(assignment.offer(d,taken))
        self.assertEqual([t["selected"] for t in (a,b,c)], ["y","z","x"])
