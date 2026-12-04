# RunSlip · 开工签

RunSlip queues Codex CLI projects that share a development machine. On macOS it can verify the return of a shared iOS simulator. The next project starts after the designated reviewer accepts the frozen submission. [中文使用说明](docs/pilot.md)

几个项目共用一台开发机时，RunSlip 记住谁在用设备、这次送审的是哪些文件、审阅者要求改什么。设备用完就还，项目签收才换队首。关掉终端后，仍能从同一本机账本继续。

[![Offline CI](https://github.com/Sealdot/runslip/actions/workflows/ci.yml/badge.svg)](https://github.com/Sealdot/runslip/actions/workflows/ci.yml) · [GitHub Releases](https://github.com/Sealdot/runslip/releases) · [MIT License](LICENSE)

## Try it offline

Python 3.9+ with SQLite. Run from the unpacked source directory. The demo uses two fictional projects and requires no account or external packages.

```sh
python3 runqueue.py demo
```

```text
give-1       release  atlas  working   head=atlas resources=-
review-1     review   atlas  changes   head=atlas resources=-
review-2     review   atlas  accepted  head=birch resources=-
```

Atlas returns the device, then receives a request for more evidence. Birch becomes eligible when the revised Atlas submission is accepted. The full event history also shows a worker handoff. [Platform and tool support](docs/compatibility.md) · [Install](docs/install.md) · [Demo events](examples/two-projects.json) · [Review and recovery](docs/review.md)

## Preview a route offline

Inspect allowlisted local CLI installations with `python3 runqueue.py doctor`. To replay a fictional account, model and reasoning-effort decision, run the following from the source directory.

```sh
python3 runqueue.py route-preview examples/route-plan.json --snapshot examples/capabilities.json --at 2026-12-04T03:00:10Z
```

The preview prints the owners, account scopes, model, native effort, budget, excluded endpoints and plan digest. It opens no queue database. The opt-in managed example binds an explicit human approval to that digest, inspects local fixture files and waits for the designated review packet. [Approval, evidence and rollback](docs/managed-routes.md)

## Run a real Codex project manifest

On macOS or Linux, a signed-in Codex CLI can implement each milestone in its own directory. Copy the example manifest beside two test workspaces to try real dispatch.

```sh
trial=$(mktemp -d)
mkdir "$trial/atlas" "$trial/birch"
cp examples/demo-plan.json "$trial/plan.json"
python3 runqueue.py --db "$trial/queue.sqlite3" run-plan "$trial/plan.json" --watch-seconds 120
```

At `awaiting_review`, inspect the frozen files and give them to the reviewer with the packet. Import their actual response with `review-import` and run the same plan again. A request for changes creates another attempt with the reviewer's feedback. A valid acceptance advances the queue. During a wait, RunSlip checks local state and retains the external run ID. [Complete walkthrough](docs/pilot.md) · [Review packet](docs/review.md)

| You need to know | RunSlip records or checks |
|---|---|
| What can start and who needs to act? | Ordered milestones, a bound Codex dispatch ID, its observed outcome, attempt limits and the designated reviewer. Use `status --brief` and `history`. |
| Is the shared device available? | On macOS with Xcode, a per-user lock spans cooperating queues. Inventory checks the actual device twice. Boot checks host pressure, starts a dedicated simulator, waits for readiness and verifies shutdown. [Device checks](docs/simulator.md) |
| Which version did the reviewer see? | The declared files are copied into a private content-addressed store. Acceptance verifies their bytes, the evidence digest and the specific submission. Review source is supplied by the operator. [Workspaces and recovery](docs/codex.md) |
| Can I keep my own workflow? | Manual queues accept JSON events, handoffs and progress notes. The included Skill explains how GPT, Codex and other implementers can share responsibilities. [Coordination Skill](skills/coordinate-project-runs/SKILL.md) · [Compatibility](docs/compatibility.md) |

## 发行验证与评测

离线套件覆盖顺序、并发争抢、故障恢复、迟到回执、冻结文件被改写和独立安装。GitHub Actions 分别运行在 Linux、macOS、Windows，POSIX 执行器和设备锁只在适用的系统运行。本机实跑了两份 Codex 任务和两个独立 GPT 审阅会话。iOS 27 专用模拟器分别验证了高压暂停和低压开机关机，重复请求复用原收据。[各平台 CI](https://github.com/Sealdot/runslip/actions/workflows/ci.yml) · [真实模拟器运行记录](https://github.com/Sealdot/runslip/actions/workflows/simulator.yml) · [当前发行说明](https://github.com/Sealdot/runslip/releases/latest)

```sh
python3 -m unittest discover -s tests -v
python3 evaluation/coordination_model.py --seed 42 --batches 5
```

配对模拟给两种流程喂入同一批任务。常规假设下，每批 12 项、共 5 批，人工协调用时从平均 75.40 分钟降至 61.30 分钟。把每条额外录入用时从 15 秒增加到 42 秒，同样的任务每批反而多花 30.81 分钟。真实用户用时与第二批自主复用仍待试点。[假设、反转条件和复现数字](docs/simulation.md) · [公开数据和试点设计](docs/evaluation.md)

## Contribute a workflow case

Keep private progress with `note PROJECT TEXT`. Turn a recurring observation into a small fictional sequence with the expected next project, resource owner and review outcome. A merged change can then link the case, its regression test and the release that includes it. [Open a workflow case](https://github.com/Sealdot/runslip/issues/new?template=workflow-case.yml) · [Product design](docs/product-plan.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)
