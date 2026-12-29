# RunSlip

**English** · [简体中文](README.zh-CN.md)

RunSlip helps people managing several AI coding projects recover **why the work matters, what the delivery proves, and who needs to decide next** after an interruption. A local queue tracks shared devices and independent review of frozen submissions. Handoff advice never changes the queue.

![Project owner, RunSlip ledger, live Codex CLI, offline worker and returned review packet](docs/assets/en/architecture.svg)

[Try it offline](#try-it-offline) · [Tool compatibility](#which-tools-can-participate) · [Preview tokens](#smaller-handoff-previews) · [Evaluation](evaluation/results/report.en.md) · [Machine-readable capabilities](runslip-capabilities.json)

## Try it offline

Open the source folder containing `runqueue.py`. From GitHub, use **Code → Download ZIP**, then unpack it. Python 3.9+ with SQLite is sufficient. On Windows use `py -3` in place of `python3`.

```sh
python3 runqueue.py demo --lang en
```

Watch Atlas return the device. Birch stays in line while the reviewer asks for changes. When the reviewer accepts Atlas’s revised submission, **the queue head changes to Birch**. This replays 14 fictional events in memory.

```sh
python3 runqueue.py route-preview examples/route-choices.json --snapshot examples/capabilities.json --at 2026-12-04T03:00:10Z --format text
```

The preview selects the local fixture worker, ranks a fictional subscription endpoint second and explains why the API endpoint falls outside the approved destination and budget. The fixed clock keeps this example reproducible.

![Real terminal recording of the two commands using fictional inputs](docs/assets/en/offline.gif)

Captured from a live terminal running the commands above. Both workloads are offline. The recording includes pauses for reading. [Original terminal stream](docs/assets/en/offline.cast) · [Recorder and renderer](tools/record_demo.py)

## Smaller handoff previews

When an agent only needs to check a handoff’s version or remaining budget, `context-preview --brief` keeps the full text out of its working context. In the fictional Atlas example, the preview drops from **1,088 to 212 tokens**. The same 798-byte handoff remains available for review.

![Atlas preview comparison. The brief uses 80.5% fewer tokens in CLI output. The handoff itself is unchanged.](docs/assets/en/preview-tokens.svg)

Use `--brief --out NEW.json` to keep a complete private copy for receipt checks. This comparison measures terminal output with `o200k_base`. It does not measure model charges. [Reproduce the comparison](evaluation/results/preview-tokens.md) · [Check handoff scope](docs/context-usage.md)

## From plan to sign-off

The managed offline path pins the plan digest, a scoped approval and the files being inspected. The worker records a receipt. The designated reviewer receives the frozen files and returns a decision referencing that submission.

![Six steps from route preview and approval through acceptance](docs/assets/en/flow.svg)

**A request for changes keeps the current project at the head.** A lost connection preserves the original run ID and any resource claim while the coordinator checks what happened. Resuming the same request reconciles the original attempt. [Operator guide](docs/operator-guide.en.md)

![Recovering an interrupted attempt with an unknown, observed or stopped run](docs/assets/en/recovery.svg)

## Which tools can participate?

At intake, run `python3 runqueue.py doctor --local` to discover local tools. [Use `assign`](docs/assignment.md#english-quick-reference) to compare independent units of work against recent evidence, existing owners and available workers. The coordinator verifies access before handing off a task.

For interface changes and UX reviews, `assign` checks for a missing independent inspection even when the lead already owns the walkthrough. Save the proposed task with `--review-plan NEW.json`. RunSlip compares qualified workers, including Devin Fable, using scoped permissions, UI review experience and evidence of image reading for screenshots.

Use `plan-draft --split` for an inert task proposal. Optional [adaptive allocation](docs/adaptive.md) rechecks model versions, outcomes and session choices at each decision. See the [historical replay and limits](evaluation/results/adaptive.md) before enabling cost trade-offs.

Run `python3 -BS examples/context_demo.py` for an offline handoff across two fictional inventories. [Project knowledge](docs/context-usage.md) adds versioned briefs, scoped upstream results, and evidence of receipt and use. Only file sessions with verified readback can reuse context. Native integrations start with a complete scoped brief. Use `doctor --local --local-tools tools.json` to add local CLI names for task matching without invoking them.

| Tool or path | Integration | What has been observed |
|---|---|---|
| Codex CLI | **Real execution** on the POSIX v1 manifest path | A signed-in CLI starts a bound `codex exec`. The v0.1.0 trial ran two projects. A new live task uses the configured account’s allowance. [Trial](https://github.com/Sealdot/runslip/releases/tag/v0.1.0) |
| Codex app-server | **Real metadata reads**, opt-in | `doctor --codex-metadata` reads sign-in, plan, available quota windows, model names and advertised native effort. Actual model and effort on a generated answer require a separate run. [Observation](evaluation/results/tools.en.md) |
| Local fixture worker | **Offline verification** | Inspects the approved frozen bytes, returns a local receipt and waits for review. All provider-looking endpoints in the bundled route example are fictional. |
| GPT / ChatGPT | **Manual handoff** | An operator sends the packet and frozen files to the designated conversation, checks the source and imports its actual decision. |
| Devin CLI / Cloud | **Background Fable inspection** | [`devin-review`](docs/devin-review.md#english-quick-reference) previews a fresh CLI session over frozen files. An approved send uses the configured account. Check `--status` before sending. Managed execution and Cloud remain planned. |
| Doubao CLI | **Text drafts, offline tested** | [Batch matching and one-shot drafts](docs/assignment.md#english-quick-reference). `doubao-draft` previews a request by default. Explicit dispatch uses the configured Doubao account and sends the specified text for a draft awaiting review. |
| Google Antigravity CLI | **Headless text tasks** | [`antigravity` workflow](docs/assignment.md#english-quick-reference). A live `agy` trial returned a response to fictional inputs. Preview is the default. Sending uses the current account's quota and leaves the response for review. |
| Claude Code, Gemini CLI, Cursor, Copilot, Aider | **Manual file handoff** where available | Native dispatch is unverified. A PATH entry records an installation observation. |

![Product planning, coordination, implementation and independent review responsibilities](docs/assets/en/roles.svg)

## Read a queue or export a local report

Use a fresh filename for this practice ledger. The final command writes a new UTF-8 text file. It reads the queue from one SQLite snapshot.

```sh
python3 runqueue.py --db practice.sqlite3 apply examples/two-projects.json
python3 runqueue.py --db practice.sqlite3 status --brief --format text
python3 runqueue.py --db practice.sqlite3 run-report --out run-report.txt
```

Run `python3 runqueue.py --db practice.sqlite3 handoff --next --format text` for one recommended step, its owner and the criterion to check. Omit `--next` for all projects. Atlas has a reviewed submission. Its user outcome still needs checking. [Outcome briefs and user decisions](docs/handoff.md) describes the optional local context and read-only relay adapter. The coordinator supplies interpretations and recommendations. RunSlip checks their basis and referenced files.

`doctor`, `route-preview`, `status` and `route-status` default to JSON. Add `--format text` for a person. `plan-draft` turns a free-text inspection brief and explicit acceptance fields into a proposal for review. [Four before/after captures](evaluation/results/cli.en.md) · [Example run report](evaluation/results/run-report.en.txt) · [Draft and approval workflow](docs/operator-guide.en.md)

Before delivery, use [`handoff --preflight`](docs/handoff.md#english-quick-reference) to check selected passages and related receipts against the latest draft. The [fictional example](examples/preflight_demo.py) shows an omitted constraint and evidence that arrives during editing.

Add `--goals goals.json` to identify requirements missing from the checklist, even when the total count looks right. For work shared directly between conversations, [`value-report --threads refs.json`](docs/outcomes.md#english-quick-reference) links requests, replies and use of the advice to one decision.

Use [`relay-discover`, `--related` and `value-report`](docs/outcomes.md#english-quick-reference) to find candidate jobs in named projects, surface receipts missing from a checklist and compare actual decisions with prior plans. These local reports never dispatch or approve work.

[Recovery and weekly reviews](docs/recovery.md) · Check outstanding revisions with `receipt-health` and compare two reporting windows with `weekly`. Verify current and frozen evidence separately. Optional [paired controls](docs/adaptive.md) retain the baseline when timing or cost is missing.

## What the evidence covers

| Evidence | Result |
|---|---|
| Offline routing | 34/34 labelled outcomes and reasons matched. There are 29 distinct plan, snapshot and clock combinations. A fixed endpoint matched 9/34. |
| Paired simulation | Five standard batches of 12 tasks averaged 75.40 manual minutes vs 61.30 with RunSlip. With slower data entry RunSlip averaged 106.21 minutes. |
| Real tools | Two historical Codex jobs and two manually relayed GPT reviews. A hosted Apple Silicon simulator completed boot and shutdown. This candidate adds metadata observations. [Device run](https://github.com/Sealdot/runslip/actions/runs/47111021015) |
| Human pilots | No first-time participant has submitted a timed walkthrough for this candidate. The 30-second, 2-minute and 10-minute targets remain unmeasured. |

[Charts, raw samples and reproduction](evaluation/results/report.en.md) · [Walkthrough record](evaluation/results/walkthrough.en.md) · [Search measurements](evaluation/results/search.en.md) · [Regression log](evaluation/results/regression.txt) · [Independent review brief](docs/acceptance.en.md) · [Releases](https://github.com/Sealdot/runslip/releases) · [MIT license](LICENSE)
