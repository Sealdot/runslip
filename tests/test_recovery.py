"""Version safety, week boundaries, and conservative paired comparisons."""
import copy
import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import adaptive
import assignment
import recovery
import weekly
from capabilities import read_json, utc

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 28, 1, 30, tzinfo=timezone.utc)


def ledger():
    event = dict(rev=2, phase="returned", at="2026-12-27T15:59:59+00:00")
    notice = dict(state="queued", target="coordinator", at=event["at"], wake="resume_failed")
    case = dict(rev=2, phase="returned", started_at=event["at"], test=False,
                history=[dict(event, notice=notice)], notice=notice)
    return dict(coordinator_thread_id="coordinator", runslip=dict(runs={"example": case}))


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.vault = self.root / "vault"
        self.live = self.root / "live"
        self.live.mkdir()
        self.path = self.live / "proof"
        self.path.write_bytes(b"alpha")
        self.sha = hashlib.sha256(b"alpha").hexdigest()
        self.files = {str(self.path): self.sha}
        self.args = (self.vault, ["example", 2], self.files, [self.live])

    def test_freeze_deduplicate_detect_changed_original_and_reject_revision_reuse(self):
        with ThreadPoolExecutor(4) as pool:
            pins = list(pool.map(lambda n: recovery.snapshot(*self.args), range(6)))
        self.assertEqual(len(set(pins)), 1)
        self.path.write_bytes(b"next")
        view = recovery.compare(*self.args)
        self.assertEqual(view["manifest"], "match")
        self.assertEqual(view["files"][str(self.path)], dict(live="changed", frozen="match"))
        new = {str(self.path): hashlib.sha256(b"next").hexdigest()}
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            recovery.snapshot(self.vault, ["example", 2], new, [self.live])
        recovery.snapshot(self.vault, ["example", 3], new, [self.live])
        (self.vault / "objects" / self.sha).chmod(0o600)
        (self.vault / "objects" / self.sha).write_bytes(b"broken")
        self.assertEqual(recovery.compare(*self.args)["files"][str(self.path)]["frozen"], "changed")

    def test_wrong_bytes_and_roots_never_publish(self):
        with self.assertRaises(ValueError):
            recovery.snapshot(*self.args[:3], [self.vault])
        self.path.write_bytes(b"next")
        with self.assertRaises(ValueError):
            recovery.snapshot(*self.args)
        self.assertFalse((self.vault / "records").exists())

    @unittest.skipUnless(os.name == "posix", "permission and link check")
    def test_symlinks_are_rejected(self):
        other = self.root / "other"
        self.path.rename(other)
        self.path.symlink_to(other)
        with self.assertRaises(ValueError):
            recovery.snapshot(*self.args)
        self.vault.chmod(0o755)
        with self.assertRaises(ValueError):
            recovery.private(self.vault)

    def test_failed_wake_deduplicates_and_late_ack_does_not_reopen(self):
        data = ledger()
        original = copy.deepcopy(data)
        alerts = self.root / "alerts"
        for _ in range(2):
            view = recovery.alert(data, alerts, now=NOW)
            self.assertFalse(view["resend"])
            self.assertEqual(view["pending"][0]["reason"], "wake_unconfirmed")
        self.assertEqual(data, original)
        self.assertEqual(len(list(alerts.iterdir())), 1)
        r = data["runslip"]["runs"]["example"]
        r["received"] = r["history"][0]["received"] = "2026-12-28T00:00:00Z"
        self.assertEqual(recovery.health(data, now=NOW)["pending"][0]["reason"], "review_pending")
        r["phase"] = "closed"
        self.assertFalse(recovery.health(data, now=NOW)["needs_check"])
        self.assertTrue(recovery.health(data, receiver_file=self.root / "missing")["needs_check"])

    def test_threshold_change_of_receiver_and_stale_revision(self):
        data = ledger()
        r = data["runslip"]["runs"]["example"]
        r["notice"].update(wake="active_writer", at="2026-12-28T01:28:01Z")
        self.assertEqual(recovery.health(data, now=NOW)["waiting"], 1)
        r["notice"]["at"] = "2026-12-28T01:28:00Z"
        self.assertEqual(recovery.health(data, now=NOW)["pending"][0]["reason"], "receipt_overdue")
        self.assertEqual(recovery.health(data, receiver_id="new")["receiver_source"], "binding_changed")
        r["rev"] = 3
        with self.assertRaisesRegex(ValueError, "revision"):
            recovery.health(data)

    def test_week_cutoff_excludes_late_ack_monday_and_probes(self):
        data = ledger()
        r = data["runslip"]["runs"]["example"]
        r["history"][0]["received"] = "2026-12-27T16:00:00Z"
        r["phase"] = "closed"
        r["history"].append(dict(phase="closed", at="2026-12-27T16:00:10Z", rev=3))
        data["runslip"]["runs"]["test"] = dict(r, test=True)
        self.path.write_text(json.dumps(data))
        db = self.root / "relay.sqlite"
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE events(job, at, phase)")
            con.executemany("INSERT INTO events VALUES(?,?,?)", [
                ("a", "2026-12-20T16:00:00Z", "review"), ("a", "2026-12-27T15:59:59Z", "closed"),
                ("b", "2026-12-27T16:00:00Z", "closed")])
        con.close()
        config = dict(version=1, projects={}, coordination=str(self.path), relay=str(db))
        result = weekly.build(config, now=NOW)
        self.assertEqual(result["current"]["relay"], dict(events=2, jobs=1, phases=dict(closed=1)))
        summary = result["current"]["coordination"]
        self.assertEqual((summary["returned"], summary["unreceived"], summary["handled"]), (1, 1, 0))
        self.assertFalse(result["live"]["needs_check"])
        self.assertEqual(weekly.build(config, "2026-12-28", now=NOW)["current"]["coordination"]["closed_in_window"], 1)
        self.assertEqual(weekly.window(now=NOW)[0].date().isoformat(), "2026-12-21")
        with self.assertRaises(ValueError):
            weekly.window("2026-12-22", NOW)

    def test_missing_input_is_not_success(self):
        view = weekly.build(dict(version=1, projects={"atlas":str(self.root)}), now=NOW)
        self.assertIn("repair_coverage", view["priorities"])
        self.assertIsNone(view["current"]["projects"]["atlas"])

    def test_outcomes_have_no_prompt_or_private_text_in_summary(self):
        sample = dict(cohort="same_tool", project="atlas", decision="scope", goal="a",
                      baseline=dict(at="2026-12-22T08:00:00Z", plan="private text", success="read", source="id"),
                      result=dict(at="2026-12-23T08:00:00Z", metrics=dict(coordination_seconds=40, baseline_seconds=60)))
        self.path.write_text(json.dumps(dict(version=1, decisions=[sample])))
        result = weekly.outcomes([self.path, self.path], *weekly.window(now=NOW))
        self.assertNotIn("private text", json.dumps(result))
        self.assertEqual(result["cohorts"]["same_tool"]["coordination_delta_seconds"], -20)
        self.assertEqual(result["cohorts"]["same_tool"]["records"], 1)


