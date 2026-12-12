# 目标交接与用户决策 / Outcome handoffs

## 先看一个真实会遇到的分歧

一位用户希望写作时随手记下一段图文，保存后继续写作。接手的 AI 拿到「浏览器测试已通过」的回执。它仍需要判断，用户关心的是保存后的焦点，还是多人共享资料库的可靠性。前一种情况只缺回到原窗口的证据。此时先别请求真实云端写入。

RunSlip 将原计划和执行状态放在一起。协调者根据用户原话补充意图、增量结果和建议。程序识别目标替换、任务状态变化和文件变化，撤下已不适用的建议。它不从聊天自动推断意图，不发消息、不派单、不改变签收或审批。

## 两种开始方式

**新需求**可以显式写入愿意交给执行者和审阅者的初衷。以下命令只生成待审草案。`--why` 与 `--defer` 进入 v1 清单的 task 和 goal 字段，验收条件仍单独需要。私有材料留在本机上下文。

```sh
python3 runqueue.py plan-draft "Check a saved note" --project note --workspace . --reviewer independent --candidate note.txt --why "Keep writing without switching windows" --acceptance "Save and return focus to the original editor" --defer "Cloud sync"
```

**已有账本**可直接读取。以下第一条命令只为演示创建练习账本。使用现有项目时跳过这一步。

```sh
python3 runqueue.py --db practice.sqlite3 apply examples/two-projects.json
python3 runqueue.py --db practice.sqlite3 handoff --format text --lang zh
python3 runqueue.py --db practice.sqlite3 handoff --draft --out intent.json
```

`intent.json` 是本机协调者的工作副本。演示取 Atlas 的已签收文件，改变接下来要做的判断。以下代码保留程序生成的 basis，写到新文件。

```python
import json
from pathlib import Path

context = json.loads(Path("intent.json").read_text(encoding="utf-8"))
context["goals"][0].update(
    why="用户要把文稿带到没有网络的现场阅读。",
    success="在目标设备离线重开本次导出的文稿。",
    source="用户访谈，第 2 条",
    defer="暂缓新增导出格式。"
)
context["work"][0].update(
    action="decide", importance="high",
    change="本地查看器已经打开同一份导出文件。",
    gap="未覆盖无网现场的实际阅读设备。",
    question="首批体验优先覆盖手机还是桌面？",
    next="建议先验证手机，现场没有桌面设备。",
    if_wait="保留已签收结果，暂不增加设备验证。",
    evidence="proof-2 / review-2"
)
with open("first-check.json", "x", encoding="utf-8") as out:
    json.dump(context, out, ensure_ascii=False, indent=2)
```

```sh
python3 runqueue.py --db practice.sqlite3 handoff --context first-check.json --decisions --format text --lang zh
python3 runqueue.py --db practice.sqlite3 handoff --context first-check.json --brief --format text --lang zh
```

后续确认优先手机时，保存一份新上下文。增加新目标并用 `supersedes` 指向旧 ID。仍指向旧目标的记录展示新方向和旧单身份，旧问题不会再出现。尚未确认的推测不能当作用户决定。此处只改变本地建议，旧任务是否暂停或撤销仍由原项目决定。

## 如何保留依据

| 记录 | 约定 |
| --- | --- |
| version / goals / work | 版本为整数 1。goals 是有序数组，每项含 id、why、success、source，可加 defer、supersedes。替代关系只指向尚未被替代的早期目标。work 数组每项目一条。 |
| project / goal / basis | 原项目或接力单号、目标 ID、从草案保留的输入摘要。摘要取本机账本标识和交接时可见的任务状态，包含运行、提交和候选。缺少账本 ID 时使用本机绝对路径，移动后需要重新核对。它不是身份签名。 |
| action / change / gap / next | 四项一起填写。continue 在原范围接续，review 由原审阅者判断，wait 必须给 trigger，stop 建议停止。可加 owner。已占用资源、待审或别人在途时不能靠 continue 取得执行权。 |
| decide / authorize | 价值取舍与权限分别登记。都要求 question、if_wait，next 写推荐。importance 取 high、normal、low，只影响排序。只有相同 group、目标、类型、问题、建议和暂缓后果同时匹配才合并。授权范围要写进问题。任何输出均不代表用户已授权。 |
| evidence / files | evidence 写清原单与原回执的可回查引用。files 是额外原件的绝对路径到 SHA-256 小写十六进制摘要的映射。只能增补，不可覆盖回执文件。普通 RunSlip 事件的 evidence 是文字引用，不自动读取其中的路径。 |
| wait / expect | 可用 expect 写明正在等的文件绝对路径。每次调用检查一次。文件出现后转协调者核对，仍需核实版本、内容与来源。 |

## 读取本机接力单

为本机 CodexDevinRelay 的 jobs 表提供可选适配器。显式提供数据库路径和任务 ID，可重复指定项目。读取现有上下文时默认使用其中列明的 ID。不要使用陌生来源的上下文。

```sh
python3 runqueue.py --db "$RELAY_DB" handoff --relay --project "$JOB_ID" --draft --out local-intent.json
python3 runqueue.py --db "$RELAY_DB" handoff --relay --context local-intent.json --check-root "$EVIDENCE_DIR" --format text --lang zh
```

- 只读 SQLite 快照。摘要核对发生在读取快照之后，文件可能继续变化。只对明确提供的本地可信目录或单个文件运行 `--check-root`，可重复。默认不打开证据。实际内容变化、缺失、不可读或预期文件出现都需要重新核对。只核摘要不能证明测试充分。
- 发生变化时重新读原件、生成新草案并重新判断。不能直接把旧结论复制到新 basis。受管路由授权、冻结候选与独立审阅仍使用原有入口。不要据此恢复在途进程。
- 不导出私有 note 内容。完整输出仍可能包括原回执、路径和用户原话，仅供本地使用。对外只传已授权的必要内容。只读模式不建立数据库，`--out` 仅创建新文件。没有列出用户问题仅说明当前上下文未登记可发出的决策。
- 首批试点评估真实跨工具接续。提前记录普通交接原本准备做什么、用户目标和可接受结果。事后记录新证据实际改变了什么、有没有重复工作、催办、越权、错误放行或打扰办公。历史回放、同单轮询、练习样例不计入真实样本。

## English quick reference

Use `handoff` with an existing ledger for a read-only brief, or add `--relay --project JOB_ID` for a named CodexDevinRelay job. Run the practice commands above without `--lang zh` for English labels. The initial `apply` creates a fictional practice queue. Only the coordinator edits the separate context. The worker and reviewer receive the intent in a new plan only when explicitly included in `plan-draft --why … --acceptance … --defer …`.

Generate a local `--draft` and keep each project's basis. Record why, success, source and optional deferred scope. Append a new goal with `supersedes` when direction changes. For a recommendation include action, change, gap and next. Use review for technical judgment, wait with trigger for a dependency, stop to end an investment, and continue only within scope. User choices (decide) and permissions (authorize) require question and if_wait. Explicitly shared group IDs allow exact duplicate decisions to merge. Importance determines order only.

`--context FILE --decisions` lists recorded choices and items to reconcile. Use `--format text --brief` for a compact handoff. Evidence references are text. Optional files map absolute paths to SHA-256 digests. Check trusted paths with repeatable `--check-root`. A wait item can name an expected file in expect. Presence triggers reconciliation on the next read. Changed inputs invalidate advice. Keep these private files local. No report approves, dispatches or accepts anything.
