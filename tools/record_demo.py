"""Capture real POSIX PTY output to asciicast v2; render that stream to a GIF."""

import argparse
import codecs
import fcntl
import json
import os
import pty
import select
import struct
import subprocess
import termios
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COLS, ROWS = 106, 42


def record(path, lang):
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
    env = dict(PATH=os.defpath, TERM="xterm", LANG="en_US.UTF-8", PS1="$ ", PS2="> ",
               PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    # Non-login shell with a controlling PTY. No profiles, account state or user prompts.
    def attach():
        os.setsid()
        fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    proc = subprocess.Popen(["/bin/sh", "-i"], cwd=ROOT, env=env, stdin=slave, stdout=slave, stderr=slave,
                            preexec_fn=attach)
    os.close(slave)
    events = []
    decoder = codecs.getincrementaldecoder("utf-8")()
    start = time.monotonic()
    header = dict(version=2, width=COLS, height=ROWS, timestamp=int(time.time()),
                  env={"TERM": env["TERM"]}, title="RunSlip · " + ("Offline replay" if lang == "en" else "离线回放"))

    def collect(seconds, prompt=False):
        until = time.monotonic() + seconds
        received = ""
        while time.monotonic() < until:
            ready, _, _ = select.select([master], [], [], max(0, until - time.monotonic()))
            if not ready:
                break
            try:
                chunk = os.read(master, 32768)
            except OSError:
                break
            if not chunk:
                break
            value = decoder.decode(chunk)
            if value:
                events.append([round(time.monotonic() - start, 5), "o", value])
                received += value
            if prompt and received.endswith("$ "):
                return
        if prompt:
            raise RuntimeError("Shell prompt missing in captured output")

    def type_command(command):
        for ch in command:
            os.write(master, ch.encode("utf-8"))
            collect(0.010)
        os.write(master, b"\n")
        collect(10, prompt=True)

    try:
        collect(5, prompt=True)
        type_command(f"python3 runqueue.py demo --lang {lang}")
        collect(3.8)
        type_command("clear")
        type_command("python3 runqueue.py route-preview examples/route-choices.json \\\n"
                     "  --snapshot examples/capabilities.json --at 2026-12-04T03:00:10Z \\\n"
                     f"  --format text --lang {lang}")
        collect(6)
        os.write(master, b"exit\n")
        collect(0.3)
        if proc.wait(timeout=5):
            raise RuntimeError("Recorded command failed")
    finally:
        os.close(master)
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if "example-api" not in "".join(e[2] for e in events):
        raise RuntimeError("Missing route result")
    with path.open("w", encoding="utf-8") as output:
        for row in [header, *events]:
            output.write(json.dumps(row, ensure_ascii=False) + "\n")


def render(path, output, mono, cjk):
    import pyte
    from PIL import Image, ImageDraw, ImageFont
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    header, events = rows[0], rows[1:]
    screen = pyte.Screen(header["width"], header["height"])
    stream = pyte.Stream(screen)
    latin, wide = ImageFont.truetype(mono, 16), ImageFont.truetype(cjk, 16)
    cell = round(latin.getlength("M"))
    width, height = screen.columns * cell + 36, screen.lines * 20 + 65
    frames, durations = [], []
    previous = None
    index = 0
    # Sample the emulator at five frames/second. Preserve the PTY clock and reading pauses.
    for tick in range(int(events[-1][0] * 5) + 4):
        while index < len(events) and events[index][0] <= tick / 5:
            stream.feed(events[index][2])
            index += 1
        state = tuple(screen.display)
        if state == previous:
            durations[-1] += 200
            continue
        previous = state
        img = Image.new("RGB", (width, height), "#142724")
        draw = ImageDraw.Draw(img)
        draw.rectangle((0, 0, width, 35), fill="#22423d")
        draw.text((17, 6), header["title"], font=wide, fill="#deefe5")
        for y in range(screen.lines):
            ink = "#8ce2bc" if state[y].startswith(("$ ", "> ")) else "#eef3ed"
            for x, char in screen.buffer[y].items():
                if char.data.strip():
                    font = latin if all(ord(c) < 0x3000 for c in char.data) else wide
                    draw.text((18 + x * cell, 43 + y * 20), char.data, font=font, fill=ink)
        frames.append(img)
        durations.append(200)
    frames[0].save(output, save_all=True, append_images=frames[1:], duration=durations, loop=0, optimize=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("lang", choices=("en", "zh"))
    p.add_argument("--render-only", action="store_true")
    p.add_argument("--mono", default="/System/Library/Fonts/Menlo.ttc")
    p.add_argument("--cjk", default="/System/Library/Fonts/Hiragino Sans GB.ttc")
    a = p.parse_args()
    folder = ROOT / "docs" / "assets" / a.lang
    folder.mkdir(parents=True, exist_ok=True)
    cast = folder / "offline.cast"
    if not a.render_only:
        record(cast, a.lang)
    render(cast, folder / "offline.gif", a.mono, a.cjk)
