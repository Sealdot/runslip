import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import assignment
import fusion
from discovery import read_object


ROOT = Path(__file__).resolve().parents[1]


class FusionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "evidence"
        shutil.copytree(ROOT / "examples/fusion", self.root)
        self.brief = read_object(self.root / "brief.json")
        self.obs = read_object(self.root / "choices.json")

    def cli(self, *args, ok=True):
        cmd = [sys.executable, "-BS", ROOT / "runqueue.py", "--db", "no/queue.db", "fusion",
               "--check-root", self.root, *args]
        p = subprocess.run(cmd, cwd=self.root, capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(p.returncode, 0 if ok else 2, p.stderr)
        self.assertFalse((self.root / "no").exists())
        if not ok:
            self.assertNotIn("Traceback", p.stderr)
            self.assertFalse(p.stdout)
        return p.stdout

    def test_intake_preserves_strict_review_and_negative_requests(self):
        for brief, mode, hint in [("让不同 AI 各出一版", "collaborate", True),
                                  ("同题多解，择优融合后发布", "strict", True),
                                  ("Compare and merge drafts", "collaborate", True),
                                  ("不要同题多解，只改标题", None, False),
                                  ("Inspect the current draft", None, False)]:
            data = json.loads(subprocess.check_output(
                [sys.executable, "-BS", ROOT / "runqueue.py", "plan-draft", brief, "--auto"],
                cwd=self.root, encoding="utf-8", timeout=15))
            self.assertFalse(data["approved"])
            self.assertEqual(data.get("suggested_workflow") == "fusion", hint)
            if mode:
                self.assertEqual(data["mode"], mode)

    def test_assignment_has_one_shared_input_no_grants_and_ordered_integration(self):
        header = json.loads(self.cli("brief.json", "--plan", "--out", "plan.json"))
        self.assertFalse(header["approved"])
        plan = read_object(self.root / "plan.json")
        assignment.validate(plan)
        self.assertEqual(plan["workers"], {})
        a, b, compare, merge = plan["tasks"]
        self.assertFalse(assignment.overlap(a, b))
        self.assertEqual(a["files"], b["files"])
        self.assertEqual(a["accept"], b["accept"])
        self.assertNotIn("owner", a)
        self.assertEqual(compare["depends_on"], ["east", "west"])
        self.assertEqual(merge["depends_on"], ["compare"])
        self.assertEqual(compare["owner"], plan["lead"])
        self.assertEqual(merge["owner"], plan["lead"])
        self.assertNotIn("choices.json", json.dumps(plan))
        observed = dict(self.obs, kind="live", basis=header["basis"])
        fusion.record(self.brief, observed, self.root)
        (self.root / "input.txt").write_text("changed")
        self.assertFalse(assignment.verify_inputs(a["originals"], self.root))
        with self.assertRaisesRegex(ValueError, "basis"):
            fusion.record(self.brief, observed, self.root)

    def test_record_verify_and_never_reuse_changed_evidence(self):
        args = ("brief.json", "--record", "choices.json", "--out", "case.json")
        report = json.loads(self.cli(*args))
        self.assertEqual(json.loads(self.cli("case.json")), report)
        self.assertEqual(report["acceptance"], "unknown")
        self.assertEqual(report["user_outcome"], "unknown")
        self.assertEqual(len(report["groups"]["demo"]["contributions"]), 2)
        self.assertIn("未采用", self.cli("case.json", "--lang", "zh", "--format", "text"))
        self.assertIn("Skipped", self.cli("case.json", "--format", "text"))
        self.cli(*args, ok=False)
        self.cli("case.json", "case.json", ok=False)
        path = self.root / "case.json"
        snapshot = read_object(path)
        snapshot["observations"]["choices"][0]["why"] = "changed"
        (self.root / "other.json").write_text(json.dumps(snapshot))
        self.cli("other.json", ok=False)
        for name in ("input.txt", "east.txt", "final.txt", "check.txt"):
            file = self.root / name
            original = file.read_bytes()
            file.write_text("different build")
            self.cli("case.json", ok=False)
            file.write_bytes(original)

    def test_joint_feature_count_and_separate_samples(self):
        self.obs["choices"][0]["sources"].append("west")
        self.obs["choices"][1]["decision"] = "defer"
        self.obs["variants"]["east"]["metrics"] = {"cost_minor": 0, "evidence": "check.txt"}
        demo = fusion.record(self.brief, self.obs, self.root)
        old = fusion.record(dict(self.brief, revision="old"), dict(self.obs, kind="retrospective"), self.root)
        groups = fusion.summarize([demo, old])["groups"]
        self.assertEqual(set(groups), {"demo", "retrospective"})
        self.assertEqual(len(groups["demo"]["contributions"]), 1)
        self.assertEqual(groups["demo"]["contributions"][0]["workers"], ["example-east", "example-west"])
        self.assertNotIn("metrics", demo["observations"]["result"])

    def test_no_invented_or_ambiguous_inputs(self):
        for update in ({"variants":["a"]}, {"variants":["East","east"]}, {"variants":["a","merge"]},
                       {"inputs":["../input.txt"]}, {"inputs":["variants/1"]}):
            with self.assertRaises(ValueError):
                fusion.brief_plan(dict(self.brief, **update), self.root)
        for path, key, value in [
                ([], "kind", "live"), (["variants", "west"], "run", "draft-1"),
                (["variants", "west"], "artifact", "east.txt"), (["choices", 1], "sources", ["other"]),
                (["choices", 1], "feature", self.obs["choices"][0]["feature"]),
                (["choices", 0], "sources", []), (["choices", 0], "decision", "accepted"),
                (["result"], "artifact", "west.txt"), (["result"], "base", "missing"),
                (["result"], "metrics", {"elapsed_ms": True, "evidence":"check.txt"}),
                (["comparison"], "evidence", "../outside"), (["result"], "check", str(self.root / "check.txt"))]:
            obs = copy.deepcopy(self.obs)
            row = obs
            for field in path:
                row = row[field]
            row[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                fusion.record(self.brief, obs, self.root)

    def test_symlink_outside_scope(self):
        outside = self.root.parent / "outside"
        outside.write_text("private")
        try:
            (self.root / "alias").symlink_to(outside)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.obs["result"]["check"] = "alias"
        with self.assertRaises(ValueError):
            fusion.record(self.brief, self.obs, self.root)

    def test_followup_needs_both_builds_and_preserves_original(self):
        self.cli("brief.json", "--record", "choices.json", "--out", "first.json")
        files = read_object(self.root / "first.json")["files"]
        note = dict(version=1, base_sha256=files["east.txt"], result_sha256=files["final.txt"],
                    before=dict(observation="asked about offline", evidence="notes.txt"),
                    after=dict(observation="found the button", evidence="notes.txt"))
        path = self.root / "note.json"
        (self.root / "notes.txt").write_text("fictional paired observation")
        args = ("first.json", "--feedback", "note.json", "--out", "second.json")
        for field in ("base_sha256", "result_sha256"):
            path.write_text(json.dumps(dict(note, **{field:"wrong"})))
            self.cli(*args, ok=False)
        path.write_text(json.dumps(note))
        report = json.loads(self.cli(*args))
        self.assertEqual(report["user_outcome"], "unknown")
        self.assertEqual(report, json.loads(self.cli("second.json")))
        self.assertNotIn("feedback", read_object(self.root / "first.json"))
        (self.root / "notes.txt").unlink()
        self.cli("second.json", ok=False)
