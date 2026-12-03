import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import codex_dispatch as adapter
import runqueue


FAKE_CLI = """
import json, os, signal, sys, time
from pathlib import Path

args = sys.argv[1:]
assert args[:4] == ['exec', '--json', '--skip-git-repo-check', '--sandbox']
assert args[-1] == '-'
task = sys.stdin.read()
with Path('calls').open('a') as log:
    log.write(str(os.getpid()) + '\\n')
print(json.dumps({'type': 'thread.started', 'thread_id': 'fixture-thread'}), flush=True)
Path('worker').write_text(str(os.getppid()))
if task == 'hold':
    for i in range(600):
        if Path('finish').exists():
            break
        time.sleep(.02)
if task == 'timeout':
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    child = os.fork()
    if not child:
        time.sleep(2)
        Path('escaped').touch()
        sys.exit(0)
    time.sleep(20)
if task == 'sleep':
    time.sleep(20)
if task == 'fail':
    print(json.dumps({'type': 'turn.failed'}))
    sys.exit(7)
Path(args[args.index('-o')+1]).write_text('fixture result')
if task != 'incomplete':
    print(json.dumps({'type': 'turn.completed'}))
"""


@unittest.skipUnless(os.name == "posix", "Codex dispatch uses POSIX process groups")
class DispatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.path = self.root / "state.db"
        self.db = runqueue.connect(self.path)
        self.addCleanup(self.db.close)
        runqueue.apply(self.db, {"type": "plan", "id": "p", "project": "atlas",
                                 "goal": "test", "reviewer": "owner"})
        fake = self.root / "codex"
        fake.write_text("#!" + sys.executable + "\n" + FAKE_CLI)
        fake.chmod(0o700)
        env = patch.dict(os.environ, {"PATH": str(self.root) + os.pathsep + os.environ["PATH"]})
        env.start()
        self.addCleanup(env.stop)

    def send(self, task, run_id="r", **options):
        return adapter.dispatch(self.db, "atlas", run_id, self.workspace, task, **options)

    def submit(self):
        return runqueue.apply(self.db, {"type": "submit", "id": "s", "project": "atlas", "run": "r",
                                         "candidate": "v1", "evidence": "local receipt", "environment": "fixture"})

    def wait_for(self, check):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            observed = check()
            if observed:
                return observed
            time.sleep(.025)
        self.fail("fixture operation did not finish")

    def test_success_evidence_identity_replay_and_separate_review(self):
        done = self.send("initial")
        self.assertEqual(done["status"], "succeeded")
        self.assertEqual(done["thread_id"], "fixture-thread")
        self.assertEqual(json.loads(Path(done["receipt"]).read_text())["exit_code"], 0)
        self.assertEqual(done, self.send("initial", background=True))
        for args in ({"task": "changed"}, {"task": "initial", "sandbox": "workspace-write"},
                     {"task": "initial", "timeout": 2}):
            with self.assertRaisesRegex(ValueError, "different content"):
                self.send(**args)
        self.assertEqual(len((self.workspace / "calls").read_text().splitlines()), 1)
        self.assertEqual(runqueue.replay(self.db).projects["atlas"]["phase"], "working")
        self.submit()
        self.assertEqual(runqueue.replay(self.db).projects["atlas"]["phase"], "review")

    def test_checks_digest_before_submit(self):
        done = self.send("initial")
        Path(done["result"]).write_text("changed")
        self.assertEqual(adapter.status(self.db, "r")["reason"], "receipt_mismatch")
        with self.assertRaises(ValueError):
            self.submit()

    def test_plan_ownership_survives_restart_and_is_part_of_request_identity(self):
        self.assertFalse(adapter.belongs_to_plan(self.db, "r", "plan-a"))
        done = self.send("initial", plan_key="plan-a")
        with closing(runqueue.connect(self.path)) as reopened:
            with reopened:
                reopened.execute("BEGIN IMMEDIATE")
                before = reopened.total_changes
                self.assertTrue(adapter.belongs_to_plan(reopened, "r", "plan-a"))
                self.assertFalse(adapter.belongs_to_plan(reopened, "r", "plan-b"))
                self.assertFalse(adapter.belongs_to_plan(reopened, "r", None))
                self.assertEqual(adapter.inspect_run(reopened, "r"), done)
                self.assertTrue(reopened.in_transaction)
                self.assertEqual(reopened.total_changes, before)
        self.assertEqual(self.send("initial", plan_key="plan-a"), done)
        for different in (None, "plan-b"):
            with self.assertRaisesRegex(ValueError, "different content"):
                self.send("initial", plan_key=different)
        self.assertEqual(len((self.workspace / "calls").read_text().splitlines()), 1)

    def test_migrating_old_reservation_does_not_adopt_or_relaunch_it(self):
        done = self.send("initial")
        # Earlier dispatch records contain the original request and receipt hash.
        with self.db:
            self.db.execute("""CREATE TABLE legacy (run_id TEXT PRIMARY KEY, project TEXT, request TEXT,
                request_hash TEXT, directory TEXT, thread_id TEXT, status TEXT, reason TEXT, receipt_hash TEXT)""")
            self.db.execute("""INSERT INTO legacy SELECT run_id,project,request,request_hash,directory,thread_id,
                status,reason,receipt_hash FROM codex_runs""")
            self.db.execute("DROP TABLE codex_runs")
            self.db.execute("ALTER TABLE legacy RENAME TO codex_runs")
        self.assertFalse(adapter.belongs_to_plan(self.db, "r", "new-plan"))
        self.assertEqual(adapter.inspect_run(self.db, "r"), done)
        self.assertEqual(self.send("initial"), done)
        self.assertIsNone(adapter._record(self.db, "r")["plan_key"])
        with self.assertRaisesRegex(ValueError, "different content"):
            self.send("initial", plan_key="new-plan")
        Path(done["receipt"]).unlink()
        with self.assertRaisesRegex(ValueError, "original Codex owner lock"):
            adapter.recover(self.db, "r", "old lock has no saved identity", confirm_stopped=True)
        self.assertEqual(len((self.workspace / "calls").read_text().splitlines()), 1)

    def test_failure_recovery_new_attempt_preserves_failed_identity(self):
        failed = self.send("fail")
        self.assertEqual((failed["status"], failed["reason"]), ("failed", "exit_nonzero"))
        self.assertEqual(json.loads(Path(failed["receipt"]).read_text())["exit_code"], 7)
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(adapter.recover(self.db, "r", "fixture error fixed")["added"], 1)
        self.assertEqual(adapter.recover(self.db, "r", "fixture error fixed")["added"], 0)
        self.assertEqual(self.send("fail"), failed)
        self.assertEqual(self.send("initial", run_id="new")["status"], "succeeded")

    def test_incomplete_zero_exit_needs_reconciliation(self):
        result = self.send("incomplete")
        self.assertEqual(result["status"], "unknown")
        with self.assertRaises(ValueError):
            adapter.recover(self.db, "r", "uncertain")
        with self.assertRaises(ValueError):
            self.submit()

    def test_manual_unknown_recovery_is_explicit_atomic_and_never_submits(self):
        self.send("incomplete")
        event = dict(type="interrupt", id="manual", project="atlas", run="r", reason="investigated")
        with self.assertRaises(ValueError):
            runqueue.apply(self.db, event)
        runqueue.apply(self.db, dict(type="acquire", id="take", project="atlas", run="r", resource="device"))
        with self.assertRaisesRegex(ValueError, "resource return"):
            adapter.recover(self.db, "r", "investigated", confirm_stopped=True)
        self.assertIsNone(adapter._record(self.db, "r")["manual_stop_reason"])
        runqueue.apply(self.db, dict(type="release", id="give", project="atlas", run="r", resource="device"))
        cli = subprocess.run([sys.executable, runqueue.__file__, "--db", str(self.path), "dispatch-recover", "r",
                              "--reason", "investigated", "--confirm-stopped"], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(cli.stdout)["added"], 1)
        self.assertEqual(adapter.recover(self.db, "r", "investigated", confirm_stopped=True)["added"], 0)
        self.assertEqual(runqueue.replay(self.db).projects["atlas"]["phase"], "blocked")
        result = self.send("incomplete")
        self.assertEqual((result["status"], result["reason"]), ("unknown", "operator_confirmed_stopped"))
        self.assertEqual(result["recovery_reason"], "investigated")
        with self.assertRaises(ValueError):
            self.submit()
        self.assertEqual(self.send("initial", run_id="new")["status"], "succeeded")

    def test_recovery_refuses_missing_or_replaced_owner_file(self):
        self.send("incomplete")
        lock = Path(adapter._record(self.db, "r")["directory"]) / "owner.lock"
        original = lock.with_name("original")
        lock.rename(original)
        with self.assertRaisesRegex(ValueError, "original Codex owner lock"):
            adapter.recover(self.db, "r", "missing lock", confirm_stopped=True)
        lock.write_bytes(original.read_bytes())
        with self.assertRaisesRegex(ValueError, "original Codex owner lock"):
            adapter.recover(self.db, "r", "replaced lock", confirm_stopped=True)
        self.assertEqual(runqueue.replay(self.db).projects["atlas"]["phase"], "working")

    def test_ambiguous_prelaunch_crash_does_not_redispatch(self):
        with patch.object(adapter.subprocess, "Popen", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.send("initial")
        self.assertEqual(self.send("initial")["status"], "unknown")
        self.assertFalse((self.workspace / "calls").exists())
        self.assertEqual(runqueue.replay(self.db).projects["atlas"]["run"], "r")
        with self.assertRaises(ValueError):
            self.submit()

    def test_missing_executable_has_actionable_failed_receipt(self):
        with patch.dict(os.environ, {"PATH": str(self.workspace)}):
            result = self.send("initial")
        self.assertEqual((result["status"], result["reason"]), ("failed", "executable_not_found"))
        self.assertEqual(adapter.recover(self.db, "r", "CLI installed")["added"], 1)

    def test_racing_same_request_launches_once(self):
        def launch(_):
            with closing(runqueue.connect(self.path)) as db:
                return adapter.dispatch(db, "atlas", "r", self.workspace, "hold", background=True)
        with ThreadPoolExecutor(max_workers=4) as pool:
            snapshots = list(pool.map(launch, range(4)))
        self.assertTrue(all(item["status"] == "running" for item in snapshots))
        with self.assertRaises(ValueError):
            adapter.recover(self.db, "r", "still running", confirm_stopped=True)
        for kind, field in [("handoff", {"worker": "other"}), ("interrupt", {"reason": "retry"})]:
            with self.assertRaises(ValueError):
                runqueue.apply(self.db, dict(type=kind, id="early", project="atlas", run="r", **field))
        with self.assertRaises(ValueError):
            self.submit()
        (self.workspace / "finish").touch()
        self.wait_for(lambda: adapter.status(self.db, "r")["status"] == "succeeded")
        self.assertEqual(len((self.workspace / "calls").read_text().splitlines()), 1)

    def test_coordinator_kill_reconciles_existing_child(self):
        # Kill the original calling process, then poll through a new database connection.
        cli = Path(runqueue.__file__).resolve()
        manager = subprocess.Popen([sys.executable, str(cli), "--db", str(self.path), "dispatch", "atlas",
                                    "--id", "r", "--workspace", str(self.workspace), "--task", "hold"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.wait_for(lambda: (self.workspace / "worker").exists())
        finally:
            manager.kill()
            manager.wait()
        with closing(runqueue.connect(self.path)) as reopened:
            observed = adapter.dispatch(reopened, "atlas", "r", self.workspace, "hold")
            self.assertEqual((observed["status"], observed["thread_id"]), ("running", "fixture-thread"))
            (self.workspace / "finish").touch()
            self.wait_for(lambda: adapter.status(reopened, "r")["status"] == "succeeded")
        self.assertEqual(len((self.workspace / "calls").read_text().splitlines()), 1)

    def test_worker_kill_leaves_child_lock_then_requires_receipt(self):
        self.send("hold", background=True)
        owner = self.wait_for(lambda: (self.workspace / "worker").exists())
        self.assertTrue(owner)
        os.kill(int((self.workspace / "worker").read_text()), signal.SIGKILL)
        self.assertEqual(self.send("hold")["status"], "running")
        (self.workspace / "finish").touch()
        self.wait_for(lambda: adapter.status(self.db, "r")["status"] == "unknown")
        self.assertEqual(self.send("hold")["reason"], "no_completion_receipt")
        with self.assertRaises(ValueError):
            adapter.recover(self.db, "r", "no exit code")
        self.assertEqual(len((self.workspace / "calls").read_text().splitlines()), 1)

    def test_timeout_kills_group_and_leaves_failed_evidence(self):
        result = self.send("timeout", timeout=1)
        self.assertEqual((result["status"], result["reason"]), ("failed", "timed_out"))
        time.sleep(1)
        self.assertFalse((self.workspace / "escaped").exists())

    def test_timeout_records_receipt_when_leader_exits_on_term(self):
        result = self.send("sleep", timeout=1)
        self.assertEqual((result["status"], result["reason"]), ("failed", "timed_out"))
        self.assertEqual(json.loads(Path(result["receipt"]).read_text())["exit_code"], -signal.SIGTERM)
        self.assertEqual(adapter.recover(self.db, "r", "reduced scope")["added"], 1)

    def test_existing_unmanaged_start_cannot_be_adopted(self):
        runqueue.apply(self.db, {"type": "start", "id": "r", "worker": "codex", "project": "atlas"})
        with self.assertRaisesRegex(ValueError, "existing event"):
            self.send("initial")
        self.assertFalse((self.workspace / "calls").exists())
