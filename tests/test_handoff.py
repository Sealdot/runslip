"""Outcome briefs must survive a change of worker without becoming approvals."""

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import handoff
from runqueue import QueueError, apply, connect

ROOT = Path(__file__).resolve().parents[1]
EVENTS = json.loads((ROOT / "examples/two-projects.json").read_bytes())


class OutcomeBriefTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = self.root / "local queue.sqlite"
        self.context = self.root / "context.json"

    def cli(self, *args, ok=True):
        p = subprocess.run([sys.executable, "-S", ROOT / "runqueue.py", "--db", self.db, *args],
                           cwd=self.root, encoding="utf-8", capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 0 if ok else 2, p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        return p.stdout if ok else p.stderr

    def append(self, events):
        with closing(connect(self.db)) as db:
            apply(db, events)

    def read(self, context, *args, ok=True):
        self.context.write_text(json.dumps(context), encoding="utf-8")
        result = self.cli("handoff", "--context", self.context, *args, ok=ok)
        return json.loads(result) if ok and "--format" not in args else result

    def test_old_queue_without_setup_and_no_private_notes(self):
        self.cli("handoff", ok=False)
        self.assertFalse(self.db.exists())
        self.append(EVENTS)
        self.append(dict(type="note", project="atlas", id="private", text="do not export"))
        before = self.db.read_bytes()
        body = self.cli("handoff", "--lang", "zh", "--format", "text")
        self.assertIn(EVENTS[0]["goal"], body)
        self.assertIn("用户目标是否达成仍需核实", body)
        self.assertIn("review-2", body)
        self.assertNotIn("do not export", body)
        self.assertIn(EVENTS[0]["goal"], self.cli("run-report"))
        self.assertIn(EVENTS[1]["goal"], self.cli("status", "--brief", "--format", "text"))
        target = self.root / "给接手人.txt"
        self.cli("handoff", "--out", target, "--lang", "zh", "--format", "text")
        self.assertEqual(target.read_text(encoding="utf-8"), body)
        self.cli("handoff", "--out", target, ok=False)
        self.cli("handoff", "--out", self.db, ok=False)
        self.assertEqual(before, self.db.read_bytes())

    def test_goal_change_and_late_same_candidate_submission(self):
        self.append(EVENTS[:6])
        ctx = json.loads(self.cli("handoff", "--draft", "--project", "atlas"))
        item = ctx["work"][0]
        item.update(action="decide", change="Export created", gap="Cannot see it yet",
                    question="Ship to testers?", next="Keep local", if_wait="No public test")
        self.assertEqual(len(self.read(ctx)["decisions"]), 1)
        # Same candidate, different submission. Do not resurface the stale question.
        self.append(EVENTS[6:11] + [dict(EVENTS[11], candidate=EVENTS[5]["candidate"])])
        data = self.read(ctx)
        self.assertFalse(data["decisions"])
        self.assertNotIn("Ship to testers?", json.dumps(data))
        self.assertEqual(data["projects"][0]["reason"], "stale")
        self.assertEqual(data["projects"][0]["submission"], "proof-2")
        ctx["goals"].append(dict(id="new", supersedes="atlas", why="Read on phone",
                                 success="Reopen on phone", source="direction 2"))
        row = self.read(ctx)["projects"][0]
        self.assertEqual(row["action"], "superseded")
        self.assertEqual(row["goal"]["id"], "new")
        self.assertEqual(row["previous_goal"]["id"], "atlas")
        self.assertNotIn("next", row)
        ctx["goals"].append(dict(ctx["goals"][1], id="fork"))
        self.read(ctx, ok=False)

    def test_handoff_invalidates_owner_and_does_not_reuse_previous_evidence(self):
        self.append(EVENTS[:8])
        before = handoff.snapshot(self.db, False, ["atlas"])["atlas"]
        self.assertIsNone(before["submission"])
        self.assertEqual(before["last_review"]["submission"], "proof-1")
        ctx = handoff.draft({"atlas": before})
        self.append(EVENTS[8])
        self.assertEqual(self.read(ctx)["projects"][0]["reason"], "stale")
        self.append(EVENTS[9])
        self.assertEqual(json.loads(self.cli("handoff"))["projects"][0]["reason"], "busy")

    def test_no_implicit_restarts_and_strict_schema(self):
        self.append(EVENTS[:6])
        ctx = json.loads(self.cli("handoff", "--draft"))
        for w in ctx["work"]:
            w.update(action="continue", change="New tests", gap="Pending", next="Implement")
        result = self.read(ctx)
        self.assertEqual(result["reconcile"], ["atlas", "birch"])
        ctx["work"][0].update(action="wait")
        self.read(ctx, ok=False)
        ctx["work"][0].update(trigger="resource returned")
        self.assertEqual(self.read(ctx)["projects"][0]["action"], "wait")
        ctx["work"][0]["approved"] = "yes"
        self.read(ctx, ok=False)
        self.context.write_text('{"version":1,"version":1}', encoding="utf-8")
        self.cli("handoff", "--context", self.context, ok=False)

    def relay(self):
        self.file = self.root / "receipt"
        self.file.write_bytes(b"unchanged")
        files = {str(self.file): hashlib.sha256(b"unchanged").hexdigest()}
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE jobs (id TEXT, rev INTEGER, phase TEXT, body TEXT)")
            for name in ("auto", "manual", "other"):
                card = dict(id=name, goal="save to private library", reviewer="reviewer", checkpoint={})
                receipt = dict(candidate="v2", summary="local test", open=["external test"], files=files)
                db.execute("INSERT INTO jobs VALUES (?,1,'review',?)",
                           (name, json.dumps(dict(card=card, receipt=receipt))))
        self.cli("handoff", "--relay", ok=False)
        return json.loads(self.cli("handoff", "--relay", "--draft", "--project", "auto", "--project", "manual"))

    def test_group_only_matching_questions_and_rank_separately_from_authority(self):
        ctx = self.relay()
        before = self.db.read_bytes()
        args = ("--relay", "--check-root", self.root, "--decisions")
        for w in ctx["work"]:
            w.update(goal="auto", action="authorize", change="Local test", gap="Real database",
                     question="One dummy record?", next="Test in library A", if_wait="Keep local", importance="low")
        ctx["work"][1]["importance"] = "high"
        self.assertEqual(self.read(ctx, "--relay")["decisions"], [])
        data = self.read(ctx, *args)
        self.assertEqual([q["importance"] for q in data["decisions"]], ["high", "low"])
        self.assertNotIn("projects", data)
        for w in ctx["work"]:
            w.update(group="one-test")
        questions = self.read(ctx, *args)["decisions"]
        self.assertEqual(len(questions), 1)
        self.assertEqual(questions[0]["projects"], ["auto", "manual"])
        self.assertEqual(questions[0]["importance"], "high")
        ctx["work"][1]["next"] = "Test in library B"
        self.assertEqual(len(self.read(ctx, *args)["decisions"]), 2)
        self.assertEqual(self.db.read_bytes(), before)

    def test_supplement_does_not_sign_off_or_override_receipt(self):
        ctx = self.relay()
        args = ("--relay", "--check-root", self.root)
        supplement = self.root / "recording"
        supplement.write_bytes(b"new")
        item = ctx["work"][0]
        item.update(action="review", change="Video", gap="sleep", next="Compare with rubric",
                    files={str(supplement): hashlib.sha256(b"new").hexdigest()})
        row = self.read(ctx, *args)["projects"][0]
        self.assertEqual(row["action"], "review")
        self.assertEqual(row["open"], ["external test"])
        self.assertEqual(row["supplements"][str(supplement)], "match")
        self.file.write_bytes(b"changed")
        row = self.read(ctx, *args)["projects"][0]
        self.assertEqual(row["action"], "reconcile")
        self.assertNotIn("next", row)
        self.assertEqual(row["checks"][str(self.file)], "changed")
        self.assertEqual(row["supplements"][str(supplement)], "match")
        supplement.unlink()
        self.assertEqual(self.read(ctx, *args)["projects"][0]["supplements"][str(supplement)], "missing")
        item["files"] = {str(self.file): "0" * 64}
        self.read(ctx, *args, ok=False)

    def test_no_reads_without_explicit_root(self):
        path = self.root / "private"
        path.write_text("secret", encoding="utf-8")
        files = {str(path): "0" * 64}
        with patch.object(Path, "open", side_effect=AssertionError("unexpected read")):
            self.assertEqual(handoff.check_files(files, [])[str(path)], "unchecked")
            self.assertEqual(handoff.check_files(files, [self.root / "safe"])[str(path)], "unchecked")
        with self.assertRaises(QueueError):
            handoff.check_files({"relative": "0" * 64}, [self.root])

    def test_notice_new_file_only_with_explicit_access_and_no_signoff(self):
        ctx = self.relay()
        expected = self.root / "report.md"
        ctx["work"][0].update(action="wait", change="Assigned", gap="Pending report",
                              next="Check review", trigger="Report arrives", expect=str(expected))
        args = ("--relay", "--project", "auto", "--check-root", self.root)
        self.assertEqual(self.read(ctx, *args)["projects"][0]["arrival"], "missing")
        expected.write_bytes(b"not yet signed")
        self.assertEqual(self.read(ctx, "--relay")["projects"][0]["arrival"], "unchecked")
        row = self.read(ctx, *args)["projects"][0]
        self.assertEqual((row["action"], row["reason"], row["phase"]), ("reconcile", "arrived", "review"))
        result = self.read(ctx, *args, "--format", "text", "--brief", "--lang", "zh")
        self.assertIn("已发现预期文件", result)
        self.assertNotIn(str(expected), result)

    def test_original_intent_follows_both_manifest_destinations(self):
        args = ("plan-draft", "inspect", "--why", "stay in the editor", "--defer", "cloud storage",
                "--project", "atlas", "--workspace", ".", "--reviewer", "r", "--candidate", "a.txt")
        self.assertIn("goal", json.loads(self.cli(*args))["missing"])
        draft = json.loads(self.cli(*args, "--acceptance", "no focus loss"))
        self.assertFalse(draft["approved"])
        for field in ("goal", "task"):
            for term in ("stay in the editor", "no focus loss", "cloud storage"):
                self.assertIn(term, draft["proposed_project"][field])
        self.cli("plan-draft", "inspect", "--defer", "upload", ok=False)


if __name__ == "__main__":
    unittest.main()
