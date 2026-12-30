import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import inbox
import review_packet
import runqueue


@unittest.skipUnless(os.name == "posix", "POSIX private inbox")
class InboxTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / "returns"
        self.folder.mkdir(mode=0o700)
        self.projects = {}
        for name in ("atlas", "birch"):
            work = self.root / name
            work.mkdir(mode=0o700)
            self.projects[name] = {"workspace": str(work)}
        self.db = runqueue.connect(":memory:")
        self.addCleanup(self.db.close)
        sample = Path(__file__).resolve().parents[1] / "examples/two-projects.json"
        self.events = json.loads(sample.read_text(encoding="utf-8"))
        runqueue.apply(self.db, self.events[:6])
        self.packet = review_packet.make_packet(self.db, "atlas")
        self.answer = dict(packet_id=self.packet["packet_id"], decision="accepted",
                           reviewer="gpt-review", source="review #3", receipt="Verified offline.")
        self.path = self.folder / (self.packet["packet_id"][7:] + ".json")

    def collect(self, **kwargs):
        return inbox.collect(self.db, self.folder, self.projects, "atlas", **kwargs)

    def write(self, item):
        self.path.write_text(json.dumps(item), encoding="utf-8")
        self.path.chmod(0o600)

    def pending(self):
        self.assertEqual(runqueue.replay(self.db).projects["atlas"]["phase"], "review")

    def test_wait_for_current_packet_then_collect_only_five_fields(self):
        self.write(self.answer)
        self.path.rename(self.path.with_name("unrelated.json"))
        self.assertEqual(self.collect(), {"pending": True, "filename": self.path.name})
        self.pending()
        self.write(self.answer)
        self.assertEqual(self.collect(), dict(pending=False, decision="accepted", added=1))
        self.assertEqual(runqueue.replay(self.db).head(), "birch")
        self.assertEqual(json.loads(self.path.read_bytes()), self.answer)
        with self.assertRaises(ValueError):
            self.collect()
        reviews = [r for r in runqueue.history(self.db) if r["event"]["type"] == "review"]
        self.assertEqual(len(reviews), 1)

    def test_complete_packet_changes_and_old_receipt_cannot_approve_new_submission(self):
        self.write(dict(self.packet, response=dict(self.answer, decision="changes")))
        self.assertEqual(self.collect(), dict(pending=False, decision="changes", added=1))
        runqueue.apply(self.db, self.events[7:12])
        new = self.collect()
        self.assertTrue(new["pending"])
        self.assertNotEqual(new["filename"], self.path.name)
        self.path = self.folder / new["filename"]
        for old in (self.answer, dict(self.packet, response=self.answer)):
            self.write(old)
            with self.assertRaises(ValueError):
                self.collect()
            self.pending()

    def test_incomplete_invalid_or_altered_review_is_never_imported(self):
        altered = dict(self.packet["context"], candidate="other")
        for value in (None, [], {}, {"response": self.answer},
                      dict(self.packet, response=self.answer, context=altered),
                      dict(self.answer, extra=True), dict(self.answer, packet_id="wrong"),
                      dict(self.answer, reviewer="author"), dict(self.answer, receipt=" "),
                      dict(self.answer, source=""), dict(self.answer, decision="okay")):
            self.write(value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.collect()
            self.pending()
        for raw in (b'{', b'{"source":"extra",' + json.dumps(self.answer).encode()[1:],
                    b' ' * (inbox.MAX_BYTES + 1)):
            self.path.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.collect()
            self.pending()

    def test_directory_permissions_ownership_and_all_workspace_boundaries(self):
        self.assertEqual(inbox.validate(self.folder, self.projects), self.folder)
        self.folder.chmod(0o750)
        with self.assertRaises(ValueError):
            self.collect()
        self.folder.chmod(0o700)
        with patch.object(inbox.os, "geteuid", return_value=os.geteuid() + 1):
            with self.assertRaises(ValueError):
                self.collect()
        link = self.root / "link"
        link.symlink_to(self.folder)
        link_parent = self.root / "birch" / "link"
        link_parent.symlink_to(self.root)
        inside = self.root / "birch" / "inbox"
        inside.mkdir(mode=0o700)
        for invalid in (self.root, inside, self.root / "birch", link):
            with self.subTest(path=invalid), self.assertRaises(ValueError):
                inbox.validate(invalid, self.projects)
        if os.geteuid() != 0:
            with self.assertRaises(ValueError):
                inbox.validate(link_parent / "returns", self.projects)
        self.pending()

    def test_reject_links_fifo_and_public_receipts(self):
        self.write(self.answer)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.collect()
        self.path.chmod(0o600)
        source = self.root / "answer"
        self.path.rename(source)
        self.path.symlink_to(source)
        with self.assertRaises(ValueError):
            self.collect()
        self.path.unlink()
        os.link(source, self.path)
        with self.assertRaises(ValueError):
            self.collect()
        self.path.unlink()
        os.mkfifo(self.path, 0o600)
        with self.assertRaises(ValueError):
            self.collect()
        self.pending()

    def test_directory_replacement_while_waiting_and_file_swap_while_reading(self):
        old = self.folder.stat()
        self.folder.rename(self.root / "prior")
        self.folder.mkdir(mode=0o700)
        self.write(self.answer)
        with self.assertRaises(ValueError):
            self.collect(identity=(old.st_dev, old.st_ino))
        self.pending()
        loads = json.loads

        def swap(raw, **kwargs):
            if kwargs.get("object_pairs_hook"):
                self.path.rename(self.root / "prior-receipt")
                self.write(self.answer)
            return loads(raw, **kwargs)

        with patch.object(inbox.json, "loads", side_effect=swap), self.assertRaises(ValueError):
            self.collect()
        self.pending()
