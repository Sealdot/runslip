# Run two projects with Codex and an independent reviewer

Use a Mac or Linux machine, Python 3.9+, and a signed-in Codex CLI on PATH. This tutorial runs two small text-file tasks in new directories and consumes your usual Codex allowance. The offline `demo` command replays a fictional history without starting a model.

## Start a queue

From the RunSlip source directory, run the following in a POSIX shell. Keep this terminal or record the three printed paths so you can resume later.

```sh
app="$PWD/runqueue.py"
trial=$(mktemp -d)
mkdir "$trial/atlas" "$trial/birch"
cp examples/demo-plan.json "$trial/plan.json"
db="$trial/queue.sqlite3"
printf '%s\n' "$app" "$trial" "$db"
python3 "$app" --db "$db" run-plan "$trial/plan.json" --watch-seconds 120
```

Atlas produces a four-line file with a header and three RGB color names. Birch produces a list of primes and their sum. Each project declares its own workspace, task, acceptance goal, designated reviewer and candidate file. Workspaces are relative to the manifest. The default sandbox is read-only. Both tutorial tasks explicitly request workspace writes. Atlas retains the queue head while its reviewer examines the file. [Example manifest](../examples/demo-plan.json)

If the JSON result says `running`, repeat the last command. You can close the terminal and run the same command later. It reconciles the original private receipt. One external implementation is launched per attempt. Use `status --brief` to see the queue independently.

## Inspect the candidate and return a decision

1. When the state becomes `awaiting_review`, open the JSON at `review_packet`. Copy it to a new response file. Keep the original template for reconnects. The `context.evidence` value contains the absolute path to a private evidence JSON and its SHA-256 digest.
2. In the evidence JSON, read `files`. Each entry records the display path, byte count and SHA-256. The frozen file is in `../objects/<sha256>` relative to the evidence JSON's directory. For this demo its display name is `artifact.txt`. Give the designated reviewer the goal, packet ID, candidate ID and the actual frozen file. A remote GPT needs those selected materials attached or pasted into its own conversation.
3. Ask the reviewer to inspect the exact bytes, return the packet ID and decide `accepted` or `changes`. Copy their decision and explanation into the response file. Fill in all five fields in `response`. Set `source` to a reference you can check later. Leave `context` and the top-level identifiers intact. RunSlip trusts the local operator to identify the reviewer. [Review format and example](review.md)
4. Import the response, then resume the queue.

```sh
python3 "$app" --db "$db" review-import "$trial/atlas-response.json"
python3 "$app" --db "$db" run-plan "$trial/plan.json" --watch-seconds 120
python3 "$app" --db "$db" status --brief
```

A `changes` decision sends the original goal and the reviewer's feedback to a fresh Atlas attempt. It produces a new submission and review packet, even if the file hash stays the same. An `accepted` Atlas decision lets Birch start. Repeat the review for Birch with its own packet. The final response is `{"state":"complete","accepted":["atlas","birch"]}`. To keep one coordinator running while a second terminal imports decisions, include `--follow-reviews --watch-seconds 600`. During a pending review it watches the local ledger without calling a model.

## Operate a real plan

| Manifest setting | Behaviour |
|---|---|
| `id`, `goal`, `reviewer`, `workspace`, `task` | Queue in array order. Choose a concrete observable goal and name the intended reviewer. Existing workspaces may belong to separate repositories. |
| `candidate_files` | List every deliverable the reviewer should sign. Relative regular file paths are frozen and hashed. Only these files form the candidate, so list source or test outputs needed to make your decision. |
| `sandbox`, `timeout`, `max_attempts` | Choose `read-only` or `workspace-write`, a timeout in seconds and a per-project attempt limit. Defaults are read-only, 600 seconds and three attempts. The example uses two attempts per project. |
| Optional `simulator` | `{"udid":"YOUR-DEVICE-UUID","mode":"inventory"}` or `boot`. After implementation, RunSlip obtains the cooperative host lock and checks the device before submitting. Heavy work launched independently by a worker or IDE needs its own resource coordination. [Simulator guide](simulator.md) |

Use the same persistent database and manifest when resuming. The plan is pinned to its task, workspaces, device and acceptance criteria. Put a new batch in its own database. Preserve the database and its adjacent `.dispatch` and `.artifacts` directories together, at their original paths. They hold private model receipts, candidate files and evidence. Other tools can use the raw event CLI for manual queues. Manifest-managed projects use the bound worker, evidence and review commands.

| State | Next action |
|---|---|
| `running` / `waiting_device` | A bounded watch rechecks the active process or machine. Inspect `detail` for the observed pressure. |
| `dispatch_attention` | Inspect `dispatch-status RUN`, its logs and the actual workspace. A confirmed failure can be closed with `dispatch-recover RUN --reason TEXT`. Ambiguous runs have a separate reconciliation procedure. [Codex recovery](codex.md) |
| `awaiting_retry` | Inspect the last interruption or missing candidate. Re-run the same manifest with `--retry-blocked` to authorize a new attempt. |
| `device_attention` | Read the returned request, UDID and reason. For an ambiguous return, use `sim-reconcile` while the original queue owns the claim. A reconciled return allows a fresh verification. |
| `evidence_attention` | Inspect the pinned candidate and receipt. The reviewer may use `review-export` to return `changes` and request fresh evidence. |
| `attempt_limit` | After reviewing the cause, run `grant-attempt PROJECT --id REQUEST --reason TEXT`. Each distinct grant permits one extra attempt. Resume the plan and include `--retry-blocked` if the run was interrupted. |

Use `note PROJECT TEXT` and `history --project PROJECT` to keep a private record of an observation, your action and its outcome. Share a small fictional reproduction when proposing a reusable rule. [Feedback template](../.github/ISSUE_TEMPLATE/workflow-case.yml)
