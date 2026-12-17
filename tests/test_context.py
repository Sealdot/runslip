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
