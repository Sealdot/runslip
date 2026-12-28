"""Opt-in queue transport check with a real CLI and a loopback-only synthetic model."""
import contextlib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import codex_wake

MARKER = "RunSlip-cold-control-001"


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        if MARKER.encode() not in data or self.headers.get("Authorization"):
            self.send_error(400)
            return
        self.server.hits.append(time.monotonic())
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        item = dict(id="msg_001", type="message", role="assistant", status="completed",
                    content=[dict(type="output_text", text="ACK")])
        for event in (dict(type="response.created", response=dict(id="resp_001")),
                      dict(type="response.output_item.done", output_index=0, item=item),
                      dict(type="response.completed", response=dict(id="resp_001", status="completed",
                           output=[item], usage=dict(input_tokens=1, output_tokens=1, total_tokens=2)))):
            self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())


@contextlib.contextmanager
def creator(binary, home):
    with subprocess.Popen([binary, "app-server", "--listen", "stdio://"], cwd=home,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True) as child:
        lines = queue.Queue()
        def pump():
            for line in child.stdout:
                lines.put(json.loads(line))
        threading.Thread(target=pump, daemon=True).start()
        def rpc(method, params, seq=None):
            request = dict(method=method, params=params)
            if seq:
                request["id"] = seq
            child.stdin.write(json.dumps(request) + "\n")
            child.stdin.flush()
            if seq:
                while True:
                    msg = lines.get(timeout=10)
                    if msg.get('id') == seq:
                        if 'error' in msg:
                            raise RuntimeError(msg['error'])
                        return msg['result']
        try:
            rpc("initialize", dict(clientInfo=dict(name="runslip", title="RunSlip", version="1")), 1)
            rpc("initialized", {})
            thread = rpc("thread/start", dict(cwd=home, ephemeral=False), 2)["thread"]
            if thread["modelProvider"] != "runslip_test":
                raise RuntimeError("Unexpected provider")
            rpc("thread/name/set", dict(threadId=thread['id'], name='runslip-control'), 3)
            yield thread['id']
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def main():
    binary = shutil.which("codex")
    if not binary or os.name != "posix":
        raise SystemExit("Requires the local Codex CLI on POSIX.")
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="rs-cold-") as home, \
            ThreadingHTTPServer(("127.0.0.1", 0), Model) as http, \
            patch.dict(os.environ, dict(HOME=home, CODEX_HOME=home, TMPDIR=home,
                       PATH=os.environ["PATH"], LANG="en_US.UTF-8"), clear=True):
        http.hits = []
        threading.Thread(target=http.serve_forever, daemon=True).start()
        config = f'''model_provider = "runslip_test"
model = "gpt-5"
web_search = "disabled"
[model_providers.runslip_test]
name = "RunSlip loopback"
base_url = "http://127.0.0.1:{http.server_port}/v1"
wire_api = "responses"
'''
        Path(home, "config.toml").write_text(config)
        socket = Path(home, "app-server-control/app-server-control.sock")
        try:
            if codex_wake.check()['daemon'] != 'daemon_absent':
                raise RuntimeError("Expected an empty home")
            with creator(binary, home) as cold:
                time.sleep(.3)
            start = time.monotonic()
            result = codex_wake.notify(cold, MARKER, cwd=home, binary=binary, start_if_missing=True)
            print(result, flush=True)
            for _ in range(100):
                if http.hits:
                    break
                time.sleep(.1)
            time.sleep(.5)
            print("cold requests", len(http.hits), "elapsed", round(time.monotonic() - start, 1), flush=True)
            if result["wake"] != "resume_requested" or len(http.hits) != 1:
                raise RuntimeError("Cold thread did not dispatch exactly once")
            with creator(binary, home) as warm:
                result = codex_wake.notify(warm, MARKER, cwd=home, binary=binary, start_if_missing=True)
                print(result, flush=True)
                for _ in range(100):
                    if len(http.hits) > 1:
                        break
                    time.sleep(.1)
                time.sleep(.5)
                print("warm requests", len(http.hits) - 1, flush=True)
                if result["wake"] not in ("active_writer", "resume_requested") or len(http.hits) != 2:
                    raise RuntimeError("Warm thread did not dispatch exactly once")
        finally:
            if socket.is_socket():
                subprocess.run([binary, "app-server", "daemon", "stop"], cwd=home,
                               capture_output=True, timeout=20, check=True)
            http.shutdown()


if __name__ == "__main__":
    main()
