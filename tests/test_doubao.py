"""Offline fixtures only. A real CLI must never be contacted by these tests."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import assignment
import doubao_adapter as adapter
from capabilities import discover, read_json, stamp

ROOT = Path(__file__).resolve().parents[1]
EVENT = dict(type="result", subtype="success", is_error=False, session_id="s01",
             result=dict(type="text", content="建议延长东馆试点。"), tool_calls=[], permission_denials=[])


class DraftTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.files = self.root / "frozen"
        self.files.mkdir()
        self.state = self.root / "private"
        self.args = SimpleNamespace(sample=False, plan=self.root / "plan.json", task="body",
                                    check_root=self.files, source_root=None, db=self.root / "relay.db",
                                    relay=False, send=None)
        now = datetime.now(timezone.utc)
        self.worker = dict(ready=True, observed_at=stamp(now-timedelta(seconds=5)),
                           expires_at=stamp(now+timedelta(minutes=5)), blocked={},
                           proof=dict(read="sample-only", draft="trial-1"), allow=dict(body="fake brief"))
        self.facts = self.files / "private-name.txt"
        self.facts.write_bytes(b"Approved fictional data")
        self.task = dict(id="body", action="draft", work="Write a concise update", state="open",
                         read=[self.facts.name], files={self.facts.name:hashlib.sha256(self.facts.read_bytes()).hexdigest()},
                         write=[], resources=[], why="private-reason", accept=["120 characters or fewer"])
        self.plan = dict(version=1, project="fake", revision="r01", lead="codex-cli", reviewer="editor",
                         goal="private-goal", workers={"doubao-cli":self.worker}, tasks=[self.task])
        self.update()
        for p in (patch.object(adapter, "store", return_value=self.state),
                  patch("shutil.which", return_value="/example/cli")):
            p.start()
            self.addCleanup(p.stop)

    def update(self):
        self.args.plan.write_text(json.dumps(self.plan), encoding="utf8")

    def approve(self):
        self.args.send = adapter.run(self.args)["approval_digest"]

    def test_discovery_and_preview_are_inert(self):
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected execution")):
            ep = next(e for e in discover(datetime.now(timezone.utc), local=True)["endpoints"]
                      if e["endpoint_id"] == "doubao-cli")
            self.assertTrue(ep["facts"]["installed"]["value"])
            self.assertIsNone(ep["facts"]["signed_in"]["value"])
            self.assertIsNone(ep["facts"]["actions"]["value"])
            out = adapter.run(self.args)
            self.assertFalse(out["sent"])
            self.assertNotIn("private", str(out))
            self.assertFalse(self.state.exists())
            self.args.send = "incorrect"
            with self.assertRaisesRegex(ValueError, "digest"):
                adapter.run(self.args)

    @unittest.skipUnless(os.name == "posix", "POSIX CLI")
    def test_knowledge_approval_and_return_rechecks(self):
        import context_store
        import context_sync
        self.plan.update(version=2, goal="Discuss library opening times")
        self.update()
        archive = self.root / "knowledge"
        draft = context_store.seed(self.plan, archive)
        draft["tasks"]["body"]["destinations"][adapter.WORKER] = dict(
            account="test", scope="private approval", allow=["goal"], budget=4096, reserve=500)
        saved = context_store.save(self.plan, draft, archive)
        self.args.knowledge = archive
        self.approve()
        draft.update(parent=saved["knowledge_digest"])
        draft["items"]["goal"]["body"] = "Explain the weekend trial"
        context_store.save(self.plan, draft, archive)
        with self.assertRaisesRegex(ValueError, "digest"):
            adapter.run(self.args)
        self.args.send = None
        self.approve()
        packet = context_sync.build(self.plan, "body", adapter.WORKER, archive, self.files)
        def invoke(cli, scratch, prompt, folder, request):
            self.assertEqual(prompt.decode(), packet["body"])
            self.assertNotIn(b"private", prompt)
            self.facts.write_bytes(b"changed")
            return "mock", b"draft"
        with patch.object(adapter, "dispatch", side_effect=invoke), patch(
                "subprocess.run", return_value=SimpleNamespace(returncode=0)):
            result = adapter.run(self.args)
        self.assertEqual(result["phase"], "attention")
        self.assertEqual(result["reason"], "context_changed")

    def test_approval_binds_plan_worker_source_and_bytes(self):
        self.approve()
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected execution")):
            for change in [dict(work="new text"), dict(action="inspect"), dict(write=["x"]),
                           dict(resources=["ui"]), dict(files={}), dict(skills=["run"]),
                           dict(originals=self.task["files"]), dict(owner="devin-cli")]:
                with patch.dict(self.task, change), self.assertRaises(ValueError):
                    self.update()
                    adapter.run(self.args)
            for change in [dict(allow={}), dict(blocked={"draft":"failed"}), dict(proof={"read":"test"}),
                           dict(ready=False)]:
                with patch.dict(self.worker, change), self.assertRaises(ValueError):
                    self.update()
                    adapter.run(self.args)
            self.update()
            self.facts.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "changed"):
                adapter.run(self.args)
            self.assertFalse(self.state.exists())

    @unittest.skipUnless(os.name == "posix", "POSIX symlink support")
    def test_symlink_and_relay_claim_block_the_draft(self):
        self.approve()
        with closing(sqlite3.connect(self.args.db)) as db:
            db.execute("create table jobs(id primary key, phase)")
            db.execute("insert into jobs values(?,?)", (assignment.job_id(self.plan,"body"), "running"))
            db.commit()
        self.args.relay = True
        with self.assertRaisesRegex(ValueError, "No live"):
            adapter.run(self.args)
        self.args.relay = False
        outside = self.root / "outside"
        self.facts.rename(outside)
        self.facts.symlink_to(outside)
        with self.assertRaisesRegex(ValueError, "symlinks"):
            adapter.run(self.args)

    @unittest.skipUnless(os.name == "posix", "POSIX CLI")
    def test_recheck_after_login_and_failure_before_reservation(self):
        self.approve()
        def change(*args, **kwargs):
            self.facts.write_text("different")
            return SimpleNamespace(returncode=0)
        with patch("subprocess.run", return_value=SimpleNamespace(returncode=4)) as proc:
            with self.assertRaisesRegex(ValueError, "login"):
                adapter.run(self.args)
            self.assertEqual(proc.call_count, 1)
        with patch("subprocess.run", side_effect=change) as proc:
            with self.assertRaisesRegex(ValueError, "changed"):
                adapter.run(self.args)
            self.assertEqual(proc.call_count, 1)
        self.assertFalse(self.state.exists())

    @unittest.skipUnless(os.name == "posix", "POSIX CLI")
    def test_timeout_keeps_reservation_and_prevents_fallback(self):
        self.approve()
        with patch("subprocess.run", side_effect=[SimpleNamespace(returncode=0),
                   subprocess.TimeoutExpired("doubao",180)]) as proc:
            with self.assertRaisesRegex(ValueError,"Unconfirmed"):
                adapter.run(self.args)
            with self.assertRaisesRegex(ValueError,"No live"):
                adapter.run(self.args)
            self.assertEqual(proc.call_count,2)
        self.assertEqual(adapter.prior_jobs(self.plan)["body"]["phase"],"attention")

    def test_invalid_or_tool_using_results_are_not_receipts(self):
        for change in [dict(session_id=""), dict(result={}), dict(result=dict(type="text", content=" ")),
                       dict(type="message"), dict(is_error=True), dict(subtype="error_during_execution"),
                       dict(permission_denials=[{}]), dict(tool_calls=[{}]), dict(tool_calls_truncated=True)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                adapter.parse_result(json.dumps(dict(EVENT, **change)))
        for raw in [b"bad", b"null", b'{"x":1,"x":1}', b'{}{}']:
            with self.assertRaises(ValueError):
                adapter.parse_result(raw)

    def test_sample_never_combines_with_business_material(self):
        self.args.sample = True
        with self.assertRaises(ValueError):
            adapter.run(self.args)
        for key in ("plan", "task", "check_root"):
            setattr(self.args, key, None)
        request, payload = adapter.prepare(self.args)
        self.assertTrue(request["sample"])
        self.assertNotIn(b"Approved fictional",payload)

    @unittest.skipUnless(os.name == "posix", "POSIX CLI")
    def test_end_to_end_mock_cli_in_empty_directory_receipt_and_replay_guard(self):
        env = dict(os.environ, HOME=str(self.root), PATH=str(self.root))
        for binary in ("codex", "doubao"):
            path = self.root / binary
            path.write_text(f"#!{sys.executable}\n" + """
