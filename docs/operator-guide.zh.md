# 草案、派单与本地报告

在源码目录用 `python3 runqueue.py` 运行。Windows 可用 `py -3 runqueue.py`，macOS 和 Linux 支持安装到新的独立前缀。[安装方法](install.md)

先看[轻量任务、增量概览、用量预算与本机回收](efficiency.md)。

## 从一句需求整理检查草案

```sh
python3 runqueue.py plan-draft "核对导出文件能否打开。" --project atlas --workspace atlas --reviewer gpt-review --acceptance "在查看器中能打开本次冻结的导出文件。" --candidate export.txt
```

原话进入任务字段，工作区、验收条件、候选文件与审阅者由操作者提供。缺字段时返回 `needs_input` 和缺口列表，填全后返回 `ready_for_review`。草案按“检查 → 独立审阅”排列依赖，审批字段为 `false`。这是支持中英文原文的确定性模板。任意需求的语义分析与自动拆解尚待验证。

规划 GPT 可通过文件补齐同一结构，Codex 审查范围、依赖和可观察的验收标准。准备真实 v1 清单时，操作者需将确认的 `proposed_project` 放入 `{"version": 1, "projects": [...]}`，核对工作区并授权实际派单。受管路由另需绑定能力快照、路由计划与批准摘要。草案本身只供审阅。

## 在虚构项目上练习

选择尚不存在的目录，创建会得到新的虚构账本、两个项目、快照和待批计划。

```sh
python3 runqueue.py route-example practice
python3 runqueue.py --db practice/queue.sqlite3 route-status atlas --format text --lang zh
python3 runqueue.py route-preview practice/atlas-route.json --snapshot practice/capabilities.json --format text --lang zh
```

逐步核对负责人、动作、依赖、所选执行端和费用，再检查工作区、允许读写的文件、允许的动作与外传目的地、仅限本地和前台设置、账户范围、资源归属及预算。备选执行端按进入该步时的剩余预算计算，仅供本步比较。切换执行端须审批相应计划。批准时填写刚核对的计划摘要，并指定未来的 UTC 到期时间，练习目录创建时会给出 `example_expiry`。[逐步批准与恢复](managed-routes.md)

执行端核对冻结文件后登记回执并归还设备，Atlas 留在队首待审。若审阅者要求修改，新一轮开工后，上次候选列在「上次已审」，本轮提交前「当前待审」显示为「无」。指定审阅者签收本轮提交后，队首才切换到 Birch。

用 `run-report --lang zh --out practice-report.txt` 导出报告。报告在首次读取 SQLite 快照后取一个 UTC 时间，用它评估所有审批。到期时刻起审批失效。报告另列生成时间。每笔派单列出绑定的计划摘要、回执和状态。回执待核实的派单需要对账。接收方从未接单时，对账关闭后回执仍可为空。重复导出请使用新文件名。[本次实际导出](../evaluation/results/run-report.zh.txt)

## 核验真实信息

`doctor` 默认只看 PATH 或显式提供的快照。`doctor --codex-metadata --format text --lang zh` 可读取 Codex 账户与套餐、两种默认额度窗口及最多 100 个模型的一页目录。缺少档位、分页或窗口字段时显示「未知」。明确返回空档位、最后一页或无窗口时分别标明。部分条目可读时保留已知值。路由仍使用获批的能力快照。真实 v1 的 `run-plan` 会启动供应商任务，观察间隔为零也会尝试派单。[本机核验与 Devin 接入条件](../evaluation/results/tools.zh.md) · [真实 Codex 派单](codex.md)

## 复现图与录屏

运行 `python3 -S tools/build_diagrams.py` 生成各语言四张流程图。运行 `python3 -S evaluation/build_report.py` 生成评测原始数据、报告和 SVG 图表。POSIX 上录制终端另需 Pillow、pyte、等宽和中文字体，以及系统搜索路径上的 Python 3。运行 `python3 tools/record_demo.py zh` 录制中文版，英文用 `en`。可用 `--mono`、`--cjk` 指定字体，`--render-only` 只重放现存记录。产品 CLI 仅依赖 Python 标准库。
