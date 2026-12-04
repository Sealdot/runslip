# 草案、派单与本地报告

在源码目录用 `python3 runqueue.py` 运行。Windows 可用 `py -3 runqueue.py`，macOS 和 Linux 支持安装到新的独立前缀。[安装方法](install.md)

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

检查计划、操作者、有效期、零费用和只读范围后，按操作说明显式批准虚构任务。执行端检查冻结字节并产生回执。队首进入待审，资源已归还。用 `run-report --lang zh --out practice-report.txt` 导出账本当时的队首、审阅者、候选、资源、批准与派单回执。重复导出请使用新文件名。[逐步批准与恢复](managed-routes.md) · [本次实际导出](../evaluation/results/run-report.zh.txt)

## 核验真实信息

`doctor` 默认只看 PATH 或显式提供的快照。`doctor --codex-metadata --format text --lang zh` 显式读取 Codex 账户与套餐、默认限额窗口及最多 100 个模型的原生档位目录。有下一页时会显示提示。真实生成所用的模型和档位、费用与工作区写权限分别核验。真实 v1 的 `run-plan` 会启动供应商任务，观察间隔为零也会尝试派单。[本机核验与 Devin 接入条件](../evaluation/results/tools.zh.md) · [真实 Codex 派单](codex.md)

## 复现图与录屏

运行 `python3 -S tools/build_diagrams.py` 生成各语言四张流程图。运行 `python3 -S evaluation/build_report.py` 生成评测原始数据、报告和 SVG 图表。POSIX 上录制终端另需 Pillow、pyte、等宽和中文字体，以及系统搜索路径上的 Python 3。运行 `python3 tools/record_demo.py zh` 录制中文版，英文用 `en`。可用 `--mono`、`--cjk` 指定字体，`--render-only` 只重放现存记录。产品 CLI 仅依赖 Python 标准库。
