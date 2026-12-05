import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import capabilities
import codex_metadata
from capabilities import digest
from cli_views import View
from evaluation.probe_tools import codex_summary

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

    def test_bilingual_preview_exposes_changed_authority_and_step_budget(self):
        plan = json.loads((EXAMPLES / "route-choices.json").read_bytes())
        snapshot = json.loads((EXAMPLES / "capabilities.json").read_bytes())
        first, audit = plan["steps"]
        first["id"] = "collect"
        plan["steps"].insert(1, dict(first, id="verify", depends_on=["collect"]))
        audit["depends_on"] = ["verify"]
        plan["boundary"].update(workspace="review-area", read=["input.md", "evidence/a.txt"], write=["result.md"],
                                egress=["provider.example", "archive.example"], foreground=True)
        plan["budget"]["cap_minor"] = 14
        for ep in snapshot["endpoints"]:
            if ep["endpoint_id"] in ("fixture-worker", "example-cli"):
                ep["facts"]["cost_minor"]["value"] = 4 if ep["endpoint_id"] == "fixture-worker" else 9
                ep["facts"]["cost_currency"]["value"] = "USD"
        plan["snapshot_digest"] = digest(snapshot)
        plan_path, cap_path = self.work / "plan.json", self.work / "caps.json"
        cap_path.write_text(json.dumps(snapshot), encoding="utf-8")
        args = ("route-preview", plan_path, "--snapshot", cap_path, "--at", CLOCK)
        for restricted in (False, True):
            if restricted:
                plan["boundary"].update(local_only=True, foreground=False, write=[], egress=[], ownership="busy")
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            raw = json.loads(self.call(*args).stdout)
            self.assertEqual(raw["decision"], "hold" if restricted else "ready")
            self.assertNotIn("accounts", raw)
            self.assertNotIn("remaining_minor", raw["steps"][0])
            for lang in ("en", "zh"):
                zh = lang == "zh"
                body = self.call(*args, "--format", "text", "--lang", lang).stdout
                for value in ("review-area", "input.md, evidence/a.txt", "inspect, audit", "fixture-device",
                              "example-cli → subscription-scope", digest(plan), "本步动作  audit" if zh else "Action  audit"):
                    self.assertIn(value, body)
                if restricted:
                    terms = (("允许写入  无", "允许外传目的地  无", "仅限本地  是", "允许占用前台  否", "占用中") if zh
                             else ("Allowed writes  none", "Allowed destinations  none", "Local only  yes",
                                   "Foreground allowed  no", "Ownership  busy"))
                else:
                    terms = ("result.md", "provider.example, archive.example", "4 USD", "9 USD", "8 / 14 USD",
                             "）  14 USD" if zh else "units)  14 USD", "）  10 USD" if zh else "units)  10 USD",
                             "切换执行端须审批" if zh else "Switching requires plan approval",
                             "仅限本地  否" if zh else "Local only  no", "允许占用前台  是" if zh else "Foreground allowed  yes")
                for term in terms:
                    self.assertIn(term, body)

    def test_catalog_and_quota_preserve_unknown_empty_and_partial_observations(self):
        project = codex_metadata.project
        limits = project("account/rateLimits/read", {"rateLimits": {"secondary": None}})
        self.assertEqual(limits, {"secondary": None})
        self.assertEqual(project("account/rateLimits/read", {"rateLimits": {"primary": {"usedPercent": 0.5}}}), {})
        window = project("account/rateLimits/read", {"rateLimits": {"primary": {"usedPercent": 100, "resetsAt": 0}}})
        self.assertEqual(window["primary"], dict(remaining_percent=0, window_minutes=None, reset_unix=0))
        partial = project("account/rateLimits/read", {"rateLimits": {"secondary": {"windowDurationMins": 60}}})
        self.assertEqual(partial["secondary"], dict(remaining_percent=None, window_minutes=60, reset_unix=None))
        data = [{"model": "missing"}, {"model": "null", "supportedReasoningEfforts": None},
                {"model": "empty", "supportedReasoningEfforts": []}, "unreadable",
                {"model": "partial", "supportedReasoningEfforts": [42, {"reasoningEffort": "high"}]},
                {"model": "malformed", "supportedReasoningEfforts": ["unreadable"]}]
        page = project("model/list", {"data": data})
        self.assertEqual(page["models"], {"missing": None, "null": None, "empty": [], "partial": ["high"], "malformed": None})
        self.assertEqual((page["unreadable_rows"], page["partial_efforts"]), (1, ["malformed", "partial"]))
        for cursor, more in (({}, None), ({"nextCursor": None}, False), ({"nextCursor": "PRIVATE"}, True),
                             ({"nextCursor": 0}, None), ({"nextCursor": " "}, None)):
            response = project("model/list", dict(data=[], **cursor))
            self.assertIs(response["more_pages"], more)
            self.assertNotIn("PRIVATE", json.dumps(response))
        self.assertEqual(project("model/list", {"nextCursor": None}), dict(models=None, more_pages=False))
        meta = dict(observed_at=CLOCK, methods={"model/list": dict(state="observed", value=page),
                    "account/rateLimits/read": dict(state="observed", value=limits), "account/read": dict(state="unknown")})
        published = codex_summary(meta, "fixture")
        self.assertEqual(published["quota_window_states"], {"primary": "unknown", "secondary": "empty"})
        self.assertEqual((published["reported_native_efforts"], published["models_with_incomplete_efforts"],
                          published["model_count_on_page"], published["unreadable_model_entries"]), (["high"], 4, 6, 1))
        for lang, terms in (("en", ("missing  unknown", "empty  none", "partial  high (incomplete)",
                                    "pages  unknown", "read]  unknown", "read]  no window reported")),
                            ("zh", ("missing  未知", "empty  无", "partial  high（部分条目不可读）",
                                    "后续页  未知", "read]  未知", "read]  明确无窗口"))):
            view = View(lang)
            view.metadata(meta)
            for term in terms:
                self.assertIn(term, "\n".join(view.lines))
        for rows, expected in (([{"model": "missing"}], None), ([], []), ([False], None)):
            meta["methods"]["model/list"]["value"] = project("model/list", {"data": rows})
            self.assertEqual(codex_summary(meta, "fixture")["reported_native_efforts"], expected)
        meta["methods"]["account/rateLimits/read"]["value"] = partial
        self.assertEqual(codex_summary(meta, "fixture")["quota_window_states"]["secondary"], "partial")

    def test_opt_in_metadata_does_not_change_routing_facts(self):
        args = SimpleNamespace(at=None, snapshot=None, codex_metadata=False)
        instant = capabilities.utc(CLOCK)
        with patch.object(capabilities, "datetime") as clock, patch.object(codex_metadata, "read_metadata") as read_metadata:
            clock.now.return_value = instant
            clock.fromisoformat.side_effect = type(instant).fromisoformat
            baseline = capabilities.doctor(args)
            read_metadata.assert_not_called()
            args.codex_metadata = True
            read_metadata.return_value = {"methods": {"account/read": {"state": "observed", "value": {"signed_in": True}}}}
            annotated = capabilities.doctor(args)
            self.assertEqual(annotated.pop("codex_metadata"), read_metadata.return_value)
            self.assertEqual(annotated, baseline)
            self.assertIsNone(annotated["effective"]["codex-cli"]["signed_in"]["value"])

    def test_metadata_method_error_and_timeout_preserve_successful_sibling(self):
        helper = self.work / "partial.py"
        helper.write_text("""import json, sys, time
for raw in sys.stdin:
    msg = json.loads(raw)
    if msg['method'] == 'initialized':
        continue
    if msg['method'] == 'model/list':
        time.sleep(60)
    if msg['method'] == 'account/rateLimits/read':
        response = {'error': {'message': 'PRIVATE'}}
    else:
        response = {'result': {'account': {'type': 'apiKey'}}}
    print('invalid protocol line', flush=True)
    print(json.dumps(dict(id=msg['id'], **response)), flush=True)
""", encoding="utf-8")
        popen = subprocess.Popen
        with patch.object(codex_metadata.subprocess, "Popen",
                          side_effect=lambda command, **kw: popen([sys.executable, "-u", helper], **kw)):
            result = codex_metadata.read_metadata(timeout=1)
        self.assertEqual(result["methods"]["account/read"]["value"]["account_type"], "apiKey")
        for method in ("account/rateLimits/read", "model/list"):
            self.assertEqual(result["methods"][method], {"state": "unknown"})
        self.assertNotIn("PRIVATE", json.dumps(result))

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
