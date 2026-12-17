"""Fictional projects only. No real relay, related project or external tool required."""

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from discovery import discover
from value_report import report


ROOT = Path(__file__).resolve().parents[1]
EARLY = "2026-01-01T05:00:00Z"
NOW = "2026-01-01T05:01:00Z"
LATER = "2026-01-01T05:02:00Z"


class LocalTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = self.root / 'local.sqlite'

    def write(self, name, data):
        path = self.root / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def cli(self, *args, ok=True):
        proc = subprocess.run([sys.executable, "-S", ROOT / 'runqueue.py', '--db', self.db, *args],
                              cwd=self.root, capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(proc.returncode, 0 if ok else 2, proc.stderr)
        self.assertNotIn('Traceback', proc.stderr)
        if ok and '--out' not in args and '--format' not in args:
            return json.loads(proc.stdout)
        return proc.stdout


class RelayTest(LocalTest):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.root / "atlas", self.root / "birch"
        self.scope = dict(version=1, shared=[str(self.root)], projects={
            "a": dict(roots=[str(self.a)], threads=["ta"]),
            "b": dict(roots=[str(self.b)], threads=["tb"])})
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("CREATE TABLE jobs(id TEXT PRIMARY KEY, project TEXT, phase TEXT, body TEXT);"
                             "CREATE TABLE events(job TEXT, phase TEXT);")

    def add(self, job, folder, thread=None, bound=None, state='closed'):
        body = dict(card=dict(id=job, project=str(folder)), note='private memo')
        if thread:
            body["binding"] = dict(thread=thread, project=str(bound))
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO jobs VALUES(?,?,?,?)", (job, str(folder), state, json.dumps(body)))
            db.executemany("INSERT INTO events VALUES(?,?)", [(job, step) for step in
                           ('running', 'review', 'review', 'watching')])

    def test_distinct_jobs_correct_root_or_verified_binding_and_cursor(self):
        self.add("first", self.a)
        self.add("child", self.b / 'export' / 'α')
        self.add("shared", self.root, 'ta', self.a)
        self.add("other", self.root / 'atlas-other')
        self.add("abandoned", self.a, state='cancelled')
        before = self.db.read_bytes()
        args = ["relay-discover", self.write("scope.json", self.scope), "--after"]
        r = self.cli(*args, '0')
        self.assertEqual([i["match"] for i in r["candidates"]], ["exact", "descendant", "binding"])
        self.assertNotIn("private memo", str(r))
        self.assertEqual(r["unresolved"], [])
        self.assertEqual(self.cli(*args, str(r["through"]))["candidates"], [])
        self.assertIn("候选单", self.cli(*args, '0', '--format', 'text', '--lang', 'zh'))
        self.cli(*args, '9999', ok=False)
        self.assertEqual(before, self.db.read_bytes())

    def test_unknown_or_conflicting_bindings_never_assigned(self):
        self.add("no-map", self.root)
        self.add("unrelated", self.root, 'other', self.b)
        self.add("wrong", self.root, 'ta', self.b)
        self.add("wrong-root", self.a, 'tb', self.b)
        data = discover(self.db, self.scope, 0)
        self.assertFalse(data["candidates"])
        self.assertEqual(len(data["unresolved"]), 4)
        self.assertNotIn('unrelated', str(data))
        self.scope["projects"]["a"]["threads"].append("tb")
        with self.assertRaises(ValueError):
            discover(self.db, self.scope, 0)

    def test_untrusted_sibling_and_path_escape(self):
        self.a.mkdir()
        self.b.mkdir()
        self.add('escape', self.a / '..' / 'outside')
        self.add('nested', self.a / 'inner')
        self.scope["projects"]["b"]["roots"].append(str(self.a / 'inner'))
        data = discover(self.db, self.scope, 0)
        self.assertEqual(data["candidates"], [])
        self.assertEqual(data["unresolved"], [dict(event=7, reason="ambiguous_root")])


class RelatedTest(LocalTest):
    def setUp(self):
        super().setUp()
        self.doc = self.root / "notes.md"
        self.doc.write_text("# Offline\nRead on a train", encoding="utf-8")
        self.spec = dict(version=1, delivery=str(self.doc))
        self.index = dict(self.spec, project="demo", sections={"Offline": {"terms": ["train"], "topics": ["reader"]}},
                          receipts=[])
        self.rec = dict(project="demo", job="new", rev=2, phase="returned", topic="viewer",
                        summary="Train mode works", files={})

    def run_check(self, spec, *opts, ok=True):
        return self.cli("handoff", "--preflight", self.write("spec.json", spec),
                        "--related", self.write("index.json", self.index), "--check-root", self.root,
                        *opts, ok=ok)

    def test_missing_topic_arrival_during_edit_without_false_assignment(self):
        self.index["receipts"] = [dict(self.rec, phase="running", rev=1),
                                  dict(self.rec, job="same-folder", project="foreign"),
                                  dict(self.rec, job="not-about-document", summary="Artwork updated")]
        start = self.run_check(self.spec, "--draft")
        self.assertEqual(self.run_check(start)["review_count"], 0)
        self.index["receipts"] += [self.rec, self.rec]
        r = self.run_check(start, "--next")
        self.assertEqual(r["coverage"], dict(project="demo", selected=0, related=1, unresolved=1))
        self.assertEqual(r["items"][0]["reasons"], ["related_receipt"])
        self.assertIn("Offline", r["items"][0]["scope"])
        self.assertNotIn("same-folder", str(r))
        self.assertFalse(self.db.exists())
        draft = self.run_check(start, "--draft")
        draft["checks"]["new"]["defer"] = "A different reader."
        self.assertEqual(self.run_check(draft)["review_count"], 0)
        self.assertEqual(self.run_check(draft, "--draft"), draft)
        self.assertIn("清单外关联", self.run_check(draft, "--format", "text", "--lang", "zh"))
        self.cli("handoff", "--preflight", self.write("bound.json",draft), ok=False)
        self.index["receipts"].append(dict(self.rec, rev=3))
        self.assertIn("receipt_changed", self.run_check(draft)["items"][0]["reasons"])
        self.index["receipts"].append(dict(self.rec, rev=4, phase="cancelled"))
        self.assertIn("receipt_missing", self.run_check(draft)["items"][0]["reasons"])
        self.assertEqual(self.run_check(self.spec)["review_count"], 0)

    def test_bind_scope_version_and_file_checks(self):
        self.index["receipts"] = [dict(self.rec, summary="unrelated wording", topic="reader",
                                       files={str(self.doc): hashlib.sha256(b'old').hexdigest()})]
        draft = self.run_check(self.spec, "--draft")
        draft["checks"]["new"]["keep"] = "# Offline"
        self.assertIn("files_unverified", self.run_check(draft)["items"][0]["reasons"])
        self.index["project"] = "different"
        self.run_check(draft, ok=False)
        self.index["project"] = "demo"
        self.index["receipts"].append(self.rec)
        self.run_check(self.spec, ok=False)
        self.index["delivery"] = str(self.root / 'other')
        self.run_check(self.spec, ok=False)

    def test_explicit_selection_is_authoritative(self):
        self.index['receipts'] = [self.rec]
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TABLE jobs (id,rev,phase,body)")
        data = self.run_check(dict(self.spec, topics={"new": "existing"}), "--relay")
        self.assertEqual(data["coverage"]["related"], 0)
        self.assertEqual(data["items"][0]["reasons"], ["receipt_missing"])

    def test_empty_unreadable_draft_cannot_suggest_a_clean_check(self):
        self.doc.unlink()
        self.run_check(self.spec, ok=False)

    def test_out_of_order_revisions_and_conflict_in_older_receipt(self):
        self.index["receipts"] = [dict(self.rec, rev=3, phase="blocked"), self.rec]
        self.assertEqual(self.run_check(self.spec)["review_count"], 0)
        self.index["receipts"].append(dict(self.rec, summary="Different"))
        self.run_check(self.spec, ok=False)


class ValueTest(LocalTest):
    def setUp(self):
        super().setUp()
        self.case = dict(project="A", goal="offline-v1", decision="ship", cohort="same_tool",
                         baseline=dict(plan="ship", success="Reconnect after offline use", source="draft", at=EARLY))
        self.result = dict(at=LATER, evidence="dropout report", action="hold", proof="issue 3", reason="data loss",
                           review="owner note 5", effect="improved", safety="clear", found_by="editor",
                           milestones={"discovered": NOW, "taken": NOW},
                           metrics=dict(reminders=0, repeated_explanations=0, relays=0, repeat_confirmations=0,
                                        choices=1, baseline_contacts=1, coordination_seconds=33))

    def test_preserve_unknowns_and_separate_contact_impact(self):
        active = dict(self.case, result=self.result)
        payload = [self.case, active, active, dict(self.case, decision="pending"),
                   dict(active, decision="older",cohort="replay"), dict(active, decision="late",cohort="backfill")]
        r = self.cli("value-report", self.write("observations.json", dict(version=1, decisions=payload)))
        self.assertEqual(len(r["decisions"]), 4)
        g = r["cohorts"]["same_tool"]
        self.assertEqual(g["effects"], dict(improved=1, unchanged=0, worse=0, unknown=1))
        self.assertEqual(g["registered"], 2)
        self.assertEqual(g["contact_delta"], -1)
        self.assertIsNone(g["coordination_delta_seconds"])
        self.assertEqual(g["before_prompt"]["taken"]["observed"], 0)
        self.assertEqual(r["cohorts"]["replay"]["registered"], 0)
        self.assertEqual(r["cohorts"]["backfill"]["registered"], 0)
        self.assertNotIn("acceptance", r["decisions"][0]["result"])
        self.assertFalse(self.db.exists())

    def test_time_pairs_and_unregistered_results(self):
        result = dict(self.result, metrics={"baseline_seconds": 12, "coordination_seconds": 35})
        second = dict(self.case, decision="post hoc", result=result)
        del second["baseline"]
        g = report([dict(self.case, result=result), second])["cohorts"]["same_tool"]
        self.assertEqual((g["records"], g["registered"], g["excluded"]), (2, 1, 1))
        self.assertEqual(g["coordination_delta_seconds"], 23)
        self.assertIsNone(g["contact_delta"])
        self.assertEqual(g["time_pairs"], 1)

    def test_no_improvement_without_effective_change_or_prior_proof(self):
        for update, expected in [({"proof": None}, "unknown"), ({"action":"ship"}, "unchanged"),
                                 ({"found_by":None}, "unknown"), ({"milestones":{"discovered":EARLY}}, "unknown"),
                                 ({"safety":"incident"}, "unknown"), ({"at":EARLY, "milestones":{}}, "unknown")]:
            result = {k:v for k,v in dict(self.result, **update).items() if v is not None}
            row = report([dict(self.case, result=result)])["decisions"][0]
            self.assertEqual(row["verified_effect"], expected)
        with self.assertRaises(ValueError):
            report([self.case, dict(self.case, cohort="cross_tool")])
        with self.assertRaises(ValueError):
            report([dict(self.case, result=dict(self.result, metrics={"relays":True}))])

    def test_cross_tool_requires_actual_receiver_and_distinct_tools(self):
        for name, milestones, expected in [('a',dict(taken=NOW),"unknown"),('b',{},"unknown"),
                                          ('b',dict(taken=NOW,prompt=LATER),"improved")]:
            result = dict(self.result, from_tool="A", to_tool=name, milestones=dict(milestones, discovered=NOW))
            data = report([dict(self.case, cohort="cross_tool", result=result)])
            self.assertEqual(data["decisions"][0]["verified_effect"], expected)
        self.assertTrue(data["decisions"][0]["before_prompt"]["taken"])

    def test_registration_is_new_timestamped_file_only(self):
        del self.case["baseline"]["at"]
        file = self.write("plan.json", dict(version=1, decisions=[self.case]))
        out = self.root / "start.json"
        self.cli("value-report", file, "--register", "--out", out)
        before = out.read_bytes()
        self.assertIn("at", json.loads(before)["decisions"][0]["baseline"])
        self.cli("value-report", file, "--register", "--out", out, ok=False)
        self.cli("value-report", out, "--register", "--out", file, ok=False)
        self.assertEqual(before, out.read_bytes())
        self.assertIn("事前登记", self.cli("value-report",out,"--format","text","--lang","zh"))


class ThreadEvidenceTest(LocalTest):
    def setUp(self):
        super().setUp()
        self.case = dict(project="atlas", goal="offline-v2", decision="ship")
        self.ask = dict(stage="request", thread="a", turn="a1", item="ask", target="b",
                        goal=self.case["goal"], decision=self.case["decision"])
        self.reply = dict(stage="reply", thread="b", turn="b1", item="answer", request="ask")
        self.read = dict(stage="read", thread="a", turn="a1", item="opened", request="ask")
        self.plan = dict(self.read, stage="planned", item="plan")
        self.run = dict(self.read, stage="executed", item="run", turn="a2")
        self.data = dict(version=1, threads={"a": "atlas", "b": "birch", "c": "clover"},
                         events=[self.ask, self.reply, self.read, self.plan])

    def test_incremental_readback_deduplicates_without_claiming_results(self):
        start = self.write("start.json", self.data)
        updates = self.write("next.json", dict(self.data, events=[
            self.run, self.run, self.read, dict(self.read, item="opened-again")]))
        first = self.cli("value-report", "--threads", start)
        self.assertEqual(first["exchanges"][0]["stage"], "planned")
        args = ["value-report", "--threads", updates, "--threads", start, "--threads", start]
        data = self.cli(*args)
        link, = data["exchanges"]
        self.assertEqual(link["stage"], "executed")
        self.assertEqual(len(link["evidence"]["read"]), 2)
        self.assertEqual(len(link["evidence"]["executed"]), 1)
        self.assertEqual(link["target_project"], "birch")
        row, = data["decisions"]
        self.assertEqual((row["cohort"], row["verified_effect"]), ("same_tool", "unknown"))
        self.assertFalse(row["eligible"])
        self.assertNotIn("result", row)
        self.assertEqual(data["cohorts"]["same_tool"]["registered"], 0)
        self.assertIn("原项目已执行", self.cli(*args, "--lang", "zh", "--format", "text"))
        self.assertIn("Executed", self.cli(*args, "--format", "text"))
        self.assertFalse(self.db.exists())

    def test_wait_for_return_without_counting_unread_replies(self):
        for length, stage in [(1, "request"), (2, "reply")]:
            data = report([], [dict(self.data, events=self.data["events"][:length])])
            self.assertEqual(data["exchanges"][0]["stage"], stage)
            self.assertFalse(data["cohorts"])
            self.assertFalse(data["decisions"])

    def test_author_record_is_preserved_across_requests_and_register_is_separate(self):
        more = [dict(self.ask, item="ask2"), dict(self.reply, item="two", request="ask2"),
                dict(self.read, item="back", request="ask2")]
        snapshot = dict(self.data, events=more + self.data["events"])
        case = dict(self.case, cohort="cross_tool", baseline=dict(plan="recheck", success="works",
                    source="draft", at=EARLY), result=dict(at=NOW, delivery="review notes"))
        before = report([case])
        after = report([case], [snapshot])
        self.assertEqual(len(after.pop("exchanges")), 2)
        self.assertEqual(after, before)
        self.assertEqual(len(report([], [snapshot])["decisions"]), 1)
        for cohort in ("exercise", "backfill", "replay"):
            with self.assertRaises(ValueError):
                report([dict(case, cohort=cohort)], [snapshot])
        plan = self.write("plan.json", dict(version=1, decisions=[dict(self.case, cohort="same_tool",
                          baseline=dict(plan="recheck", success="works", source="draft"))]))
        dest = self.root / "unwritten.json"
        self.cli("value-report", plan, "--threads", self.write("links.json", snapshot),
                 "--register", "--out", dest, ok=False)
        self.assertFalse(dest.exists())
        self.cli("value-report", ok=False)

    def test_reject_misattribution_and_raw_message_fields(self):
        for events in (
            [self.reply], [self.ask, self.read], [self.ask, self.reply, self.run],
            [self.ask, dict(self.reply, thread="c")],
            [self.ask, self.reply, dict(self.read, thread="b", turn="b2")],
            [self.ask, self.reply, self.read, dict(self.run, thread="c")],
            [dict(self.ask, target="a")], [dict(self.ask, target="d")],
            [self.ask, dict(self.ask, decision="other")], [self.ask, dict(self.reply, turn="a1")],
            [dict(self.ask, prompt="private contents")], [dict(self.ask, stage="approved")],
            [None], [self.ask, dict(self.reply, turn="")],
        ):
            with self.subTest(events=events), self.assertRaises(ValueError):
                report([], [dict(self.data, events=events)])
        with self.assertRaises(ValueError):
            report([], [self.data, dict(self.data, threads={"a":"different"}, events=[])])
