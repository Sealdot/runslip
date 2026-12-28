"""Common approval, input checks and local receipts for one-shot text handoffs."""

import hashlib
import os
import shutil
import subprocess
import tempfile
import time
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import assignment
from capabilities import canonical, digest, discover, read_json, stamp
from handoff import file_status, text
from runqueue import require

MAX_BYTES = 1024 * 1024


def prior_jobs(plan):
    """One-shot providers share the stable task ID, even after a change of owner."""
    import antigravity_adapter
    import devin_adapter
    import doubao_adapter

    previous = {}
    for adapter in (doubao_adapter, antigravity_adapter, devin_adapter):
        for task, job in adapter.prior_jobs(plan).items():
            require(task not in previous, "Conflicting text reservations. Check both original sessions.")
            previous[task] = job
    return previous


def receipts(plan, root, worker):
    previous = {}
    for task in plan["tasks"]:
        key = assignment.job_id(plan, task["id"])
        folder = root / key
        if not os.path.lexists(folder):
            continue
        phase = "attention"
        if (folder / "receipt.json").is_file():
            receipt = read_json(folder / "receipt.json")
            if (isinstance(receipt, dict) and receipt.get("phase") == "review"
                    and receipt.get("worker") == worker and receipt.get("job") == key
                    and receipt.get("candidate") == digest(task.get("files"))
                    and file_status(str(folder / "draft.md"), [folder.resolve()],
                                    receipt.get("draft_sha256")) == "match"):
                # Only the coordinator records a reviewed task as done.
                phase = "closed" if task["state"] == "done" else "review"
        previous[task["id"]] = dict(id=key, phase=phase, worker=worker)
    return previous


def materials(task, directory):
    root = Path(directory).expanduser().resolve(strict=True)
    require(root.is_dir() and root != root.parent, "Select a specific input directory.")
    texts, remaining = [], MAX_BYTES
    for name in task["read"]:
        path = root / name
        require(path.resolve(strict=True) == path and path.is_file(), "Use regular files without symlinks.")
        with path.open("rb") as stream:
            data = stream.read(remaining + 1)
        remaining -= len(data)
        require(remaining >= 0 and hashlib.sha256(data).hexdigest() == task["files"][name],
                "Input too large or changed. Check the frozen text.")
        value = data.decode("utf-8-sig")
        require(text(value) and "\0" not in value, "Use nonempty UTF-8 text.")
        texts.append(value)
    return texts


def prepare(args, *, worker, actions, sample, rule, **options):
    import context_sync
    import adaptive
    policy = adaptive.load(args)
    allocation = None
    knowledge = getattr(args, "knowledge", None)
    tools = getattr(args, "local_tools", None)
    if policy is not None:
        require(not args.sample and worker == "antigravity-cli" and knowledge,
                "Adaptive native sending requires a model-pinning Antigravity task with --knowledge. Use approved file handoffs otherwise.")
    if args.sample:
        require(not any((args.plan, args.task, args.source_root, args.check_root, args.relay, knowledge, tools)),
                "The built-in fictional sample takes no project input.")
        job = "sample-" + digest(sample)[:24]
        binding = dict(job=job, candidate=digest(sample), reviewer="operator")
        payload = sample
    else:
        require(args.plan and args.task and args.check_root, "Supply PLAN TASK --check-root DIR.")
        plan = read_json(args.plan)
        assignment.validate(plan)
        task = next((t for t in plan["tasks"] if t["id"] == args.task), None)
        require(task and task["action"] in actions and task.get("files") and not task["write"]
                and not task["resources"] and not set(task.get("skills", [])) & {"run", "write"},
                "Select a supported text-only action with frozen inputs.")
        now = datetime.now(timezone.utc)
        report = assignment.assess(plan, discover(now, local=True, tools=tools), now, args.db if args.relay else None,
                                   args.source_root, prior_jobs(plan), knowledge=knowledge, check_root=args.check_root, adaptive=policy)
        row = next(r for r in report["tasks"] if r["id"] == args.task)
        require(row["decision"] == "offer" and row["selected"] == worker,
                f"No live {worker} offer. Check assign and existing receipts before dispatch.")
        if policy is not None:
            allocation = adaptive.selected(report, args.task)
            require(options.get("model") in (None, allocation["model"]) and
                    allocation["version"] == allocation["model"],
                    "Use the verified, version-specific model slug as both model and version.")
            options.update(model=allocation["model"], allocation=allocation)
        if not knowledge:
            payload = dict(work=task["work"], accept=task["accept"], materials=materials(task, args.check_root))
        binding = dict(job=assignment.job_id(plan, args.task), candidate=digest(task["files"]),
                       reviewer=plan["reviewer"], plan_digest=report["plan_digest"],
                       relay=digest(str(Path(args.db).expanduser().resolve())) if args.relay else None)
    if knowledge:
        packet = context_sync.build(plan, args.task, worker, knowledge, args.check_root, native=True, allocation=allocation)
        binding["context_binding"] = context_sync.metadata(packet)
        prompt = packet["body"].encode()
    else:
        prompt = rule.encode() + canonical(payload)
    require(len(prompt) <= MAX_BYTES and len(prompt.decode()) <= 262144, "Prompt exceeds CLI limits.")
    request = dict(binding, worker=worker, prompt_sha256=hashlib.sha256(prompt).hexdigest(),
                   size_bytes=len(prompt), sample=args.sample, **options)
    return dict(request, approval_digest=digest(request)), prompt


