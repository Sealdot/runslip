"""Synthetic stream and executable only. Never contact the signed-in client."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import antigravity_adapter as adapter
import assignment
from capabilities import discover, read_json, stamp

ROOT = Path(__file__).resolve().parents[1]
INPUT = dict(event="step_update", step_update=dict(conversation_id="c1", step_type="user_input", state="DONE"))
ANSWER = dict(event="step_update", step_update=dict(conversation_id="c1", step_type="agent_response",
                                                    state="DONE", text_delta="80 visits"))
RESULT = dict(event="result", result=dict(conversation_id="c1", status="SUCCESS", response="80 visits", num_turns=1))


def stream(*events):
    return b"".join(json.dumps(item).encode() + b"\n" for item in events)


class ProtocolTests(unittest.TestCase):
    def test_rejects_errors_tool_calls_and_mixed_turns(self):
        self.assertEqual(adapter.parse_result(stream(INPUT, ANSWER, RESULT), "c1"), b"80 visits")
        invalid = [b"not JSON", b'{"event":"result","event":"step_update"}', stream(RESULT),
                   stream(INPUT, ANSWER), stream(INPUT, RESULT, RESULT), stream(INPUT, INPUT, RESULT),
                   stream(INPUT, {"event":"init"}, RESULT)]
        for change in [dict(status="ERROR"), dict(error="denied"), dict(response=" "), dict(num_turns=2),
                       dict(conversation_id="another"), dict(permission_denials=["tool"])]:
            invalid.append(stream(INPUT, ANSWER, dict(RESULT, result=dict(RESULT["result"], **change))))
        for change in [dict(step_type="tool"), dict(subagent_info={"other":1}), dict(tool_name="read_file"),
                       dict(state="ERROR"), dict(conversation_id="another")]:
            invalid.append(stream(INPUT, dict(ANSWER, step_update=dict(ANSWER["step_update"], **change)), RESULT))
        for raw in invalid:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                adapter.parse_result(raw, "c1")

    def test_preview_and_discovery_never_launch_a_provider(self):
        args = SimpleNamespace(sample=True, plan=None, task=None, source_root=None, check_root=None,
                               relay=False, model=None, send=None)
        with patch("subprocess.Popen", side_effect=AssertionError("unexpected execution")), \
             patch("shutil.which", side_effect=lambda name: "/fake/agy" if name == "agy" else None):
            now = datetime.now(timezone.utc)
            self.assertNotIn(adapter.WORKER, str(discover(now)))
            ep = next(e for e in discover(now, local=True)["endpoints"] if e["endpoint_id"] == adapter.WORKER)
            self.assertTrue(ep["facts"]["installed"]["value"])
            self.assertIsNone(ep["facts"]["signed_in"]["value"])
            self.assertNotIn("/fake/", str(ep))
            preview = adapter.run(args)
            self.assertFalse(preview["sent"])
            self.assertFalse(preview["settings"]["useG1Credits"])
            args.send = preview["approval_digest"]
            args.model = "changed"
            with self.assertRaisesRegex(ValueError, "digest"):
                adapter.run(args)
            args.plan = "private"
            with self.assertRaisesRegex(ValueError, "no project input"):
                adapter.run(args)


@unittest.skipUnless(os.name == "posix", "POSIX CLI")
class HandoffTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.env = dict(os.environ, HOME=str(self.root), PATH=str(self.root), SCENARIO="ok")
        self.base = self.root / ".local/state/runslip"
        self.input = self.root / "private-name.txt"
        self.input.write_bytes(b"Fictional count\n80 visits")
        now = datetime.now(timezone.utc)
        self.task = dict(id="counts", action="inspect", work="Check the number", why="private notes",
                         state="open", accept=["Give the unit"], read=[self.input.name], write=[], resources=[],
                         files={self.input.name:hashlib.sha256(self.input.read_bytes()).hexdigest()})
        worker = dict(ready=True, observed_at=stamp(now - timedelta(seconds=5)),
                      expires_at=stamp(now + timedelta(minutes=10)), allow={"counts":"private scope"},
                      blocked={}, proof=dict(read="private evidence", inspect="trial", draft="trial", plan="trial"))
        self.plan = dict(version=1, project="fictional", revision="r1", goal="private goal", lead="codex-cli",
                         reviewer="editor", workers={adapter.WORKER:worker}, tasks=[self.task])
        self.command = ["antigravity", "plan.json", "counts", "--check-root", self.root, "--model", "mock-low"]
        self.folder = self.base / "antigravity" / assignment.job_id(self.plan, "counts")
        for name in ("codex", "doubao"):
            binary = self.root / name
            binary.write_text("#!/bin/sh\nexit 99\n")
            binary.chmod(0o700)
        binary = self.root / "agy"
        binary.write_text(f"#!{sys.executable}\n" + """
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
home = Path.home()
scenario = os.environ["SCENARIO"]
assert not os.listdir()
if args == ["login","--status"]:
    sys.exit(1 if scenario == "no-login" else 0)
