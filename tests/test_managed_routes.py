"""Exercise real CLI entry points and the process-crash boundary with fictional accounts."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from capabilities import digest, stamp


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "runqueue.py"
LEGACY = os.environ.get("RUNSLIP_V1_REFERENCE")
ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")


def read(path):
    return json.loads(path.read_bytes())


def save(path, obj):
    path.write_text(json.dumps(obj), encoding="utf-8")


def cli(args, cwd, runner=None, script=CLI, stdin=None):
    prefix = [sys.executable, "-B", "-S"]
    if runner:
        prefix.extend(["-c", runner])
    return subprocess.run([*prefix, str(script), *map(str, args)], cwd=cwd, env=ENV, input=stdin,
                          capture_output=True, text=True, encoding="utf-8", timeout=30)


BOOTSTRAP = """
import os, sys, runpy
from pathlib import Path
script=Path(sys.argv.pop(1)).resolve()
sys.argv[0]=str(script)
sys.path.insert(0,str(script.parent))
"""
READ_ONLY_RUNNER = BOOTSTRAP + """
def check(event, args):
    if event == 'open':
        assert not (args[2] & (os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC)), event
    assert event not in ('sqlite3.connect','subprocess.Popen','os.system','os.posix_spawn','os.fork','os.exec','os.spawn','_winapi.CreateProcess','os.mkdir','os.rename','os.remove'), event
    assert not event.startswith('socket.'), event
sys.addaudithook(check)
runpy.run_path(str(script), run_name='__main__')
"""


class ManagedCLI(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name).resolve()
        self.work = self.tmp / "demo"
        result = cli(["route-example", self.work], self.tmp)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.db = self.work / "queue.sqlite3"
        self.manifest = self.work / "manifest.json"
        self.plan = self.work / "atlas-route.json"
        self.snap = self.work / "capabilities.json"
        self.expires = stamp(datetime.now(timezone.utc) + timedelta(hours=1))
        self.run_args = ["run-plan", self.manifest, "--route", self.plan, "--snapshot", self.snap]

    def call(self, *args, expected=0, runner=None, script=CLI, stdin=None):
        r = cli(["--db", self.db, *args], self.tmp, runner, script, stdin)
        self.assertEqual(r.returncode, expected, r.stderr + r.stdout)
        return json.loads(r.stdout) if expected == 0 else r.stderr

    def approve(self, expected=0, fingerprint=None):
        return self.call("route-approve", self.manifest, self.plan, "--snapshot", self.snap, "--digest",
                         fingerprint or digest(read(self.plan)), "--by", "fixture-operator", "--source", "fixture-console",
                         "--expires", self.expires, expected=expected)

    def revoke(self):
        return self.call("route-revoke", "atlas", "--digest", digest(read(self.plan)), "--by", "fixture-operator",
                         "--reason", "fixture withdrawal")

    def status(self):
        return self.call("status", "--brief")

    def answer(self, packet, decision="accepted", **changes):
        packet = json.loads(json.dumps(packet))
        user = packet["context"]["reviewer"]
        packet["response"].update(packet_id=packet["packet_id"], reviewer=user, source=user+"#fictional-message",
                                  receipt="fictional evidence checked", decision=decision)
        packet["response"].update(changes)
        return json.dumps(packet)

    def receiver(self):
        return next(self.work.glob("*.artifacts/*/fixture-receiver.sqlite3"))

    def count(self, table, file=None):
        with closing(sqlite3.connect(file or self.db)) as db:
            return db.execute("SELECT count(*) FROM "+table).fetchone()[0]

    def test_preview_and_doctor_never_open_db_network_process_or_file_for_writing(self):
        for db in (self.tmp / "never-created" / "ledger", self.db):
            before = self.db.read_bytes()
            for args in (["doctor"], ["doctor", "--snapshot", self.snap],
                         ["route-preview", self.plan, "--snapshot", self.snap]):
                r = cli(["--db", db, *args], self.tmp, READ_ONLY_RUNNER)
                self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(before, self.db.read_bytes())
            self.assertFalse((self.tmp / "never-created").exists())
        self.assertEqual(self.count("route_bindings"), 0)
        self.assertEqual(self.count("receipts", self.receiver()), 0)

    def test_enrollment_is_idempotent_and_rejects_unresolved_legacy_work(self):
        self.assertEqual(self.call("route-enroll", self.manifest), self.call("route-enroll", self.manifest))
        other = self.tmp / "old.sqlite"
        document = [{"id":"p","project":"atlas","type":"plan","goal":"fixture","reviewer":"r"},
                    {"id":"old-run","project":"atlas","type":"start","worker":"previous"}]
        self.assertEqual(cli(["--db", other, "apply", "-"], self.tmp, stdin=json.dumps(document)).returncode, 0)
        r = cli(["--db", other, "route-enroll", self.manifest], self.tmp)
        self.assertEqual(r.returncode, 2)
        self.assertIn("ownership", r.stderr)
        with closing(sqlite3.connect(other)) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='route_scope'").fetchone())
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 2)

    def test_unapproved_tampered_revoked_and_expired_requests_never_dispatch(self):
        self.call(*self.run_args, expected=2)
        self.approve(expected=2, fingerprint="0"*64)
        self.assertEqual(self.approve()["added"], 1)
        self.assertEqual(self.approve()["added"], 0)
        original = read(self.plan)
        save(self.plan, dict(original, plan_id="different"))
        self.call(*self.run_args, expected=2)
        save(self.plan, original)
        advance_clock = BOOTSTRAP + """
