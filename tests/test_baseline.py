"""Acceptance contract for the fixed v0.1.1 Atlas/Birch and cost fixtures."""

import hashlib
import json
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path

from runqueue import QueueError, apply, connect, history, replay


ROOT = Path(__file__).resolve().parents[1]
CONTRACT = json.loads((ROOT / "evaluation/baseline-v0.1.1.json").read_text(encoding="utf-8"))


class BaselineTests(unittest.TestCase):
    def test_queue_acceptance_contract(self):
        path = ROOT / "examples/two-projects.json"
        self.assertEqual(hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
                         CONTRACT["queue_fixture_sha256_lf"])
        events = json.loads(path.read_bytes())
        with closing(connect(":memory:")) as db:
            for event in events:
                if event["id"] in ("proof-2", "review-2"):
                    event = dict(event, candidate="demo-v1")
                apply(db, event)
                state = replay(db)
                if event["id"] == "give-1":  # Q01
                    self.assertEqual((state.head(), state.resources), ("atlas", {}))
                if event["id"] == "atlas-relay":  # Q04
                    stale = dict(id="old-claim", type="acquire", project="atlas", run="atlas-r2", resource="test-device")
                    with self.assertRaises(QueueError):
                        apply(db, stale)
                    self.assertEqual(state.snapshot(), replay(db).snapshot())
                if event["id"] == "proof-2":  # Q02
                    before = list(history(db))
                    with self.assertRaises(QueueError):
                        apply(db, dict(events[6], id="late", decision="accepted"))
                    self.assertEqual(before, list(history(db)))
                if event["id"] == "review-2":  # Q03
                    self.assertEqual(state.head(), "birch")
                    self.assertEqual(apply(db, event)[0], 0)

    def test_seeded_simulation_including_reversals(self):
        output = subprocess.check_output([sys.executable, "-S", str(ROOT / "evaluation/coordination_model.py"),
                                          "--seed", "42", "--batches", "5"])
        for name, expected in CONTRACT["mean_minutes_per_batch"].items():
            batches = json.loads(output)["scenarios"][name]["batches"]
            actual = [round(sum(b[key] for b in batches) / len(batches), 2)
                      for key in ("manual_minutes", "runslip_minutes")]
            self.assertEqual(actual, expected, name)
