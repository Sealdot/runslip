import argparse
import copy
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from review_packet import add_commands, make_packet, record_response
from runqueue import QueueError, apply, connect, history, queue_id, replay


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "two-projects.json"


class ReviewPacketTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")
        self.addCleanup(self.db.close)
        self.events = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        self.by_id = {event["id"]: event for event in self.events}

    def event_range(self, first, last):
        start = self.events.index(self.by_id[first])
        end = self.events.index(self.by_id[last]) + 1
        return self.events[start:end]

    def pending(self):
        apply(self.db, self.event_range("plan-atlas", "proof-1"))
        return make_packet(self.db, "atlas")

    def answer(self, packet, decision="accepted"):
        packet["response"] = {
            "packet_id": packet["packet_id"],
            "reviewer": "gpt-review", "decision": decision,
            "source": "reviewer chat, message 1", "receipt": "Open the export in the target viewer.",
        }
        return packet

    def test_template_excludes_notes_and_needs_a_completed_response(self):
        packet = self.pending()
        apply(self.db, {"id": "private", "type": "note", "project": "atlas", "text": "private note"})
        self.assertEqual(packet, make_packet(self.db, "atlas"))
        self.assertNotIn("private note", json.dumps(packet))
        self.assertEqual(packet["context"], {
            "project": "atlas", "goal": self.by_id["plan-atlas"]["goal"], "reviewer": "gpt-review",
            "submission": "proof-1", "candidate": "demo-v1", "environment": "simulated",
            "evidence": "fixture: export created, viewer check missing", "previous_changes": [],
        })
        packet["response"]["decision"] = "accepted"
        with self.assertRaises(QueueError):
            record_response(self.db, packet)
        self.assertEqual(replay(self.db).projects["atlas"]["phase"], "review")

    def test_accepted_response_advances_once_and_conflicts_are_rejected(self):
        packet = self.answer(self.pending())
        result = record_response(self.db, packet)
        self.assertEqual(result["head"], "birch")
        self.assertEqual(result["added"], 1)
        self.assertEqual(record_response(self.db, packet), {**result, "added": 0})
        review = list(history(self.db, "atlas"))[-1]["event"]
        self.assertEqual(review["id"], result["review_id"])
        self.assertEqual(json.loads(review["receipt"]), {
            key: packet["response"][key] for key in ("source", "receipt")
        })

        for field, value in (("decision", "changes"), ("source", "another chat"), ("receipt", "new response")):
            with self.subTest(field=field), self.assertRaisesRegex(QueueError, "different content"):
                conflicting = copy.deepcopy(packet)
                conflicting["response"][field] = value
                record_response(self.db, conflicting)

    def test_old_packet_cannot_sign_same_candidate_with_new_evidence(self):
        packet = self.answer(self.pending())
        apply(self.db, self.event_range("review-1", "give-2"))
        apply(self.db, {**self.by_id["proof-2"], "candidate": "demo-v1"})
        latest = make_packet(self.db, "atlas")
        self.assertNotEqual(packet["packet_id"], latest["packet_id"])
        self.assertEqual(latest["context"]["previous_changes"], [{
            "submission": "proof-1", "candidate": "demo-v1", "receipt": self.by_id["review-1"]["receipt"],
        }])
        with self.assertRaisesRegex(QueueError, "current submission and candidate"):
            record_response(self.db, packet)
        with self.assertRaisesRegex(QueueError, "response is for a different review packet"):
            record_response(self.db, {**latest, "response": packet["response"]})
        self.assertEqual(record_response(self.db, self.answer(latest))["head"], "birch")

    def test_returned_feedback_carries_forward_and_old_receipt_is_idempotent(self):
        packet = self.answer(self.pending(), "changes")
        self.assertEqual(record_response(self.db, packet)["head"], "atlas")
        apply(self.db, self.event_range("atlas-r2", "proof-2"))
        latest = make_packet(self.db, "atlas")
        self.assertEqual(latest["context"]["previous_changes"], [{
            "submission": "proof-1", "candidate": "demo-v1", "source": packet["response"]["source"],
            "receipt": packet["response"]["receipt"],
        }])
        self.assertEqual(record_response(self.db, packet)["added"], 0)
        self.assertEqual(replay(self.db).projects["atlas"]["phase"], "review")

    def test_unbound_or_incomplete_responses_are_rejected(self):
        packet = self.answer(self.pending())
        changes = (
            ("context", "evidence", None), ("context", "evidence", "different evidence"),
            ("context", "candidate", "demo-v2"), ("context", "reviewer", "worker"),
            ("response", "reviewer", "worker"), ("response", "source", None),
            ("response", "receipt", " "), ("response", "decision", "approved"),
        )
        for section, field, value in changes:
            altered = copy.deepcopy(packet)
            if value is None:
                del altered[section][field]
            else:
                altered[section][field] = value
            with self.subTest(section=section, field=field, value=value), self.assertRaises(QueueError):
                record_response(self.db, altered)
        with self.assertRaisesRegex(QueueError, "Packet ID or context differs"):
            record_response(self.db, {**packet, "packet_id": "sha256:garbled"})
        self.assertEqual(replay(self.db).projects["atlas"]["phase"], "review")

    def test_separate_queues_with_identical_submissions_cannot_share_packets(self):
        packet = self.answer(self.pending())
        with closing(connect(":memory:")) as other:
            apply(other, self.event_range("plan-atlas", "proof-1"))
            with self.assertRaisesRegex(QueueError, "Packet ID or context differs"):
                record_response(other, packet)
            self.assertIsNone(queue_id(other, create=False))
            other_packet = make_packet(other, "atlas")
            self.assertEqual(other_packet["context"], packet["context"])
            self.assertNotEqual(other_packet["packet_id"], packet["packet_id"])
            with self.assertRaisesRegex(QueueError, "Packet ID or context differs"):
                record_response(other, packet)
            self.assertEqual(replay(other).projects["atlas"]["phase"], "review")

    def test_exported_file_and_response_survive_reopening_the_ledger(self):
        parser = argparse.ArgumentParser()
        add_commands(parser.add_subparsers(required=True))
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "state.sqlite3"
            output = Path(folder) / "packet.json"
            export = parser.parse_args(["review-export", "atlas", "--out", str(output)])
            ingest = parser.parse_args(["review-import", str(output)])
            with closing(connect(database)) as db:
                apply(db, self.event_range("plan-atlas", "proof-1"))
                exported = export.pilot_handler(db, export)
                raw = output.read_text(encoding="utf-8")
                packet = json.loads(raw)
                self.assertEqual(exported, {"packet_id": packet["packet_id"], "path": str(output)})
                with self.assertRaises(FileExistsError):
                    export.pilot_handler(db, export)
                self.assertEqual(output.read_text(encoding="utf-8"), raw)

            raw = json.dumps(self.answer(packet, "changes"))
            with closing(connect(database)) as db:
                output.write_text(raw.replace('"schema":', '"schema": 0, "schema":', 1), encoding="utf-8")
                with self.assertRaisesRegex(QueueError, "Duplicate review packet field schema"):
                    ingest.pilot_handler(db, ingest)
                output.write_text(raw, encoding="utf-8")
                self.assertEqual(ingest.pilot_handler(db, ingest)["added"], 1)

            with closing(connect(database)) as db:
                self.assertEqual(ingest.pilot_handler(db, ingest)["added"], 0)


if __name__ == "__main__":
    unittest.main()
