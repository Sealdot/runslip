# RunSlip

**English** · [简体中文](README.zh-CN.md)

**One developer. Multiple AI coding agents. Multiple projects.**

RunSlip is a local-first CLI that helps you decide who takes each task, pick up interrupted work and see exactly which revision an independent reviewer accepted.

[▶ 60-second demo (MP4)](https://github.com/Sealdot/runslip/releases/download/v0.4.1/runslip-demo-en.mp4) · [Try it offline](#try-it-offline) · [Supported tools](#which-tools-can-participate) · [Evaluation](evaluation/results/report.en.md)

## Decide who builds and who checks

On Atlas, an offline map project, the author keeps building the reader while other agents check the legend and draft release notes. [`assign`](docs/assignment.md#english-quick-reference) weighs ownership, dependencies, permissions and past results. You approve the handoff before work goes out.

[![Example assignment. Codex builds the reader, Devin checks a frozen copy of the legend and Antigravity drafts release notes. Download the demo.](docs/assets/en/agents.svg)](https://github.com/Sealdot/runslip/releases/download/v0.4.1/runslip-demo-en.mp4)

For open-ended work, [compare independent variants](docs/fusion.md#english-quick-reference), trace each selected feature to its source and verify the combined result.

## Switch agents without starting over

The map exported. Will it reopen on a tablet without a connection? Check the original process, device and receipt before retrying. The next agent gets a [brief](docs/context-usage.md) with the result and the open question. A designated reviewer [checks the exact revision](docs/review.md) and accepts it or requests changes.

![Example handoff. Agent A exports M17. After the original run is checked, agent B takes over testing and an independent reviewer checks the evidence.](docs/assets/en/handoff.svg)

## Share a machine across projects

Queue builds or [simulator tests](docs/simulator.md) that compete for the same resource. Birch can draft documentation while Atlas tests. If you choose to **run whole projects in order**, Birch waits for the reviewer to accept Atlas.

![Example schedule. Tests take turns on a shared simulator while documentation proceeds in parallel.](docs/assets/en/resources.svg)

## Try it offline

[Download the source](https://github.com/Sealdot/runslip/releases/download/v0.4.1/runslip-0.4.1.zip), unzip it and run this in the folder containing `runqueue.py`. Use Python 3.9+ with the standard SQLite module. On Windows, replace `python3` with `py -3`.

```sh
python3 runqueue.py demo --lang en
```

Watch the **queue head**. Atlas returns the device, but the reviewer requests changes. The head stays `atlas` until the reviewer accepts the revision. Then it changes to `birch`. The demo replays 14 fictional events in memory. No account or device required.

<details>
<summary>Preview a route, inspect the queue and export a report</summary>

```sh
python3 runqueue.py route-preview examples/route-choices.json --snapshot examples/capabilities.json --at 2026-12-04T03:00:10Z --format text
```

The preview selects a local fixture worker and explains why a fictional API falls outside the allowed destination and budget. The next commands create a practice ledger and report. Use fresh filenames.

```sh
python3 runqueue.py --db practice.sqlite3 apply examples/two-projects.json
python3 runqueue.py --db practice.sqlite3 status --brief --format text
python3 runqueue.py --db practice.sqlite3 run-report --out run-report.txt
```

Run `python3 runqueue.py --db practice.sqlite3 handoff --next --format text` for the next recommended step, its owner and the evidence to check.

[Terminal recording](docs/assets/en/offline.gif) · [Original stream](docs/assets/en/offline.cast) · [Handoff example](examples/context_demo.py) · [Sample report](evaluation/results/run-report.en.txt)

</details>

## Smaller handoff previews

Use `context-preview --brief` to check a version or budget. In the fictional Atlas example, the CLI prints **212 tokens instead of 1,088, an 80.5% reduction**. The 798-byte handoff stays intact. Approval still requires the full preview. The comparison measures terminal output only. Model costs remain unmeasured.

[View the chart](docs/assets/en/preview-tokens.svg) · [Reproduce the comparison](evaluation/results/preview-tokens.md) · [How briefs work](docs/context-usage.md)

## Which tools can participate?

Run `python3 runqueue.py doctor --local` to find local tools. RunSlip stores the queue and receipts locally. External tools can receive approved materials and use your account allowance.

| Tool | Current support |
|---|---|
| [Codex CLI](docs/codex.md) | Dispatch work with a v1 manifest on POSIX and check execution receipts. |
| [Devin CLI](docs/devin-review.md#english-quick-reference) | Get a separate Fable inspection of frozen files. Check the original job first. Preview by default. |
| [Antigravity CLI and Doubao CLI](docs/assignment.md#english-quick-reference) | Run background text tasks with Antigravity or draft with Doubao. Preview first, send explicitly and review the response. |
| [GPT / ChatGPT](docs/review.md) and other tools | Hand off approved files and review packets manually, then verify the source of the reply. |

<details>
<summary>Guides, reusable skills and evidence</summary>

- **Get started** · [Install](docs/install.md) · [Operator guide](docs/operator-guide.en.md) · [Model selection](docs/adaptive.md) · [UI review](docs/assignment.md#english-quick-reference) · [Capabilities](runslip-capabilities.json)
- **Follow a delivery** · [Recovery](docs/managed-routes.md) · [Preflight](docs/handoff.md) · [Outcomes](docs/outcomes.md) · [Weekly checks](docs/recovery.md)
- **Optional skills** · [Check repeat runs](skills/repeat-run-check/SKILL.md) · [Read thread updates](skills/thread-read-delta/SKILL.md) · [Verify handoffs](skills/runslip-handoff-check/SKILL.md)
- **Evidence** · All 34 offline routing cases matched the expected decision and reason, covering 29 distinct inputs. See [replays and simulations](evaluation/results/report.en.md), [live tool observations](evaluation/results/tools.en.md) and [the first-use walkthrough](evaluation/results/walkthrough.en.md). No first-time participant has submitted a timed run yet.

</details>

[Releases](https://github.com/Sealdot/runslip/releases) · [Changelog](CHANGELOG.md) · [MIT license](LICENSE)