import sys, os
args = sys.argv[1:]
if args == ['auth', 'status', '--verify']:
    sys.exit(0)
assert args == ['-C', os.getcwd(), '-p', '-', '--output-format', 'json', '--permission-mode', 'ask_always']
assert not os.listdir()
data = sys.stdin.buffer.read()
assert b'private' not in data and b'Approved fictional data' in data
assert b'trial-1' not in data and b'Write a concise' in data
print(""" + repr(json.dumps(EVENT)) + ")\n", encoding="utf8")
            path.chmod(0o700)

        def cli(*cmd, expected=0):
            res = subprocess.run([sys.executable, "-BS", ROOT / "runqueue.py", *cmd], cwd=self.root,
                                 capture_output=True, encoding="utf8", env=env, timeout=15)
            self.assertEqual(res.returncode,expected,res.stderr)
            return res.stderr if expected else json.loads(res.stdout)

        draft = ["doubao-draft", self.args.plan, "body", "--check-root", self.files]
        auth = cli(*draft)["approval_digest"]
        out = cli(*draft,"--send",auth)
        self.assertEqual(out["phase"],"review")
        self.assertEqual(out["session_id"],"s01")
        self.assertEqual(Path(out["draft"]).read_text(encoding="utf8"),EVENT["result"]["content"])
        self.assertEqual(read_json(out["receipt"])["draft_sha256"],out["draft_sha256"])
        self.assertEqual(Path(out["draft"]).parent.stat().st_mode & 0o077,0)
        self.assertIn("No live",cli(*draft,"--send",auth,expected=2))
        row = cli("assign",self.args.plan)["tasks"][0]
        self.assertEqual(row["decision"],"wait")
        self.assertEqual(row["relay"]["phase"],"review")
        self.task.update(state="done")
        self.update()
        self.assertEqual(cli("assign",self.args.plan)["tasks"][0]["decision"],"stop")
        Path(out["draft"]).write_bytes(b"unexpected change")
        row = cli("assign", self.args.plan)["tasks"][0]
        self.assertEqual(row["decision"], "wait")
        self.assertEqual(row["relay"]["phase"], "attention")
