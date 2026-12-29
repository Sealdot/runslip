"""Fictional inspection. The only CLI and relay live in the test's private home."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import assignment
import context_store
from capabilities import stamp

ROOT = Path(__file__).resolve().parents[1]
FAKE_DEVIN = r"""
from pathlib import Path
import json, os, sys, time
home = Path.home()
args = sys.argv[1:]
case = os.environ.get("CASE")
with (home / "calls").open("a") as output:
    print(json.dumps(args), file=output)
assert Path.cwd() == home / os.environ["WORKSPACE"]
if args == ["auth","status"]:
    print("Logged in locally" if case != "signed-out" else "Not logged in")
elif args == ["models"]:
    print("other" if case == "unavailable" else "  claude-fable-5-2-medium     Fable")
elif args == ["list","--format","json"]:
    print(json.dumps([dict(state="running" if case in ("busy", "busy-source") else None,
                           id="desktop-session", working_directory=str(home / "source") if case=="busy-source" else os.getcwd())]))
elif args[-1:] == ["--print"]:
    assert args[:-2] == ["--process-model=in-process","--respect-workspace-trust","true",
                        "--permission-mode","normal","--model","claude-fable-5-2-medium","--prompt-file"]
    assert not sys.stdin.read()
    assert os.getsid(0) == os.getpid()
    prompt = Path(args[-2]).read_text()
    assert "Static review only" in prompt and "mock.txt" in prompt and "List issues" in prompt
    assert "PRIVATE" not in prompt
    if case == "race":
        time.sleep(0.2)
    if case == "locked":
        print("session_locked", file=sys.stderr)
        sys.exit(1)
    if case == "changed":
        (home / "source" / "mock.txt").write_text("changed")
    if case != "empty":
        print("Fictional observation. Recheck the label.")
else:
    sys.exit(73)
"""

FAKE_RELAY = """
import json, os, sqlite3, sys
from pathlib import Path
db = sqlite3.connect(Path(os.environ["RELAY_STATE_DIR"])/"relay.sqlite3")
args = sys.argv[1:]
if args[0] == "add":
    card = json.loads(Path(args[1]).read_text())
    assert not card["checkpoint"]["safe_to_resume"]
    assert "devin_session" not in card and "review_thread" not in card
    db.execute("insert into jobs values(?,?,?,0,?)",(card["id"],card["project"],"planned",json.dumps(dict(card=card))))
    if os.environ.get("CASE") == "competing":
        db.execute("insert into jobs values(?,?,?,0,?)",("manual",str(Path.home() / "source"),"attached","{}"))
elif args[0] == "submit":
    if os.environ.get("CASE") == "lost-submit":
        sys.exit(1)
    row, = db.execute("select body from jobs where id=?",(args[1],)).fetchone()
    body=json.loads(row)
    receipt=json.loads(Path(args[2]).read_text())
    assert receipt["candidate"] == body["card"]["checkpoint"]["candidate"]
    assert all(Path(f).is_file() for f in receipt["evidence"])
    body["receipt"]=receipt
    db.execute("update jobs set body=?, phase='review',rev=1 where id=?",(json.dumps(body),args[1]))
else:
    sys.exit(74)
