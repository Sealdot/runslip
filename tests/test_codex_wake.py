"""No daemon, contacts or real queue writes."""
import json
import subprocess
import unittest
from unittest.mock import patch

import codex_wake as wake

TARGET = "10000000-0000-4000-8000-000000000001"
TOKEN = "20000000-0000-4000-8000-000000000002"


def result(out="", err="", code=0):
    return subprocess.CompletedProcess([], code, out, err)


MISSING = result(err="failed to connect to /private/app-server-control.sock: No such file or directory", code=1)
READY = result('{"status":"running"}')
SUCCESS = f"Queued message {TOKEN} for thread {TARGET}."
WARNING = f"Warning: message was queued, but could not resume thread {TARGET}: "


class WakeTests(unittest.TestCase):
    def send(self, *responses, start=True):
        with patch.object(wake, "_call", side_effect=responses) as run:
            data = wake.notify(TARGET, "private notice", binary="codex", cwd=".", start_if_missing=start)
        calls = [c.args[0] for c in run.call_args_list]
        queues = [c for c in calls if c[1] == "queue"]
        self.assertEqual(queues, [["codex", "queue", "--thread", TARGET, "--resume", "--message", "private notice"]])
        self.assertNotIn("private", json.dumps(data))
        return data, [cmd[-1] for cmd in calls[:-1]]

    def test_daemon_missing_start_once_confirm_before_sending(self):
        info, steps = self.send(MISSING, result(), READY, result(SUCCESS))
        self.assertEqual(steps, ["version", "start", "version"])
        self.assertTrue(info["start_attempted"])
        self.assertEqual(info["wake"], "resume_requested")
        self.assertEqual(info["queue_id"], TOKEN)
        self.assertEqual(wake.delivery(info), "awaiting_receipt")
        self.assertEqual(wake.delivery(info, received="now"), "received")

    def test_health_never_starts_a_service(self):
        with patch("shutil.which", return_value="codex"), patch.object(wake, "_call", return_value=MISSING) as run:
            self.assertEqual(wake.check()["daemon"], "daemon_absent")
            run.assert_called_once_with(["codex", "app-server", "daemon", "version"], 5, None)
        with patch("shutil.which", return_value=None), patch.object(wake, "_call") as run:
            self.assertEqual(wake.check()["daemon"], "cli_missing")
            self.assertEqual(wake.notify(TARGET, "abc", cwd=".")["state"], "not_sent")
            run.assert_not_called()

    def test_other_writer_is_never_stepped_on(self):
        data, steps = self.send(READY, result(SUCCESS, WARNING + "already has an active writer"))
        self.assertEqual(steps, ["version"])
        self.assertEqual((data["wake"], data["resume_warning"]), ("active_writer", True))
        self.assertEqual(wake.delivery(data), "awaiting_receipt")
        self.assertEqual(wake.delivery(data, taken=True), "taken")

    def test_timeout_ambiguous_result_or_wrong_target_never_resends(self):
        for response in [subprocess.TimeoutExpired("cmd", 20), OSError(), result(""), result(SUCCESS, code=5),
                         result(SUCCESS.replace(TARGET, TOKEN)), result(SUCCESS + "\n" + SUCCESS)]:
            with self.subTest(response=response):
                data, _ = self.send(READY, response)
                self.assertIsNone(data["queue_id"])
                self.assertEqual(wake.delivery(data), "queue_unconfirmed")

    def test_start_failure_retains_queue_warning_even_with_success_code(self):
        data, _ = self.send(MISSING, subprocess.TimeoutExpired("cmd", 30), MISSING,
                            result(SUCCESS, WARNING + "start a local daemon or specify a server with --remote"))
        self.assertEqual((data["state"], data["wake"]), ("queued", "daemon_absent"))
        self.assertEqual(wake.delivery(data), "wake_unconfirmed")
        self.assertEqual(wake.delivery(data, received="now"), "received")
        self.assertEqual(wake.delivery(dict(state="queued", resume_warning=True)), "wake_unconfirmed")

    def test_unknown_health_does_not_start_or_restart(self):
        for health in [result("bad json"), result("[]"), result(err="permission denied", code=1),
                       subprocess.TimeoutExpired("cmd", 5), OSError()]:
            data, steps = self.send(health, result(SUCCESS))
            self.assertEqual(steps, ["version"])
            self.assertEqual(data["wake"], "resume_unverified")
        data, steps = self.send(MISSING, result(SUCCESS), start=False)
        self.assertEqual(steps, ["version"])
        self.assertFalse(data["start_attempted"])

    def test_unrelated_warning_distinguished_from_resume_failure(self):
        data, _ = self.send(READY, result(SUCCESS, "Warning: private unrelated warning"))
        self.assertEqual(data["wake"], "warning_unclassified")
        self.assertFalse(data["resume_warning"])
        data, _ = self.send(READY, result(SUCCESS, WARNING + "permission denied"))
        self.assertEqual(data["wake"], "resume_failed")

    def test_invalid_target_not_sent(self):
        with patch.object(wake, "_call") as run:
            with self.assertRaises(ValueError):
                wake.notify("invalid", "task", cwd=".")
            run.assert_not_called()
