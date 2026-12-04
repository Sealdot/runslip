"""Capture before/after stdout against the same fictional inputs on two checkouts."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evaluation/results"
CLOCK = "2026-12-04T03:00:10Z"


def call(cli, *args):
    return subprocess.check_output([sys.executable, "-S", str(cli), *map(str, args)], cwd=ROOT).decode("utf-8")


def capture(reference):
    old, new = reference / "runqueue.py", ROOT / "runqueue.py"
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch) / "practice"
        example = json.loads(call(old, "route-example", folder))
        db = ["--db", folder / "queue.sqlite3"]
        legacy = ["--db", Path(scratch) / "manual.db"]
        call(old, *legacy, "apply", "examples/two-projects.json")
        caps = folder / "capabilities.json"
        plan = folder / "atlas-route.json"
        manifest = folder / "manifest.json"
        preview = json.loads(call(old, "route-preview", plan, "--snapshot", caps))
        call(old, *db, "route-approve", manifest, plan, "--snapshot", caps, "--digest", preview["plan_digest"],
             "--by", "fictional-operator", "--source", "fixture-comparison", "--expires", example["example_expiry"])
        commands = {"doctor": ["doctor", "--snapshot", caps], "route-preview": ["route-preview",
                    "examples/route-choices.json", "--snapshot", "examples/capabilities.json", "--at", CLOCK],
                    "status": [*legacy, "status", "--brief"], "route-status": [*db, "route-status", "atlas"]}
        results = {}
        for name, args in commands.items():
            before = call(old, *args)
            after = call(new, *args)
            if before != after:
                raise RuntimeError(f"Default stdout changed for {name}")
            results[name] = dict(default_sha256=hashlib.sha256(before.encode()).hexdigest(),
                                 before_json=before, same_default_stdout=True,
                                 en=call(new, *args, "--format", "text"), zh=call(new, *args, "--format", "text", "--lang", "zh"))
        # Only the fixture adapter on an explicitly enrolled temporary queue can run here.
        result = json.loads(call(new, *db, "run-plan", manifest, "--route", plan, "--snapshot", caps))
        if result["state"] != "awaiting_review":
            raise RuntimeError("Expected independent review of the fixture candidate")
        for lang in ("en", "zh"):
            (OUT / f"run-report.{lang}.txt").write_text(call(new, *db, "run-report", "--lang", lang), encoding="utf-8")
    return results


def publish(captures, lang):
    en = lang == "en"
    lines = ["# " + ("Four commands before and after" if en else "四个命令改版前后"), "",
             ("Both checkouts read the same inputs. Default JSON stdout matched byte for byte on all four invocations. The excerpts below come directly from the full captures."
              if en else "两个版本读取同一批输入。四次调用的默认 JSON 标准输出逐字节相同。下列节选直接取自完整实录。"),
             "[JSON](cli-captures.json)", ""]
    for name, r in captures.items():
        before = r["before_json"].splitlines()
        after = r[lang].splitlines()
        lines.extend([f"## `{name}`", "", "479030d · JSON", "", "```json", *before[:8], "```", "",
                      ("Candidate · text" if en else "本候选 · 人读输出"), "", "```text",
                      *(after[:9] if name == "doctor" else after), "```", ""])
    lines.extend([("The doctor snapshot and approved managed ledger came from a new route-example directory. The status comparison used the bundled two-project history. The preview used route-choices.json and the fixed replay clock."
                   if en else "doctor 读取新建练习目录里的快照，route-status 查询同一虚构账本的批准记录。status 使用仓库内双项目事件，route-preview 使用 route-choices.json 及固定重放时钟。"), "",
                  ("Reproduce using a checkout of the review baseline." if en else "用审阅基线的源码副本复现。"), "",
                  "```sh", "python3 -S evaluation/compare_cli.py --reference /path/to/479030d", "```", ""])
    (OUT / f"cli.{lang}.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reference", type=Path, required=True)
    OUT.mkdir(parents=True, exist_ok=True)
    captures = capture(p.parse_args().reference.resolve())
    (OUT / "cli-captures.json").write_text(json.dumps(captures, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for language in ("en", "zh"):
        publish(captures, language)
