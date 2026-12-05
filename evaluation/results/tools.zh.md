# 真实工具核验及第二执行端条件

2026 年 12 月 5 日在 macOS 上读取了本机 CLI 元数据，推理与项目任务启动数为 0。公开记录包含字段可用性、目录数量、版本与来源。[脱敏观察记录](tool-observations.json)

| 入口 | 本次实际观察 | 仍待核验 |
|---|---|---|
| Codex CLI 0.173.0-alpha.4.1，`account/read` | 已登录，返回账户类型和套餐类型，请求使用 `refreshToken=false`。 | 对具体仓库的权限、一次任务费用及批准的账户范围。 |
| `account/rateLimits/read` | 默认主额度窗口返回使用百分比，次窗口明确返回 `null`。 | 其他产品的权益、货币金额和单次任务预算。 |
| `model/list` | 本页 8 个模型及其档位条目均可读，共见 `low`、`medium`、`high`、`xhigh`、`max`、`ultra` 六个原生档位。游标明确返回 `null`，表示最后一页。 | 各模型支持的档位不同，单次生成实际使用的模型和强度尚未实跑。 |
| Devin CLI 3000.16.16 | Desktop 内置 CLI 已登录，目录返回 57 个模型家族、1,051 个变体。仅查 PATH 的 doctor 找不到此内置位置。 | 本项目没有显式信任登记。目录含变体标识与成本标签，独立的原生推理档字段、剩余额度、套餐权益和实际锁定结果均待核验。 |
| 历史 Codex 与 GPT | macOS 上两个 Codex 项目生成冻结文件，经操作者转给两个独立 GPT 验收。 | 本候选的独立签收及任何新的真实执行均需各自回执。[发行记录](https://github.com/Sealdot/runslip/releases/tag/v0.1.0) |

## Devin 接入判断

已安装 CLI 可非交互执行，也能按会话号续接。云端 API 的账户、组织权限和计费口径须另行核实。当前 RunSlip 受管执行只开放本地夹具和人工审阅包，Devin 原生派单列为计划接入。[CLI 官方参考](https://docs.devin.ai/cli/reference/commands) · [云 API](https://docs.devin.ai/api-reference/overview)

首个 PR 候选的 GitHub 自动状态显示，Devin Review 因其试用结束且无可用积分而跳过了完整审阅。这项观察只覆盖 PR 审阅服务。本地 CLI 的任务额度和指定 GPT 的独立结论仍待核验。[该提交的状态原文](https://api.github.com/repos/Sealdot/runslip/commits/31101123ebf8fffa5061e07e36d01d51f22862e4/status)

获得专项授权后，先约定具体工作区、候选文件、数据目的地、账户、费用上限和信任设置。核清旧执行者终态及资源后再交接，将选定变体和本次尝试绑定同一持久请求号。记录真实外部号与终态回执，重放同一请求确认只有一次执行。演练中断与归还，对照冻结字节，再将原验收项交由独立审阅者签收。登录状态与目录标签只能证明对应元数据可读。

## 复现

默认 doctor 离线。以下命令显式读取元数据，若 Devin 位于 Desktop 应用内，用已安装 CLI 的路径替换示例。探针只发布脱敏字段。

```sh
python3 -S runqueue.py doctor --codex-metadata --format text --lang zh
python3 -S evaluation/probe_tools.py --devin /path/to/devin
```

Codex 客户端只发送初始化和三种读取消息。档位列表或游标缺失时显示「未知」，空档位列表显示「无」。分页游标为 `null` 表示最后一页，非空字符串表示有下一页。两个额度窗口各自标明状态。某个方法超时时，已返回的其他观测仍可查看。路由使用计划绑定的能力快照。[客户端实现](../../codex_metadata.py) · [协议与脱敏回归](../../tests/test_product_views.py)
