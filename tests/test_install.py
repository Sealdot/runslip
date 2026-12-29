import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tools import install as installer


ROOT = Path(__file__).resolve().parents[1]
POSIX = unittest.skipUnless(os.name == "posix", "the installed launcher is for macOS/Linux")


class DistributionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.prefix = self.folder / "local tools"
        self.work = self.folder / "fictional project"
        self.work.mkdir()
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", PYTHONUTF8="1")
        self.env.pop("PYTHONPATH", None)

    def call(self, *args, check=True):
        result = subprocess.run(args, cwd=self.work, env=self.env, capture_output=True,
                                encoding="utf-8", timeout=15)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def install_cli(self, prefix, check=True):
        return self.call(sys.executable, "-S", ROOT / "tools/install.py", "--prefix", prefix, check=check)

    def check_fictional_queue(self, command, example):
        demo = self.call(*command, "demo").stdout
        self.assertRegex(demo, r"(?m)^give-1\s+release\s+atlas\s+working\s+head=atlas resources=-$")
        self.assertRegex(demo, r"(?m)^review-2\s+review\s+atlas\s+accepted\s+head=birch resources=-$")
        self.assertEqual(list(self.work.iterdir()), [])

        queue = [*command, "--db", self.work / "fixture ledger.sqlite3"]
        added = json.loads(self.call(*queue, "apply", example).stdout)
        self.assertEqual(added, {"added": 14, "head": "birch"})
        self.assertEqual(json.loads(self.call(*queue, "apply", example).stdout)["added"], 0)
        state = json.loads(self.call(*queue, "status").stdout)
        self.assertEqual(state["projects"]["atlas"]["phase"], "accepted")
        self.assertEqual(state["projects"]["birch"]["phase"], "working")
        self.assertEqual(state["resources"], {})

    def test_source_entry_from_outside_the_checkout(self):
        self.check_fictional_queue([sys.executable, "-S", ROOT / "runqueue.py"],
                                   ROOT / "examples/two-projects.json")

    @POSIX
    def test_installed_command_after_moving_prefix(self):
        source = self.folder / "unpacked source"
        for name in (*installer.PAYLOAD, "tools/install.py"):
            destination = source / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, destination)
        (source / "examples/local-notes.json").write_bytes(b"private fixture")
        self.call(sys.executable, "-S", source / "tools/install.py", "--prefix", self.prefix)
        source.rename(self.folder / "archived source")
        moved = self.folder / "moved 开工签"
        self.prefix.rename(moved)
        bundle = moved / "share/runslip"
        for name in ("LICENSE", "examples/demo-plan.json", "skills/coordinate-project-runs/SKILL.md",
                     "skills/coordinate-project-runs/scripts/sample_macos.py"):
            self.assertEqual((bundle / name).read_bytes(), (ROOT / name).read_bytes(), name)
        self.assertFalse((bundle / "examples/local-notes.json").exists())
        self.assertEqual((moved / "bin/runslip").resolve(), (bundle / "runqueue.py").resolve())
        # Exercise PATH lookup with only this release and the interpreter under test.
        interpreters = self.folder / "interpreters"
        interpreters.mkdir()
        (interpreters / "python3").symlink_to(sys.executable)
        self.env["PATH"] = os.pathsep.join(map(str, [moved / "bin", interpreters]))
        self.check_fictional_queue(["runslip"], bundle / "examples/two-projects.json")
        args = ["runslip", "--db", self.work / "never-created" / "queue"]
        snap = bundle / "examples/capabilities.json"
        report = json.loads(self.call(*args, "route-preview", bundle / "examples/route-plan.json",
                                      "--snapshot", snap, "--at", "2026-12-04T03:00:10Z").stdout)
        self.assertEqual([step["decision"] for step in report["steps"]], ["select","manual"])
        self.assertEqual(json.loads(self.call(*args,"doctor","--snapshot",snap).stdout)["snapshot_digest"],
                         report["snapshot_digest"])
        decisions = self.work / "decisions.json"
        decisions.write_text('{"version":1,"decisions":[]}', encoding="utf-8")
        self.assertEqual(json.loads(self.call(*args, "value-report", decisions).stdout)["schema"],
                         "runslip.value.v1")
        threads = self.work / "threads.json"
        threads.write_text(json.dumps(dict(version=1, threads={"aa": "atlas", "bb": "birch"},
                           events=[dict(stage="request", thread="aa", target="bb", turn="t1",
                                        item="q1", goal="reader", decision="ship")])), encoding="utf-8")
        activity = json.loads(self.call(*args, "value-report", "--threads", threads).stdout)
        self.assertEqual(activity["exchanges"][0]["stage"], "request")
        self.assertEqual(activity["decisions"], [])
        goals = self.work / "goals.json"
        goals.write_text(json.dumps(dict(version=1, source="draft", revision="r1",
                                         goals={"reader": "offline restart"})), encoding="utf-8")
        spec = self.work / "spec.json"
        spec.write_text(json.dumps(dict(version=1, delivery=str(decisions.resolve()))), encoding="utf-8")
        preflight = json.loads(self.call(*args, "handoff", "--preflight", spec,
                                         "--goals", goals, "--check-root", self.work).stdout)
        self.assertEqual(preflight["goal_coverage"]["missing"], ["reader"])
        self.assertIn("--related", self.call(*args, "handoff", "--help").stdout)
        weekly = self.work / "weekly.json"
        weekly.write_text('{"version":1,"projects":{}}')
        view = json.loads(self.call(*args, "weekly", weekly, "--save-dir", self.work / "reports").stdout)
        self.assertTrue(Path(view["saved"]).is_file())
        self.assertIn("--receiver-file", self.call(*args, "receipt-health", "--help").stdout)
        self.assertIn("--after", self.call(*args, "relay-discover", "--help").stdout)
        self.assertTrue((bundle / "docs/handoff.md").is_file())
        self.assertTrue((bundle / "docs/outcomes.md").is_file())
        self.assertTrue((bundle / "docs/assignment.md").is_file())
        self.assertTrue((bundle / "docs/context-usage.md").is_file())
        self.assertIn("context-preview", self.call(*args, "--help").stdout)
        self.assertIn("--brief", self.call(*args, "context-preview", "--help").stdout)
        for skill in ("repeat-run-check", "runslip-handoff-check", "thread-read-delta"):
            self.assertTrue((bundle / "skills" / skill / "SKILL.md").is_file())
        self.assertTrue((bundle / "skills/runslip-handoff-check/scripts/compact_json.py").is_file())
        demo = self.call(sys.executable, "-BS", bundle / "examples/context_demo.py")
        self.assertIn("fixture-worker → example-api", demo.stdout)
        self.assertIn("delta", demo.stdout)
        split = self.call(*args, "assign", bundle / "examples/assignment.json", "--snapshot", snap,
                          "--at", "2026-12-04T03:00:10Z")
        self.assertEqual([r["decision"] for r in json.loads(split.stdout)["tasks"]], ["keep", "offer", "wait"])
        self.assertTrue((bundle / "docs/adaptive.md").is_file())
        self.assertTrue((bundle / "codex_wake.py").is_file())
        self.assertTrue((bundle / "docs/codex-wake.md").is_file())
        self.assertIn("--codex-wake", self.call(*args, "doctor", "--help").stdout)
        proposal = self.call(*args, "assign", bundle / "examples/assignment.json", "--snapshot", snap,
                             "--at", "2026-12-04T03:00:10Z", "--adaptive", bundle / "examples/adaptive.json")
        self.assertEqual(json.loads(proposal.stdout)["tasks"][1]["allocation"]["worker"], "example-api")
        writing = self.call(*args, "assign", bundle / "examples/writing.json", "--snapshot",
                            bundle / "examples/writing-inventory.json", "--at", "2026-12-04T03:00:10Z")
        self.assertEqual([r["selected"] for r in json.loads(writing.stdout)["tasks"]],
                         [None, "doubao-cli", "devin-cli", None])
        self.assertFalse(json.loads(self.call(*args, "doubao-draft", "--sample").stdout)["sent"])
        preview = json.loads(self.call(*args, "antigravity", "--sample").stdout)
        self.assertEqual(preview["worker"], "antigravity-cli")
        self.assertFalse(preview["sent"])
        self.assertTrue((bundle / "docs/devin-review.md").is_file())
        self.assertIn("--status", self.call(*args, "devin-review", "--help").stdout)
        self.env.update(HOME=str(self.work), RELAY_STATE_DIR=str(self.work / "offline-relay"))
        status = self.call(*args, "devin-review", bundle / "examples/devin-review.json",
                           "empty-search", "--check-root", self.work, "--status")
        self.assertIsNone(json.loads(status.stdout)["previous"])
        self.assertFalse(json.loads(status.stdout)["sent"])
        self.assertFalse((self.work / "never-created").exists())

    @POSIX
    def test_existing_command_or_bundle_is_preserved(self):
        for relative in ("bin/runslip", "share/runslip"):
            with self.subTest(relative=relative):
                prefix = self.prefix / relative.split("/")[0]
                occupied = prefix / relative
                occupied.parent.mkdir(parents=True)
                if relative == "bin/runslip":
                    occupied.write_bytes(b"my command")
                    keep = occupied
                    other = prefix / "share/runslip"
                else:
                    occupied.mkdir()
                    keep = occupied / "my notes"
                    keep.write_bytes(b"my notes")
                    other = prefix / "bin/runslip"
                original = keep.read_bytes()
                self.assertNotEqual(self.install_cli(prefix, check=False).returncode, 0)
                self.assertEqual(keep.read_bytes(), original)
                self.assertFalse(os.path.lexists(other))

    @POSIX
    def test_linked_directories_and_dangling_names_are_preserved(self):
        outside = self.folder / "outside"
        outside.mkdir()
        for index, relative in enumerate((".", "bin", "share", "bin/runslip", "share/runslip")):
            with self.subTest(relative=relative):
                prefix = self.prefix / str(index)
                link = prefix / relative
                link.parent.mkdir(parents=True, exist_ok=True)
                target = outside / "missing" if relative.endswith("runslip") else outside
                link.symlink_to(target)
                self.assertNotEqual(self.install_cli(prefix, check=False).returncode, 0)
                self.assertEqual(link.readlink(), target)
                self.assertEqual(list(outside.iterdir()), [])

    @POSIX
    def test_late_launcher_conflict_rolls_back_only_new_payload(self):
        def occupy_command(command, target):
            command.write_bytes(b"another installer")
            raise FileExistsError(command)

        with patch.object(Path, "symlink_to", occupy_command), self.assertRaises(FileExistsError):
            installer.install(self.prefix)
        self.assertEqual((self.prefix / "bin/runslip").read_bytes(), b"another installer")
        self.assertEqual(list((self.prefix / "share").iterdir()), [])

    @POSIX
    def test_concurrent_installers_preserve_winner_and_neighbors(self):
        neighbor = self.prefix / "bin" / "another tool"
        neighbor.parent.mkdir(parents=True)
        neighbor.write_bytes(b"keep")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda prefix: self.install_cli(prefix, check=False), [self.prefix] * 2))
        self.assertEqual(sorted(result.returncode for result in results), [0, 2])
        self.assertEqual(neighbor.read_bytes(), b"keep")
        self.call(self.prefix / "bin/runslip", "demo")


if __name__ == "__main__":
    unittest.main()