class PairTests(unittest.TestCase):
    def setUp(self):
        self.plan, self.snap, self.policy = [read_json(ROOT / "examples" / (k + ".json")) for k in
                                             ("assignment", "capabilities", "adaptive")]
        self.control = dict(worker="fixture-worker", model="fictional-code", version="demo-1")
        self.policy["tasks"]["legend"]["control"] = self.control
        self.policy["history"] = [
            dict(self.control, worker=worker, case=str(i), run=worker + str(i), action="inspect", topic="legends",
                 at="2026-12-04T03:00:00Z", ok=True, cost=price, seconds=price, evidence="test")
            for worker, price in [("fixture-worker", 10), ("example-api", 8)] for i in range(4)]

    def row(self):
        return assignment.assess(self.plan, self.snap, utc("2026-12-04T03:00:10Z"), adaptive=self.policy)["tasks"][1]

    def test_promotion_requires_cost_time_and_quality(self):
        row = self.row()
        self.assertEqual(row["selected"], "example-api")
        self.assertEqual(row["comparisons"][0]["pairs"], 4)
        for field, value in [("seconds", 23), ("ok", False), ("cost", 40)]:
            original = self.policy["history"][-1].copy()
            self.policy["history"][-1][field] = value
            self.assertEqual(self.row()["selected"], "fixture-worker")
            self.policy["history"][-1] = original
        self.policy["history"][-1].pop("seconds")
        self.assertEqual(self.row()["comparisons"][0]["reason"], "incomplete_measurements")
        self.assertEqual(self.row()["selected"], "fixture-worker")

    def test_versions_duplicates_missing_permission_and_unequal_topics(self):
        self.policy["history"][-1]["topic"] = "different"
        self.policy["history"][-2]["case"] = "0"
        result = self.row()["comparisons"][0]
        self.assertEqual((result["pairs"], result["ambiguous"]), (1, 1))
        self.assertFalse(result["promote"])
        self.control["version"] = "other"
        self.assertEqual(self.row()["decision"], "wait")
        self.control["version"] = "demo-1"
        self.plan["workers"]["fixture-worker"]["ready"] = False
        self.assertEqual(self.row()["reasons"], ["control_ineligible"])
