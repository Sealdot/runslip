# 回收、版本与每周复盘

## 有通知却没人收件

先核实接收者和当前版本。守护进程可用、队列返回编号、原会话收到当前版本、指定审阅者签收、用户受益是五件不同的事。[通知说明](codex-wake.md)列出传输状态。

```sh
runslip receipt-health private/state.json --receiver-id coordinator --timeout 120
runslip receipt-health private/state.json --receiver-file private/receiver.log --alert-dir private/alerts
```

以上文件名和标识均为虚构示例。状态文件由拥有交接权的适配器提供。最小结构如下。

```json
{
  "coordinator_thread_id": "coordinator",
  "runslip": {
    "runs": {
      "atlas": {
        "rev": 2, "phase": "returned", "test": false,
        "started_at": "2026-12-04T03:00:00Z",
        "history": [{"rev": 2, "phase": "returned", "at": "2026-12-04T03:04:00Z"}],
        "notice": {"at": "2026-12-04T03:04:00Z", "target": "coordinator",
                   "state": "queued", "wake": "resume_failed"}
      }
    }
  }
}
```

- 只核当前版本。接收时间同时写入该单及对应 history 条目的 received。只在同版确认后销掉待收。转交由原目标执行者核实 take。已收未复核、目标变化、唤醒警告和超时分别展示。
- 传入接收端依赖的本地文件路径时只检查文件是否存在且非空。仍应使用宿主实际读取会话。宿主变更存储方式后需复核绑定。命令只检查一次。项目适配器可在投递后立即检查，正常入队尚无回执时再延时检查一次。失败时由原交付端汇报，并让独立的例行汇总检查当前积压。
- 每个接收者、任务号和版本至多生成一份私有对账标记。标记留作历史，是否还有积压取决于当前账本。不要按标记数量重派。
- 原对话失效时，协调者先查队列、执行者与原件。确认原接收端不能恢复且获准换手时，锁住账本，保留旧绑定与原队列编号，切换适配器、账本和已有兜底的接收目标。复核旧端不能再办理。新接收者按当前版本逐单核收和处理，晚到的旧事件跳过。用独立测试单校验接收和结案，不计业务样本。

## 交付时保留可复查的版本

`context-record` 自动把获准登记的原件快照保存在知识目录的 `vault`。同版冲突拒绝覆盖。用 `context-status` 对照每阶段的 `versions` 中 live 和 frozen。原件变化仍会阻止旧结论进入分工。原始交付的证据不代表最新稿件通过。历史记录没有冻结件时标为 unverified，禁止事后冒充交付时的快照。

项目适配器可在本机写入交易内调用 `recovery.snapshot(vault, [job, revision], files, roots)`，传入明确批准的路径和原摘要。核对时用同参数调用 `recovery.compare`。清单在 records，内容在 objects，文件名由内容摘要确定。相同文件复用，单个文件上限 128 MiB。只支持同卷硬链接和私有本机目录，POSIX 目录须由当前用户持有且组和其他人无权限。快照没有加密，保留期限由原项目管理，不要上传原件或将目录加入 Git。

带知识档案的原生文本任务记录返回耗时，能核对会话的回稿登记为 delivered。Devin 静态检查缺会话身份时仅保留原稿与运行记录，不能按计划模型计分。记录失败时保留原单核对，不再调用一次。首次引入自动登记前已交回的资料仍沿用原证据。

## 每周看哪些数据

用一个本机私有配置选定输入。目录和文件使用绝对路径，各项只列获准统计的范围。独立账本可能覆盖同一工作，禁止将各表相加。relay 只汇总所选接力库全部事件，范围不适用时省略该字段。除 version 和 projects 外均可省略。

```json
{
  "version": 1,
  "projects": {"atlas": "/private/atlas/knowledge"},
  "coordination": "/private/state.json",
  "receiver_id": "coordinator",
  "receiver_file": "/private/receiver.log",
  "relay": "/private/relay.sqlite3",
  "decisions": ["/private/observed.json"]
}
```

```sh
runslip weekly private/weekly.json --save-dir private/weekly
runslip weekly private/weekly.json --week 2026-12-21
```

默认按 UTC+8 的周一零时起算，取上个完整周并对照前一周。指定本周时对照上一周相同时长。每次独立读账，不派单。汇总按内容保存，重复运行不会覆盖旧版本。周报调度可交给已有的独立本地定时任务。普通安装不会创建后台进程。

1. 按任务号选窗口内最后一次交回，列接收和协调结论。迟到的回收不改历史到期时的状态，跨周关闭计入本周 closed_in_window。按实际接收的单算延迟中位数，保留未收到的数量。
2. 对照此刻 live 与历史。出现积压先复核原版本，查看 errors 的缺失来源。缺失来源单列，部分汇总不能视作全部项目。
3. 分项目检查回稿、会话身份、采纳、争议、可评分记录与成本覆盖。原生返回与阶段回执可能是同一单。源文件有效性以复盘时可核实的内容为准。不同项目金额单位可能不同，不跨项目累计费用。
4. 从[决策记录](outcomes.md)统计改善、用户补充和配对时间。保留同工具、跨工具、历史回放和演练分组。新决定在项目登记后将记录的路径列入配置。缺少对照就保留未知。按 priorities 从最影响下一步的证据开始复盘。

## English quick reference

Use `receipt-health` to inspect current revisions and optionally create private reconciliation markers. Use `weekly CONFIG` for the previous two Monday-based windows at UTC+08 plus current receiver health. Both commands are local. Verify the registered owner and evidence before recovery. Never repeat a provider call to repair missing bookkeeping. Knowledge receipts keep private content-addressed copies, with independent live and frozen checks. [Paired comparisons](adaptive.md) only influence explicitly configured, authorized alternatives.
