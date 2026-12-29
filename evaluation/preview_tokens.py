"""Compare two CLI renderings of the same fictional Atlas handoff."""
import argparse
import hashlib
from html import escape
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "evaluation/results/preview-tokens.json"
ENCODING = "o200k_base"


def run(directory, *args):
    process = subprocess.run([sys.executable, "-X", "utf8", "-BS", *args], cwd=directory,
                             capture_output=True, encoding="utf-8", timeout=60, check=True)
    return process.stdout


def sample():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        run(root, ROOT / "examples/context_demo.py", "atlas")
        preview = (ROOT / "runqueue.py", "context-preview", "atlas/plan.json", "legend",
                   "--knowledge", "atlas/knowledge", "--check-root", "atlas/inputs",
                   "--worker", "fixture-worker")
        full = run(root, *preview)
        brief = run(root, *preview, "--brief")
        saved = json.loads(run(root, *preview, "--brief", "--out", "private.json"))
        packet, summary = json.loads(full), json.loads(brief)
        if (saved.pop("saved") != "private.json" or saved != summary
                or (root / "private.json").read_text(encoding="utf-8") != full
                or not summary["preview_only"] or "body" in summary or "context" in summary
                or any(summary[k] != packet[k] for k in ("packet", "prompt_sha256", "size_bytes", "mode"))
                or hashlib.sha256(packet["body"].encode()).hexdigest() != summary["prompt_sha256"]):
            raise ValueError("The full file, preview or binding changed.")
        return {"full": full, "brief": brief}, len(packet["body"].encode())


def chart(lang, data):
    zh = lang == "zh"
    first, second = (data["stdout"][k]["tokens"] for k in ("full", "brief"))
    percent = f"{100*(1-second/first):.1f}%"
    size = data["body_bytes"]
    title = "交接预览需要多少 Token？" if zh else "How many tokens does a handoff preview need?"
    description = (f"虚构地图任务，完整预览 {first}，简报 {second}，正文仍为 {size} 字节。"
                   if zh else f"Fictional map task. Full preview {first}, brief {second}. The handoff is still {size} bytes.")
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="380" viewBox="0 0 1000 380" role="img" aria-labelledby="t d" lang="{lang}">',
        f'<title id="t">{escape(title)}</title><desc id="d">{escape(description)}</desc>',
        '<style>text{font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}</style>',
        '<rect width="1000" height="380" rx="18" fill="#f2f6f2"/>',
        '<rect x="665" y="32" width="303" height="260" rx="16" fill="#103f39"/>',
        '<path d="M32 312H968" stroke="#bbcdc5"/>',
    ]

    def label(x, y, text, size, color="#123b36", weight=500, anchor="start"):
        lines.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
                     f'text-anchor="{anchor}" fill="{color}">{escape(text)}</text>')

    label(36, 52, "RUNSLIP    /    ATLAS     ·     " + ("虚构地图任务" if zh else "FICTIONAL MAP TASK"), 16, "#43665e", 650)
    label(34, 97, title, 31 if zh else 24, weight=700)
    for y, name, n, color in [(150, "完整预览" if zh else "Full preview", first, "#90aaa3"),
                               (234, "简报  --brief" if zh else "Brief preview  --brief", second, "#007b65")]:
        label(36, y, name, 21, weight=600)
        label(624, y, f"{n:,}", 25, weight=700, anchor="end")
        lines.append(f'<rect x="36" y="{y+13}" width="588" height="23" rx="5" fill="#dfebe5"/>')
        lines.append(f'<rect x="36" y="{y+13}" width="{588*n/first:.2f}" height="23" rx="5" fill="{color}"/>')
    label(692, 82, "预览输出 Token 减少" if zh else "Fewer preview tokens", 21, "#e3f3ec", 550)
    label(688, 163, percent, 72, "#b9f6ce", 720)
    lines.append('<path d="M692 194H941" stroke="#548079"/>')
    label(692, 232, "交接正文保持不变" if zh else "Handoff unchanged", 21, "white", 620)
    label(692, 263, f"{size:,} " + ("字节  ·  摘要一致" if zh else "bytes  ·  same digest"), 18, "#d4eae1")
    label(36, 352, ("仅测量终端预览文本   ·   o200k_base   ·   未调用模型，未测量账单变化" if zh else
                    "CLI output only   ·   o200k_base   ·   No model calls or billing measurements"), 18, "#34574f")
    return "\n".join(lines + ["</svg>", ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true", help="recount with tiktoken 0.14.0 and rebuild charts")
    args = parser.parse_args()
    strings, length = sample()
    if args.measure:
        import tiktoken
        if tiktoken.__version__ != "0.14.0":
            parser.error("Use tiktoken==0.14.0 for the published benchmark")
        enc = tiktoken.get_encoding(ENCODING)
        data = dict(fixture="Atlas legend, edition 2", encoding=ENCODING, tiktoken=tiktoken.__version__,
                    body_bytes=length, stdout={k: dict(tokens=len(enc.encode_ordinary(v)),
                    sha256=hashlib.sha256(v.encode()).hexdigest()) for k, v in strings.items()})
        RESULT.write_bytes((json.dumps(data, indent=2) + "\n").encode())
    else:
        data = json.loads(RESULT.read_bytes())
        if length != data["body_bytes"] or any(hashlib.sha256(v.encode()).hexdigest() != data["stdout"][k]["sha256"]
                                                for k, v in strings.items()):
            raise ValueError("Atlas output changed. Inspect the change and rerun with --measure.")
    for lang in ("en", "zh"):
        path = ROOT / "docs/assets" / lang / "preview-tokens.svg"
        svg = chart(lang, data)
        if args.measure:
            path.write_bytes(svg.encode())
        elif path.read_text(encoding="utf-8") != svg:
            raise ValueError(f"Stale illustration: {path.name}")
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
