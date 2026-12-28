import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


CLI = Path(__file__).resolve().parents[1] / "runqueue.py"
FAKE_CODEX = """
import json
import sys
import time
from pathlib import Path

args = sys.argv[1:]
assert args[:5] == ['exec', '--json', '--skip-git-repo-check', '--sandbox', 'workspace-write']
assert args[-1] == '-'
task = sys.stdin.read()
with Path('calls.jsonl').open('a', encoding='utf-8') as log:
    log.write(json.dumps(task) + '\\n')
print(json.dumps({'type': 'thread.started', 'thread_id': 'fixture-' + Path.cwd().name}), flush=True)
retry = 'Previous interruption:' in task
if task.startswith('timeout fixture') and not retry:
    time.sleep(6)
if not task.startswith('missing fixture') or retry:
    Path('candidate.txt').write_text('candidate for ' + Path.cwd().name, encoding='utf-8')
Path(args[args.index('-o') + 1]).write_text('fixture result', encoding='utf-8')
print(json.dumps({'type': 'turn.completed'}), flush=True)
"""


@unittest.skipUnless(os.name == "posix", "Codex dispatch uses POSIX process groups")
class PilotLoopTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = self.root / "pilot.sqlite3"
        self.manifest = self.root / "plan.json"
        fake = self.root / "codex"
        fake.write_text("#!" + sys.executable + "\n" + FAKE_CODEX, encoding="utf-8")
        fake.chmod(0o700)
        self.env = {**os.environ, "PATH": str(self.root)}

    def project(self, project_id, **overrides):
        (self.root / project_id).mkdir()
        spec = {
            "id": project_id, "goal": "Inspect the candidate", "reviewer": "independent-reviewer",
            "workspace": project_id, "task": "normal fixture", "candidate_files": ["candidate.txt"],
            "sandbox": "workspace-write",
        }
        return {**spec, **overrides}

    def plan(self, *projects):
        self.manifest.write_text(json.dumps({"version": 1, "projects": projects}), encoding="utf-8")

    def call(self, *args, input_text=None):
        return subprocess.run(
            [sys.executable, str(CLI), "--db", str(self.db), *map(str, args)],
            cwd=self.root, env=self.env, input=input_text, text=True, capture_output=True, timeout=12,
        )

    def cli(self, *args, input_text=None):
        result = self.call(*args, input_text=input_text)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def run_plan(self, *flags):
        return self.cli("run-plan", self.manifest, "--watch-seconds", "5", *flags)

    def calls(self, project):
        log = self.root / project / "calls.jsonl"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    def reviewable(self, result, project):
        self.assertEqual((result["state"], result["project"]), ("awaiting_review", project))
        return json.loads(Path(result["review_packet"]).read_text(encoding="utf-8"))

    def answered(self, packet, decision, receipt):
        return {**packet, "response": {
            "packet_id": packet["packet_id"], "reviewer": packet["context"]["reviewer"],
            "source": "virtual reviewer fixture", "receipt": receipt, "decision": decision,
        }}

    def review(self, packet, decision, receipt):
        response = self.answered(packet, decision, receipt)
        path = self.root / ("answer-" + packet["packet_id"].split(":", 1)[1] + ".json")
        path.write_text(json.dumps(response), encoding="utf-8")
        return self.cli("review-import", path)

    def test_scoped_codex_knowledge_rechecked_before_acceptance(self):
        self.plan(self.project("A"))
        knowledge = self.root / "knowledge"
        opts = ["--knowledge", knowledge]
        draft = self.cli("context-init", self.manifest, *opts)
        draft["tasks"]["main"]["destinations"]["codex-cli"] = dict(
            account="local", scope="private source", allow=["goal"], budget=4096, reserve=500)
        draft["items"]["goal"]["body"] = "Inspect the frozen document"
        path = self.root / "draft.json"
        path.write_text(json.dumps(draft))
        saved = self.cli("context-save", self.manifest, path, *opts)
        packet = self.cli("context-preview", self.manifest, "--worker", "codex-cli", *opts)
        receipt = self.reviewable(self.run_plan(*opts), "A")
        self.assertEqual(self.calls("A"), [packet["body"]])
        self.assertNotIn("private source", packet["body"])
        self.assertNotEqual(self.call("run-plan", self.manifest).returncode, 0)
        draft["parent"] = saved["knowledge_digest"]
        draft["items"]["goal"]["body"] = "New goal"
        path.write_text(json.dumps(draft))
        self.cli("context-save", self.manifest, path, *opts)
        self.assertEqual(self.run_plan(*opts)["state"], "evidence_attention")
        path.write_text(json.dumps(self.answered(receipt, "accepted", "old evidence")))
        self.assertNotEqual(self.call("review-import", path).returncode, 0)
        self.review(receipt, "changes", "Revise the document")
        self.reviewable(self.run_plan(*opts), "A")
        self.assertIn("Revise the document", self.calls("A")[1])
        self.assertIn("New goal", self.calls("A")[1])

    def test_rejected_candidate_requires_fresh_review_before_b_dispatches(self):
        self.plan(self.project("A"), self.project("B"))
        workspace = self.root / "A"
        (workspace / "private.txt").write_text("Do not collect this file", encoding="utf-8")
        first = self.run_plan()
        packet = self.reviewable(first, "A")
        self.assertEqual(self.calls("A"), ["normal fixture"])
        self.assertEqual(self.calls("B"), [])
        self.assertEqual(self.cli("status", "--brief")["queued"], ["B"])

        evidence, expected = first["evidence"].rsplit(" sha256:", 1)
        evidence = Path(evidence).read_bytes()
        self.assertEqual(hashlib.sha256(evidence).hexdigest(), expected)
        frozen = json.loads(evidence)["files"]
        self.assertEqual([item["path"] for item in frozen], ["candidate.txt"])
        blob = Path(first["review_packet"]).parents[1] / "objects" / frozen[0]["sha256"]
        (workspace / "candidate.txt").write_text("edited workspace after submission", encoding="utf-8")
        self.assertEqual(blob.read_text(encoding="utf-8"), "candidate for A")
        self.assertEqual(self.run_plan()["packet_id"], packet["packet_id"])
        self.assertEqual(self.calls("A"), ["normal fixture"])

        self.assertEqual(self.review(packet, "changes", "Attach the missing viewer proof.")["head"], "A")
        second = self.reviewable(self.run_plan(), "A")
        self.assertNotEqual(second["packet_id"], packet["packet_id"])
        self.assertNotEqual(second["context"]["submission"], packet["context"]["submission"])
        self.assertEqual(second["context"]["candidate"], packet["context"]["candidate"])
        self.assertIn("Attach the missing viewer proof.", self.calls("A")[1])
        self.assertEqual(len(self.calls("A")), 2)

        stale = self.answered(packet, "accepted", "Late approval for the first packet.")
        old_response = self.call("review-import", "-", input_text=json.dumps(stale))
        self.assertEqual(old_response.returncode, 2)
        self.assertIn("different content", old_response.stderr)
        pasted = {**second, "response": stale["response"]}
        pasted_response = self.call("review-import", "-", input_text=json.dumps(pasted))
        self.assertEqual(pasted_response.returncode, 2)
        self.assertIn("different review packet", pasted_response.stderr)
        self.assertEqual(self.cli("status", "--brief")["head"], "A")
        self.assertEqual(self.calls("B"), [])

        self.assertEqual(self.review(second, "accepted", "Verified the attached proof.")["head"], "B")
        self.assertEqual(self.calls("B"), [])
        third = self.reviewable(self.run_plan(), "B")
        self.assertEqual(self.calls("B"), ["normal fixture"])
        self.assertIsNone(self.review(third, "accepted", "Verified B's candidate.")["head"])
        self.assertEqual(self.run_plan(), {"state": "complete", "accepted": ["A", "B"]})

    def test_missing_candidate_requires_explicit_retry_and_does_not_submit(self):
        self.plan(self.project("A", task="missing fixture", max_attempts=2), self.project("B"))
        first = self.run_plan()
        self.assertEqual((first["state"], first["run"]), ("awaiting_retry", "pilot-A-1"))
        self.assertIn("Missing or out-of-workspace candidate", first["detail"])
        events = self.cli("history", "--project", "A")
        self.assertEqual([item["event"]["type"] for item in events], ["plan", "start", "interrupt"])
        self.assertEqual(self.run_plan()["state"], "awaiting_retry")
        self.assertEqual(self.calls("A"), ["missing fixture"])
        self.assertEqual(self.calls("B"), [])

        packet = self.reviewable(self.run_plan("--retry-blocked"), "A")
        self.assertEqual(packet["context"]["submission"], "pilot-A-2-submit")
        self.assertIn("Missing or out-of-workspace candidate", self.calls("A")[1])
        self.assertEqual(self.cli("status", "--brief")["queued"], ["B"])
        self.assertEqual(self.calls("B"), [])

    def test_frozen_candidate_tampering_blocks_signoff(self):
        self.plan(self.project("A"), self.project("B"))
        result = self.run_plan()
        packet = self.reviewable(result, "A")
        evidence_file = Path(result["evidence"].rsplit(" sha256:", 1)[0])
        digest = json.loads(evidence_file.read_bytes())["files"][0]["sha256"]
        blob = Path(result["review_packet"]).parents[1] / "objects" / digest
        original = blob.read_bytes()

        changed = blob.with_name("replacement")
        changed.write_bytes(b"tampered candidate")
        changed.replace(blob)
        response = self.answered(packet, "accepted", "Reviewed the original frozen bytes.")
        rejected = self.call("review-import", "-", input_text=json.dumps(response))
        self.assertEqual(rejected.returncode, 2, rejected.stdout)
        self.assertIn("Frozen candidate changed", rejected.stderr)
        context = packet["context"]
        manual = {key: context[key] for key in ("project", "submission", "candidate", "reviewer")}
        manual.update(id="manual-review", type="review", decision="accepted", receipt="bypass fixture")
        blocked = self.call("apply", "-", input_text=json.dumps(manual))
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("managed by run-plan", blocked.stderr)
        status = self.cli("status", "--brief")
        self.assertEqual((status["head"], status["phase"]), ("A", "review"))
        self.assertEqual(self.calls("B"), [])

        changed.write_bytes(original)
        changed.replace(blob)
        (self.root / "A" / "candidate.txt").write_bytes(b"workspace changed after submission")
        self.assertEqual(self.review(packet, "accepted", "Reviewed the original frozen bytes.")["head"], "B")

    def test_timeout_requires_explicit_recovery_before_resuming(self):
        self.plan(self.project("A", task="timeout fixture", timeout=1))
        failed = self.run_plan()
        self.assertEqual((failed["state"], failed["detail"], failed["run"]),
                         ("dispatch_attention", "timed_out", "pilot-A-1"))
        self.assertEqual(self.run_plan("--retry-blocked")["state"], "dispatch_attention")
        self.assertEqual(self.calls("A"), ["timeout fixture"])
        self.cli("dispatch-recover", "pilot-A-1", "--reason", "Verified timed-out process stopped")
        self.assertEqual(self.run_plan()["state"], "awaiting_retry")

        manual = {"id": "manual-attempt", "project": "A", "type": "start", "worker": "operator"}
        blocked = self.call("apply", "-", input_text=json.dumps(manual))
        self.assertEqual(blocked.returncode, 2)
        self.assertIn("managed by run-plan", blocked.stderr)
        packet = self.reviewable(self.run_plan("--retry-blocked"), "A")
        self.assertEqual(packet["context"]["submission"], "pilot-A-2-submit")
        self.assertEqual(len(self.calls("A")), 2)
        self.assertIn("Verified timed-out process stopped", self.calls("A")[1])
        self.review(packet, "accepted", "Verified the retried candidate.")
        self.assertEqual(self.run_plan(), {"state": "complete", "accepted": ["A"]})

    def test_grant_attempt_is_idempotent_and_allows_exactly_one_more_run(self):
        self.plan(self.project("A", max_attempts=1))
        first = self.reviewable(self.run_plan(), "A")
        self.review(first, "changes", "Include the missing proof.")
        limited = self.run_plan()
        self.assertEqual((limited["state"], limited["attempts"]), ("attempt_limit", 1))
        self.assertEqual(self.calls("A"), ["normal fixture"])

        grant = ("grant-attempt", "A", "--id", "proof-followup", "--reason")
        reason = "One more attempt to collect the evidence"
        self.assertEqual(self.cli(*grant, reason), {"added": 1, "project": "A"})
        self.assertEqual(self.cli(*grant, reason), {"added": 0, "project": "A"})
        conflict = self.call(*grant, "A different authorization")
        self.assertEqual(conflict.returncode, 2)
        self.assertIn("different content", conflict.stderr)

        second = self.reviewable(self.run_plan(), "A")
        self.assertEqual(second["context"]["submission"], "pilot-A-2-submit")
        self.assertEqual(len(self.calls("A")), 2)
        self.review(second, "changes", "The same proof is still missing.")
        limited = self.run_plan()
        self.assertEqual((limited["state"], limited["attempts"]), ("attempt_limit", 2))
        self.assertEqual(len(self.calls("A")), 2)

    def test_invalid_paths_and_manifest_changes_are_rejected(self):
        spec = self.project("A")
        self.plan({**spec, "candidate_files": ["../outside.txt"]})
        invalid = self.call("run-plan", self.manifest)
        self.assertEqual(invalid.returncode, 2)
        self.assertIn("relative candidate file paths", invalid.stderr)
        self.assertEqual(self.cli("status")["projects"], {})

        self.plan(spec)
        self.reviewable(self.run_plan(), "A")
        self.plan({**spec, "task": "a materially different request"})
        conflict = self.call("run-plan", self.manifest)
        self.assertEqual(conflict.returncode, 2)
        self.assertIn("different manifest", conflict.stderr)
        self.assertEqual(self.calls("A"), ["normal fixture"])


if __name__ == "__main__":
    unittest.main()
