"""Offline context handoffs. Only synthetic projects, inventories, evidence and receiving sessions."""

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import assignment
import context_feedback
import context_store
import context_sync
from capabilities import discover, read_json, stamp, utc

ROOT = Path(__file__).resolve().parents[1]
NOW = utc("2026-12-04T03:00:10Z")


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ContextTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name).resolve()
        self.root = self.directory / "private"
        self.sources = self.root / "sources"
        self.sources.mkdir(parents=True)
        self.frozen = self.directory / "inputs"
        self.frozen.mkdir()
        self.inventory = read_json(ROOT / "examples/capabilities.json")
        self.plan = read_json(ROOT / "examples/assignment.json")
        self.plan["version"] = 2
        self.plan["tasks"].pop()
        self.upstream, self.task = self.plan["tasks"]
        self.upstream.update(state="done")
        self.task.update(depends_on=["export"], read=["input.txt"], why="PRIVATE-REASON",
                         files={"input.txt":hashlib.sha256(b"claim").hexdigest()})
        (self.frozen / "input.txt").write_bytes(b"claim")
        self.worker = "fixture-worker"
        self.planfile = self.directory / "plan.json"
        write(self.planfile, self.plan)
        self.draft = context_store.seed(self.plan, self.root)
        self.spec = self.draft["tasks"]["legend"]
        self.auth = dict(account="acct-fixture", scope="approved in this project", allow=["goal", "rule", "old", "result"],
                         budget=6000, reserve=200)
        self.spec["destinations"][self.worker] = self.auth
        self.spec.update(needs=["old"], optional=["personal"], dependencies={"export":"result"})
        self.items = self.draft["items"]
        self.items.update(
            rule=dict(kind="rule", source="source-1", body="No network", state="active"),
            old=dict(kind="decision", source="source-2", body="Avoid live maps", state="active"),
            personal=dict(kind="background", source="private note", body="PRIVATE", state="active"),
            result=dict(kind="result", source="private-id", task="export", file="receipt.json",
                        body="Export OK", state="active"))
        self.result = dict(project="atlas", revision="export-r3", task="export", candidate="M17", receipt="R17",
                           summary="Export OK", limitations="Reopening unverified")
        write(self.sources / "receipt.json", self.result)
        self.args = SimpleNamespace(knowledge=self.root, preview=self.directory / "out", receipt=self.directory / "stage")
        self.copy = self.directory / "readback"

    def save(self):
        saved = context_store.save(self.plan, self.draft, self.root)
        self.draft["parent"] = saved["knowledge_digest"]
        return saved

    def build(self, **args):
        return context_sync.build(self.plan, "legend", self.worker, self.root, self.frozen, **args)

    def assess(self, snap=None):
        return assignment.assess(self.plan, snap or self.inventory, NOW, knowledge=self.root,
                                 check_root=self.frozen)["tasks"][-1]

    def test_cli_initial_project_and_no_preview_side_effect(self):
        def cli(*args, code=0):
            result = subprocess.run([sys.executable, "-BS", ROOT / "runqueue.py", *args, "--knowledge", self.root],
                                    cwd=self.directory, text=True, capture_output=True, timeout=10)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            return result.stderr if code else json.loads(result.stdout)
        out = self.directory / "init.json"
        cli("context-init", self.planfile, "--new-project", "--out", out)
        self.assertEqual(read_json(out)["history"], "new")
        self.assertFalse((self.root / "knowledge.sqlite3").exists())
        self.assertIn("Missing", cli("context-preview", self.planfile, "legend", "--worker", self.worker, code=2))
        spec = self.directory / "approved.json"
        write(spec, self.draft)
        self.assertEqual(cli("context-save", self.planfile, spec)["edition"], 1)
        self.assertIn("Concurrent", cli("context-save", self.planfile, spec, code=2))
        db = self.root / "knowledge.sqlite3"
        before = db.read_bytes()
        result = cli("context-preview", self.planfile, "legend", "--worker", self.worker, "--check-root", self.frozen)
        self.assertEqual(result["mode"], "full")
        self.assertEqual(cli("context-status")["packets"], {})
        self.assertEqual(before, db.read_bytes())

    def test_brief_preview_preserves_private_packet_and_checks(self):
        self.save()
        full = self.build()
        saved = self.directory / "full.json"
        cmd = [sys.executable, "-BS", ROOT / "runqueue.py", "context-preview", self.planfile, "legend",
               "--knowledge", self.root, "--worker", self.worker, "--check-root", self.frozen, "--brief"]
        def run(*args, code=0):
            p = subprocess.run([*cmd, *args], cwd=self.directory, text=True, capture_output=True, timeout=10)
            self.assertEqual(p.returncode, code, p.stderr)
            self.assertNotIn("Traceback", p.stderr)
            return p.stdout

        before = (self.root / "knowledge.sqlite3").read_bytes()
        stdout = run()
        brief = json.loads(stdout)
        self.assertTrue(brief["preview_only"])
        self.assertEqual(brief["packet"], full["packet"])
        self.assertEqual(brief["prompt_sha256"], hashlib.sha256(full["body"].encode()).hexdigest())
        self.assertEqual(brief["remaining_bytes"], full["limit"] - full["size_bytes"])
        self.assertEqual(brief["counts"]["omitted"], 1)
        for secret in ("body", "context", "audience", "claim", "personal", "No network", "acct-fixture"):
            self.assertNotIn(secret, stdout)
        self.assertEqual(json.loads(run("--out", saved)), dict(brief, saved=str(saved)))
        self.assertEqual(run("--out", saved, code=2), "")
        self.assertEqual(read_json(saved), full)
        self.assertEqual((self.root / "knowledge.sqlite3").read_bytes(), before)
        write(self.args.preview, brief)
        write(self.args.receipt, {})
        with self.assertRaisesRegex(ValueError, "incomplete preview"):
            context_feedback.record(self.args)
        (self.frozen / "input.txt").write_bytes(b"another version")
        self.assertEqual(run(code=2), "")

    def test_cli_checks_delivery_inside_the_supplied_root(self):
        self.save()
        draft = self.frozen / "交付稿.md"
        draft.write_text(self.plan["goal"] + "\nNo network", encoding="utf-8")
        goals = self.directory / "goals.json"
        write(goals, dict(version=1, source="brief", revision=self.plan["revision"],
                          goals=dict(reopen="Restart the app offline")))
        cmd = [sys.executable, "-BS", ROOT / "runqueue.py", "context-status", "--knowledge", self.root,
               "--delivery", draft, "--goals", goals, "--check-root"]
        def check(scope):
            return subprocess.run([*cmd, scope], cwd=self.directory, capture_output=True, text=True, timeout=10)
        outside = check(self.sources)
        self.assertEqual(outside.returncode, 2)
        self.assertIn("trusted root", outside.stderr)
        for root in (self.frozen, self.frozen.name):
            result = check(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["integration"]["missing"], ["original/reopen"])

    def test_scope_and_real_upstream_not_just_done(self):
        self.save()
        packet = self.build()
        self.assertIn("Reopening unverified", packet["body"])
        for value in ("PRIVATE", "private-id", "receipt.json", "input.txt", "approved in this project"):
            self.assertNotIn(value, packet["body"])
        self.assertEqual(packet["omitted"], {"personal":"private"})
        self.spec["dependencies"]["export"] = None
        self.assertEqual(self.save()["awaiting_classification"], ["legend"])
        with self.assertRaisesRegex(ValueError, "Classify"):
            self.build()
        self.spec["dependencies"]["export"] = "order"
        self.save()
        self.assertNotIn("Reopening", self.build()["body"])

    def test_source_changed_wrong_version_and_review(self):
        self.save()
        write(self.sources / "receipt.json", dict(self.result, candidate="M18"))
        with self.assertRaisesRegex(ValueError, "Source changed"):
            self.build()
        self.assertIsNone(self.assess()["selected"])
        for invalid in (dict(task="other"), dict(project="birch"), dict(revision="r2")):
            write(self.sources / "receipt.json", dict(self.result, **invalid))
            with self.assertRaises(ValueError):
                self.save()
        self.items["result"].update(signed=True, original="input.txt")
        self.result.update(artifact_sha256=self.task["files"]["input.txt"])
        write(self.sources / "receipt.json", self.result)
        with self.assertRaises(ValueError):
            self.save()
        review = dict(reviewer="atlas-reviewer", decision="accepted", candidate="M17", reference="review-1")
        write(self.sources / "receipt.json", dict(self.result, review=review))
        self.save()
        self.assertIn("input_number", self.build()["body"])
        (self.frozen / "input.txt").write_bytes(b"wrong")
        with self.assertRaises(ValueError):
            self.build()

    def test_unknown_goal_stale_archive_and_no_permission_leak(self):
        self.items["goal"]["state"] = "conflict"
        self.save()
        with self.assertRaisesRegex(ValueError, "Unresolved"):
            self.build()
        self.items["goal"]["state"] = "active"
        self.auth["allow"].remove("goal")
        self.save()
        with self.assertRaisesRegex(ValueError, "not approved"):
            self.build()
        self.task["work"] += " another part"
        with self.assertRaisesRegex(ValueError, "another plan"):
            self.build()
        new = context_store.seed(self.plan, self.root)
        self.assertFalse(new["tasks"]["legend"]["destinations"])

    def test_trimming_optional_content_then_hold_required(self):
        self.auth["allow"].append("personal")
        self.items["personal"]["body"] = "Optional" * 1000
        self.save()
        self.assertEqual(self.build()["omitted"], {"personal":"budget"})
        self.auth.update(budget=250)
        self.save()
        with self.assertRaisesRegex(ValueError, "budget"):
            self.build()

    def test_dynamic_inventory_and_grants_precede_matching(self):
        self.spec["destinations"]["example-api"] = dict(self.auth, account="api-scope")
        self.save()
        self.assertEqual(self.assess()["selected"], self.worker)
        other = copy.deepcopy(self.inventory)
        other["endpoints"] = [ep for ep in other["endpoints"] if ep["endpoint_id"] != self.worker]
        self.assertEqual(self.assess(other)["selected"], "example-api")
        self.auth["account"] = "another-account"
        self.save()
        self.assertEqual(self.assess()["selected"], "example-api")
        self.spec["destinations"]["example-api"]["allow"] = []
        self.save()
        self.assertIsNone(self.assess()["selected"])

    def test_user_installed_tool_not_in_default_catalog(self):
        path = self.directory / "tools.json"
        write(path, {"my-reviewer":"local-inspect", "example-cli":"local-lead"})
        self.plan["workers"] = {"my-reviewer":self.plan["workers"][self.worker]}
        self.draft = context_store.seed(self.plan, self.root)
        self.draft["tasks"]["legend"]["destinations"] = {"my-reviewer":dict(self.auth, allow=["goal"])}
        self.draft["tasks"]["legend"]["dependencies"]["export"] = "order"
        self.save()
        with patch("subprocess.Popen", side_effect=AssertionError("no execution allowed")), \
             patch("shutil.which", side_effect=lambda b: "/mock" if b in ("local-inspect", "local-lead") else None):
            self.assertEqual(self.assess(discover(NOW, local=True, tools=path))["selected"], "my-reviewer")
            self.assertIsNone(self.assess(discover(NOW, local=True))["selected"])
        write(path, {"codex-cli":"spoof"})
        with self.assertRaises(ValueError):
            discover(NOW, local=True, tools=path)

    def stage(self, packet, stage="delivered", run="run-1", quote="Export OK"):
        proof = dict(session="S", run=run, worker=self.worker, account="acct-fixture", packet=packet["packet"])
        path = self.sources / (run + "-" + stage)
        sha = write(path, proof if stage == "delivered" else dict(response="Export OK. Reopening unverified."))
        write(self.args.preview, packet)
        write(self.args.receipt, dict(proof, stage=stage, evidence=path.name, sha256=sha, quote=quote,
                                     assessment="checked scope", checked_by="editor"))
        return context_feedback.record(self.args)

    def acknowledged(self):
        self.save()
        packet = self.build(session="S")
        self.stage(packet)
        self.stage(packet, "understood")
        write(self.copy, dict(session="S", run="run-1", packet=packet["packet"], items=packet["context"]["items"]))
        return packet

    @patch("context_store.now", return_value="2026-12-04T03:00:09Z")
    def test_measured_fresh_session_without_policy(self, clock):
        import weekly
        self.save()
        packet = self.build()
        proof = dict(session="S", run="run-1", worker=self.worker, account="acct-fixture", packet=packet["packet"])
        path = self.sources / "proof"
        sha = write(path, dict(proof, elapsed_ms=3610, measurements=dict(cost=30, rework=1),
                               actual=dict(model="mock", version="v1", mode="fresh", parent=None)))
        write(self.args.preview, packet)
        write(self.args.receipt, dict(proof, stage="delivered", evidence=path.name, sha256=sha))
        context_feedback.record(self.args)
        self.stage(packet, "understood")
        self.stage(packet, "adopted")
        data = weekly.feedback(self.root, self.plan["project"], NOW - timedelta(days=1), NOW)
        self.assertEqual(data["scoreable"], 1)
        self.assertEqual((data["measured_cost"], data["median_seconds"], data["rework"]), (30, 4, 1))
        path.write_text("new version")
        info = context_feedback.report(self.args)["packets"][packet["packet"]]
        self.assertEqual(info["versions"]["delivered"], dict(frozen="match", live="changed"))
        self.assertFalse(context_feedback.history(self.root)[1])

    def test_overview_reads_live_receipts_and_keeps_prior_risks(self):
        import overview
        self.save()
        packet = self.build(session="S")
        self.stage(packet)
        row, before = overview.archive(self.root)
        self.assertEqual(row["stages"], {"delivered": 1})
        self.assertNotIn("PRIVATE", str(row))
        (self.sources / "run-1-delivered").unlink()
        row, after = overview.archive(self.root)
        self.assertNotEqual(after, before)
        self.assertEqual(row["checks"]["invalid_evidence"], 1)
        self.assertEqual(row["checks"]["live_unavailable"], 1)
        self.items["goal"]["body"] = "Revision"
        self.save()
        row, _ = overview.archive(self.root, focus=True)
        self.assertEqual(row["previous"], 1)
        self.assertEqual(row["checks"]["invalid_prior"], 1)
        self.assertEqual(row["goal"], "Revision")

    def test_receipt_does_not_itself_prove_retention(self):
        self.save()
        packet = self.build(session="S")
        self.assertEqual(self.stage(packet)["added"], 1)
        self.assertEqual(self.stage(packet)["added"], 0)
        write(self.args.receipt, dict(read_json(self.args.receipt), sha256=None))
        with self.assertRaisesRegex(ValueError, "Wrong stage"):
            context_feedback.record(self.args)
        with self.assertRaisesRegex(ValueError, "earlier"):
            self.stage(packet, "adopted")
        with self.assertRaisesRegex(ValueError, "judgment"):
            self.stage(packet, "understood", quote="unsupported assertion")
        self.assertEqual(self.build(session="S", retained=self.copy)["mode"], "full")
        self.stage(packet, "understood")
        self.stage(packet, "adopted")
        self.assertEqual(context_feedback.report(self.args)["acceptance"], "unknown")
        (self.sources / "run-1-delivered").unlink()
        self.assertFalse(context_feedback.report(self.args)["packets"][packet["packet"]]["evidence_current"])

    def test_delta_new_topic_revocation_replacement_and_memory_loss(self):
        packet = self.acknowledged()
        self.assertEqual(self.build(session="other", retained=self.copy)["mode"], "full")
        self.assertEqual(self.build(session="S")["mode"], "full")
        resumed = self.build(session="S", retained=self.copy)
        self.assertEqual(resumed["mode"], "delta")
        self.assertEqual(resumed["reused"], ["goal","old"])
        self.assertEqual(set(resumed["supplied"]), {"rule","result"})
        self.items["old"]["state"] = "withdrawn"
        self.items["new"] = dict(kind="decision", body="Print the map", state="active",
                                 source="updated decision", supersedes="old")
        self.spec["needs"] = ["new"]
        self.auth["allow"].append("new")
        self.items["rule"]["body"] = "Use only the tablet"
        self.save()
        delta = self.build(session="S", retained=self.copy)
        self.assertEqual(delta["context"]["withdrawn"], ["old"])
        summary = context_sync.brief_preview(delta)
        self.assertEqual(summary["mode"], "delta")
        self.assertEqual(summary["counts"]["withdrawn"], 1)
        self.assertEqual(summary["counts"]["replaced"], len(delta["context"]["replaced"]))
        self.assertEqual(summary["counts"]["reused"], len(delta["reused"]))
        self.assertEqual(delta["context"]["replaced"], ["rule"])
        self.assertIn("Print the map", delta["body"])
        self.assertNotIn("Avoid live maps", delta["body"])
        self.assertNotEqual(delta["packet"], packet["packet"])
        write(self.copy, {})
        self.assertEqual(self.build(session="S", retained=self.copy)["mode"], "full")

    def test_dispute_and_narrowed_access_do_not_reuse_sessions(self):
        packet = self.acknowledged()
        self.stage(packet, "disputed")
        self.assertEqual(self.build(session="S", retained=self.copy)["mode"], "full")
        self.auth["scope"] = "different authorization"
        self.save()
        with self.assertRaisesRegex(ValueError, "clean session"):
            self.build(session="S", retained=self.copy)
        self.assertEqual(self.build(session="new")["mode"], "full")

    def test_enrolled_plan_requires_archive(self):
        with self.assertRaisesRegex(ValueError, "knowledge"):
            assignment.assess(self.plan, self.inventory, NOW)

    def test_new_task_same_edition_needs_new_facts(self):
        task = dict(self.task, id="release", work="Check the release notes")
        self.plan["tasks"].append(task)
        self.plan["workers"][self.worker]["allow"]["release"] = "new authorization"
        from capabilities import digest
        self.draft["plan_digest"] = digest(self.plan)
        extra = copy.deepcopy(self.spec)
        extra.update(needs=["old", "personal"], optional=[])
        extra["destinations"][self.worker]["allow"].append("personal")
        self.draft["tasks"]["release"] = extra
        first = self.acknowledged()
        second = context_sync.build(self.plan, "release", self.worker, self.root, self.frozen,
                                    session="S", retained=self.copy)
        self.assertEqual(first["edition"], second["edition"])
        self.assertEqual(second["reused"], ["goal", "old"])
        self.assertEqual(second["supplied"], ["personal", "result", "rule"])
        self.assertNotIn("personal", first["context"]["items"])
        self.assertEqual(second["prior"], first["packet"])

    @unittest.skipUnless(os.name == "posix", "POSIX executable discovery")
    def test_automatic_custom_worker_and_public_body(self):
        tools = self.directory / "tools.json"
        write(tools, {self.worker:"checker", "example-cli":"leader"})
        for name in ("checker", "leader"):
            binary = self.directory / name
            binary.write_text("#!/bin/sh\ntouch invoked\nexit 1\n")
            binary.chmod(0o700)
        now = datetime.now(timezone.utc)
        worker = self.plan["workers"][self.worker]
        worker.update(observed_at=stamp(now - timedelta(seconds=10)), expires_at=stamp(now + timedelta(minutes=5)))
        from capabilities import digest
        self.draft["plan_digest"] = digest(self.plan)
        write(self.planfile, self.plan)
        self.save()
        public = self.directory / "handoff.txt"
        cmd = [sys.executable, "-BS", ROOT / "runqueue.py", "context-preview", self.planfile, "legend",
               "--knowledge", self.root, "--local-tools", tools, "--check-root", self.frozen, "--body-out", public]
        env = dict(os.environ, HOME=str(self.directory), PATH=str(self.directory))
        job = subprocess.run(cmd, cwd=self.directory, env=env, text=True, capture_output=True, timeout=10)
        self.assertEqual(job.returncode, 0, job.stderr)
        preview = json.loads(job.stdout)
        self.assertEqual(preview["audience"]["worker"], self.worker)
        self.assertEqual(public.read_bytes(), preview["body"].encode())
        self.assertNotIn("personal", preview["body"])
        self.assertNotIn("PRIVATE", preview["body"])
        self.assertFalse((self.directory / "invoked").exists())
        (self.directory / "checker").unlink()
        job = subprocess.run(cmd[:-2], cwd=self.directory, env=env, text=True, capture_output=True, timeout=10)
        self.assertEqual(job.returncode, 2)
        self.assertIn("No eligible offer", job.stderr)

    def test_late_assessment_and_lost_readback_do_not_move_session_forward(self):
        previous = self.acknowledged()
        self.items["rule"]["body"] = "Use a tablet offline"
        self.save()
        newer = self.build(session="S", retained=self.copy)
        self.stage(newer, "delivered", "run-2")
        self.stage(previous, "adopted")
        self.assertEqual(self.build(session="S", retained=self.copy)["mode"], "full")
        self.stage(newer, "understood", "run-2")
        self.assertEqual(self.build(session="S", retained=self.copy)["mode"], "full")

    def test_import_only_current_handoff_fields(self):
        path = self.directory / "handoff.json"
        data = dict(goals=[dict(id="g", why="site is offline", success="map visible")],
                    work=[dict(project="atlas", goal="g", gap="no tablet", notes="secret")])
        write(path, data)
        draft = context_store.seed(self.plan, self.root, handoff=path)
        self.assertEqual(draft["items"]["handoff-gap"]["body"], "no tablet")
        self.assertNotIn("secret", str(draft))
        data["goals"].append(dict(id="new", supersedes="g"))
        write(path, data)
        with self.assertRaisesRegex(ValueError, "current handoff"):
            context_store.seed(self.plan, self.root, handoff=path)

    def test_immutable_source_root(self):
        self.items["result"]["file"] = "../other.json"
        with self.assertRaises(ValueError):
            self.save()
        if os.name == "posix":
            (self.sources / "link").symlink_to(self.sources / "receipt.json")
            self.items["result"]["file"] = "link"
            with self.assertRaises(ValueError):
                self.save()

    def test_unknown_file_session_and_unexpected_reuse(self):
        self.acknowledged()
        packet = self.build()
        self.assertEqual(packet["reason"], "session_unknown")
        self.assertIsNone(packet["audience"]["session"])
        with self.assertRaisesRegex(ValueError, "Unplanned"):
            self.stage(packet, run="new")
        self.assertEqual(len(context_feedback.report(self.args)["packets"]), 1)

    def test_grant_survives_a_rewording_but_not_narrowing(self):
        self.auth["grant"] = "approved-screens-v1"
        self.acknowledged()
        self.auth["scope"] = "same permission, new screenshot description"
        self.save()
        self.assertEqual(self.build(session="S", retained=self.copy)["mode"], "delta")
        self.auth["allow"].remove("old")
        self.spec["needs"] = []
        self.save()
        with self.assertRaisesRegex(ValueError, "clean session"):
            self.build(session="S")

    def test_goal_checks_do_not_claim_acceptance(self):
        self.acknowledged()
        self.args.check_root = [self.directory]
        self.args.delivery = str(self.frozen / "draft")
        self.args.goals = str(self.directory / "goals")
        Path(self.args.delivery).write_text("No network")
        write(Path(self.args.goals), dict(version=1, source="brief", revision=self.plan["revision"],
                                         goals=dict(reader="reopen offline")))
        view = context_feedback.report(self.args)
        self.assertEqual(set(view["integration"]["missing"]), {"goal", "original/reader"})
        self.assertEqual(view["integration"]["pending"][0]["reason"], "understood")
        self.assertEqual(view["acceptance"], "unknown")
        self.args.check_root = [self.sources]
        with self.assertRaisesRegex(ValueError, "trusted root"):
            context_feedback.report(self.args)

    @patch("context_store.now", return_value="2026-12-04T03:00:09Z")
    def test_automatic_feedback_new_version_fork_and_replan(self, clock):
        from capabilities import digest
        policy = read_json(ROOT / "examples/adaptive.json")
        policy["history"] = []
        self.task["owner"] = self.worker
        self.draft["plan_digest"] = digest(self.plan)
        self.save()

        def match():
            return assignment.assess(self.plan, self.inventory, NOW, adaptive=policy,
                                     knowledge=self.root, check_root=self.frozen)["tasks"]

        def handoff(packet, actual):
            proof = dict(session="S", run="run-first", worker=self.worker,
                         account="acct-fixture", packet=packet["packet"])
            write(self.args.preview, packet)
            path = self.sources / "first"
            sha = write(path, dict(proof, actual=actual))
            write(self.args.receipt, dict(proof, stage="delivered", evidence=path.name, sha256=sha))
            return context_feedback.record(self.args)

        first = match()[1]["allocation"]
        packet = self.build(allocation=first)
        self.assertNotIn("demo-1", packet["body"])
        expected = dict(model="fictional-code", version="demo-1", mode="fresh", parent=None)
        with self.assertRaisesRegex(ValueError, "actual model"):
            handoff(packet, dict(expected, version="another"))
        handoff(packet, expected)
        self.stage(packet, "understood", "run-first")
        self.stage(packet, "adopted", "run-first")
        self.assertEqual(match()[1]["reasons"], ["registered"])
        self.assertEqual(len(context_feedback.history(self.root)[1]), 1)
        self.assertEqual(context_feedback.history(self.root, NOW - timedelta(seconds=2)), ({}, []))

        self.task["state"] = "done"
        second = dict(self.task, state="open", id="compare")
        self.plan["tasks"].append(second)
        self.plan["workers"][self.worker]["allow"]["compare"] = "additional review"
        self.draft["plan_digest"] = digest(self.plan)
        self.draft["tasks"]["compare"] = copy.deepcopy(self.spec)
        self.save()
        model = policy["workers"][self.worker]["models"]["fictional-code"]
        model["tasks"].append("compare")
        policy["tasks"]["compare"] = dict(topic="legends", intent="followup")
        row = match()[-1]
        self.assertEqual(row["eligible"][0]["profile"]["samples"], 1)
        self.assertEqual(row["allocation"]["session"]["mode"], "continue")
        self.assertEqual(row["allocation"]["session"]["parent"], "S")
        write(self.copy, dict(session="S", run="run-first", packet=packet["packet"],
                              items=packet["context"]["items"]))
        next_packet = context_sync.build(self.plan, "compare", self.worker, self.root, self.frozen,
                                         allocation=row["allocation"], retained=self.copy)
        self.assertEqual(next_packet["mode"], "delta")
        policy["tasks"]["compare"]["intent"] = "explore"
        fork = match()[-1]["allocation"]
        self.assertEqual(fork["session"], dict(mode="fork", parent="S", reasons=["alternative"]))
        branched = context_sync.build(self.plan, "compare", self.worker, self.root, self.frozen, allocation=fork)
        self.assertIsNone(branched["audience"]["session"])
        self.assertEqual(branched["mode"], "full")
        self.items["goal"]["body"] = "Check a replacement objective"
        self.save()
        self.assertEqual(match()[-1]["allocation"]["session"]["mode"], "restart")
        self.items["goal"]["body"] = self.plan["goal"]
        self.save()
        self.assertEqual(match()[-1]["allocation"]["session"]["mode"], "fork")
        model["version"] = "demo-2"
        self.assertEqual(match()[-1]["allocation"]["session"]["mode"], "restart")
        self.stage(packet, "disputed", "run-first")
        self.assertFalse(context_feedback.history(self.root)[1][0]["ok"])
        (self.sources / "first").write_text("changed")
        self.assertFalse(context_feedback.history(self.root)[1])
