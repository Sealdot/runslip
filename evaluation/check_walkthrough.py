"""Run both README quickstarts in clean local directories, timing command execution."""

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.install import PAYLOAD


def replay(lang):
    readme = ROOT / ("README.md" if lang == "en" else "README.zh-CN.md")
    source = readme.read_text(encoding="utf-8")
    blocks = re.findall(r"^```sh\n(.*?)^```", source, flags=re.M | re.S)
    commands = [shlex.split(line) for block in blocks for line in block.strip().splitlines()]
    allowed = ["demo", "route-preview", "apply", "status", "run-report"]
    actions = [args[4] if args[2] == "--db" else args[2] for args in commands]
    if actions != allowed or any(cmd[:2] != ["python3", "runqueue.py"] for cmd in commands):
        raise ValueError("The quickstart changed; review its offline commands before replay.")
    with tempfile.TemporaryDirectory() as scratch:
        work = Path(scratch)
        for name in PAYLOAD:
            dest = work / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
        env = dict(os.environ, PATH="", PYTHONUTF8="1", PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
        env.pop("PYTHONPATH", None)
        records = []
        for args in commands:
            start = time.perf_counter()
            p = subprocess.run([sys.executable, "-S", *args[1:]], cwd=work, env=env,
                               encoding="utf-8", capture_output=True, timeout=15)
            if p.returncode:
                raise RuntimeError(p.stderr)
            records.append(dict(command=args, seconds=round(time.perf_counter() - start, 4),
                                exit_code=p.returncode, stdout=p.stdout))
        report = (work / "run-report.txt").read_text(encoding="utf-8")
        expected = ["head birch" if lang == "en" else "队首 birch", "example-api", '"added": 14',
                    "Queue head  birch" if lang == "en" else "当前队首  birch"]
        if not all(term in row["stdout"] for row, term in zip(records, expected)) or "14" not in report:
            raise RuntimeError("Expected queue transition, exclusion and export were not observed.")
        return dict(language=lang, readme_sha256=hashlib.sha256(source.encode()).hexdigest(),
                    process_seconds=round(sum(r["seconds"] for r in records), 4), commands=records,
                    exported_report=report)


if __name__ == "__main__":
    result = dict(observed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                  evidence="automated clean-directory CLI replay", human_participants=0, python=sys.version.split()[0],
                  runs=[replay(lang) for lang in ("en", "zh")])
    print(json.dumps(result, indent=2, ensure_ascii=False))
