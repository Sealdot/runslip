import argparse
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import codex_dispatch
import runqueue
import usage


def counts(inputs=100, cached=80, outputs=20):
    return {"input_tokens": inputs, "cached_input_tokens": cached, "output_tokens": outputs,
            "reasoning_output_tokens": 8, "total_tokens": inputs + outputs}


def cli_events(session="abc", **fields):
    return [{"type": "thread.started", "thread_id": session}, {"type": "turn.started"},
            {"type": "item.completed", "item": {"text": "private text"}},
            {"type": "turn.completed", "usage": {**counts(), **fields}}]


def snapshot(total, last):
    return {"type": "event_msg", "payload": {"type": "token_count", "info": {
        "total_token_usage": total, "last_token_usage": last}}}


class UsageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        parser = argparse.ArgumentParser()
        parser.add_argument("--db", default=str(self.root / "missing.db"))
        usage.add_commands(parser.add_subparsers())
        self.parse = parser.parse_args

    def log(self, events, name="log"):
        path = self.root / name
        path.write_bytes(b"".join((json.dumps(item) + "\n").encode() for item in events))
        return path

    def report(self, *args):
        ns = self.parse(args)
        return ns.provider_handler(ns)

    def test_separate_baseline_cannot_double_count_a_session(self):
        a = "execution=" + str(self.log(cli_events(), "old"))
        b = "execution=" + str(self.log(cli_events("new", output_tokens=10, total_tokens=110), "new"))
        pair = self.report("usage", "--baseline-log", a, "--log", b, "--scope", "test")
        self.assertEqual(pair["delta"]["total_tokens"], -10)
        self.assertEqual(pair["delta"]["uncached_input_tokens"], 0)
        self.assertFalse(pair["changed_roles"])
        for args in [("--log", a, "--scope", "test"), ("--log", b), ("--scope", "test")]:
            with self.assertRaises(ValueError):
                self.report("usage", "--baseline-log", a, *args)

    def test_declared_roles_and_exact_duplicates_without_ledger_or_output_text(self):
        first = self.log(cli_events())
        other = self.log(cli_events("second", cached_input_tokens=None), "other")
        result = self.report("usage", "--log", f"coordination={first}", "--log", f"coordination={first}",
                             "--log", f"review={other}")
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["total_tokens"], 240)
        self.assertIsNone(result["cached_input_tokens"])
        self.assertIsNone(result["uncached_input_tokens"])
        self.assertEqual(result["by_role"]["coordination"]["uncached_input_tokens"], 20)
        self.assertEqual(result["by_role"]["review"]["output_tokens"], 20)
        self.assertNotIn("private text", json.dumps(result))
        self.assertNotIn(str(first), json.dumps(result))
        with self.assertRaises(ValueError):
            usage.log_usage([f"coordination={first}", f"retry={first}"])
        with self.assertRaises(sqlite3.Error):
            self.report("usage")
        self.assertFalse((self.root / "missing.db").exists())

    def test_rollout_snapshots_are_not_summed_and_must_reconcile(self):
        a = snapshot(counts(), counts())
        second = snapshot(counts(140, 110, 30), counts(40, 30, 10))
        events = [{"type": "session_meta", "payload": {"id": "fixture"}}, a, a,
                  {"type": "event_msg", "payload": {"type": "token_count", "info": None}}, second]
        report = usage.log_usage([f"execution={self.log(events)}"])
        self.assertEqual(report["total_tokens"], 170)
        self.assertEqual(report["uncached_input_tokens"], 30)
        for broken in (events + [a], [events[0], second], events + [events[0]]):
            with self.assertRaises(ValueError):
                usage.log_usage([f"execution={self.log(broken)}"])

    def test_ambiguous_or_missing_measurements_do_not_report_zero(self):
        bad = [cli_events(input_tokens=True), cli_events(cached_input_tokens=101),
               cli_events(total_tokens=20), cli_events(output_tokens=-1),
               cli_events() + [cli_events()[-1]], cli_events() + [{"type": "turn.started"}],
               cli_events()[:-1], [{"type": "turn.failed"}], []]
        for events in bad:
            with self.subTest(events=events), self.assertRaises(ValueError):
                usage.log_usage([f"coordination={self.log(events)}"])
        path = self.log(cli_events())
        with path.open("ab") as stream:
            stream.write(b'{"type":"turn.st')
        with self.assertRaises(ValueError):
            usage.log_usage([f"execution={path}"])

    def test_empty_manual_and_missing_dispatch_accounting(self):
        db = runqueue.connect(":memory:")
        self.addCleanup(db.close)
        runqueue.apply(db, dict(type="plan", id="a", project="a", goal="task", reviewer="qa"))
        self.assertEqual(usage.project_usage(db, "a")["total_tokens"], 0)
        runqueue.apply(db, dict(type="start", id="s", project="a", worker="codex"))
        result = usage.project_usage(db, "a")
        self.assertEqual(result["attempts"], 1)
        self.assertIsNone(result["total_tokens"])

    @unittest.skipUnless(os.name == "posix", "POSIX dispatch receipts")
    def test_dispatch_receipts_retry_replay_and_changed_evidence(self):
        # PATH includes only the local fixture. No network or AI client is used.
        fake = self.root / "codex"
        fake.write_text("#!" + sys.executable + "\n" +
                        "import sys, json\n"
                        "from pathlib import Path\n"
                        "task = sys.stdin.read()\n"
                        "Path(sys.argv[sys.argv.index('-o') + 1]).write_text('answer')\n"
                        "print(json.dumps({'type':'thread.started','thread_id':task}))\n"
                        "print(json.dumps({'type':'turn.completed','usage':" + repr(counts()) + "}))\n")
        fake.chmod(0o700)
        path = self.root / "queue.db"
        db = runqueue.connect(path)
        self.addCleanup(db.close)
        runqueue.apply(db, dict(type="plan", id="a", project="a", goal="task", reviewer="qa"))
        with patch.dict(os.environ, {"PATH": str(self.root)}):
            for run in ("first", "second", "second"):
                result = codex_dispatch.dispatch(db, "a", run, self.root, run)
                self.assertEqual(result["status"], "succeeded")
                if run == "first":
                    runqueue.apply(db, dict(type="interrupt", id="stop", project="a", run=run, reason="rework"))
        before = db.total_changes
        result = usage.project_usage(db, "a")
        self.assertEqual(db.total_changes, before)
        self.assertEqual(result, self.report("--db", str(path), "usage", "--project", "a"))
        self.assertEqual([result], self.report("--db", str(path), "usage")["projects"])
        self.assertEqual(result["total_tokens"], 240)
        self.assertEqual(result["by_role"]["retry"]["total_tokens"], 120)
        self.assertEqual(result["by_role"]["execution"]["output_tokens"], 20)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["cached_input_tokens"], 160)
        self.assertEqual(result["uncached_input_tokens"], 40)
        with self.assertRaises(ValueError):
            self.report("--db", str(path), "usage", "--project", "unknown")
        directory = Path(codex_dispatch._record(db, "first")["directory"])
        event_file = directory / "events.jsonl"
        original = event_file.read_bytes()
        event_file.write_bytes(original.replace(b'100', b'101'))
        missing = usage.project_usage(db, "a")
        self.assertIsNone(missing["total_tokens"])
        self.assertEqual(missing["measured_attempts"], 1)
        event_file.write_bytes(original)
        receipt = directory / "receipt.json"
        receipt.write_bytes(receipt.read_bytes() + b"\n")
        self.assertIsNone(usage.project_usage(db, "a")["total_tokens"])
