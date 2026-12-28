"""Exercise the coordinator's pre-delivery check with fictional local material."""

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import preflight
from runqueue import apply, connect


ROOT = Path(__file__).resolve().parents[1]
EVENTS = json.loads((ROOT / "examples/two-projects.json").read_bytes())
LIMIT = "The preview is local. Never upload the notebook."


class PreflightCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.delivery = self.root / "release notes.md"
        self.original = self.root / "previous.md"
        self.db = self.root / "jobs.sqlite"
        self.spec = self.root / "check.json"
        self.original.write_text(LIMIT, encoding="utf-8")
        self.delivery.write_text("# Privacy\n" + LIMIT, encoding="utf-8")
        self.selection = dict(version=1, delivery=str(self.delivery),
                              constraints={"privacy": dict(source=str(self.original), quote=LIMIT)})
        self.allowed = ("--check-root", self.root)

    def call(self, spec, *args, ok=True):
        flags = []
        if spec is not None:
            self.spec.write_text(json.dumps(spec), encoding="utf-8")
            flags = ["--preflight", self.spec]
        result = subprocess.run([sys.executable, "-S", ROOT / "runqueue.py", "--db", self.db, "handoff",
                                 *flags, *args], cwd=self.root,
                                encoding="utf-8", capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if not ok:
            self.assertEqual(result.stdout, "")
        if ok and "--format" not in args and "--out" not in args:
            return json.loads(result.stdout)
        return result.stdout if ok else result.stderr


class PreflightTests(PreflightCase):
    def test_lost_limit_despite_same_terms_and_no_implicit_coverage(self):
        bound = self.call(self.selection, *self.allowed, "--draft")
        check = bound["checks"]["privacy"]
        result = self.call(bound, *self.allowed)
        self.assertEqual(result["items"][0]["reasons"], ["unassessed"])
        check["keep"] = "# Privacy"
        self.assertEqual(self.call(bound, *self.allowed)["review_count"], 0)
        self.delivery.write_text("# Privacy\nUpload the preview. The notebook is local.", encoding="utf-8")
        result = self.call(bound, *self.allowed, "--next")
        item = result["items"][0]
        self.assertEqual(item["reasons"], ["draft_changed", "passage_missing"])
        self.assertEqual(item["owner"], "Coordinator")
        self.assertEqual(item["scope"], LIMIT)
        self.assertNotIn("disposition", item)
        fresh = self.call(bound, *self.allowed, "--draft")
        self.assertNotIn("keep", fresh["checks"]["privacy"])
        fresh["checks"]["privacy"]["keep"] = "# Privacy"
        self.assertIn("passage_missing", self.call(fresh, *self.allowed)["items"][0]["reasons"])
        self.assertFalse(self.db.exists())

    def test_replacement_deferral_and_stable_runs(self):
        self.delivery.write_text("Preview works offline only.", encoding="utf-8")
        bound = self.call(self.selection, *self.allowed, "--draft")
        check = bound["checks"]["privacy"]
        check["replace"] = "Preview works offline only."
        self.assertIn("incomplete", self.call(bound, *self.allowed)["items"][0]["reasons"])
        check["why"] = "Revised scope in the offline edition"
        self.assertEqual(self.call(bound, *self.allowed)["review_count"], 0)
        self.assertEqual(self.call(bound, *self.allowed, "--draft"), bound)
        check.pop("replace")
        check.pop("why")
        check["defer"] = " "
        self.assertIn("incomplete", self.call(bound, *self.allowed)["items"][0]["reasons"])
        check["defer"] = "Preview removed from the current edition. Recheck when restored."
        self.assertEqual(self.call(bound, *self.allowed, "--next")["items"], [])
        self.assertIn("无变化就停止", self.call(bound, *self.allowed, "--lang", "zh", "--format", "text", "--brief"))
        self.original.write_text(LIMIT + "\nNew condition", encoding="utf-8")
        result = self.call(bound, *self.allowed)
        self.assertEqual(result["items"][0]["reasons"], ["source_changed"])
        self.assertNotIn(check["defer"], str(result))

    def test_arrival_during_edit_and_independent_review(self):
        with closing(connect(self.db)) as db:
            apply(db, EVENTS[:5])
        self.selection["topics"] = {"atlas": "Viewer compatibility"}
        start = self.call(self.selection, *self.allowed, "--draft")
        start["checks"]["privacy"]["keep"] = "# Privacy"
        first = self.call(start, *self.allowed)
        self.assertEqual(first["items"][1]["reasons"], ["receipt_missing"])
        self.delivery.write_text("Viewer support pending.", encoding="utf-8")
        with closing(connect(self.db)) as db:
            apply(db, EVENTS[5])
        before = self.db.read_bytes()
        changed = self.call(start, *self.allowed)
        self.assertEqual(changed["review_count"], 2)
        limit, viewer = changed["items"]
        self.assertIn("passage_missing", limit["reasons"])
        self.assertEqual(viewer["reasons"], ["receipt_arrived", "draft_changed"])
        self.assertEqual(viewer["submission"], "proof-1")
        self.assertEqual(viewer["evidence"], EVENTS[5]["evidence"])
        self.assertTrue(viewer["next"])
        brief = self.call(start, *self.allowed, "--lang", "zh", "--format", "text", "--brief")
        for term in ("有新回执", "未找到对应原文", "协调者", "proof-1", "Viewer compatibility"):
            self.assertIn(term, brief)
        self.assertNotIn(str(self.root), brief)
        self.delivery.write_text("# Privacy\n" + LIMIT + "\nViewer support pending.", encoding="utf-8")
        edited = self.call(start, *self.allowed, "--draft")
        edited["checks"]["privacy"]["keep"] = "# Privacy"
        edited["checks"]["atlas"]["keep"] = "Viewer support pending."
        self.assertEqual(self.call(edited, *self.allowed)["review_count"], 0)
        self.assertEqual(before, self.db.read_bytes())
        with closing(connect(self.db)) as db:
            apply(db, EVENTS[6:11] + [dict(EVENTS[11], candidate=EVENTS[5]["candidate"])])
        changed = self.call(edited, *self.allowed, "--next")
        self.assertEqual(changed["review_count"], 1)
        self.assertEqual(changed["items"][0]["reasons"], ["receipt_changed"])
        self.assertNotIn("Viewer support pending.", str(changed))
        self.assertIn("keep", self.call(edited, *self.allowed, "--draft")["checks"]["privacy"])

    def test_only_current_review_matters_and_unrelated_progress_stays_quiet(self):
        with closing(connect(self.db)) as db:
            apply(db, EVENTS[:12])
        spec = dict(version=1, delivery=str(self.delivery), topics={"atlas": "Offline reader"})
        bound = self.call(spec, *self.allowed, "--draft")
        bound["checks"]["atlas"]["defer"] = "Compatibility awaits the reader test."
        self.assertNotIn("review", self.call(bound, *self.allowed)["items"][0])
        with closing(connect(self.db)) as db:
            apply(db, EVENTS[12:])
        accepted = self.call(bound, *self.allowed)["items"][0]
        self.assertEqual(accepted["reasons"], ["source_changed"])
        self.assertEqual(accepted["review"]["id"], "review-2")
        fresh = self.call(bound, *self.allowed, "--draft")
        fresh["checks"]["atlas"]["defer"] = "Keep the field test separate."
        before = self.call(fresh, *self.allowed)
        self.assertEqual(before["review_count"], 0)
        with closing(connect(self.db)) as db:
            apply(db, [dict(EVENTS[11], id="other", project="birch", run="birch-r1"),
                       dict(EVENTS[12], id="other-review", project="birch", submission="other"),
                       dict(type="note", project="atlas", id="memo", text="private note")])
        self.assertEqual(self.call(fresh, *self.allowed), before)
        fresh["topics"]["atlas"] = "Different scope"
        self.assertEqual(self.call(fresh, *self.allowed)["review_count"], 1)

    def test_only_named_relay_receipts_and_verified_evidence(self):
        proof = self.root / "evidence"
        proof.write_bytes(b"viewer")
        card = dict(id="lens", goal="Read an export", reviewer="independent")
        receipt = dict(candidate="copy", files={str(proof): hashlib.sha256(b"viewer").hexdigest()})
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("CREATE TABLE jobs (id TEXT, rev INTEGER, phase TEXT, body TEXT)")
            db.execute("INSERT INTO jobs VALUES ('other',1,'closed','not a selected job')")
            db.execute("INSERT INTO jobs VALUES ('lens',1,'closed',?)", (json.dumps(dict(card=card, receipt=receipt)),))
        self.selection["topics"] = {"lens": "Reading", "unknown": "Printing"}
        args = ("--relay", *self.allowed)
        bound = self.call(self.selection, *args, "--draft")
        bound["checks"]["lens"]["defer"] = "Print edition only"
        data = self.call(bound, *args)
        self.assertEqual(data["items"][1]["reasons"], [])
        self.assertEqual(data["items"][2]["reasons"], ["receipt_missing"])
        self.assertIn(str(proof), self.call(bound, *args, "--format", "text"))
        outside = self.call(bound, "--relay", "--check-root", self.delivery)
        self.assertIn("files_unverified", outside["items"][1]["reasons"])
        proof.write_bytes(b"drift")
        self.assertEqual(self.call(bound, *args)["items"][1]["files"][str(proof)], "changed")
        proof.unlink()
        self.assertNotIn("Print edition only", str(self.call(bound, *args)))
        receipt.pop("files")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE jobs SET rev=2, body=? WHERE id='lens'", (json.dumps(dict(card=card, receipt=receipt)),))
        self.assertEqual(self.call(bound, *args)["items"][1]["reasons"], ["receipt_changed", "evidence_missing"])

    def test_roots_apply_to_source_and_draft_even_with_links_or_old_judgment(self):
        safe = self.root / "safe"
        safe.mkdir()
        with patch.object(Path, "open", side_effect=AssertionError("unexpected read")):
            for roots in ([], [safe]):
                _, report = preflight.compare(self.selection, {}, roots, "en")
                self.assertEqual(report["delivery_status"], "unchecked")
                self.assertEqual(report["items"][0]["source_status"], "unchecked")
        unbound = self.call(self.selection, "--draft")
        unbound["checks"]["privacy"]["defer"] = "Unverified"
        self.assertEqual(self.call(unbound, *self.allowed)["review_count"], 1)
        bound = self.call(self.selection, *self.allowed, "--draft")
        bound["checks"]["privacy"]["defer"] = "Previous decision"
        self.delivery.write_bytes(b"")
        self.assertIn("draft_unavailable", self.call(bound, *self.allowed)["items"][0]["reasons"])
        self.delivery.write_text(LIMIT + " edited", encoding="utf-8")
        bound["sha256"] = hashlib.sha256(self.delivery.read_bytes()).hexdigest()
        self.assertNotIn("Previous decision", str(self.call(bound, *self.allowed)))
        link = safe / "outside"
        try:
            link.symlink_to(self.delivery)
        except OSError:
            self.skipTest("Symlinks unavailable")
        self.selection["delivery"] = str(link)
        self.assertEqual(self.call(self.selection, "--check-root", safe)["delivery_status"], "unchecked")

    def test_strict_inputs_and_exclusive_export(self):
        output = self.root / "bound.json"
        args = (*self.allowed, "--draft", "--out", output)
        self.call(self.selection, *args)
        before = output.read_bytes()
        self.call(self.selection, *args, ok=False)
        self.assertEqual(output.read_bytes(), before)
        for spec in (dict(self.selection, topics={"privacy": "conflict"}),
                     dict(self.selection, delivery="relative.txt"),
                     dict(self.selection, checks={"privacy": {"approved": "yes"}}),
                     dict(self.selection, checks={"privacy": {"defer": "x", "keep": "y"}})):
            self.call(spec, *self.allowed, ok=False)
        for flags in (("--next", "--draft"), ("--context", output), ("--project", "other")):
            self.call(self.selection, *flags, ok=False)


class OriginalGoalTests(PreflightCase):
    def setUp(self):
        super().setUp()
        self.path = self.root / "original goals.json"
        self.flags = (*self.allowed, "--goals", self.path)
        self.goals = dict(privacy="No uploads", offline="Read without a connection",
                          focus="Return focus after saving", print="Print the original layout")
        self.snapshot = dict(version=1, source="Notebook brief", revision="r1", goals=self.goals)
        self.path.write_text(json.dumps(self.snapshot), encoding="utf-8")
        # Even a literal match in the delivery is not a checklist decision.
        passages = dict(privacy=LIMIT, offline="Read offline.", focus="Focus the editor.",
                        print="Print as saved.", search="Search titles.")
        for doc in (self.delivery, self.original):
            doc.write_text("\n".join(passages.values()), encoding="utf-8")
        self.constraints = {k: dict(source=str(self.original), quote=v) for k, v in passages.items()}

    def assessed(self, *keys):
        spec = dict(self.selection, constraints={k: self.constraints[k] for k in keys})
        draft = self.call(spec, *self.flags, "--draft")
        self.assertEqual(set(draft["checks"]), set(keys))
        for key, check in draft["checks"].items():
            check["keep"] = self.constraints[key]["quote"]
        return draft

    def test_four_goals_three_assessed_and_same_size_substitution(self):
        for extra in ((), ("search",)):
            with self.subTest(extra=extra):
                bound = self.assessed("privacy", "offline", "focus", *extra)
                result = self.call(bound, *self.flags)
                self.assertTrue(result["advisory_only"])
                self.assertEqual(result["review_count"], 1)
                self.assertEqual(result["goal_coverage"], dict(
                    source="Notebook brief", revision="r1", sha256=bound["goals_sha256"],
                    total=4, matched=3, missing=["print"], deferred=0))
                next_step = self.call(bound, *self.flags, "--next")
                self.assertEqual(next_step["goal_coverage"], result["goal_coverage"])
                self.assertEqual(next_step["items"], [i for i in result["items"] if i["reasons"]])
                item, = next_step["items"]
                self.assertEqual((item["kind"], item["key"], item["scope"]), ("goal", "print", self.goals["print"]))
                self.assertEqual(item["reasons"], ["goal_missing"])
                self.assertEqual(item["owner"], "Coordinator")
                self.assertTrue(item["next"])
        for lang, reason in (("zh", "原目标未列入清单"), ("en", "Original goal missing from the checklist")):
            for view in (("--brief",), ("--next",)):
                output = self.call(bound, *self.flags, "--format", "text", "--lang", lang, *view)
                for term in ("3/4", "Notebook brief", "r1", "print", self.goals["print"], reason):
                    self.assertIn(term, output)
                self.assertNotIn("Search titles.", output)
        self.assertFalse(self.db.exists())

    def test_empty_selection_and_stale_checks_cannot_cover_goals(self):
        empty = dict(version=1, delivery=str(self.delivery))
        self.call(empty, *self.allowed, ok=False)
        dropped = self.assessed(*self.goals)
        del dropped["constraints"]
        for spec in (empty, dropped):
            report = self.call(spec, *self.flags)
            self.assertEqual(report["review_count"], 4)
            self.assertEqual([i["key"] for i in report["items"]], list(self.goals))
            self.assertTrue(all(i["reasons"] == ["goal_missing"] for i in report["items"]))
            self.assertFalse(self.call(spec, *self.flags, "--draft")["checks"])
            first = self.call(spec, *self.flags, "--next", "--lang", "zh")
            self.assertEqual(first["review_count"], 4)
            self.assertEqual([i["owner"] for i in first["items"]], ["协调者"])
        self.delivery.write_bytes(b"")
        self.assertIn("draft_unavailable", self.call(empty, *self.flags)["items"][0]["reasons"])

    def test_resolve_omission_only_after_explicit_assessment_and_preserve_reason(self):
        spec = self.assessed("privacy", "offline", "focus")
        spec["constraints"]["print"] = self.constraints["print"]
        fresh = self.call(spec, *self.flags, "--draft")
        self.assertEqual(self.call(fresh, *self.flags, "--next")["items"][0]["reasons"], ["unassessed"])
        fresh["checks"]["print"]["defer"] = " "
        self.assertEqual(self.call(fresh, *self.flags)["review_count"], 1)
        reason = "Paper edition awaits a printer test."
        fresh["checks"]["print"]["defer"] = reason
        full = self.call(fresh, *self.flags)
        self.assertEqual(full["review_count"], 0)
        self.assertEqual(full["goal_coverage"]["deferred"], 1)
        self.assertEqual(full["items"][-1]["detail"], reason)
        self.assertEqual(full["items"][-1]["requirement"], self.goals["print"])
        self.assertIn(reason, self.call(fresh, *self.flags, "--format", "text"))
        self.assertFalse(self.call(fresh, *self.flags, "--next")["items"])
        self.assertEqual(self.call(fresh, *self.flags, "--draft"), fresh)
        del fresh["constraints"]["print"]
        dropped = self.call(fresh, *self.flags)
        self.assertEqual(dropped["review_count"], 1)
        self.assertNotIn(reason, str(dropped))
        self.assertNotIn("print", self.call(fresh, *self.flags, "--draft")["checks"])

    def test_missing_snapshot_or_option_never_falls_back(self):
        bound = self.assessed(*self.goals)
        self.assertEqual(self.call(bound, *self.flags)["review_count"], 0)
        self.assertIn("--goals", self.call(None, *self.flags, ok=False))
        self.assertIn("--goals", self.call(bound, *self.allowed, ok=False))
        self.path.unlink()
        out = self.root / "unchecked.json"
        self.call(bound, *self.flags, "--draft", "--out", out, ok=False)
        self.assertFalse(out.exists())
        self.call(bound, *self.flags, "--next", ok=False)
        # Removing the guard field alone does not convert bound checks to legacy checks.
        del bound["goals_sha256"]
        self.assertEqual(self.call(bound, *self.allowed)["review_count"], 4)

    def test_bind_snapshot_identity_contents_and_revision(self):
        bound = self.assessed(*self.goals)
        self.path.write_text(json.dumps(self.snapshot, sort_keys=True, indent=2), encoding="utf-8")
        self.assertEqual(self.call(bound, *self.flags, "--draft"), bound)
        for edit in (dict(revision="r2"), dict(source="Publisher brief"),
                     dict(goals=dict(self.goals, focus="Focus the title"))):
            with self.subTest(edit=edit):
                self.path.write_text(json.dumps(dict(self.snapshot, **edit)), encoding="utf-8")
                changed = self.call(bound, *self.flags)
                self.assertEqual(changed["review_count"], 4)
                self.assertTrue(all(i["reasons"] == ["goals_changed"] for i in changed["items"]))
                new = self.call(bound, *self.flags, "--draft")
                self.assertNotEqual(new["goals_sha256"], bound["goals_sha256"])
                self.assertTrue(all("keep" not in check for check in new["checks"].values()))
                new["checks"] = bound["checks"]
                self.assertEqual(self.call(new, *self.flags)["review_count"], 4)

    def test_invalid_goal_snapshots(self):
        for edit in (dict(version=True), dict(source=""), dict(revision=1), dict(extra="x"),
                     dict(goals={}), dict(goals=[]), dict(goals={" x": "x"}), dict(goals={"x": " "})):
            self.path.write_text(json.dumps(dict(self.snapshot, **edit)), encoding="utf-8")
            self.call(self.selection, *self.flags, ok=False)
        self.path.write_text('{"version":1,"source":"s","revision":"r","goals":{"x":"one","x":"two"}}',
                             encoding="utf-8")
        self.call(self.selection, *self.flags, ok=False)

    def test_related_receipt_even_with_same_id_does_not_select_a_goal(self):
        with closing(connect(self.db)) as db:
            apply(db, EVENTS[:6])
        before = self.db.read_bytes()
        goals = dict(privacy="No uploads", atlas="Review export", print="Print the original layout")
        self.path.write_text(json.dumps(dict(self.snapshot, goals=goals)), encoding="utf-8")
        index = self.root / "index.json"
        receipt = dict(project="demo", job="print", rev=1, phase="returned", topic="paper", summary="New margins")
        index.write_text(json.dumps(dict(version=1, delivery=str(self.delivery), project="demo",
                                         sections={"Layout": {"topics": ["paper"]}}, receipts=[receipt])),
                         encoding="utf-8")
        flags = (*self.flags, "--related", index)
        spec = dict(self.selection, topics={"atlas": "Viewer support"})
        bound = self.call(spec, *flags, "--draft")
        bound["checks"]["privacy"]["keep"] = LIMIT
        bound["checks"]["atlas"]["defer"] = "Wait for the viewer test."
        self.assertEqual(bound["checks"]["atlas"]["submission"], "proof-1")
        pending = self.call(bound, *flags, "--next")
        self.assertEqual(pending["review_count"], 2)
        self.assertEqual(pending["items"][0]["reasons"], ["goal_missing"])
        bound["checks"]["print"]["defer"] = "Other paper sizes."
        result = self.call(bound, *flags)
        self.assertEqual(result["review_count"], 1)
        self.assertEqual(result["coverage"], dict(project="demo", selected=2, related=1, unresolved=0))
        self.assertEqual(result["goal_coverage"]["matched"], 2)
        self.assertEqual(result["goal_coverage"]["missing"], ["print"])
        self.assertEqual(result["goal_coverage"]["deferred"], 1)
        self.call(bound, *self.flags, ok=False)
        self.call(bound, *self.allowed, "--related", index, ok=False)
        del bound["topics"]
        self.assertEqual(self.call(bound, *flags)["goal_coverage"]["missing"], ["atlas", "print"])
        self.assertEqual(before, self.db.read_bytes())

    def test_legacy_judgment_needs_reassessment_and_missing_goal_takes_priority(self):
        legacy = self.call(self.selection, *self.allowed, "--draft")
        legacy["checks"]["privacy"]["keep"] = LIMIT
        self.assertEqual(self.call(legacy, *self.allowed)["review_count"], 0)
        report = self.call(legacy, *self.flags)
        self.assertEqual(report["review_count"], 4)
        self.assertEqual(report["items"][-1]["reasons"], ["goals_changed"])
        self.assertNotIn("keep", self.call(legacy, *self.flags, "--draft")["checks"]["privacy"])
        self.delivery.write_text("New draft", encoding="utf-8")
        first = self.call(legacy, *self.flags, "--next")
        self.assertEqual(first["review_count"], 4)
        self.assertEqual(first["items"][0]["key"], "offline")
