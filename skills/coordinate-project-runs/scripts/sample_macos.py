#!/usr/bin/env python3
"""Read one macOS host sample for a development queue. Requires only Python 3."""

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone


def read_command(*args):
    return subprocess.run(
        args, capture_output=True, check=True, text=True, timeout=5,
        env={**os.environ, "LC_ALL": "C"},
    ).stdout


def swap_counter():
    raw = read_command("/usr/bin/vm_stat")
    page_size = re.search(r"page size of (\d+) bytes", raw)
    swapouts = re.search(r"^Swapouts:\s*(\d+)\.?\s*$", raw, re.MULTILINE)
    if not page_size or not swapouts:
        raise ValueError("vm_stat did not report its page size and swapout count")
    return int(page_size[1]), int(swapouts[1]), time.monotonic()


def swap_rate(interval):
    first_size, first_count, first_time = swap_counter()
    time.sleep(interval)
    last_size, last_count, last_time = swap_counter()
    if first_size != last_size or last_count < first_count or last_time <= first_time:
        raise ValueError("swapout counters changed discontinuously")
    return round((last_count - first_count) * last_size / (last_time - first_time) / 2**20, 3)


def memory_pressure():
    level = int(read_command("/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level").strip())
    names = {1: "normal", 2: "warning", 4: "critical"}
    if level not in names:
        raise ValueError(f"unrecognized memory pressure level {level}")
    return names[level]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", default=".", help="existing path on the volume used for the job")
    parser.add_argument("--interval", type=float, default=1.5, help="seconds between swap readings (0.2 to 30)")
    args = parser.parse_args()
    if not math.isfinite(args.interval) or not 0.2 <= args.interval <= 30:
        parser.error("--interval must be between 0.2 and 30 seconds")
    if sys.platform != "darwin":
        print(json.dumps({"status": "unsupported", "reason": "macOS is required"}))
        return 2

    errors = {}
    sample = {"logical_cpus": os.cpu_count()}
    readers = {
        "swapout_mib_per_s": lambda: swap_rate(args.interval),
        "load_1m": lambda: round(os.getloadavg()[0], 2),
        "memory_pressure": memory_pressure,
        "disk_free_gib": lambda: round(shutil.disk_usage(args.path).free / 2**30, 2),
    }
    for field, read in readers.items():
        try:
            sample[field] = read()
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            sample[field] = None
            errors[field] = str(error)
    if sample["logical_cpus"] is None:
        errors["logical_cpus"] = "logical CPU count unavailable"
    sample["observed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    sample["status"] = "partial" if errors else "ok"
    if errors:
        sample["errors"] = errors
    print(json.dumps(sample, ensure_ascii=False))
    return 2 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
