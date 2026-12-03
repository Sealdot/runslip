#!/usr/bin/env python3
"""Exercise the public CLI against a newly created, disposable iOS simulator."""

import argparse
import json
import re
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def ctl(*args):
    result = subprocess.run(["/usr/bin/xcrun", "simctl", *args], capture_output=True,
                            text=True, timeout=90)
    if result.returncode:
        raise ValueError(f"simctl {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def devices():
    groups = json.loads(ctl("list", "devices", "--json"))["devices"]
    return [device for group in groups.values() for device in group]


def select_device():
    runtimes = json.loads(ctl("list", "runtimes", "--json"))["runtimes"]
    ios = [r for r in runtimes if r["isAvailable"] and ".SimRuntime.iOS-" in r["identifier"]]
    ios.sort(key=lambda r: tuple(int(v) for v in r["version"].split(".")), reverse=True)
    for runtime in ios:
        iphones = [d for d in runtime.get("supportedDeviceTypes", [])
                   if d.get("productFamily") == "iPhone"]
        if iphones:
            compact = next((d for d in iphones if d["identifier"].endswith("iPhone-SE-3rd-generation")), iphones[0])
            return runtime["identifier"], compact["identifier"]
    raise ValueError("Xcode must have an available iOS runtime with a supported iPhone device type.")


def cleanup(marker):
    if not marker.exists():
        return
    data = json.loads(marker.read_text(encoding="utf-8"))
    name = data["name"]
    if not re.fullmatch(r"RunSlip-smoke-[0-9a-f]{32}", name):
        raise ValueError("Unexpected smoke device marker.")
    inventory = devices()
    matches = [d for d in inventory if d["name"] == name]
    if len(matches) > 1:
        raise ValueError(f"Ambiguous smoke device name {name}.")
    if not matches and any(d["udid"].upper() == data.get("udid") for d in inventory):
        raise ValueError("Recorded device was renamed; inspect its marker.")
    if matches:
        device = matches[0]
        udid = str(uuid.UUID(device["udid"])).upper()
        if data.get("udid", udid) != udid:
            raise ValueError(f"Device ID changed for {name}; inspect its marker.")
        deadline = time.monotonic() + 45
        while device:
            reason = "device still present"
            if device["name"] != name:
                raise ValueError(f"Device {udid} was renamed; inspect its marker.")
            if device["state"] not in ("Shutdown", "Shutting Down"):
                try:
                    ctl("shutdown", udid)
                except ValueError as error:
                    print(str(error), file=sys.stderr, flush=True)
            try:
                ctl("delete", udid)
            except ValueError as error:
                reason = str(error)
            device = next((d for d in devices() if d["udid"].upper() == udid), None)
            if device and time.monotonic() >= deadline:
                raise ValueError(f"Failed to clean up {udid}: {reason}")
            if device:
                time.sleep(2)
        print(f"Deleted dedicated smoke device {udid}", flush=True)
    marker.unlink()


def queue(db, *args, payload=None):
    command = [sys.executable, str(ROOT / "runqueue.py"), "--db", str(db), *args]
    # Allow time for initial boot, first-boot migrations and observed shutdown.
    result = subprocess.run(command, text=True, input=payload, capture_output=True, timeout=900)
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"{args[0]} exited {result.returncode}.")
    return json.loads(result.stdout)


def check(db, udid, mode, wait_seconds):
    args = ["sim-check", "smoke", "--run", "smoke-run", "--udid", udid,
            "--mode", mode, "--request", "smoke-" + mode]
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            receipt = queue(db, *args)
            break
        except ValueError as error:
            if not str(error).startswith("Host deferred boot.") or time.monotonic() >= deadline:
                raise
            print(str(error), file=sys.stderr, flush=True)
            time.sleep(min(15, max(0, deadline - time.monotonic())))
    if (receipt["outcome"] != "verified" or receipt["initial"]["state"] != "Shutdown"
            or receipt["returned"]["state"] != "Shutdown"
            or (mode == "boot" and receipt["booted"]["state"] != "Booted")):
        raise ValueError(f"Missing physical observations: {receipt}")
    history = queue(db, "history")
    if receipt != queue(db, *args) or history != queue(db, "history"):
        raise ValueError(f"Retry changed the {mode} receipt or queue history.")
    if queue(db, "status")["resources"]:
        raise ValueError("Queue still holds a device after its release receipt.")
    print(json.dumps({"receipt": receipt, "retry_unchanged": True, "events": len(history)}),
          flush=True)


def smoke(db, marker, wait_seconds):
    # Verify the CLI before creating any device.
    queue(db, "apply", "-", payload=json.dumps([
        {"type": "plan", "id": "plan", "project": "smoke", "goal": "Verify iOS boot and return",
         "reviewer": "operator"},
        {"type": "start", "id": "smoke-run", "project": "smoke", "worker": "cli"},
    ]))
    runtime, device_type = select_device()
    name = "RunSlip-smoke-" + uuid.uuid4().hex
    # Record the unique name before create so the cleanup step can find the
    # device even if the CLI dies before it receives the assigned UDID.
    with marker.open("x", encoding="utf-8") as file:
        json.dump({"name": name}, file)
    try:
        udid = str(uuid.UUID(ctl("create", name, device_type, runtime))).upper()
        update = marker.with_suffix(".new-" + uuid.uuid4().hex)
        update.write_text(json.dumps({"name": name, "udid": udid}), encoding="utf-8")
        update.replace(marker)
        print(f"Created dedicated smoke device {udid} ({runtime}, {device_type})", flush=True)
        check(db, udid, "inventory", 0)
        check(db, udid, "boot", wait_seconds)
    finally:
        cleanup(marker)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--wait-seconds", type=int, default=0,
                     help="bounded wait for host pressure to clear before boot (0–600)")
    cli.add_argument("--marker", type=Path, help="device marker for recovery after interruption")
    cli.add_argument("--cleanup-only", action="store_true", help="remove the device named by --marker")
    args = cli.parse_args()
    if not 0 <= args.wait_seconds <= 600 or (args.cleanup_only and not args.marker):
        cli.error("Use a wait of 0 to 600 seconds and supply --marker with --cleanup-only.")

    def interrupt(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    if args.cleanup_only:
        cleanup(args.marker)
    else:
        with tempfile.TemporaryDirectory(prefix="runslip-smoke-") as folder:
            root = Path(folder)
            smoke(root / "queue.sqlite3", args.marker or root / "device.json", args.wait_seconds)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