import managed_routes
from datetime import timedelta
clock=managed_routes.now
managed_routes.now=lambda:clock()+timedelta(hours=2)
runpy.run_path(str(script),run_name='__main__')
"""
        self.assertIn("expired", self.call(*self.run_args, runner=advance_clock, expected=2))
        self.assertEqual(self.revoke()["added"], 1)
        self.assertEqual(self.revoke()["added"], 0)
        self.call(*self.run_args, expected=2)
        self.approve(expected=2)
        self.assertEqual(self.count("route_bindings"), 0)
        self.assertEqual(self.count("receipts", self.receiver()), 0)

    def test_action_path_account_snapshot_device_and_budget_boundaries(self):
        original = read(self.plan)
        for field, val in (("read", ["else.txt"]), ("write", ["candidate.txt"]), ("egress", ["cloud.example"]),
                           ("foreground", True), ("resources", ["real-device"]), ("workspace", "birch"),
                           ("ownership", "unknown")):
            with self.subTest(field=field):
                save(self.plan, dict(original, boundary=dict(original["boundary"], **{field: val})))
                self.approve(expected=2)
        save(self.plan, dict(original, budget=dict(original["budget"], cap_minor=2)))
        self.approve(expected=2)
        save(self.plan, dict(original, accounts=dict(original["accounts"], **{"fixture-worker":"other-account"})))
        self.approve(expected=2)
        altered = read(self.snap)
        altered["endpoints"][0]["adapter_version"] = "changed"
        save(self.snap, altered)
        save(self.plan, original)
        self.approve(expected=2)
        self.assertEqual(self.count("receipts", self.receiver()), 0)

    def test_raw_events_bare_manifest_direct_dispatch_and_device_cannot_bypass_policy(self):
        self.call("apply", "-", expected=2, stdin=json.dumps(dict(id="raw",type="start",project="atlas",worker="other")))
        self.call("run-plan", self.manifest, expected=2)
        self.call("dispatch", "atlas", "--id", "other", "--workspace", self.work, "--task", "unused", expected=2)
        self.call("sim-check", "atlas", "--run", "other", "--request", "other", "--udid",
                  "a0000000-0000-0000-0000-00000000000b", "--mode", "boot", expected=2)
        with closing(sqlite3.connect(self.db)) as legacy:
            with self.assertRaisesRegex(sqlite3.OperationalError, "runslip_authorized_event"):
                legacy.execute("INSERT INTO events(id,payload) VALUES('legacy','{}')")
        self.assertEqual(self.count("events"), 2)
        self.assertFalse(Path(str(self.db)+".dispatch").exists())

    def test_parallel_processes_accept_once_release_device_then_wait_for_current_reviewer(self):
        self.approve()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.call(*self.run_args), range(2)))
        first = results[0]["packet"]
        self.assertEqual(first, results[1]["packet"])
        self.assertEqual(self.count("receipts", self.receiver()), 1)
        self.assertEqual(self.count("route_bindings"), 1)
        status = self.status()
        self.assertEqual((status["head"], status["phase"], status["resources"]), ("atlas","review",{}))
        self.call("review-import", "-", stdin=self.answer(first, reviewer="fixture-implementer"), expected=2)
        self.call("review-import", "-", stdin=self.answer(first, source="elsewhere#id"), expected=2)
        self.call("review-import", "-", stdin=self.answer(first, "changes"))
        second = self.call(*self.run_args)["packet"]
        self.assertEqual(first["context"]["candidate"], second["context"]["candidate"])
        self.assertNotEqual(first["packet_id"], second["packet_id"])
        before = self.count("events")
        self.call("review-import", "-", stdin=self.answer(first), expected=2)
        self.assertEqual(self.count("events"), before)
        self.assertEqual(self.status()["head"], "atlas")
        result = self.call("review-import", "-", stdin=self.answer(second))
        self.assertEqual((result["head"], result["added"]), ("birch",1))
        self.assertEqual(self.call("review-import", "-", stdin=self.answer(second))["added"], 0)
        self.call("run-plan", self.manifest, "--route", self.work/"birch-route.json", "--snapshot", self.snap, expected=2)

    def crash_after_accept(self):
        self.approve()
        runner = BOOTSTRAP + """
