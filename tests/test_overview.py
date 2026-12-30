import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import context_store
import runqueue

ROOT = Path(__file__).resolve().parents[1]


class OverviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = self.root / "queue.db"
        self.index = self.root / "first.json"

    def cli(self, *args, ok=True, silent=False, raw=False):
        result = subprocess.run([sys.executable, "-S", ROOT / "runqueue.py", "--db", self.db, *args],
                                cwd=self.root, capture_output=True, text=True, timeout=12)
        self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if silent:
            self.assertEqual(result.stdout, "")
        elif ok:
            return result.stdout if raw else json.loads(result.stdout)

    def test_no_profile_for_direct_and_no_automatic_approval(self):
        for brief, expected in [("查看 README.md", "direct"), ("开发离线阅读", "track"),
                                ("交接给另一个 AI 处理", "collaborate"), ("上线并签收", "strict")]:
            data = self.cli("plan-draft", brief, "--auto")
            self.assertEqual(data["mode"], expected)
            self.assertFalse(data["approved"])
            self.assertEqual("tasks" in data, expected != "direct")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_ledger_priorities_unchanged_and_scope(self):
        batch = json.loads((ROOT / "examples/two-projects.json").read_bytes())
        with closing(runqueue.connect(self.db)) as db:
            runqueue.apply(db, batch[:6])
            result = self.cli("overview", "--save", self.index)
            self.assertEqual(result["recommendation"]["action"], "review")
            self.assertFalse(result["decisions"])
            self.assertNotIn(batch[0]["goal"], self.index.read_text())
            self.cli("overview", "--since", self.index, "--quiet", silent=True)
            self.cli("overview", "--since", self.index, "--focus", ok=False)
            runqueue.apply(db, batch[6])
            delta = self.cli("overview", "--since", self.index)
            self.assertEqual([r["project"] for r in delta["projects"]], ["atlas"])
            self.assertEqual(delta["recommendation"]["action"], "continue")
            self.assertEqual(len(list(runqueue.history(db))), 7)
            self.cli("overview", "--save", self.index, ok=False)

    def test_registry_membership_and_damaged_index(self):
        plan = json.loads((ROOT / "examples/assignment.json").read_bytes())
        archive = self.root / "priv"
        context_store.save(plan, context_store.seed(plan, archive), archive)
        registry = self.root / "registry"
        doc = dict(version=1, projects={"atlas": str(archive), "other": str(archive)})
        registry.write_text(json.dumps(doc))
        cmd = ("overview", "--registry", registry)
        data = self.cli(*cmd, "--save", self.index)
        text = self.cli(*cmd, "--format", "text", "--lang", "zh", raw=True)
        self.assertIn("不可核", text)
        self.assertIn("other | ?", text)
        self.assertEqual(data["unavailable"], 1)
        self.assertEqual(data["acceptance"], "unknown")
        self.assertEqual(self.cli(*cmd, "--since", self.index), {"unchanged": True})
        del doc["projects"]["other"]
        registry.write_text(json.dumps(doc))
        delta = self.cli(*cmd, "--since", self.index)
        self.assertEqual(delta["removed"], ["other"])
        self.assertFalse(delta["projects"])
        old = json.loads(self.index.read_text())
        old["items"].clear()
        self.index.write_text(json.dumps(old))
        self.cli(*cmd, "--since", self.index, ok=False)
        self.assertFalse(self.db.exists())
