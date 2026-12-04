# RunSlip 评测报告

离线策略命中允许结果的记录为 **34/34**（按计划、快照和时钟去重后为 29 种输入）。配对成本模型在两个场景节时，在另两个场景增加用时。

## 路由回放

固定单端基线始终选择 example-cli。策略可选执行端、转人工或暂停。输入与标注均为虚构，各组有重合。结果衡量这组用例的规则覆盖。

![各组允许集合命中](../../docs/assets/zh/routing.svg)

| 分组 | 标注条数 | 允许命中 | 理由命中 | 固定端命中 | 违规，策略／固定端 | 人工／暂停 |
|---|---:|---:|---:|---:|---:|---:|
| 开发组 | 16 | 16 | 16 | 6 | 0 / 10 | 2 / 6 |
| 保留组 | 8 | 8 | 8 | 1 | 0 / 7 | 0 / 6 |
| 虚构影子组 | 10 | 10 | 10 | 2 | 0 / 8 | 1 / 6 |

## 配对协调成本模型

随机种子为 42，每场景 5 批。每一对流程共享任务、交接和中断，首批计入设置成本。慢录入将每次额外录入从常规场景的 15 秒延长到 42 秒。

![配对场景用时](../../docs/assets/zh/minutes.svg)

| 场景 | 每批任务 | 人工流程分/批 | RunSlip 分/批 | 差值 |
|---|---:|---:|---:|---:|
| 常规 | 12 | 75.40 | 61.30 | -14.10 |
| 繁忙 | 20 | 186.43 | 131.77 | -54.66 |
| 小批量 | 4 | 16.73 | 17.07 | +0.34 |
| 慢录入 | 12 | 75.40 | 106.21 | +30.81 |

## 真实工具调用与真人证据

v0.1.0 发行记录包含两次真实 Codex CLI 执行、两次人工传递的 GPT 验收。v0.1.1 托管 Apple Silicon 实测了模拟器开机与归还，Intel／iOS 26.2 的问题仍在跟进。 [v0.1.0](https://github.com/Sealdot/runslip/releases/tag/v0.1.0) · [Apple Silicon](https://github.com/Sealdot/runslip/actions/runs/47111021015) · [Intel](https://github.com/Sealdot/runslip/issues/1)

本候选的真实供应商核验仅覆盖元数据读取。第二端项目任务与真人用时暂无记录。真人试点人数为 0，实际节时和理解速度待测。 [工具核验](tools.zh.md) · [走读记录](walkthrough.zh.md)

## 版本与复现

审阅基线 `479030d` · 路由策略 `offline-1` · v0.1.1 `dddaa43`

在源码目录使用 Python 3.9 或更新版本执行。

```sh
python3 -S evaluation/build_report.py
python3 -S -m unittest discover -s tests -v
```

[路由逐题原始数据](routes.json) · [配对逐批数据与动作成本](simulation.json) · [输入与引擎指纹](inputs.json) · [冻结标注](../route-cases.json) · [v0.1.1 基线合同](../baseline-v0.1.1.json) · [回归记录](regression.txt)