def save(path, data):
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def reserve(folder, request, prompt, prepare, args, *, alias=None):
    # Serialize only the last recheck and mkdir across providers, never the model call.
    import fcntl
    folder.parent.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (folder.parent.parent / ".text-handoff.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        require(prepare(args) == (request, prompt), "The request changed during verification.")
        folder.parent.mkdir(exist_ok=True, mode=0o700)
        folder.mkdir(mode=0o700)
        save(folder / "request.json", canonical(dict(request, reserved_at=stamp(datetime.now(timezone.utc)))))
        if alias is not None:
            save(alias, canonical(dict(job=request["job"])))


def trace(directory, folder, receipt):
    """Preserve provider evidence even when session identity is unavailable."""
    import recovery
    root = Path(directory).expanduser().resolve()
    binding = receipt["context_binding"]
    draft = folder.resolve() / "draft.md"
    expected = receipt["draft_sha256"]
    job = receipt["job"]
    pin = recovery.snapshot(root / "vault", ["native", job, binding["packet"]],
                            {str(draft): expected}, [draft.parent])
    event = dict(job=job, packet=binding["packet"], worker=receipt["worker"], phase=receipt["phase"],
                 received_at=receipt["received_at"], elapsed_ms=receipt["elapsed_ms"],
                 requested_model=receipt.get("model"), actual=receipt.get("actual"),
                 has_session=bool(receipt.get("session_id")), snapshot=pin)
    body = canonical(event)
    recovery.publish(recovery.private(root / "runs"), digest([job, binding["packet"]]) + ".json",
                     hashlib.sha256(body).hexdigest(), data=body)


def run(args, root, prepare, binary, login, dispatch):
    request, prompt = prepare(args)
    folder = root / request["job"]
    if args.send is None:
        return dict(request, phase="preview", sent=False, prior=folder.exists())
    require(args.send == request["approval_digest"], "Review the exact request digest before sending.")
    require(not folder.exists(), "Already reserved. Check the original receipt or session.")
    cli = shutil.which(binary)
    require(cli and os.name == "posix", f"A configured {binary} CLI on POSIX is required.")
    cli = str(Path(cli).absolute())
    with tempfile.TemporaryDirectory(prefix="runslip-draft-") as scratch:
        scratch = str(Path(scratch).resolve())
        try:
            auth = subprocess.run([cli, *login], cwd=scratch, timeout=30,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            raise ValueError(f"{binary} login check timed out. Nothing sent.") from None
        require(auth.returncode == 0, f"Verify {binary} login. Nothing sent.")

        reserve(folder, request, prompt, prepare, args)
        try:
            started = time.monotonic()
            session, draft = dispatch(cli, scratch, prompt, folder, request)
        except (OSError, subprocess.TimeoutExpired, ValueError) as error:
            raise ValueError(f"Unconfirmed handoff {request['job']} ({type(error).__name__}). "
                             f"Check the original session before any retry. Reservation: {folder}") from None
    save(folder / "draft.md", draft)
    receipt = dict(request, phase="review", elapsed_ms=round((time.monotonic() - started) * 1000), session_id=session, draft_sha256=hashlib.sha256(draft).hexdigest(),
                   received_at=stamp(datetime.now(timezone.utc)))
    if request["worker"] == "antigravity-cli" and request.get("model"):
        # The adapter verifies this versioned model slug during init before sending bytes.
        receipt["actual"] = dict(model=request["model"], version=request["model"],
                                 mode="fresh", parent=None)
    if "context_binding" in request:
        import context_sync
        try:
            plan = read_json(args.plan)
            task = next(t for t in plan["tasks"] if t["id"] == args.task)
            packet = context_sync.build(plan, args.task, request["worker"], args.knowledge, args.check_root, native=True,
                                        allocation=request.get("allocation"))
            require(context_sync.metadata(packet) == request["context_binding"] and
                    (not task.get("originals") or assignment.verify_inputs(task["originals"], args.source_root)),
                    "Changed knowledge or originals.")
        except (ValueError, OSError, StopIteration, KeyError, TypeError):
            receipt.update(phase="attention", reason="context_changed")
    save(folder / "receipt.json", canonical(receipt))
    result = dict(receipt, draft=str(folder / "draft.md"), receipt=str(folder / "receipt.json"))
    if "context_binding" in request and receipt["phase"] == "review":
        import context_feedback
        try:
            trace(args.knowledge, folder, receipt)
            result["feedback"] = context_feedback.capture(args.knowledge, packet, receipt)
        except (OSError, ValueError, sqlite3.Error):
            # Provider output is durable. Reconcile it, never call the provider again.
            result["feedback"] = dict(stage="reconcile", resend=False)
    return result


def options(parser, label):
    if label == "Antigravity":
        parser.add_argument("--adaptive", metavar="POLICY", help="bind a live, verified model choice")
    parser.add_argument("--knowledge", metavar="DIR", help="bind approved project knowledge to the prompt")
    parser.add_argument("--local-tools", metavar="FILE", help="use the same local inventory as assign")
    parser.add_argument("plan", nargs="?")
    parser.add_argument("task", nargs="?")
    parser.add_argument("--sample", action="store_true", help="use only a fixed fictional trial")
    parser.add_argument("--check-root", metavar="DIR", help="root of frozen UTF-8 inputs")
    parser.add_argument("--source-root", metavar="DIR", help="root of pinned originals")
    parser.add_argument("--relay", action="store_true", help="recheck the Devin relay in --db read-only")
    parser.add_argument("--send", metavar="DIGEST", help=f"send this approved preview to {label} once")