assert args[:4] == ["--input-format","stream-json","--output-format","stream-json"]
assert "--sandbox" in args and "--disable-slash-commands" in args and "--dangerously-skip-permissions" not in args
assert "Fictional" not in str(args)
settings = json.loads(args[args.index("--settings") + 1])
assert settings["toolPermission"] == "strict" and not settings["useG1Credits"]
assert settings["agentMode"] == "" and not settings["allowNonWorkspaceAccess"]
init = dict(permission_mode="strict", cwd=os.getcwd(), model=args[args.index("--model")+1])
if scenario == "unsafe":
    init["permission_mode"] = "always-proceed"
print(json.dumps(dict(event="init", conversation_id="c1", init=init)), flush=True)
data = sys.stdin.buffer.read()
if not data:
    sys.exit(1)
(home / "sent").write_bytes(data)
assert len(data.splitlines()) == 1 and b"private" not in data
msg = json.loads(data)
assert msg["event"] == "user" and "Fictional count" in msg["message"]["content"]
assert "Give the unit" in msg["message"]["content"]
if scenario == "interrupted":
    sys.exit(2)
sys.stdout.buffer.write(""" + repr(stream(INPUT, ANSWER, RESULT)) + ")\n", encoding="utf8")
        binary.chmod(0o700)

    def cli(self, *args, ok=True):
        (self.root / "plan.json").write_text(json.dumps(self.plan))
        proc = subprocess.run([sys.executable, "-BS", ROOT / "runqueue.py", *args], env=self.env,
                              cwd=self.root, timeout=12, capture_output=True, encoding="utf8")
        self.assertEqual(proc.returncode, 0 if ok else 2, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        return json.loads(proc.stdout) if ok else proc.stderr

    def test_scoped_knowledge_matches_every_byte_sent(self):
        self.plan.update(version=2, goal="Check fictional facts")
        archive = self.root / "knowledge"
        opts = ["--knowledge", archive]
        draft = self.cli("context-init", "plan.json", *opts)
        draft["tasks"]["counts"]["destinations"][adapter.WORKER] = dict(
            account="test", scope="private approval", allow=["goal"], budget=4096, reserve=500)
        path = self.root / "draft.json"
        path.write_text(json.dumps(draft))
        self.cli("context-save", "plan.json", path, *opts)
        packet = self.cli("context-preview", "plan.json", "counts", "--worker", adapter.WORKER,
                          "--check-root", self.root, *opts)
        approval = self.cli(*self.command, *opts)
        result = self.cli(*self.command, *opts, "--send", approval["approval_digest"])
        raw = (self.root / "sent").read_bytes()
        self.assertEqual(json.loads(raw)["message"]["content"], packet["body"])
        self.assertEqual(len(raw), packet["size_bytes"])
        self.assertEqual(result["context_binding"]["packet"], packet["packet"])
        self.assertEqual(result["feedback"]["stage"], "delivered")
        self.assertGreaterEqual(result["elapsed_ms"], 0)
        status = self.cli("context-status", "--knowledge", archive)
        seen = status["packets"][packet["packet"]]
        self.assertEqual(seen["stage"], "delivered")
        self.assertEqual(seen["versions"]["delivered"]["frozen"], "match")
        self.assertEqual(status["acceptance"], "unknown")
        self.assertEqual(result["phase"], "review")

    def test_send_and_reconcile_across_providers(self):
        preview = self.cli(*self.command)
        self.assertFalse(self.base.exists())
        args = [*self.command, "--send", preview["approval_digest"]]
        out = self.cli(*args)
        self.assertEqual(out["phase"], "review")
        self.assertEqual(out["session_id"], "c1")
        self.assertEqual(read_json(self.folder / "session.json")["session_id"], "c1")
        self.assertEqual(Path(out["draft"]).read_bytes(), b"80 visits")
        self.assertEqual(self.folder.stat().st_mode & 0o077, 0)
        self.assertIn("No live", self.cli(*args, ok=False))
        self.assertEqual(self.cli("assign", "plan.json")["tasks"][0]["relay"]["phase"], "review")
        self.task.update(action="draft")
        self.plan["workers"]["doubao-cli"] = self.plan["workers"].pop(adapter.WORKER)
        self.assertIn("No live", self.cli("doubao-draft", "plan.json", "counts", "--check-root", self.root, ok=False))
        Path(out["draft"]).write_bytes(b"changed")
        self.assertEqual(self.cli("assign", "plan.json")["tasks"][0]["relay"]["phase"], "attention")

    def test_only_approved_frozen_text(self):
        for action in ["plan", "inspect", "draft"]:
            self.task["action"] = action
            self.assertFalse(self.cli(*self.command)["sent"])
        for change in [dict(action="test"), dict(action="audit"), dict(write=["x"]), dict(resources=["ui"]),
                       dict(skills=["run"]), dict(owner="other")]:
            with patch.dict(self.task, change):
                self.cli(*self.command, ok=False)
        digest = self.cli(*self.command)["approval_digest"]
        self.input.write_bytes(b"unapproved change")
        self.assertIn("changed", self.cli(*self.command, "--send", digest, ok=False))
        self.assertFalse(self.base.exists())

    def test_no_prompt_before_strict_init(self):
        args = [*self.command, "--send", self.cli(*self.command)["approval_digest"]]
        self.env["SCENARIO"] = "no-login"
        self.assertIn("login", self.cli(*args, ok=False))
        self.assertFalse(self.folder.exists())
        self.env["SCENARIO"] = "unsafe"
        self.assertIn("Unconfirmed", self.cli(*args, ok=False))
        self.assertFalse((self.root / "sent").exists())
        self.assertFalse((self.folder / "receipt.json").exists())

    def test_interruption_preserves_session_and_blocks_retry(self):
        self.env["SCENARIO"] = "interrupted"
        args = [*self.command, "--send", self.cli(*self.command)["approval_digest"]]
        self.assertIn("Unconfirmed", self.cli(*args, ok=False))
        self.assertTrue((self.root / "sent").exists())
        self.assertEqual(read_json(self.folder / "session.json")["session_id"], "c1")
        self.assertFalse((self.folder / "receipt.json").exists())
        self.assertIn("No live", self.cli(*args, ok=False))

    def test_adaptive_assignment_binds_changed_policy_and_actual_model(self):
        self.plan.update(version=2, goal="Check fictional facts")
        archive = self.root / "knowledge"
        opts = ["--knowledge", archive]
        draft = self.cli("context-init", "plan.json", *opts)
        draft["tasks"]["counts"]["destinations"][adapter.WORKER] = dict(
            account="test", scope="private approval", allow=["goal"], budget=4096, reserve=500)
        path = self.root / "draft.json"
        path.write_text(json.dumps(draft))
        self.cli("context-save", "plan.json", path, *opts)
        model = dict(version="mock-low", proof="observed", modes=["fresh"], tasks=["counts"])
        policy = dict(version=1, project="fictional", revision="r1", goal=self.plan["goal"], tasks={},
                      workers={adapter.WORKER:dict(slots=1, models={"mock-low":model})})
        path = self.root / "policy.json"
        path.write_text(json.dumps(policy))
        opts += ["--adaptive", str(path)]
        command = [*self.command[:-2], *opts]
        approval = self.cli(*command)
        self.assertEqual(approval["model"], "mock-low")
        model["proof"] = "another trial"
        path.write_text(json.dumps(policy))
        self.assertIn("digest", self.cli(*command, "--send", approval["approval_digest"], ok=False))
        self.assertFalse((self.root / "sent").exists())
        packet = self.cli("context-preview", *command[1:])
        result = self.cli(*command, "--send", self.cli(*command)["approval_digest"])
        self.assertEqual(result["actual"], dict(model="mock-low", version="mock-low", mode="fresh", parent=None))
        self.assertEqual(result["context_binding"]["packet"], packet["packet"])
        self.assertEqual(result["feedback"]["stage"], "delivered")
        self.assertGreaterEqual(result["elapsed_ms"], 0)
        status = self.cli("context-status", "--knowledge", archive)
        seen = status["packets"][packet["packet"]]
        self.assertEqual(seen["stage"], "delivered")
        self.assertEqual(seen["versions"]["delivered"]["frozen"], "match")
        self.assertEqual(status["acceptance"], "unknown")
        self.assertEqual(result["phase"], "review")
