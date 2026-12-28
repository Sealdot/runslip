# Codex 本机通知与接收

在已授权的项目里，协调者需要知道接收人是否真的接到了当前版本。[Codex 队列命令](https://learn.chatgpt.com/docs/developer-commands#codex-queue)会先排队，再尝试恢复未加载的会话。恢复需要本机守护进程或指定服务。恢复失败时命令可能仍以成功退出，另给警告。

## 先做只读检查

```sh
runslip doctor --codex-wake --format text --lang zh
```

此选项仅调用本机 `codex app-server daemon version`。普通 `doctor` 和 `doctor --local` 不增加进程调用。已打开桌面应用不保证这个服务可连接。

| 结果 | 含义 |
|---|---|
| running | 本机守护进程可连接。目标会话是否已加载、是否接受任务还要单独核实 |
| daemon_absent | 控制套接字不存在或拒绝连接 |
| cli_missing | 当前 PATH 找不到 Codex 命令 |
| unavailable / timeout / unknown | 无法可靠确认服务状态。保留现场，先核对本机权限、版本和已有回执 |

## 已获授权的项目适配器

通知只由本身有发送权限、已固定项目与目标会话的适配器发起。RunSlip 不新增通知命令、远程控制、定时器或常驻轮询。项目先锁定本版原单，持久保存通知预留，再释放锁并调用 `codex_wake.notify`。每次调用最多提交一次消息。跨进程去重和审批由原项目负责，禁止把命令重试当成去重。

- 默认只核对状态。明确启用 `start_if_missing=True` 后，在确认控制套接字缺失或拒绝连接时尝试一次 `codex app-server daemon start` 并复查。这可能在用户 Codex 目录安装本地守护进程包并让该进程继续运行。不会主动更新、重启、停止已有服务或修改登录配置。
- 本机服务无法确认时，仍保留一次原队列投递机会。已加载的桌面会话也能消费通知。记录 `daemon_before`、`daemon`、`start_attempted`、`state`、`queue_id`、`resume_warning`、`wake`。不记录消息正文和原始错误。队列编号及目标均必须匹配。
- `active_writer` 表示已有写入者。等原接收端处理，不强制抢占。`resume_requested` 只表示提出恢复请求。`queue_unconfirmed`、`wake_unconfirmed` 或长期缺回执时，先按原单核对，不能补发同一条消息。
- 同一个任务号和版本上，由登记接收者完成 receive，或指定执行者完成 take，才算确认接收或接手。旧事件不能推进新版本。结案、原审阅者签收和用户收益另有依据。

## 验证

使用 `python3 -BS -m unittest tests.test_codex_wake` 跑隔离测试。源码中的 `python3 -BS evaluation/check_wakeup.py` 可选用真实 CLI 和临时本机模拟模型核对未加载和已加载两条路径。它隔离 HOME 和 CODEX_HOME，仅在临时目录启动和关闭测试服务。安装包不包含这份开发检查脚本。真实项目仍需按原渠道核实原接收者的接收及交回。
