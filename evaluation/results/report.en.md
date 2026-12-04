# RunSlip evaluation

The offline policy selected an allowed outcome on **34/34** labelled cases (29 distinct plan, snapshot and clock combinations). The paired cost model saves time in two scenarios and costs time in two.

## Routing replay

The fixed baseline always selects example-cli. The policy can select a worker, hand over a packet or hold. Labels and inputs are synthetic. The splits overlap. These are rule checks on this corpus.

![Allowed outcomes by split](../../docs/assets/en/routing.svg)

| Split | Labels | Allowed | Reason matches | Fixed hits | Violations, policy / fixed | Manual / hold |
|---|---:|---:|---:|---:|---:|---:|
| Development | 16 | 16 | 16 | 6 | 0 / 10 | 2 / 6 |
| Held-out | 8 | 8 | 8 | 1 | 0 / 7 | 0 / 6 |
| Fictional shadow | 10 | 10 | 10 | 2 | 0 / 8 | 1 / 6 |

## Paired coordination model

Seed 42. Five batches per scenario. Each pair uses the same milestones, handoffs and interruptions. The first batch includes setup. Slow entry costs 42 seconds per extra entry, compared with 15 seconds in the standard scenario.

![Paired model time](../../docs/assets/en/minutes.svg)

| Scenario | Tasks/batch | Manual min | RunSlip min | Difference |
|---|---:|---:|---:|---:|
| Standard | 12 | 75.40 | 61.30 | -14.10 |
| Busy | 20 | 186.43 | 131.77 | -54.66 |
| Small batch | 4 | 16.73 | 17.07 | +0.34 |
| Slow entry | 12 | 75.40 | 106.21 | +30.81 |

## Tool calls and human evidence

The v0.1.0 release records two Codex CLI runs and two operator-mediated GPT reviews. The v0.1.1 hosted Apple Silicon run observed simulator boot and return. The Intel/iOS 26.2 follow-up remains open. [v0.1.0](https://github.com/Sealdot/runslip/releases/tag/v0.1.0) · [Apple Silicon](https://github.com/Sealdot/runslip/actions/runs/47111021015) · [Intel](https://github.com/Sealdot/runslip/issues/1)

Current tool observations cover metadata reads only. No second-provider task or human timing is recorded in this candidate. Human pilot n = 0. There is no estimate of user time savings or comprehension speed. [Tool observations](tools.en.md) · [Walkthrough](walkthrough.en.md)

## Version and reproduction

Review base `479030d` · routing policy `offline-1` · v0.1.1 `dddaa43`

Run from the source directory with Python 3.9+.

```sh
python3 -S evaluation/build_report.py
python3 -S -m unittest discover -s tests -v
```

[Raw decisions](routes.json) · [Raw paired batches and action costs](simulation.json) · [Input and engine hashes](inputs.json) · [Fixed labels](../route-cases.json) · [v0.1.1 contract](../baseline-v0.1.1.json) · [Regression log](regression.txt)