db.commit()
"""


@unittest.skipUnless(os.name == "posix", "POSIX provider")
class DevinReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.root = self.home / "frozen 示例"
        self.source = self.home / "source"
        self.relay = self.home / "relay" / "relay.sqlite3"
        self.folder = self.home / ".local/state/runslip/devin"
        self.pending = self.home / "calls"
        self.planfile = self.home / "plan.json"
        self.archive = self.home / "knowledge"
        self.env = dict(
            os.environ,
            PATH=str(self.home),
            HOME=str(self.home),
            WORKSPACE=self.root.name,
            RELAY_STATE_DIR=str(self.relay.parent),
            PYTHONDONTWRITEBYTECODE="1",
            CASE="normal",
        )
        for name in ("codex", "devin"):
            binary = self.home / name
            binary.write_text(
                "#!" + sys.executable + "\n" + (FAKE_DEVIN if name == "devin" else "raise SystemExit(1)")
            )
            binary.chmod(0o700)
        for directory in (self.root, self.source):
            directory.mkdir()
            (directory / "mock.txt").write_bytes(b"atlas")
        frozen = {"mock.txt": hashlib.sha256(b"atlas").hexdigest()}
        self.task = dict(
            id="ui",
            state="open",
            action="inspect",
            work="Check this view",
            why="PRIVATE",
            read=["mock.txt"],
            write=[],
            resources=[],
            accept=["List issues"],
            files=frozen,
            originals=frozen,
        )
        now = datetime.now(timezone.utc)
        self.worker = dict(
            ready=True,
            observed_at=stamp(now - timedelta(seconds=3)),
            expires_at=stamp(now + timedelta(minutes=12)),
            proof=dict(read="PRIVATE", inspect="trial"),
            blocked={},
            allow={"ui": "PRIVATE"},
        )
        self.plan = dict(
            version=1,
            project="atlas",
            revision="r1",
            goal="PRIVATE",
            lead="codex-cli",
            reviewer="editor",
            tasks=[self.task],
            workers={"devin-cli": self.worker},
        )
        self.store_plan()
        self.job = assignment.job_id(self.plan, "ui")
        self.reservation = self.folder / self.job
        self.opts = ["--check-root", self.root, "--source-root", self.source]
        self.trust = self.home / ".local/share/devin/cli/trusted_workspaces.json"
        self.trust.parent.mkdir(parents=True)
        self.trust.write_text(json.dumps({"trusted_paths": [str(self.root)]}))

    def store_plan(self):
        self.planfile.write_text(json.dumps(self.plan))

    def setup_relay(self):
        self.relay.parent.mkdir()
        with closing(sqlite3.connect(self.relay)) as db:
            db.execute("create table jobs(id text primary key, project text, phase text, rev integer, body text)")
        script = self.home / ".agents/skills/codex-devin-relay/scripts/relay.py"
        script.parent.mkdir(parents=True)
        script.write_text(FAKE_RELAY)
        self.opts.append("--relay")

    def call(self, *extra, success=True, task="ui"):
        proc = subprocess.run(
            [
                sys.executable,
                "-BS",
                ROOT / "runqueue.py",
                "--db",
                self.relay,
                "devin-review",
                self.planfile,
                task,
                *self.opts,
                *extra,
            ],
            cwd=self.home,
            env=self.env,
            check=False,
            timeout=20,
            capture_output=True,
            text=True,
        )
        self.assertNotIn("Traceback", proc.stderr)
        if success is None:
            return proc.returncode
        self.assertEqual(proc.returncode, 0 if success else 2, proc.stderr)
        return json.loads(proc.stdout) if success else proc.stderr

    def sends(self):
        return [json.loads(line) for line in self.pending.read_text().splitlines() if "--print" in line]

    def test_preview_is_inert_digest_bound_and_scoped(self):
        path = self.home / "prompt"
        preview = self.call("--prompt-out", path)
        self.assertFalse(preview["sent"])
        self.assertEqual(preview["model"], "claude-fable-5-2-medium")
        self.assertEqual(preview["prompt_sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertNotIn("PRIVATE", path.read_text())
        self.assertNotIn("mock.txt", str(preview))
        self.assertEqual(preview, self.call())
        self.call("--prompt-out", path, success=False)
        self.call("--send", "wrong", success=False)
        self.task["accept"] = ["different"]
        self.store_plan()
        self.call("--send", preview["approval_digest"], success=False)
        self.assertFalse(self.pending.exists() or self.folder.exists() or self.relay.exists())

    def test_one_session_returns_evidence_without_signoff(self):
        result = self.call("--send", self.call()["approval_digest"])
        self.assertEqual(result["phase"], "review")
        self.assertTrue(result["sent"])
        self.assertIsNone(result["session_id"])
        self.assertEqual(self.call("--status")["previous"]["phase"], "review")
        self.assertEqual(len(self.sends()), 1)
        self.assertEqual(
            (self.reservation / "draft.md").read_bytes(), (self.reservation / "stdout.log").read_bytes()
        )
        self.assertTrue((self.reservation / "process.json").exists())
        self.assertEqual(self.reservation.stat().st_mode & 0o077, 0)
        self.call(success=False)
        (self.reservation / "draft.md").write_text("changed")
        self.assertEqual(self.call("--status")["previous"]["phase"], "attention")
        self.assertEqual(len(self.sends()), 1)

    def test_concurrent_submissions_and_renamed_duplicates(self):
        self.env["CASE"] = "race"
        token = self.call()["approval_digest"]
        with ThreadPoolExecutor(max_workers=2) as executor:
            codes = list(executor.map(lambda _: self.call("--send", token, success=None), range(2)))
        self.assertEqual(sorted(codes), [0, 2])
        self.task["id"] = "renamed"
        self.worker["allow"] = {"renamed": "same inspection"}
        self.store_plan()
        status = self.call("--status", task="renamed")
        self.assertEqual(status["previous"]["id"], self.job)
        self.assertEqual(status["reservation"], str(self.reservation))
        self.call(task="renamed", success=False)
        self.assertEqual(len(self.sends()), 1)

    def test_failed_preflight_does_not_reserve_or_dispatch(self):
        for case in ("busy", "busy-source", "unavailable", "signed-out"):
            self.env["CASE"] = case
            self.call("--send", self.call()["approval_digest"], success=False)
        self.assertFalse(self.sends())
        self.trust.write_text('{"trusted_paths":[]}')
        before = self.pending.read_bytes()
        self.call("--send", self.call()["approval_digest"], success=False)
        self.assertEqual(before, self.pending.read_bytes())
        self.assertFalse(self.folder.exists())

    def test_unsupported_scope_changed_or_linked_inputs(self):
        for change in (
            dict(state="owned"),
            dict(action="audit"),
            dict(action="implement"),
            dict(resources=["tablet"]),
            dict(write=["file"]),
            dict(skills=["run"]),
        ):
            self.plan["tasks"] = [dict(self.task, **change)]
            self.store_plan()
            self.call(success=False)
        self.plan["tasks"] = [self.task]
        self.store_plan()
        token = self.call()["approval_digest"]
        (self.source / "mock.txt").write_text("different")
        self.call("--send", token, success=False)
        (self.source / "mock.txt").write_text("atlas")
        (self.root / "mock.txt").rename(self.root / "other")
        (self.root / "mock.txt").symlink_to("other")
        self.call("--send", token, success=False)
        self.assertFalse(self.pending.exists())

    def test_no_retry_after_session_lock_empty_or_changed_original(self):
        for index, case in enumerate(("locked", "empty", "changed"), 1):
            self.env["CASE"] = case
            self.plan["revision"] = str(index)
            self.task["work"] = "Check version " + str(index)
            self.store_plan()
            token = self.call()["approval_digest"]
            self.assertIn("Unconfirmed", self.call("--send", token, success=False))
            self.call("--send", token, success=False)
            self.assertEqual(self.call("--status")["previous"]["phase"], "attention")
            self.assertEqual(len(self.sends()), index)

    def test_reservations_shared_across_providers_and_projects(self):
        elsewhere = self.folder.parent / "antigravity" / self.job
        elsewhere.mkdir(parents=True)
        self.call(success=False)
        self.assertEqual(self.call("--status")["previous"]["worker"], "antigravity-cli")
        self.plan["project"] = "birch"
        self.store_plan()
        self.call("--send", self.call()["approval_digest"])
        result = subprocess.run(
            [sys.executable, "-BS", ROOT / "runqueue.py", "assign", self.planfile, "--source-root", self.source],
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        )
        row = json.loads(result.stdout)["tasks"][0]
        self.assertEqual((row["decision"], row["relay"]["worker"]), ("wait", "devin-cli"))

    def test_registered_manual_or_terminal_job_never_relaunches(self):
        self.setup_relay()
        for status in ("planned", "attached", "running", "review", "attention", "closed", "cancelled"):
            key = self.job if status in ("closed", "cancelled") else "manual"
            with closing(sqlite3.connect(self.relay)) as db:
                db.execute("delete from jobs")
                db.execute(
                    "insert into jobs values(?,?,?,6,?)",
                    (key, str(self.source), status, json.dumps(dict(previous_receipt=dict(candidate="old")))),
                )
                db.commit()
            original = self.relay.read_bytes()
            previous = self.call("--status")["previous"]
            self.assertEqual((previous["id"], previous["phase"], previous["has_receipt"]), (key, status, True))
            self.call(success=False)
            self.assertEqual(self.relay.read_bytes(), original)
        self.opts.remove("--relay")
        self.call(success=False)
        self.assertFalse(self.pending.exists())

    def test_approved_relay_card_and_receipt(self):
        self.setup_relay()
        preview = self.call()
        self.assertFalse(self.folder.exists())
        self.call("--send", preview["approval_digest"])
        self.assertEqual(self.call("--status")["previous"]["phase"], "review")
        with closing(sqlite3.connect(self.relay)) as db:
            body = json.loads(db.execute("select body from jobs").fetchone()[0])
            self.assertNotIn("PRIVATE", str(body))
            self.assertEqual(body["receipt"]["candidate"], preview["candidate"])
        self.call("--send", preview["approval_digest"], success=False)
        self.assertEqual(len(self.sends()), 1)

    def test_frozen_review_separate_from_unrelated_return_in_trusted_project(self):
        self.setup_relay()
        parent = self.home / "project"
        parent.mkdir()
        self.root = self.root.rename(parent / "screens")
        self.source = self.source.rename(parent / "source")
        self.opts = ["--check-root", self.root, "--source-root", self.source, "--relay",
                     "--cli-workspace", parent, "--knowledge", self.archive]
        self.env["WORKSPACE"] = parent.name
        self.plan.update(version=2, goal="Approved context")
        self.store_plan()
        doc = context_store.seed(self.plan, self.archive)
        doc["tasks"]["ui"]["destinations"]["devin-cli"] = dict(
            account="local", scope="PRIVATE", allow=["goal"], budget=8192, reserve=1024, transport="native")
        context_store.save(self.plan, doc, self.archive)
        self.call(success=False)  # the project itself has no explicit trust entry
        self.trust.write_text(json.dumps({"trusted_paths": [str(parent)]}))
        with closing(sqlite3.connect(self.relay)) as db:
            db.execute("insert into jobs values(?,?,?,1,?)", ("old", str(parent), "review",
                       json.dumps({"receipt": {"candidate": "old-build"}})))
            db.commit()
            self.call(success=False)
            self.opts.extend(["--workspace-receipt", "old"])
            preview = self.call("--prompt-out", self.home / "prompt")
            self.assertIn("screens/mock.txt", (self.home / "prompt").read_text())
            db.execute("insert into jobs values(?,?,?,1,?)", ("duplicate", str(parent), "closed",
                       json.dumps({"receipt": {"candidate": preview["candidate"]}})))
            db.commit()
            self.call(success=False)
            db.execute("delete from jobs where id='duplicate'")
            db.execute("update jobs set phase='running',rev=2")
            db.commit()
            self.call("--send", preview["approval_digest"], success=False)
            db.execute("update jobs set phase='review',rev=3")
            db.commit()
            self.call("--send", preview["approval_digest"], success=False)
            self.assertFalse(self.pending.exists())
            self.call("--send", self.call()["approval_digest"])
            self.assertEqual(len(self.sends()), 1)
            self.assertEqual(list(db.execute("select project,phase,rev from jobs order by rowid")),
                             [(str(parent), "review", 3), (str(self.root), "review", 1)])

    def test_adaptive_ui_review_requires_pinned_version_and_binds_policy(self):
        self.plan.update(version=2, goal="Review UI hierarchy")
        self.task.update(work="Review UI hierarchy", skills=["ui-review"])
        self.worker["proof"]["ui-review"] = "Synthetic screen critique"
        self.store_plan()
        doc = context_store.seed(self.plan, self.archive)
        doc["tasks"]["ui"]["destinations"]["devin-cli"] = dict(
            account="local", scope="PRIVATE", allow=["goal"], budget=8192, reserve=1024, transport="native")
        context_store.save(self.plan, doc, self.archive)
        path = self.home / "policy.json"
        self.opts.extend(["--knowledge", self.archive, "--adaptive", path])
        model = "claude-fable-5-2-medium"
        entry = dict(version="unknown", proof="fixture", modes=["fresh"], tasks=["ui"])
        policy = dict(version=1, project="atlas", revision="r1", goal=self.plan["goal"],
                      workers={"devin-cli": dict(slots=1, models={model: entry})}, tasks={})
        path.write_text(json.dumps(policy))
        self.call(success=False)
        entry["version"] = model
        path.write_text(json.dumps(policy))
        preview = self.call()
        self.assertEqual(preview["allocation"]["model"], model)
        policy["tasks"]["ui"] = dict(topic="design")
        path.write_text(json.dumps(policy))
        self.call("--send", preview["approval_digest"], success=False)
        self.assertFalse(self.pending.exists())
        result = self.call("--send", self.call()["approval_digest"])
        self.assertEqual(result["allocation"]["topic"], "design")
        self.assertEqual(len(self.sends()), 1)

    def test_manual_review_in_subdirectory_appears_after_preview(self):
        self.setup_relay()
        token = self.call()["approval_digest"]
        with closing(sqlite3.connect(self.relay)) as db:
            db.execute(
                "insert into jobs values(?,?,?,0,?)", ("manual", str(self.source / "review"), "attached", "{}")
            )
            db.commit()
        self.call("--send", token, success=False)
        self.root.rename(self.home / "archived")
        self.assertEqual(self.call("--status")["previous"]["id"], "manual")
        self.assertFalse(self.pending.exists() or self.folder.exists())

    def test_competing_manual_registration_stops_before_model(self):
        self.setup_relay()
        self.env["CASE"] = "competing"
        token = self.call()["approval_digest"]
        self.call("--send", token, success=False)
        self.call("--send", token, success=False)
        self.assertFalse(self.call("--status")["has_process_record"])
        self.assertFalse(self.sends())

    def test_previous_receipt_matches_closed_manual_job_by_candidate(self):
        self.setup_relay()
        preview = self.call()
        with closing(sqlite3.connect(self.relay)) as db:
            body = json.dumps({"previous_receipt": {"candidate": preview["candidate"]}})
            db.execute("insert into jobs values(?,?,?,1,?)", ("manual", str(self.source), "closed", body))
            db.commit()
        status = self.call("--status")
        self.assertEqual(status["previous"]["id"], "manual")
        self.call("--send", preview["approval_digest"], success=False)
        self.assertFalse(self.pending.exists())

    def test_lost_submit_keeps_output_and_reservation(self):
        self.setup_relay()
        self.env["CASE"] = "lost-submit"
        token = self.call()["approval_digest"]
        self.call("--send", token, success=False)
        self.call("--send", token, success=False)
        self.assertTrue((self.reservation / "draft.md").is_file())
        self.assertFalse((self.reservation / "receipt.json").exists())
        status = self.call("--status")
        self.assertEqual(status["previous"]["phase"], "planned")
        self.assertTrue(status["has_process_record"] and status["has_draft"])
        self.assertEqual(status["local"]["phase"], "attention")
        self.assertEqual(len(self.sends()), 1)

    def test_knowledge_is_required_and_scope_checked(self):
        self.plan.update(version=2, goal="Approved context")
        self.store_plan()
        self.call(success=False)
        self.opts.extend(["--knowledge", self.archive])
        doc = context_store.seed(self.plan, self.archive)
        context_store.save(self.plan, doc, self.archive)
        self.call(success=False)
        doc = context_store.seed(self.plan, self.archive)
        doc["tasks"]["ui"]["destinations"]["devin-cli"] = dict(
            account="local", scope="PRIVATE", allow=["goal"], budget=8192, reserve=1024, transport="native"
        )
        context_store.save(self.plan, doc, self.archive)
        preview = self.call()
        self.assertEqual(preview["context_binding"]["edition"], 2)
        context_store.save(self.plan, context_store.seed(self.plan, self.archive), self.archive)
        self.call("--send", preview["approval_digest"], success=False)
        result = self.call("--send", self.call()["approval_digest"])
        self.assertIn("Approved context", (Path(result["draft"]).parent / "prompt.txt").read_text())
        self.assertNotIn("PRIVATE", (Path(result["draft"]).parent / "prompt.txt").read_text())
