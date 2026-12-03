# 在一台 Mac 上借用并归还 iOS 模拟器

单机试点支持 Xcode 默认设备集中的一个指定 iOS 模拟器。先在队列中启动项目，记下开工事件的 ID，作为本次执行号。从 `xcrun simctl list devices available` 的 iOS 列表选择一个已关机的设备，记录其 UDID。下面的变量需换成本机实际值。

```sh
queue=.runqueue/state.sqlite3
project=atlas
run=atlas-r1
udid=00000000-0000-4000-8000-000000000001

python3 runqueue.py --db "$queue" sim-check "$project" \
  --run "$run" --udid "$udid" --mode inventory --request atlas-inventory-1
```

| 模式 | 实际动作 | 收据能证明什么 |
|---|---|---|
| `inventory` | 持锁登记占用，分两次读取目标设备清单，两次均要求 `Shutdown` | 本次检查可找到该设备，领取时与归还时均已关机 |
| `boot` | 检查主机余量，核实初始关机后用 `simctl boot` 后台开机，等待 `bootstatus`，再查到 `Booted`，执行关机并轮询至 `Shutdown` | 指定 iOS 运行时成功开机并完成关机，收据附状态、时间、采样及阈值 |

```sh
python3 runqueue.py --db "$queue" sim-check "$project" \
  --run "$run" --udid "$udid" --mode boot --request atlas-boot-1
```

两种模式只针对指定 UDID，均不打开 Simulator.app。两次独立检查各用一个请求号。同一队列、项目、执行号和设备上重试同一检查时，复用原请求号。已完成的检查会返回第一次的收据。若需重新测量，使用新请求号。开机检查涵盖系统就绪和关机状态；应用安装、功能测试与项目签收各自另行取证。归还后可用 `history --project atlas` 查看领取、释放和 `simulator receipt` 笔记；项目仍归当前执行者。

## 开机前的主机准入

适配器调用仓库随附的 macOS 采样脚本，对默认设备目录所在卷检查空间。每次开机前采一次样，换出速率来自约 1.5 秒内两次 `vm_stat` 的增量。试点采用以下起始阈值，预留前台办公和系统写盘余量。使用者可结合机器基线评估这些值。[只读采样脚本](../skills/coordinate-project-runs/scripts/sample_macos.py)

| 指标 | 开机放行值 | 原因 |
|---|---|---|
| 内存压力 | `normal` | 系统报告警告或严重压力时暂缓增加运行时占用 |
| 一分钟平均负载 ÷ 逻辑 CPU 数 | ≤ 0.8 | 给交互任务留出计算余量。平均负载是队列负载指标，不能直接换算成 CPU 使用率 |
| 换出速率 | ≤ 1 MiB/s | 发生明显换出时暂缓新的开机负担 |
| 模拟器卷可用空间 | ≥ 10 GiB | 给运行时文件、日志及普通办公写入留余地 |

读数缺失、系统压力超限或采样失败时，开机命令在申请设备前退出。稍后可用原请求号重试。`inventory` 和归还对账只查询当前设备状态，即使主机繁忙也可进行。

## 中断与恢复

同一 macOS 用户运行的各个 RunSlip 进程会按设备 UDID 共用一个 `flock` 系统锁。用户专属的 `~/Library/Application Support/RunSlip/simulators/` 保存设备锁文件与 SQLite 请求记录。每个队列账本保存本次占用和归还。即使不同项目使用不同队列数据库，前一次请求未核对时，另一份账本也会得到原归属、请求号与队列路径。请保留原队列及该目录，锁文件需保留同一文件身份；清理文件不能充当归还凭据。

检查在设备状态未知、发现已有开机设备或开机命令返回结果不确定时保留待核对记录。适配器仅在本次开机命令成功返回后才会发送关机命令。请先由实际持有者完成使用并关机，再在原队列执行下例。对账只查询实际设备状态，仍在运行、不可用或查不到时继续阻止借用。

```sh
python3 runqueue.py --db "$queue" sim-reconcile "$project" \
  --run "$run" --udid "$udid" --request atlas-boot-1
```

对账实测到 `Shutdown` 后才登记归还，`outcome=reconciled` 表示已核实当前归还。若原检查的完整收据在中断前已写进队列，对账会恢复该收据。新请求仅允许当前队首的有效执行号发起。

系统锁覆盖使用本适配器的进程。手工运行的 `simctl`、Xcode 和其他工具可以独立改变设备状态。试点应分配一个专用 UDID，或让共享者统一通过适配器借用。收据中的时间戳对应每次实测时刻。

## 在专用临时设备上验证完整 CLI

在已安装 iOS 运行时的 Mac 上执行 `python3 tools/smoke_simulator.py`。脚本优先选择运行时支持的小尺寸 iPhone SE，若无此型号则使用运行时列出的首个 iPhone，创建带唯一名称的临时设备和独立队列，通过 CLI 分别执行 inventory、boot 和各自的请求重放，并打印实测状态、事件数及归还收据。结束时按专用设备标识删除并复查；常用开发设备可以继续使用。

GitHub Actions 的 **Real iOS simulator smoke** 工作流支持手动运行。选择托管 Mac 的架构，并可提供要核验的发布标签。工作流在所选代码上运行同一脚本，最多等 600 秒让新主机的负载回落。最终仍超限、未取得真实开关机收据或未清理设备时，任务失败。独立清理步骤会复查本次设备标记，日志保留每一步的观察。[冒烟脚本](../tools/smoke_simulator.py) · [工作流](../.github/workflows/simulator.yml)

2026-12-03 在同一台 8 核 Mac 上做了两次独立实测，均使用新建的专用 iOS 27.0 设备。

| 运行时主机状况 | CLI 实际观察 |
|---|---|
| 内存压力 warning，一分钟负载 10.14，换出 0 MiB/s，可用空间 12.83 GiB | 清点时两次读到 `Shutdown`。重放仍为 5 条事件。开机请求在主机准入处被拦截，脚本清理了设备。 |
| 内存压力 normal，一分钟负载 5.24，换出 0 MiB/s，可用空间 12.62 GiB | 从 `Shutdown` 开始，通过 `bootstatus`，观察到 `Booted`，关机后实际读到 `Shutdown`。从初始到归还观测约 96 秒。重复请求复用相同收据，账本保持 8 条事件。脚本删除专用设备并复查。 |

v0.1.0 的一次托管 Intel Mac 验证超过了 120 秒就绪等待时间，归还进入待核对。v0.1.1 将首次开机就绪等待延长至 420 秒，超时会记录最后的状态消息。关机命令超时后继续查询设备，只有观察到实际关机才可归还。如果就绪和归还都失败，两段错误分别保留。环境压力准入、就绪观测和关机归还各自核验。[原运行记录](https://github.com/Sealdot/runslip/actions/runs/47108133612)

这些结果验证模拟器运行时和归还行为。应用自身的功能验收仍由项目提供证据。
