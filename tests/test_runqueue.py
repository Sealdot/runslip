import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

from runqueue import QueueError, apply, connect, history, replay


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "two-projects.json"


class QueueTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "state.sqlite3"
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        self.events = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.by_id = {event["id"]: event for event in self.events}

    def through(self, last):
        end = self.events.index(self.by_id[last]) + 1
        apply(self.db, self.events[:end])

    def test_return_does_not_advance_the_project(self):
        self.through("give-1")
        state = replay(self.db)
        self.assertEqual(state.resources, {})
        self.assertEqual(state.head(), "atlas")
        with self.assertRaises(QueueError):
            apply(self.db, self.by_id["birch-r1"])

    def test_review_is_bound_to_submission_candidate_and_reviewer(self):
        self.through("proof-2")
        current = self.by_id["review-2"]
        for changed in ({"submission": "proof-1"}, {"candidate": "demo-v1"},
                        {"reviewer": "worker"}, {"receipt": ""}):
            with self.subTest(changed=changed), self.assertRaises(QueueError):
                apply(self.db, {**current, **changed})
        self.assertEqual(replay(self.db).projects["atlas"]["phase"], "review")
        self.through("birch-r1")
        self.assertEqual(replay(self.db).head(), "birch")

    def test_new_evidence_on_same_candidate_requires_a_fresh_review(self):
        self.through("give-2")
        new_evidence = {**self.by_id["proof-2"], "candidate": "demo-v1"}
        apply(self.db, new_evidence)
        late_reply = {**self.by_id["review-1"], "id": "late", "decision": "accepted"}
        with self.assertRaises(QueueError):
            apply(self.db, late_reply)
        apply(self.db, {**self.by_id["review-2"], "candidate": "demo-v1"})
        self.assertEqual(replay(self.db).head(), "birch")

    def test_handoff_invalidates_old_attempt(self):
        self.through("atlas-relay")
        with self.assertRaises(QueueError):
            apply(self.db, {**self.by_id["proof-2"], "run": "atlas-r2"})
        state = replay(self.db)
        self.assertEqual(state.projects["atlas"]["worker"], "backup-worker")
        self.assertEqual(state.projects["atlas"]["last_review"]["decision"], "changes")

    def test_handoff_and_submission_require_resource_return(self):
        self.through("take-1")
        for event in (self.by_id["proof-1"], {**self.by_id["atlas-relay"], "run": "atlas-r1"},
                      {**self.by_id["take-1"], "id": "claim-again"}):
            with self.subTest(event=event["id"]), self.assertRaises(QueueError):
                apply(self.db, event)
        self.assertEqual(replay(self.db).resources, {"test-device": "atlas-r1"})

    def test_event_retries_survive_reopening(self):
        added, _ = apply(self.db, self.events)
        self.assertEqual(added, len(self.events))
        with closing(connect(self.path)) as other:
            self.assertEqual(apply(other, self.events)[0], 0)
            with self.assertRaises(QueueError):
                apply(other, {**self.by_id["plan-atlas"], "goal": "different goal"})
            note = {"id": "my-note", "type": "note", "project": "birch", "text": "try a smaller build"}
            apply(other, note)
        self.assertEqual(list(history(self.db, "birch"))[-1]["event"], note)
        self.assertEqual(replay(self.db).projects["atlas"]["phase"], "accepted")

    def test_invalid_event_rolls_back_whole_batch(self):
        with self.assertRaises(QueueError):
            apply(self.db, [self.by_id["plan-atlas"], self.by_id["birch-r1"]])
        self.assertEqual(list(history(self.db)), [])

    def test_concurrent_starts_only_admit_one_attempt(self):
        self.through("plan-birch")
        barrier = Barrier(2)

        def attempt(event_id):
            event = {**self.by_id["atlas-r1"], "id": event_id}
            barrier.wait(timeout=5)
            return subprocess.run(
                [sys.executable, str(EXAMPLE.parents[1] / "runqueue.py"), "--db", str(self.path), "apply", "-"],
                input=json.dumps(event), capture_output=True, text=True, timeout=10,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, ["start-a", "start-b"]))
        self.assertEqual(sorted(item.returncode for item in results), [0, 2])
        loser = next(item for item in results if item.returncode != 0)
        self.assertIn("not ready for a new attempt", loser.stderr)
        self.assertEqual(replay(self.db).projects["atlas"]["phase"], "working")


if __name__ == "__main__":
    unittest.main()
