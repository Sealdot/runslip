# RunSlip 开工签

[English](README.md) · **简体中文**

RunSlip 帮助同时维护多个 AI 项目的人，在中断或换人后找回**最初为什么做、这次交付证明了什么、下一步谁来决定**。本地队列记录设备归还和指定审阅者对冻结版本的签收。交接建议只供判断，不改变队列。

![项目负责人、本机账本、真实 Codex CLI、离线执行端与审阅回执](docs/assets/zh/architecture.svg)

[离线试用](#离线试用) · [工具兼容矩阵](#各个工具能做什么) · [评测报告](evaluation/results/report.zh.md) · [机器可读能力清单](runslip-capabilities.json)

## 离线试用

在当前 GitHub 页面通过 **Code → Download ZIP** 下载并解压源码，在含 `runqueue.py` 的目录执行。需要 Python 3.9 或更新版本及自带的 SQLite。Windows 可将 `python3` 换成 `py -3`。

```sh
python3 runqueue.py demo --lang zh
```

看 Atlas 归还设备时的队首。审阅者要求补证，Birch 继续排队。下一次送审获签后，**队首才从 Atlas 变为 Birch**。这段演示在内存中回放 14 个虚构事件。

```sh
python3 runqueue.py route-preview examples/route-choices.json --snapshot examples/capabilities.json --at 2026-12-04T03:00:10Z --format text --lang zh
```

预览会选本地虚构执行端，将虚构的订阅端列为备用，并解释 API 端在哪些数据目的地和预算条件上被排除。固定时钟可重复观察同一次选择。

![真实终端执行离线示例与分工预览的中文录屏](docs/assets/zh/offline.gif)

录屏来自真实终端执行上述命令，使用离线虚构任务，画面留出了阅读停顿。[原始终端记录](docs/assets/zh/offline.cast) · [录制与渲染程序](tools/record_demo.py)

## 从计划到签收

受管离线路径将计划摘要、批准范围和待检查文件绑定。执行端检查冻结字节并交回回执，指定审阅者收到同一份文件，按本次送审编号决定签收或退回。

![从预览、批准到独立签收与切换队首的完整流程](docs/assets/zh/flow.svg)

**要求修改时，当前项目留在队首。** 如果连接中断，协调方保留原运行编号和资源占用，先核对原进程、回执与设备。恢复同一请求会对原尝试进行对账。[受管派单与恢复](docs/managed-routes.md)

![执行或归还不明时的暂停、对账和授权重试流程](docs/assets/zh/recovery.svg)

## 各个工具能做什么

| 工具或入口 | 接入方式 | 已有证据与边界 |
|---|---|---|
| Codex CLI | **真实执行**，POSIX v1 清单入口 | 使用已登录的 CLI 启动绑定的 `codex exec`。v0.1.0 实跑两个项目。新开真实任务会使用所配置账户的权益。[试跑记录](https://github.com/Sealdot/runslip/releases/tag/v0.1.0) |
| Codex app-server | **真实元数据读取**，显式启用 | `doctor --codex-metadata` 可读登录、套餐、返回的额度窗口、模型和原生推理档。生成时实际采用的模型与档位仍需单独实跑核验。[核验范围](evaluation/results/tools.zh.md) |
| 本地夹具执行端 | **离线验证** | 检查批准范围内的冻结字节，给出本地回执后等待验收。附带示例中的订阅端与 API 端均为虚构数据。 |
| GPT／ChatGPT | **人工交接** | 操作者将审阅包及冻结文件交给指定对话，核对来源后导入实际回复。 |
| Devin CLI／Cloud | **计划接入真实执行** | 已观察本地 CLI 登录和模型目录。RunSlip 实际派单、费用、恢复和签收仍待授权验证。 |
| Claude Code、Gemini CLI、Cursor、Copilot、Aider | 支持收发文件时可**人工交接** | 原生派单尚未验证。PATH 发现只记录安装事实。 |

![GPT 规划、Codex 协调、执行者开发测试、独立 GPT 验收的职责图](docs/assets/zh/roles.svg)

## 查看队列与导出本地报告

用一个新的文件名练习。最后一条命令从同一份 SQLite 只读快照生成 UTF-8 文本报告，输出到新文件。

```sh
python3 runqueue.py --db practice.sqlite3 apply examples/two-projects.json
python3 runqueue.py --db practice.sqlite3 status --brief --format text --lang zh
python3 runqueue.py --db practice.sqlite3 run-report --lang zh --out run-report.txt
```

用 `python3 runqueue.py --db practice.sqlite3 handoff --next --format text --lang zh` 看首选建议、负责人和判断标准。去掉 `--next` 查看逐项交接。Atlas 的提交已签收，产品效果仍需单独核实。[目标变更、补证和用户决策示例](docs/handoff.md)包含如何只读核对已有接力单。目标解读和取舍由协调者提出，程序核对版本与已列明的证据。

`doctor`、`route-preview`、`status` 和 `route-status` 默认输出 JSON。为人阅读时加 `--format text --lang zh`。`plan-draft` 可将自然语言检查需求和明确提供的验收字段整理成待审草案。[四个命令的前后实录](evaluation/results/cli.zh.md) · [实际导出的报告](evaluation/results/run-report.zh.txt) · [草案与授权操作说明](docs/operator-guide.zh.md)

## 效果与证据

| 证据类型 | 已观察结果 |
|---|---|
| 离线路由 | 34/34 条标注命中允许结果及预期理由。按计划、快照和时钟去重为 29 种输入。固定单端基线命中 9/34。 |
| 配对模拟 | 常规场景每批 12 项、共 5 批。每批平均人工协调用时从 75.40 分钟降至 61.30 分钟。慢录入场景中 RunSlip 增至 106.21 分钟。 |
| 真实工具 | 历史记录含两次 Codex 执行和两次人工传递的 GPT 审阅。托管 Apple Silicon 完成了模拟器开机与归还。本候选新增只读元数据观察。[设备记录](https://github.com/Sealdot/runslip/actions/runs/47111021015) |
| 真人试点 | 本候选尚无首次使用者的计时走读回执。30 秒理解价值、2 分钟理解流程和 10 分钟跑通三个目标均待测。 |

[图表、原始样本与复现方法](evaluation/results/report.zh.md) · [走读记录](evaluation/results/walkthrough.zh.md) · [检索实测](evaluation/results/search.zh.md) · [回归日志](evaluation/results/regression.txt) · [整版独立验收包](docs/acceptance.zh.md) · [发行版](https://github.com/Sealdot/runslip/releases) · [MIT 许可证](LICENSE)
