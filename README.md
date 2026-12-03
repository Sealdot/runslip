# Project Run Queue

A local queue for projects that share a development machine and an independent reviewer. A worker can return a test device immediately. The next project starts after the reviewer accepts the current candidate. The preview runs offline with the Python standard library.

多项目共用开发机时，实现者、审阅者和设备各有自己的进度。这个原型用一个本地账本保存项目顺序、资源归还、版本证据和审阅决定。适合想先在一台机器上验证这套方法的个人开发者或小团队。

## 三分钟体验

在本目录使用 Python 3.9 或更高版本运行虚构的两项目示例。

```sh
python3 runqueue.py demo
```

观察 `give-1`、`review-1` 和 `review-2` 三行。设备归还后队首仍是 atlas。审阅者要求补证，另一位实现者随后接手。直到新版获得签收，birch 才成为队首。示例在内存中运行，所有候选与回执均为示例数据。

## 日常使用

```sh
python3 runqueue.py apply examples/two-projects.json
python3 runqueue.py status
python3 runqueue.py note birch "今天先等设备。下次开工前核对上一轮的归还记录。"
python3 runqueue.py history --project birch
```

这些命令默认使用当前目录的 `.runqueue/state.sqlite3`。重新打开终端后从同一目录或同一个 `--db` 路径继续。多个项目共用队列时，各参与者须指向同一个本地数据库文件。首次实际使用建议另选一个空库，按期望顺序写入自己的 `plan` 事件。每个排队单位代表本轮的一个可签收里程碑。

```sh
python3 runqueue.py --db .runqueue/my-projects.sqlite3 apply - <<'JSON'
{"id":"plan-001","type":"plan","project":"first-project","goal":"Open the file produced by this run","reviewer":"gpt-review"}
JSON
```

## 如何接入自己的工作流

每个事件都有唯一的 `id`、`type` 和 `project`。一条 JSON 对象表示一次动作，数组按事务一起提交。重发同一编号和相同内容会复用原记录。[完整事件示例](examples/two-projects.json)

| 动作 | 使用时机 |
|---|---|
| `plan`、`start` | 逐一给里程碑排队，指定验收目标与审阅者。仅队首项目可开始实现。首个 `start` 的编号就是本轮执行号。 |
| `acquire`、`release` | 用执行号登记共享资源的领取和实际归还。重任务启动前由接入方执行机器压力检查、加系统锁或领取构建队列名额。 |
| `handoff` | 在旧执行者停工并归还资源后登记接手人。后续动作使用交接事件的编号作为新执行号。 |
| `submit` | 提交候选版本、实际测试环境和证据引用。资源应已归还。 |
| `review` | 从指定审阅者取得实际回执后，由操作者或受信适配器登记。结论绑定当前提交编号、候选和审阅者。补证返回原项目，签收放行下一项目。 |
| `note` | 随时追加一次观察、进度或待验证的假设。用 `history` 回看。处理网络重试的程序应预先生成事件编号并使用 `apply`。 |

当前原型提供严格串行的本地状态记录、人工导入回执及重启动后的状态恢复。资源占用的范围是共用同一账本的参与者。并行轻任务、系统级执行控制、审阅者身份认证及 GPT/Codex 自动连接留给实机适配阶段。公开示例中的 `gpt-review` 是角色名称，实际审阅由使用者指定的工具完成。

macOS 可以单独运行技能中的只读采样脚本查看内存压力、换出速率、CPU 负载和项目卷余量。它与队列分开运行，具体放行策略由接入端决定。[技能说明](skills/coordinate-project-runs/SKILL.md)

## 把一次使用经验变成下一版规则

1. 在本机用 `note` 记下项目、触发条件、采取的动作和结果。`status` 查看当前进度，`history` 回看当时的候选和审阅记录。运行库和 `evidence/` 在 Git 忽略清单中。
2. 判断这条经验适用于哪类项目。保留个体偏好在本机，把值得共享的案例改写为虚构的最小事件序列。外部使用者可以通过仓库的使用反馈模板描述相同场景。
3. 用同一条变更更新规则、回归用例和版本记录。例如，要求补证后，上一份提交的通过意见即使迟到也不能签收新版。对应行为已经有独立测试。公开的试点进展记录在路线图里。[回归用例](tests/test_runqueue.py) · [项目进展](ROADMAP.md) · [版本记录](CHANGELOG.md)

```sh
python3 -m unittest discover -s tests -v
```