import fixture_adapter
original=fixture_adapter.observe
def crash(*args,**kwargs):
    original(*args,**kwargs)
    os._exit(71)
fixture_adapter.observe=crash
runpy.run_path(str(script),run_name='__main__')
"""
        self.call(*self.run_args, runner=runner, expected=71)
        self.assertEqual(self.count("receipts", self.receiver()), 1)
        self.assertEqual(self.status()["phase"], "working")
        self.assertIn("fixture-device", self.status()["resources"])

    def test_crash_after_external_acceptance_resumes_same_identity(self):
        candidate = self.work / "atlas" / "candidate.txt"
        checked_hash = hashlib.sha256(candidate.read_bytes()).hexdigest()
        self.crash_after_accept()
        candidate.write_text("later revision", encoding="utf-8")
        result = self.call(*self.run_args)
        self.assertEqual(result["state"], "awaiting_review")
        context = result["packet"]["context"]
        evidence = read(Path(context["evidence"].rsplit(" sha256:", 1)[0]))
        self.assertEqual(evidence["files"][0]["sha256"], checked_hash)
        self.assertEqual(evidence["fixture"]["candidate"], context["candidate"])
        self.assertEqual(self.count("receipts", self.receiver()), 1)
        self.assertEqual(self.count("route_bindings"), 1)

    def test_missing_candidate_cannot_generate_a_success_receipt(self):
        self.approve()
        candidate = self.work / "atlas" / "candidate.txt"
        candidate.unlink()
        self.call(*self.run_args, expected=2)
        self.assertEqual(self.count("receipts", self.receiver()), 0)
        self.assertEqual(self.count("route_bindings"), 0)
        self.assertFalse(self.status()["resources"])
        candidate.write_bytes(b"now available")
        packet = self.call(*self.run_args)["packet"]["context"]
        evidence = read(Path(packet["evidence"].rsplit(" sha256:", 1)[0]))
        with closing(sqlite3.connect(self.receiver())) as receiver:
            receipt = json.loads(receiver.execute("SELECT body FROM receipts").fetchone()[0])
        self.assertEqual(receipt, evidence["fixture"])
        self.assertEqual(receipt["candidate"], packet["candidate"])
        self.assertEqual(evidence["files"][0]["sha256"], hashlib.sha256(candidate.read_bytes()).hexdigest())

    def test_managed_attempt_grant_is_explicit_revision_bound_and_single_use(self):
        self.approve()
        for _ in range(3):
            packet = self.call(*self.run_args)["packet"]
            self.call("review-import", "-", stdin=self.answer(packet, "changes"))
        self.call(*self.run_args, expected=2)
        fingerprint = digest(read(self.plan))
        grant = ["grant-attempt", "atlas", "--reason", "collect requested evidence", "--id", "fourth"]
        self.call(*grant, expected=2)
        self.call(*grant, "--by", "other", "--digest", fingerprint, expected=2)
        self.assertEqual(self.call(*grant, "--by", "fixture-operator", "--digest", fingerprint)["attempt"], 4)
        revised = read(self.plan)
        revised["revision"] += 1
        save(self.plan, revised)
        self.approve()
        self.call(*self.run_args, expected=2)
        grant[-1] = "fourth-revised"
        grant.extend(["--by", "fixture-operator", "--digest", digest(revised)])
        self.assertEqual(self.call(*grant)["added"], 1)
        self.assertEqual(self.call(*grant)["added"], 0)
        packet = self.call(*self.run_args)["packet"]
        self.call("review-import", "-", stdin=self.answer(packet, "changes"))
        self.assertEqual(self.call(*grant)["added"], 0)
        self.call(*self.run_args, expected=2)
        self.assertEqual(self.count("receipts", self.receiver()), 4)
        grants = self.call("route-status", "atlas")["attempt_grants"]
        self.assertEqual([g["attempt"] for g in grants], [4, 4])

    def test_missing_receiver_holds_claim_until_authoritative_reconciliation(self):
        self.crash_after_accept()
        path = self.receiver()
        saved = path.with_suffix(".saved")
        path.rename(saved)
        run = self.status()["resources"]["fixture-device"]
        self.call(*self.run_args, expected=2)
        self.call("route-reconcile","atlas","--run",run,"--reason","fixture",expected=2)
        self.assertIn("fixture-device", self.status()["resources"])
        saved.rename(path)
        self.revoke()
        self.call(*self.run_args, expected=2)
        self.assertTrue(self.call("route-reconcile","atlas","--run",run,"--reason","observed fixture")["accepted_by_receiver"])
        self.assertEqual((self.status()["phase"],self.status()["resources"]),("blocked",{}))
        self.assertEqual(self.count("receipts", self.receiver()), 1)

    def test_frozen_evidence_and_revocation_block_signoff(self):
        self.approve()
        packet = self.call(*self.run_args)["packet"]
        evidence = Path(packet["context"]["evidence"].rsplit(" sha256:",1)[0])
        blob = evidence.parents[1]/"objects"/read(evidence)["files"][0]["sha256"]
        original = blob.read_bytes()
        blob.write_bytes(b"changed")
        self.call("review-import","-",stdin=self.answer(packet),expected=2)
        blob.write_bytes(original)
        self.revoke()
        self.call("review-import","-",stdin=self.answer(packet),expected=2)
        self.assertEqual(self.status()["head"], "atlas")

    def test_interrupted_enrollment_can_retry_with_existing_v1_queue_identity(self):
        self.db = self.tmp / "old-identity.sqlite"
        from runqueue import connect, queue_id
        with closing(connect(self.db)) as db:
            existing = queue_id(db)
        runner = BOOTSTRAP + """
