# Operating RunSlip

From the unpacked source folder, use `python3 runqueue.py` on macOS/Linux or `py -3 runqueue.py` on Windows. To install a relocatable macOS/Linux command in a fresh prefix, run `python3 tools/install.py --prefix ./local-tools`. The command is then `./local-tools/bin/runslip`. Place the ledger outside any workspace a real worker may edit.

## Turn an inspection brief into a proposal

```sh
python3 runqueue.py plan-draft "Check whether the exported file opens." --project atlas --workspace atlas --reviewer gpt-review --acceptance "The frozen export opens in the viewer." --candidate export.txt
```

The free text becomes the task. Explicit fields supply the workspace, observable acceptance criterion, candidate files and reviewer. Leaving fields out produces `needs_input` and the list of gaps. A complete proposal has `ready_for_review`, an inspection followed by an audit, and `approved: false`. This deterministic template supports English or Chinese text. Interpretation of open-ended requests and automatic project decomposition are research work.

A planning GPT can fill the same fields through a manual file handoff. Codex reviews the proposed boundary, dependencies and acceptance rule. For a real v1 manifest the operator must deliberately place the reviewed `proposed_project` under `{"version": 1, "projects": [...]}`, confirm the workspace exists, and authorize execution. For a managed route the operator separately pins the capability snapshot, fills the route plan and approves its digest. The draft format is distinct from both runnable formats.

## Practice an approval-bound inspection

`route-example` builds two fictional workspaces, a fixture-only ledger, a current snapshot and two unapproved route plans. In a POSIX shell, choose a directory that does not exist yet.

```sh
python3 runqueue.py route-example practice
python3 runqueue.py --db practice/queue.sqlite3 route-status atlas --format text
python3 runqueue.py route-preview practice/atlas-route.json --snapshot practice/capabilities.json --format text
```

Check the displayed digest, worker, reviewer, files, budget and expiry. For this fictional exercise, replace `DIGEST` with the value just reviewed and `EXPIRY` with the future UTC timestamp printed as `example_expiry`. The separate approval is the operator’s decision.

```sh
python3 runqueue.py --db practice/queue.sqlite3 route-approve practice/manifest.json practice/atlas-route.json --snapshot practice/capabilities.json --digest DIGEST --by fixture-operator --source fixture-practice --expires EXPIRY
python3 runqueue.py --db practice/queue.sqlite3 run-plan practice/manifest.json --route practice/atlas-route.json --snapshot practice/capabilities.json
python3 runqueue.py --db practice/queue.sqlite3 route-status atlas --format text
python3 runqueue.py --db practice/queue.sqlite3 run-report --out practice-report.txt
```

The local receiver reads the frozen bytes and records its external ID. The `awaiting_review` state keeps Atlas at the head with its device returned. To review, use `review-export atlas --out packet.json` against this database, send the packet and frozen files to the designated reviewer, and import the real response with `review-import packet.json`. Managed review sources have the form `reviewer-id#message-reference`. A changes decision creates a new attempt. A matching acceptance advances the queue. [Review format](review.md) · [Sample pre-acceptance report](../evaluation/results/run-report.en.txt)

## Working with real tools

`doctor` checks allowlisted executables on PATH. An optional snapshot carries the source, observation time, conflicts and freshness of each fact. `doctor --codex-metadata --format text` explicitly starts a local metadata client. It requests the account type and plan, the default rate-limit windows, and one catalog page of up to 100 models. A continuation is reported when present. Account identifiers and provider responses are excluded from the published observation. Subscription access, model availability, workspace write access and the price of a particular run have separate evidence. [Tool observations and Devin conditions](../evaluation/results/tools.en.md)

The real Codex entry is the POSIX **v1 manifest path**. It launches a provider task even if the watch interval is zero. Configure a signed-in CLI, explicit allowance and an authorized workspace before using the real walkthrough. During recovery, check the stored external run ID and receipts. Reconcile uncertain shutdown or worker ownership before authorizing another attempt. Keep the database and sibling dispatch/artifact directories together for rollback. [Real Codex walkthrough](pilot.md) · [v0.1.1 release and device limits](https://github.com/Sealdot/runslip/releases/tag/v0.1.1)

## Reproduce the published assets

`python3 -S tools/build_diagrams.py` builds the four diagrams per language. `python3 -S evaluation/build_report.py` generates all benchmark tables, raw outputs and SVG charts. The optional POSIX recorder needs Pillow, pyte and monospace/CJK fonts. From a UTF-8 environment with Python 3 on the system search path, run `python3 tools/record_demo.py en` or `zh`. The renderer accepts `--mono` and `--cjk` font paths. `--render-only` replays the committed asciicast. These authoring packages are separate from the CLI's standard-library runtime.
