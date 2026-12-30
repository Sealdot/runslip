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
from value_report import next_view, report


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

    def test_token_comparisons_need_both_measurements_and_live_evidence(self):
        metrics = dict(cached_input_tokens=8, uncached_input_tokens=2, output_tokens=5,
                       baseline_cached_input_tokens=7, baseline_uncached_input_tokens=9, baseline_output_tokens=4)
        complete = dict(self.case, result=dict(self.result, metrics=metrics))
        replay = dict(complete, cohort="replay", decision="replay")
        other = dict(complete, result=dict(complete["result"], safety="unknown"), decision="other")
        data = report([complete, complete, replay, other])["cohorts"]
        self.assertEqual(data["same_tool"]["token_pairs"], 1)
        self.assertEqual(data["same_tool"]["token_delta"]["uncached_input_tokens"], -7)
        self.assertIsNone(data["replay"]["token_delta"])
        metrics.pop("output_tokens")
        self.assertIsNone(report([complete])["cohorts"]["same_tool"]["token_delta"])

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


class NextValueTest(LocalTest):
    def setUp(self):
        super().setUp()
        self.key = dict(project="atlas", goal="offline-v2", decision="ship")
        self.baseline = dict(plan="claim support", success="reopen offline", source="draft 2")
        self.case = dict(self.key, cohort="same_tool", baseline=dict(self.baseline, at=EARLY))
        self.fact = dict(self.key, evidence="check-7@2", basis="check-7@2", owner="reader team",
                         reason="only export tested")
        self.gap = dict(self.fact, state="gap", next="try the original file offline")
        self.question = dict(self.fact, state="authorize", question="Allow device access?",
                             if_wait="device check remains blocked")

    def test_register_then_preview_leaves_files_ledger_and_measures_unchanged(self):
        plan = dict(self.case, baseline=self.baseline)
        path = self.write("plan.json", dict(version=1, decisions=[plan]))
        start = self.root / "start.json"
        self.cli("value-report", path, "--register", "--out", start)
        signals = self.write("signals.json", dict(version=1, signals=[self.gap]))
        originals = [p.read_bytes() for p in (start, signals)]
        before = self.cli("value-report", start)
        args = ["value-report", start, "--next"]
        quiet = self.cli(*args)
        self.assertEqual(quiet["unverified_count"], 1)
        self.assertIsNone(quiet["recommendation"])
        self.assertFalse(quiet["user_decisions"])
        args.extend(["--signals", signals])
        data = self.cli(*args)
        self.assertTrue(data["advisory_only"])
        self.assertNotIn("cohorts", data)
        self.assertEqual(data["recommendation"], dict(self.gap, plan="claim support",
                                                      source="draft 2", until="reopen offline"))
        self.assertIn("First recommendation", self.cli(*args, "--format", "text"))
        self.assertEqual(before, self.cli("value-report", start))
        self.assertFalse(self.db.exists())
        self.cli(*args, "--out", start, ok=False)
        self.assertEqual(originals, [p.read_bytes() for p in (start, signals)])

    def test_one_action_in_registration_order_and_only_genuine_user_questions(self):
        cases = [self.case, dict(self.case, project="birch", cohort="cross_tool"),
                 dict(self.case, decision="scope"), dict(self.case, goal="offline-v3")]
        signals = [dict(self.gap, goal="offline-v3", next="other check"),
                   dict(self.question, decision="scope", state="decide", question="Limit support?"),
                   dict(self.gap, project="birch", owner="Birch tester"), self.question]
        start = self.write("start.json", dict(version=1, decisions=cases))
        args = ["value-report", start, "--next", "--signals", self.write("s.json", dict(version=1, signals=signals))]
        data = self.cli(*args)
        self.assertEqual(data["gap_count"], 2)
        self.assertEqual(data["recommendation"]["owner"], "Birch tester")
        self.assertEqual([r["state"] for r in data["user_decisions"]], ["authorize", "decide"])
        body = self.cli(*args, "--format", "text", "--lang", "zh")
        self.assertEqual(body.count("首选建议"), 1)
        self.assertNotIn("other check", body)
        for phrase in ("需用户决定", "Birch tester", "reopen offline", "Limit support?", self.question["if_wait"]):
            self.assertIn(phrase, body)
        only = next_view([self.case], [self.question])
        self.assertEqual(only["recommendation"], only["user_decisions"][0])

    def test_missing_signals_are_unknown_even_alongside_a_verified_gap(self):
        cases = [self.case, dict(self.case, project="birch"), dict(self.case, project="clover")]
        start = self.write("start.json", dict(version=1, decisions=cases))
        signals = self.write("signals.json", dict(version=1, signals=[self.gap]))
        for missing, flags in ((3, []), (2, ["--signals", signals])):
            args = ["value-report", start, "--next", *flags]
            data = self.cli(*args)
            self.assertEqual(data["unverified_count"], missing)
            self.assertFalse(data["user_decisions"])
            body = self.cli(*args, "--format", "text", "--lang", "zh")
            self.assertIn(f"未核实 {missing} 项", body)
            self.assertIn("尚不能判断", body)
            self.assertNotIn("暂无需追加", body)
            self.assertEqual(body.count("首选建议"), 3 - missing)
            self.assertIn(f"{missing} unverified", self.cli(*args, "--format", "text"))

    def test_do_not_reopen_or_reuse_a_judgment_after_revision_change(self):
        for state, proof in (("handled", "action:revision-3"), ("handled", "decision:review-4"),
                             ("running", "run:device-42")):
            fact = dict(self.fact, state=state, proof=proof)
            data = next_view([self.case], [fact])
            self.assertIsNone(data["recommendation"])
            self.assertEqual(data["user_decisions"], [])
            self.assertEqual(data["inactive"], [fact])
            for signals in ([fact, self.question], [self.gap, fact], [dict(fact, evidence="check-7@3")]):
                with self.subTest(signals=signals), self.assertRaises(ValueError):
                    next_view([self.case], signals)
        fresh = dict(self.gap, evidence="check-7@3", basis="check-7@3")
        self.assertEqual(next_view([self.case], [fresh])["recommendation"]["evidence"], "check-7@3")

    def test_wait_or_stop_gives_revisit_condition_without_an_action(self):
        start = self.write("start.json", dict(version=1, decisions=[self.case]))
        for state in ("wait", "stop"):
            fact = dict(self.fact, state=state, trigger="new device record")
            args = ["value-report", start, "--next", "--signals", self.write("s.json", dict(version=1, signals=[fact]))]
            self.assertIsNone(self.cli(*args)["recommendation"])
            body = self.cli(*args, "--format", "text", "--lang", "zh")
            self.assertIn(fact["trigger"], body)
            self.assertNotIn("首选建议", body)

    def test_fail_closed_on_unknown_conflicting_or_incomplete_evidence(self):
        for update in (dict(project="birch"), dict(goal="offline-v3"), dict(decision="other"),
                       dict(basis="check-7@1"), dict(evidence="check", basis="check"),
                       dict(owner=" "), dict(reason=None), dict(next=["command"]), dict(command="send"),
                       dict(state="received"), dict(state="notified"), dict(state="improved"), dict(state=[])):
            with self.subTest(update=update), self.assertRaises(ValueError):
                next_view([self.case], [dict(self.gap, **update)])
        for fact in (None, dict(self.fact, state="running"), dict(self.fact, state="handled", proof="notified"),
                     dict(self.fact, state="running", proof="received:1"),
                     dict(self.fact, state="handled", proof="self:1"), dict(self.fact, state="decide"),
                     dict(self.fact, state="wait"), dict(self.fact, state="gap")):
            with self.subTest(fact=fact), self.assertRaises(ValueError):
                next_view([self.case], [fact])
        for records in ([], [self.case, self.case], [dict(self.case, result=dict(at=NOW))],
                        [dict(self.key, cohort="same_tool")], [dict(self.case, cohort="replay")]):
            with self.subTest(records=records), self.assertRaises(ValueError):
                next_view(records, [])
        with self.assertRaises(ValueError):
            next_view([self.case], [self.gap, self.gap])

    def test_signal_input_is_exclusive_and_strict(self):
        start = self.write("start.json", dict(version=1, decisions=[self.case]))
        path = self.write("s.json", dict(version=1, signals=[self.gap]))
        for flags in ([], ["--next", "--register"], ["--next", "--threads", path], ["--next", "--signals", path]):
            self.cli("value-report", start, "--signals", path, *flags, ok=False)
        for bad in (dict(version=True, signals=[]), dict(version=1, signals=[], command="run"),
                    dict(version=1, signals={})):
            self.cli("value-report", start, "--next", "--signals", self.write("bad.json", bad), ok=False)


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
