#!/usr/bin/env python3
"""Install the RunSlip command under a local prefix on macOS or Linux."""

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
# Keep the release payload explicit so local scripts, ledgers and evidence stay private.
PAYLOAD = (
    "runqueue.py",
    "codex_dispatch.py",
    "pilot_loop.py",
    "capabilities.py",
    "route_policy.py",
    "managed_routes.py",
    "fixture_adapter.py",
    "route_example.py",
    "cli_views.py",
    "handoff.py",
    "preflight.py",
    "discovery.py",
    "assignment.py",
    "adaptive.py",
    "task_intake.py",
    "context_sync.py",
    "context_store.py",
    "context_feedback.py",
    "doubao_adapter.py",
    "antigravity_adapter.py",
    "devin_adapter.py",
    "text_handoff.py",
    "value_report.py",
    "thread_evidence.py",
    "plan_draft.py",
    "codex_metadata.py",
    "codex_wake.py",
    "recovery.py",
    "weekly.py",
    "usage.py",
    "overview.py",
    "fusion.py",
    "fusion_advice.py",
    "docs/fusion.md",
    "examples/fusion/brief.json",
    "examples/fusion/choices.json",
    "examples/fusion/input.txt",
    "examples/fusion/east.txt",
    "examples/fusion/west.txt",
    "examples/fusion/final.txt",
    "examples/fusion/check.txt",
    "inbox.py",
    "examples/route-plan.json",
    "examples/route-choices.json",
    "examples/assignment.json",
    "examples/devin-review.json",
    "examples/adaptive.json",
    "examples/context_demo.py",
    "examples/writing.json",
    "examples/writing-inventory.json",
    "examples/capabilities.json",
    "review_packet.py",
    "sim_resource.py",
    "examples/demo-plan.json",
    "docs/handoff.md",
    "docs/efficiency.md",
    "docs/outcomes.md",
    "docs/assignment.md",
    "docs/devin-review.md",
    "docs/adaptive.md",
    "docs/codex-wake.md",
    "docs/recovery.md",
    "docs/context-sync.md",
    "docs/context-usage.md",
    "docs/assets/zh/context-sync.html",
    "examples/two-projects.json",
    "skills/coordinate-project-runs/SKILL.md",
    "skills/coordinate-project-runs/scripts/sample_macos.py",
    "skills/thread-read-delta/SKILL.md",
    "skills/thread-read-delta/agents/openai.yaml",
    "skills/repeat-run-check/SKILL.md",
    "skills/repeat-run-check/agents/openai.yaml",
    "skills/runslip-handoff-check/SKILL.md",
    "skills/runslip-handoff-check/agents/openai.yaml",
    "skills/runslip-handoff-check/scripts/compact_json.py",
    "LICENSE",
)


def install(prefix):
    """Publish a fresh bundle, then expose it through a relative executable link."""
    prefix = prefix.expanduser().absolute()
    bindir = prefix / "bin"
    share = prefix / "share"
    command = bindir / "runslip"
    bundle = share / "runslip"
    for directory in (prefix, bindir, share):
        if directory.is_symlink():
            raise OSError(f"Installation directory is a symbolic link: {directory}")
    for target in (command, bundle):
        if os.path.lexists(target):
            raise FileExistsError(f"{target} already exists. Choose a fresh --prefix.")

    bindir.mkdir(parents=True, exist_ok=True)
    share.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".runslip-", dir=share) as scratch:
        staged = Path(scratch) / "runslip"
        for relative in PAYLOAD:
            target = staged / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, target)
        (staged / "runqueue.py").chmod(0o755)

        # Reserve the name exclusively. A POSIX rename alone can replace an empty directory.
        bundle.mkdir()
        try:
            staged.replace(bundle)
            command.symlink_to(Path("..") / "share" / "runslip" / "runqueue.py")
        except BaseException:
            if staged.exists():
                bundle.rmdir()
            else:
                bundle.rename(staged)
            raise
    return command


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, default=Path.home() / ".local",
                        help="install below this directory (default: ~/.local)")
    args = parser.parse_args()
    if os.name != "posix":
        parser.exit(2, "On Windows, run from the source directory: py -3 runqueue.py demo\n")
    if sys.version_info < (3, 9):
        parser.exit(2, "RunSlip requires Python 3.9 or newer.\n")
    try:
        command = install(args.prefix)
    except OSError as error:
        parser.exit(2, f"Installation failed: {error}\n")
    print(f"Installed {command}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
