# 离线审阅包

执行者用 `submit` 登记候选版本、测试环境和证据引用。项目进入待审后，操作者导出 JSON，将目标和必要证据交给计划中指定的审阅者，再把实际回执填进 JSON 导回。指定 GPT 或其他工具时，由操作者在对应会话中发起审阅并取回结论。

## 导出与回传

在已有待审项目 `atlas` 的账本上执行以下命令。`--db` 请使用送审时的同一本地账本。

```sh
db=.runqueue/state.sqlite3
python3 runqueue.py --db "$db" review-export atlas --out .runqueue/atlas-review.json
```

省略 `--out` 会把 JSON 打印到标准输出。指定文件时请使用新文件名。导出从队列记录提取目标、指定审阅者、提交编号、候选版本、测试环境、证据引用和此前的退回意见。证据文件由操作者按需补充。共享前检查引用和历史意见，保留原始 JSON 供回传，审阅者只需收到判断所需的材料。

请审阅者逐项核对目标和证据，在回复中写出包标识、结论、提交编号及候选版本，并说明根据哪条证据签收，或还需要补什么。证据不足时请返回 `changes`。只填写 JSON 中的 `response`，保留 `schema`、`packet_id` 和 `context` 的原值。

| 字段 | 填法 |
|---|---|
| `packet_id` | 填审阅者在回执里确认的包标识，应与 JSON 顶层的 `packet_id` 一致。 |
| `reviewer` | 填实际取得回执的审阅者，应与 `context.reviewer` 一致。 |
| `source` | 填可回查的来源，例如审阅对话名和消息编号，或人工审阅记录的引用。 |
| `receipt` | 填实际回执的简短原话或可定位引用。退回意见应写明缺少的证据或修改要求，供下一轮承接。 |
| `decision` | `accepted` 签收并放行下一项目，`changes` 退回原项目。 |

```sh
python3 runqueue.py --db "$db" review-import .runqueue/atlas-review.json
python3 runqueue.py --db "$db" status
```

首次登记返回 `added: 1`。同一回执重复导入返回 `added: 0`。同一个包的来源、回执或结论发生变化会被拒绝。可用 `history --project atlas` 回看已登记的来源和回执。补证要重新执行 `submit`，即使候选版本号相同，也要为新的提交重新导出审阅包。包标识由本账本和送审上下文生成，绑定这一次提交。导入会核对待审提交、候选版本、指定审阅者及必填回执字段。RunSlip 记录操作者提供的审阅来源，由操作者核实回执确实来自指定审阅者。整个流程离线运行，RunSlip 无需 GPT 登录凭据，也不验证 GPT 或人工审阅者的身份。

## 用虚构数据练习一次退回

在仓库根目录运行以下命令，把前六个虚构事件写进临时目录中的新账本，停在首轮待审。首轮证据只显示已生成导出文件。

```sh
demo_dir=$(mktemp -d)
python3 -c 'import json; print(json.dumps(json.load(open("examples/two-projects.json"))[:6]))' \
  | python3 runqueue.py --db "$demo_dir/queue.sqlite3" apply -
python3 runqueue.py --db "$demo_dir/queue.sqlite3" review-export atlas --out "$demo_dir/review.json"
```

在练习文件中把空白 `response` 替换成以下虚构回执，把 `packet_id` 换成本次导出的包标识，然后导回。

```json
{
  "packet_id": "本次导出的包标识",
  "reviewer": "gpt-review",
  "source": "fictional example, first review",
  "receipt": "Show the exported file opening in the target viewer.",
  "decision": "changes"
}
```

```sh
python3 runqueue.py --db "$demo_dir/queue.sqlite3" review-import "$demo_dir/review.json"
python3 runqueue.py --db "$demo_dir/queue.sqlite3" status
```

导入后 `atlas` 仍是队首，状态为 `changes`。实际项目应填写审阅者返回的来源、回执和结论。
