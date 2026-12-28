"""A fictional revision and a late receipt. All writes stay in a temporary directory."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def demo(folder):
    cli = [sys.executable, "-S", ROOT / "runqueue.py", "--db", folder / "practice.sqlite"]
    events = json.loads((ROOT / "examples/two-projects.json").read_bytes())

    def append(batch):
        subprocess.run([*cli, "apply", "-"], input=json.dumps(batch), encoding="utf-8",
                       stdout=subprocess.DEVNULL, check=True)

    def check(spec, *flags):
        path = folder / "selection.json"
        path.write_text(json.dumps(spec), encoding="utf-8")
        return subprocess.check_output([*cli, "handoff", "--preflight", path, "--check-root", folder,
                                        "--lang", "zh", *flags], encoding="utf-8")

    append(events[:5])
    source, draft = folder / "original.md", folder / "current.md"
    limit = "预览只读本地副本，不上传笔记。"
    source.write_text(limit, encoding="utf-8")
    draft.write_text("## 预览\n" + limit, encoding="utf-8")
    # The coordinator selects an existing passage and the job that could affect the release notes.
    selected = dict(version=1, delivery=str(draft),
                    constraints={"隐私": dict(source=str(source), quote=limit)},
                    topics={"atlas": "导出的文稿能否在目标阅读器中打开"})
    start = json.loads(check(selected, "--draft"))
    start["checks"]["隐私"]["keep"] = "## 预览"

    draft.write_text("## 预览\n可预览和导出笔记。", encoding="utf-8")
    append(events[5:6])
    print(check(start, "--format", "text", "--brief"))

    # After reading the actual receipt, restore the limit and explain the remaining gap.
    draft.write_text("## 预览\n" + limit + "\n可以导出笔记。", encoding="utf-8")
    revised = json.loads(check(start, "--draft"))
    revised["checks"]["隐私"]["keep"] = "## 预览"
    revised["checks"]["atlas"]["defer"] = "只验证了导出。等阅读器打开同一份文稿后再承诺兼容。"
    print(check(revised, "--format", "text", "--brief"))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        demo(Path(tmp).resolve())