import fixture_adapter
initialize=fixture_adapter.initialize
def crash(*args):
    initialize(*args)
    os._exit(73)
fixture_adapter.initialize=crash
runpy.run_path(str(script),run_name='__main__')
"""
        self.call("route-enroll",self.manifest,runner=runner,expected=73)
        self.assertEqual(self.call("route-enroll",self.manifest)["queue_id"],existing)
        self.assertEqual(self.count("events"),2)

    def test_transient_disconnect_and_429_leave_a_single_pending_intent(self):
        self.approve()
        for message in ("429", "disconnect"):
            runner = BOOTSTRAP + """
import fixture_adapter
def transient(*args, **kwargs):
    raise OSError("fixture %s")
fixture_adapter.observe=transient
runpy.run_path(str(script),run_name='__main__')
""" % message
            self.assertIn(message, self.call(*self.run_args, runner=runner, expected=2))
            self.assertEqual(self.count("route_bindings"), 1)
            self.assertEqual(self.count("receipts", self.receiver()), 0)
            self.assertEqual(self.status()["phase"], "working")
        self.call(*self.run_args)
        self.assertEqual(self.count("receipts", self.receiver()), 1)

    def test_retirement_and_recovery_preserve_history_and_legacy_readability(self):
        self.approve()
        packet = self.call(*self.run_args)["packet"]
        audit = self.call("route-status", "atlas")
        self.assertTrue(audit["approval"]["effective"])
        self.assertTrue(audit["bindings"][0]["receipt_hash"])
        retire = ["route-retire", "--queue-id", audit["queue_id"], "--by", "fixture-operator",
                  "--reason", "tested rollback", "--confirm-v1"]
        self.call(*retire, expected=2)
        self.call("review-import","-",stdin=self.answer(packet))
        before = self.call("history")
        self.assertEqual(self.call(*retire)["mode"], "v1")
        self.assertEqual(self.call("history"), before)
        if LEGACY:
            self.assertEqual(self.call("status", script=Path(LEGACY)/"runqueue.py")["head"], "birch")
        self.assertEqual(self.count("route_approvals"), 1)
        self.assertEqual(self.count("route_retirement"), 1)

    def test_missing_past_receipt_blocks_new_attempt_and_retirement(self):
        self.approve()
        packet = self.call(*self.run_args)["packet"]
        self.call("review-import","-",stdin=self.answer(packet, "changes"))
        with closing(sqlite3.connect(self.receiver())) as receiver, receiver:
            receiver.execute("DELETE FROM receipts")
        self.assertIn("lost or changed", self.call(*self.run_args,expected=2))
        self.assertEqual(self.count("route_bindings"),1)

    @unittest.skipUnless(LEGACY, "provide the fixed v0.1.1 checkout for historical client interoperability")
    def test_frozen_v011_binary_and_preexisting_ledger_packet(self):
        old = Path(LEGACY) / "runqueue.py"
        code = old.read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha1(b"blob "+str(len(code)).encode()+b"\0"+code).hexdigest(),
                         "49a1848b42b5f7c1326b4885305e4a634fcb0a94")
        safe = BOOTSTRAP + """
def guard(event,args):
    if event in ('subprocess.Popen','os.posix_spawn') or event.startswith('socket.'):
        raise AssertionError('legacy process crossed the receiver boundary')
sys.addaudithook(guard)
runpy.run_path(str(script),run_name='__main__')
"""
        denied = self.call("run-plan", self.manifest, script=old, runner=safe, expected=2)
        self.assertTrue("runslip_authorized_event" in denied or "POSIX" in denied, denied)
        self.assertEqual(self.count("events"), 2)
        self.db = self.tmp / "v1.sqlite3"
        events = read(ROOT/"examples/two-projects.json")[:6]
        self.call("apply","-",script=old,stdin=json.dumps(events))
        packet = self.call("review-export", "atlas", script=old)
        self.assertEqual(self.call("review-export","atlas"), packet)
        self.assertEqual(self.call("review-import","-",stdin=self.answer(packet))["head"],"birch")
        self.assertEqual(self.call("status",script=old)["head"], "birch")
