import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import codex_metadata

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, "-S", str(ROOT / "runqueue.py")]
EXAMPLES = ROOT / "examples"
CLOCK = "2026-12-04T03:00:10Z"


class ProductViews(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.db = self.work / "uncreated" / "queue.db"

    def call(self, *args, check=True):
        return subprocess.run([*CLI, "--db", self.db, *args], cwd=self.work, capture_output=True,
                              encoding="utf-8", check=check, timeout=15)

    def test_preview_explains_rank_and_exclusions_without_changing_machine_result(self):
        args = ("route-preview", EXAMPLES / "route-choices.json", "--snapshot", EXAMPLES / "capabilities.json",
                "--at", CLOCK)
        legacy = self.call(*args).stdout
        self.assertEqual(legacy, self.call(*args, "--format", "json").stdout)
        self.assertNotIn("alternatives", json.loads(legacy)["steps"][0])
        for lang, terms in (("en", ["First advantage over backup  endpoint priority", "Alternates  example-cli",
                                     "Excluded  example-api", "Depends on  inspect", "fictional capability"]),
                            ("zh", ["端点优先级", "备用执行端  example-cli", "排除原因  example-api", "依赖  inspect"])):
            text = self.call(*args, "--format", "text", "--lang", lang).stdout
            for term in terms:
                self.assertIn(term, text)
        self.assertFalse(self.db.parent.exists())

    def test_snapshot_clock_and_offline_default(self):
        args = ("doctor", "--snapshot", EXAMPLES / "capabilities.json", "--format", "text")
        self.assertIn("fictional-code (low, medium)", self.call(*args, "--at", CLOCK).stdout)
        self.assertIn("[stale · fixture]", self.call(*args, "--at", "2030-12-04T00:00:00Z").stdout)
        self.assertNotIn("codex_metadata", json.loads(self.call("doctor").stdout))
        self.assertNotEqual(0, self.call("doctor", "--at", CLOCK, check=False).returncode)
        self.assertFalse(self.db.parent.exists())

    def test_readonly_export_on_old_and_managed_ledgers(self):
        self.assertNotEqual(0, self.call("run-report", check=False).returncode)
        self.assertFalse(self.db.parent.exists())
        self.call("apply", EXAMPLES / "two-projects.json")
        before = self.db.read_bytes()
        target = self.work / "report.txt"
        self.call("run-report", "--out", target)
        self.assertIn("Queue head  birch", target.read_text(encoding="utf-8"))
        self.assertIn("Recorded events  14", target.read_text(encoding="utf-8"))
        self.assertNotEqual(0, self.call("run-report", "--out", target, check=False).returncode)
        self.assertNotEqual(0, self.call("run-report", "--out", self.db, check=False).returncode)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertIn("Queue head  birch", self.call("status", "--brief", "--format", "text").stdout)
        folder = self.work / "practice"
        self.call("route-example", folder)
        self.db = folder / "queue.sqlite3"
        self.assertIn("Approval  missing", self.call("route-status", "atlas", "--format", "text").stdout)
        self.assertIn("受管离线审批与回执", self.call("run-report", "--lang", "zh").stdout)
        self.assertEqual([], json.loads(self.call("route-status", "atlas").stdout)["bindings"])

    def test_draft_never_registers_or_executes_a_request(self):
        goal = "核对导出的文件能否打开。"
        raw = json.loads(self.call("plan-draft", goal).stdout)
        self.assertEqual(raw["requirement"], goal)
        self.assertIn("goal", raw["missing"])
        fields = ["--project", "atlas", "--workspace", ".", "--reviewer", "reviewer", "--acceptance", "文件可读"]
        complete = json.loads(self.call("plan-draft", goal, *fields, "--candidate", "a.txt").stdout)
        self.assertEqual(complete["state"], "ready_for_review")
        self.assertFalse(complete["approved"])
        inspect, review = complete["steps"]
        self.assertEqual(review["depends_on"], [inspect["id"]])
        self.assertEqual(review["role"], "independent_reviewer")
        self.assertNotEqual(0, self.call("plan-draft", goal, *fields, "--candidate", "../a", check=False).returncode)
        self.assertEqual([], list(self.work.iterdir()))

    def test_metadata_only_protocol_and_projection(self):
        helper = self.work / "provider.py"
        helper.write_text("""import json, sys
for line in sys.stdin:
    msg = json.loads(line)
    method = msg['method']
    if method == 'initialized':
        continue
    if method == 'initialize':
        result = {}
    elif method == 'account/read' and msg['params'] == {'refreshToken': False}:
        result = {'account': {'email': 'PRIVATE', 'planType': 'plus', 'type': 'chatgpt'}}
    elif method == 'account/rateLimits/read':
        result = {'accountId': 'PRIVATE', 'rateLimits': {'primary': {'usedPercent': 100}}}
    elif method == 'model/list':
        result = {'nextCursor': 'PRIVATE', 'data': [{'model': 'sample', 'supportedReasoningEfforts': [{'reasoningEffort': 'high'}]}]}
    else:
        break
    print(json.dumps({'id': msg['id'], 'result': result}), flush=True)
""", encoding="utf-8")
        popen = subprocess.Popen
        def launch(command, **kwargs):
            self.assertEqual(command, ["codex", "app-server", "--listen", "stdio://"])
            return popen([sys.executable, "-u", helper], **kwargs)
        with patch.object(codex_metadata.subprocess, "Popen", side_effect=launch):
            report = codex_metadata.read_metadata()
        self.assertNotIn("PRIVATE", json.dumps(report))
        observed = report["methods"]
        self.assertEqual(observed["account/rateLimits/read"]["value"]["primary"]["remaining_percent"], 0)
        self.assertTrue(observed["model/list"]["value"]["more_pages"])
        self.assertEqual(observed["account/read"]["value"]["plan"], "plus")
        self.assertIsNone(codex_metadata.project("account/read", {"account": None, "requiresOpenaiAuth": False}))
        absent = codex_metadata.read_metadata(binary=str(self.work / "missing"))
        self.assertTrue(all(row == {"state": "unknown"} for row in absent["methods"].values()))
