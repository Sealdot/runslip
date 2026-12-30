# RunSlip 开工签

[English](README.md) · **简体中文**

**一个人，协调多个 AI 和多个项目。**

RunSlip 是本地运行的命令行工具。它根据能力和权限建议分工，记录每个项目做到哪一步，让你在中断后接着做，在交付前看清谁验收了哪个版本。

[▶ 1 分钟中文演示（MP4）](https://github.com/Sealdot/runslip/releases/download/v0.4.1/runslip-demo-zh.mp4) · [离线试用](#离线试用) · [工具支持](#各个工具能做什么) · [评测报告](evaluation/results/report.zh.md)

## 谁来做，谁来查

以离线地图项目 Atlas 为例。原作者继续开发，其他 AI 可以同时核对图例、起草更新说明。[`assign`](docs/assignment.md) 会参考任务依赖、已有分工和同类任务回执。你确认后再派发。

[![分工示例。Codex 开发阅读器，Devin 核对冻结版图例，Antigravity 起草更新说明。点击下载中文演示。](docs/assets/zh/agents.svg)](https://github.com/Sealdot/runslip/releases/download/v0.4.1/runslip-demo-zh.mp4)

同一需求也可以交给多个 AI 独立作答。用 [同题多解，择优融合](docs/fusion.md) 记录各版贡献、取舍理由和合稿后的实测。

## 换个 AI，从上次停下的地方继续

地图已导出，平板断网后还能打开吗？先核对原进程、设备和回执，避免重复启动。接手者从[交接单](docs/context-usage.md)看清已完成和待验证的部分。指定审阅者依据[同一版文件和证据](docs/review.md)决定签收或退回。

![跨 AI 接力示例。AI 甲已导出 M17，核对原任务后由 AI 乙接手验证，最后独立验收。](docs/assets/zh/handoff.svg)

## 两个项目共用一台机器

只需错开编译或[模拟器测试](docs/simulator.md)时，让争用同一资源的任务排队。Atlas 测试期间，Birch 可以先写文档。若要求**整项目串行**，上一个项目签收后，下一个项目才开工。

![共享资源排期示例。两个项目轮流使用模拟器，文档工作同时进行。](docs/assets/zh/resources.svg)

## 离线试用

[下载源码](https://github.com/Sealdot/runslip/releases/download/v0.4.1/runslip-0.4.1.zip)并解压，在含 `runqueue.py` 的目录运行。需要 Python 3.9+ 和标准库 SQLite。Windows 可将 `python3` 换成 `py -3`。

```sh
python3 runqueue.py demo --lang zh
```

观察**队首**。Atlas 归还设备后，审阅者要求修改，队首仍是 `atlas`。修订版签收后，队首才变成 `birch`。演示在内存中回放 14 个虚构事件，无需账号或真实设备。

<details>
<summary>继续试用分工预览、队列查询和报告导出</summary>

```sh
python3 runqueue.py route-preview examples/route-choices.json --snapshot examples/capabilities.json --at 2026-12-04T03:00:10Z --format text --lang zh
```

预览会选出本地示例执行端，并解释虚构 API 为何超出授权和预算。下一组命令会新建练习账本和报告，请使用尚不存在的文件名。

```sh
python3 runqueue.py --db practice.sqlite3 apply examples/two-projects.json
python3 runqueue.py --db practice.sqlite3 status --brief --format text --lang zh
python3 runqueue.py --db practice.sqlite3 run-report --lang zh --out run-report.txt
```

用 `python3 runqueue.py --db practice.sqlite3 handoff --next --format text --lang zh` 查看下一步建议、负责人和验收依据。

[终端录屏](docs/assets/zh/offline.gif) · [原始记录](docs/assets/zh/offline.cast) · [交接示例](examples/context_demo.py) · [报告样例](evaluation/results/run-report.zh.txt)

</details>

## 让 AI 少读重复的交接材料

只查版本和预算时，用 `context-preview --brief`。在 Atlas 虚构示例中，终端预览从 **1,088 降至 212 Token，减少 80.5%**。交接正文仍为 798 字节。审批时仍需看全文。这个数字只衡量终端输出，实际模型费用尚未测量。

[查看对照图](docs/assets/zh/preview-tokens.svg) · [复现实验](evaluation/results/preview-tokens.md#中文说明) · [简报用法](docs/context-usage.md#只看预算和版本)

## 各个工具能做什么

`python3 runqueue.py doctor --local` 可查看本机入口。队列和回执保存在本机。调用外部工具可能发送获准的材料并消耗相应账号额度。

| 工具 | 当前支持 |
|---|---|
| [Codex CLI](docs/codex.md) | 在 POSIX 环境通过 v1 清单派发任务、核对执行回执。 |
| [Devin CLI](docs/devin-review.md) | 用 Fable 独立静态审阅冻结文件。先查原单，默认预览。 |
| [Antigravity CLI](docs/assignment.md#antigravity-cli) · [豆包 CLI](docs/assignment.md) | 前者支持后台文本任务，后者支持起草。默认预览，显式发送后需复核回稿。 |
| [GPT / ChatGPT](docs/review.md) 及其他工具 | 按权限人工传递文件和审阅包，核实回复来源。 |

<details>
<summary>进阶操作、可复用 Skills 与验证范围</summary>

- **开始使用**　[安装](docs/install.md) · [操作指南](docs/operator-guide.zh.md) · [按任务选择模型](docs/adaptive.md) · [界面审阅](docs/assignment.md#界面审阅分工) · [能力清单](runslip-capabilities.json)
- **项目接力**　[中断恢复](docs/managed-routes.md) · [交付前核对](docs/handoff.md) · [使用效果](docs/outcomes.md) · [每周复盘](docs/recovery.md)
- **可选 Skills**　[重复执行检查](skills/repeat-run-check/SKILL.md) · [增量读取](skills/thread-read-delta/SKILL.md) · [交接核验](skills/runslip-handoff-check/SKILL.md)
- **验证范围**　离线分工评测的 34 个用例均符合预期，覆盖 29 组不同输入。[离线回放和模拟](evaluation/results/report.zh.md)、[真实工具记录](evaluation/results/tools.zh.md)与[新用户走读](evaluation/results/walkthrough.zh.md)分开统计。暂无新用户计时结果。

</details>

[版本发布](https://github.com/Sealdot/runslip/releases) · [更新日志](CHANGELOG.md) · [MIT 许可证](LICENSE)
