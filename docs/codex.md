# Codex CLI 后台派单与对账

先在本机配置能正常工作的 Codex CLI，并在同一个账本中给项目登记 `plan`。这个适配器使用 POSIX 文件锁和进程组，供 macOS 本机试点使用。每次派单启动一个新的 `codex exec` 会话。原始任务、模型输出及诊断日志保存在本机，按工作区已有的 Codex 账号配置运行。

在项目目录执行以下命令。假设队首项目叫 `atlas`。

```sh
python3 runqueue.py --db .runqueue/state.sqlite3 dispatch atlas \
  --id atlas-r1 --workspace . --sandbox read-only --timeout 300 \
  --task '核对本次里程碑的验收条件，列出已验证项和仍缺的证据。' --background

python3 runqueue.py --db .runqueue/state.sqlite3 dispatch-status atlas-r1
```

默认沙箱为 `read-only`，默认时限 600 秒。需要在该工作区编辑文件时显式指定 `--sandbox workspace-write`，并将账本和回执目录放在执行者可写工作区之外。省略 `--background` 时，本次新派单会等待 Codex 退出。指定它时，终端可立即断开，独立后台进程负责等待、记录退出码和执行时限。工具使用 `--task` 接受提示词，shell 历史和进程参数可能留存原文。提示词中应使用材料引用，凭据使用既有的本机登录配置。

开工事件、派单编号与计划归属在同一笔 SQLite 事务中保存。重复同一个编号、项目、工作区、任务、沙箱、时限与计划归属，只查询原运行。修改其中任一项并重用编号会报错。`--background` 只控制首次调用的等待方式。`run-plan` 自动续接本计划派出的执行。独立 `dispatch` 及升级前缺少归属的运行均保留原身份。

| `status` | 如何处理 |
|---|---|
| `running` | 系统锁仍由派单进程或其子进程持有。稍后再次运行 `dispatch-status`。 |
| `succeeded` | Codex 已正常退出，可按回执中的路径检查结果。用实际候选、环境与验证证据登记 `submit`，再由指定审阅者签收。 |
| `failed` | 查看 `reason` 及本机诊断资料。归还受管资源后，可登记恢复原因，再用新编号重新派单。 |
| `unknown` | 外部动作与本地证据尚未核实。保留账本和回执目录，按 `thread_id` 查原 Codex 会话，恢复原始证据后重新对账。默认暂停送审、交接和关闭；已独立核实停止时，可明确登记中断。 |

`dispatch-status` 读取原运行的 JSONL 并绑定外部 `thread_id`。它同时核对本地完成回执、外部会话号和文件摘要。收到了退出码 0、`turn.completed`、有效的会话号和非空结果文件，才会报告成功。日志中的最后一行、进程消失或单独一份结果文件都无法证明 CLI 正常退出。若写回执的后台进程本身被强杀，Codex 子进程可以继续持锁，待其退出后可能留下 `unknown`。这时重复派单不会产生第二个 Codex 会话；适配器只读取现存证据。若材料已永久丢失，此运行需要人工调查。

`receipt` 指向本地完成回执，记录退出码、停止原因、外部会话号及证据摘要。`result` 指向本次最终回复，`sha256` 是该文件的摘要。同目录的 `events.jsonl` 与 `stderr.log` 可用于本机复核。将 SQLite 文件和旁边的 `<账本文件名>.dispatch/` 目录保存在原路径。源码、提示词及日志可能出现在这些资料中。对外送审时选择需要的证据。

确认失败并处理原因后，例如超时、CLI 启动失败、非零退出，使用同一个账本关闭该次执行，再新建执行号。

```sh
python3 runqueue.py --db .runqueue/state.sqlite3 dispatch-recover atlas-r1 \
  --reason '已核对失败回执，将用更窄的核验范围重试。'
python3 runqueue.py --db .runqueue/state.sqlite3 dispatch atlas \
  --id atlas-r2 --workspace . --task '核对第一条验收条件。' --background
```

超时会终止本次 CLI 的本地进程组，并登记 `timed_out`。设备归还、候选送审与审阅结论各自保留独立记录。

## 已核实停止，但缺少完成回执

先通过原会话、工作区及本机进程记录核实旧执行和子进程均已停止。若仍无法判断，保留 `unknown` 等待对账。确认后在 `--reason` 记下核实依据，并归还该执行持有的受管资源。

```sh
python3 runqueue.py --db .runqueue/state.sqlite3 dispatch-recover atlas-r1 \
  --confirm-stopped --reason '已核对原会话和本机进程记录，原执行已退出，缺少完成回执。'
```

该操作检查派单时登记的原始锁文件身份和空闲状态。锁仍在使用、锁文件丢失、被替换，或旧账本缺少锁身份时，人工关闭会被拒绝。成功后项目转为 `blocked`，`dispatch-status` 保留 `unknown` 并显示 `operator_confirmed_stopped` 和人工依据。后续尝试使用新派单编号，并重新收集送审证据。
