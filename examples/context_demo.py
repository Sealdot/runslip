"""Offline first handoff, changed inventory, readback and loss. Never starts an AI."""

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(root):
    archive, plan = root / "knowledge", root / "plan.json"
    inputs, sources = root / "inputs", archive / "sources"
    sources.mkdir(parents=True)
    inputs.mkdir()

    def cli(*args):
        proc = subprocess.run([sys.executable, "-BS", ROOT / "runqueue.py", *args, "--knowledge", archive],
                              cwd=root, capture_output=True, encoding="utf-8", timeout=12)
        if proc.returncode:
            raise ValueError(proc.stderr)
        return json.loads(proc.stdout)

    project = json.loads((ROOT / "examples/assignment.json").read_text(encoding="utf-8"))
    project.update(version=2, goal="巡查员需要在无网现场查看地图与图例。")
    upstream, check, _ = project["tasks"]
    upstream["state"] = "done"
    claim = inputs / "claim.txt"
    claim.write_text("已支持在平板上离线重开。", encoding="utf-8")
    check.update(depends_on=["export"], read=[claim.name], files={claim.name:hashlib.sha256(claim.read_bytes()).hexdigest()},
                 work="核对这句发布文案。", accept=["指出证据边界并给出建议。"])
    project["tasks"] = [upstream, check]
    write(plan, project)
    draft = cli("context-init", plan)
    write(sources / "export.json", dict(project="atlas", revision="export-r3", task="export", receipt="E17",
        candidate="M17", summary="M17 已成功导出。", limitations="平板断网重开尚未验证。"))
    draft.update(history="known")
    draft["items"].update(
        decision=dict(kind="decision", state="active", source="D1", body="现场无网，放弃在线图例。"),
        tablet=dict(kind="rule", state="active", source="D2", body="在目标平板断网重开同一文件。"),
        export=dict(kind="result", state="active", source="E17", body="M17 已成功导出。", task="export", file="export.json"))
    spec = draft["tasks"]["legend"]
    spec.update(needs=["decision"], dependencies={"export":"export"})
    for worker, account in [("fixture-worker", "acct-fixture"), ("example-api", "api-scope")]:
        spec["destinations"][worker] = dict(account=account, scope="fictional exercise only",
            allow=list(draft["items"]), budget=4096, reserve=512, transport="file")
    write(root / "draft.json", draft)
    cli("context-save", plan, "draft.json")
    snapshot = ROOT / "examples/capabilities.json"
    def choose(path):
        result = cli("assign", plan, "--snapshot", path, "--at", "2026-12-04T03:00:10Z", "--check-root", inputs)
        return result["tasks"][1]["selected"]

    worker = choose(snapshot)
    inventory = json.loads(snapshot.read_text(encoding="utf-8"))
    inventory["endpoints"] = [e for e in inventory["endpoints"] if e["endpoint_id"] != worker]
    write(root / "second.json", inventory)
    print("更换虚构工具清单", worker, "→", choose("second.json"))

    args = ["context-preview", plan, "legend", "--worker", worker, "--check-root", inputs, "--session", "S"]
    packet = cli(*args)
    print("首次接手", packet["mode"], packet["body"])
    write(root / "packet.json", packet)
    proof = dict(session="S", run="demo-1", worker=worker, account="acct-fixture", packet=packet["packet"])
    for stage in ("delivered", "understood"):
        filename = stage + ".json"
        quote = "只确认导出，不能宣称支持离线重开。"
        sha = write(sources / filename, proof if stage == "delivered" else dict(reply=quote))
        write(root / "feedback.json", dict(proof, stage=stage, evidence=filename, sha256=sha,
              checked_by="demo-editor", assessment="本例核对了 E17 的范围", quote=quote))
        cli("context-record", "packet.json", "feedback.json")
    # In production this must come from actual session readback, never from the sender's preview.
    write(root / "readback.json", dict(session="S", run="demo-1", packet=packet["packet"],
                                      items=packet["context"]["items"]))
    draft = cli("context-init", plan)
    draft["items"]["tablet"]["body"] = "在目标平板断网重开同一文件并逐条检查图例。"
    write(root / "next.json", draft)
    cli("context-save", plan, "next.json")
    delta = cli(*args, "--retained", "readback.json")
    print("有模拟读回凭据", delta["mode"], "重新发送", delta["supplied"], "沿用", delta["reused"])
    print("读回丢失", cli(*args)["mode"])
    print("本地文件", root)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        folder = Path(sys.argv[1]).expanduser().resolve()
        folder.mkdir(mode=0o700, parents=True, exist_ok=False)
        run(folder)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp))
