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
python3 runqueue.py --db practice.sqlite3 handoff --context first-check.json --next --format text --lang zh
```

后续确认优先手机时，保存一份新上下文。增加新目标并用 `supersedes` 指向旧 ID。仍指向旧目标的记录展示新方向和旧单身份，旧问题不会再出现。尚未确认的推测不能当作用户决定。此处只改变本地建议，旧任务是否暂停或撤销仍由原项目决定。

## 交付前选一件值得继续做的事

完整交接开头给出一个首选建议。只读这一段可加 `--next`。它保留待用户决定的问题数，另用 `--decisions` 查看全部取舍和授权。JSON 完整输出增加 `recommendation`，没有合适的当前项时为 `null`。单独读取首选建议时另有 `decision_count`。程序提示可用 `--lang` 选择语言，原话保持不变。

1. 先排除已被替代的目标和队首之后尚未放行的项目。旧状态、证据变化或归属冲突会撤下具体动作。核对文件需显式列明可信路径，尚未核对的文件不能支持具体审阅建议。
2. 优先考虑可以判断或推进的事项，包括核对刚到的材料。其次是其他待核对项，再是建议停止的投入，最后是等待项。同类先按 importance 排序，再优先有具体建议的记录，同等时保留输入顺序。排序只决定先读哪条建议，不会改变队列。
3. 协调者检查这一步会改变什么决定。可用 `until` 写明本步的判断标准，如「区分同库读回和异库拒绝，只列仍缺的交互」。缺省沿用目标成功标准或原任务。确认没有新增价值时写 `stop` 并说明何时值得重看。实际处理后重读原件并更新本地判断，避免反复推荐已处理的事。
4. 等待时分开写负责人、触发条件和已核实的接收方式。例如，执行者交回报告是 `trigger`，原审阅线程已登记的回传通知是 `wake`。缺少后者时先由协调者核实谁会接到回传。这里仅展示记录，不建立通知、不验证通知是否送达。另行核实回执和实际接手。

## 改稿后对照原话和新回执

运行 `python3 -S examples/preflight_demo.py`。这个[虚构示例](../examples/preflight_demo.py)只在临时目录写文件。初稿明确预览不上传笔记。改稿丢了这句，同时 Atlas 交回了导出证据。协调者恢复限制并注明为何暂缓承诺阅读器兼容，复核数从两项归零。Atlas 仍待原审阅者判断。

**开工时**，协调者从已有清单选出仍影响判断的原句和专题，保留原版文件。即使总稿没有自己的运行单，也可以用 `selection.json` 指向当前稿和相关专题。以下路径为虚构示意，实际使用本机绝对路径。限制和专题不能同名。未使用 `--goals` 或 `--related` 时至少选一项。

```json
{
  "version": 1,
  "delivery": "/work/notes/current.md",
  "constraints": {
    "隐私": {"source": "/work/notes/original.md", "quote": "预览只读本地副本，不上传笔记。"}
  },
  "topics": {"atlas": "导出的文稿能否在目标阅读器中打开"}
}
```

第一条命令保存开工时的稿件摘要和专题状态。**交付前先执行第二条**，核对编辑期间新到或更换的回执。第三条在修稿后生成本版工作副本，撤下已失效的判断。接力库每条命令都加 `--relay`，专题键用原任务 ID。

```sh
python3 runqueue.py --db "$LEDGER" handoff --preflight selection.json --check-root "$NOTES" --draft --out start.json
python3 runqueue.py --db "$LEDGER" handoff --preflight start.json --check-root "$NOTES" --format text --lang zh
python3 runqueue.py --db "$LEDGER" handoff --preflight start.json --check-root "$NOTES" --draft --out current.json
```

**核对后**，协调者在 `current.json` 的 `checks` 下给每个同名条目补一项，保留生成的 `basis`、`submission` 和顶层 `sha256`。不要让用户重填。根据实际原件和权限判断，不能仅凭新回执扩大范围。

| 去向 | 在条目中追加的字段 | 对照方式 |
| --- | --- | --- |
| 保留或已纳入 | `"keep": "## 预览"` | 提供本版能逐字定位的标题或原文。限制还须能定位原句。专题用能体现处理结果的正文。 |
| 替代 | `"replace": "离线版只读取本机笔记。", "why": "新版范围说明第 2 条限定离线使用"` | 新原文须能定位，说明替代依据。 |
| 暂缓 | `"defer": "目前只验证了导出，等阅读器打开同一份文稿后再承诺兼容。"` | 写明理由。缺失或无法核实的来源仍需复核。 |

```sh
python3 runqueue.py --db "$LEDGER" handoff --preflight current.json --check-root "$NOTES" --format text --brief --lang zh
```

- `--brief` 只列待复核项，`--next` 优先给出一项漏选目标，其次是原文缺失或来源变化。JSON 的 `review_count` 按项计数，同一项可有多个 `reasons`。命令成功只表示完成读取。未提供独立目标时，零待核只适用于所选内容和已配置的关联规则。用户决策仍用原来的 `--context … --decisions` 单独查看。
- 稿件、原版用 UTF-8，连同回执附件都受可重复的 `--check-root` 限制。仅列限制时无需账本。清单由协调者显式提供，连同输出一并留在本机忽略目录。不会扫描聊天、访问链接或自动监听。
- 同一路径下稿件字节变化也需要重新评估整版。单项来源、适用范围或回执变化只影响相应条目。再次核对沿用上次核对过的副本，先读变化，再用 `--draft --out` 另存。逐字定位可能受改写或排版影响，语义、证据是否充分和授权都要由人核实。

## 按独立原始目标查漏

**先存原始要求，再选交付项。** 假设笔记预览的需求单有四项，交付清单只列了前三项。即使三项都有本版判断，协调者仍要核对漏掉的打印要求。把需求单独立抄录为本机 `goals.json`，不要从已选清单或测试结果反推它。

```json
{
  "version": 1,
  "source": "笔记预览需求单第 2 节",
  "revision": "r1",
  "goals": {
    "privacy": "预览不上传笔记",
    "offline": "断网后能重开本地副本",
    "focus": "保存后焦点回到原编辑器",
    "print": "打印保留原排版"
  }
}
```

`version` 固定为整数 1。`source` 是可回查的出处，程序不打开它。`revision` 是原需求版本，两者均为非空字符串。`goals` 至少一项，键为唯一、无首尾空白的稳定 ID，值为非空要求。限制用同一 ID 作键，专题沿用原任务单号作 ID。程序精确比对 ID，不根据字数、相似措辞或通过的测试数推断覆盖。

以下虚构的 `selection.json` 只含限制，无需账本。把路径换成自己的绝对路径，将 `NOTES` 设为稿件和原版所在的可信目录，保留能在原版定位的原句。

```json
{
  "version": 1,
  "delivery": "/work/notes/current.md",
  "constraints": {
    "privacy": {"source": "/work/notes/original.md", "quote": "预览不上传笔记。"},
    "offline": {"source": "/work/notes/original.md", "quote": "断网后能重开本地副本。"},
    "focus": {"source": "/work/notes/original.md", "quote": "保存后焦点回到原编辑器。"}
  }
}
```

起草、复查和另存都带上同一来源的 `--goals`。第一条写出副本。按上表在副本的 `checks` 中逐项记录判断后，再执行后面三条。

```sh
python3 runqueue.py handoff --preflight selection.json --goals goals.json --check-root "$NOTES" --draft --out bound.json
python3 runqueue.py handoff --preflight bound.json --goals goals.json --check-root "$NOTES" --format text --brief --lang zh
python3 runqueue.py handoff --preflight bound.json --goals goals.json --check-root "$NOTES" --next
python3 runqueue.py handoff --preflight bound.json --goals goals.json --check-root "$NOTES"
```

| 虚构情形 | 预期结果 |
| --- | --- |
| 三项均有本版有效判断 | 已选 3/4，`review_count` 为 1。`--next` 指向 `print` 和原始要求，原因是 `goal_missing`。 |
| 再选并核对一项 `search` | 虽然也有四项，仍漏选 `print`。 |
| 只给 `version` 和 `delivery` | 四项都待复核。旧判断不能替代已删掉的选项。 |
| 补选 `print`，重新起草但尚未判断 | 已选 4/4，仍有一项待复核。 |
| 四项均有本版有效判断，其中打印明确暂缓 | 待核为 0，暂缓为 1。完整输出保留理由，不能据此认定打印已实现或已签收。 |

补选时在副本的 `constraints` 或 `topics` 中加回原 ID，带原参数用 `--draft --out revised.json` 另存。核对依据后再填新判断。例如在 `checks.print` 保留生成的 `basis`，补入 `"defer": "尚未核实纸张尺寸，待样张确认后再评估。"`。只填空白理由、只在稿中找到原句或只留下旧 `checks.print` 都不能消除待核项。

- `goal_coverage` 给出来源、版本、摘要、总数 `total`、已选目标数 `matched`、漏选 ID 列表 `missing` 和有效暂缓数 `deferred`。完整报告在已选目标旁列出 `requirement`。漏项以 `kind: "goal"` 和原始要求 `scope` 单列。`--next` 保留总数，只展开一项。
- 可同时使用 [`--related index.json`](outcomes.md)。其 `coverage` 仍单独计算。同名关联回执和漏选目标分别核对。要将关联单转为正式专题，在新副本里从 `related_topics` 和 `checks` 移除该单的旧条目，按原单号加入 `topics`。保留两个参数，指定原账本 `--db`，接力库再加 `--relay`，重新起草并核对原单。
- 保留草案的 `goals_sha256` 和逐项 `basis`。已绑定的清单漏传 `--goals`、文件缺失或无效时退出码为 2，不输出结论。旧清单首次加目标，或变更目标来源、版本、ID、要求时，原判断全部重新核对。仅调整 JSON 缩进或键顺序不影响判断。先读变化，再另存并重新评估。
- 不带 `--goals` 的旧流程照常使用。快照本身漏抄、ID 对应错误、证据能否满足要求都需协调者回查原件。无新变化就停止核对。可在项目根目录运行 `python3 -S -m unittest discover -s tests -p 'test_preflight.py' -v` 复现上述虚构情形。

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

`--context FILE --decisions` lists recorded choices and items to reconcile. Use `--format text --brief` for a compact handoff. Use `--next` for one recommendation and a decision count. The full report also includes the recommendation. The current goal and queue constrain selection. Ready work and fresh arrivals come before routine reconciliation, stops and waits. Importance breaks ties within each tier. Add `until` to describe the immediate test of success and `wake` to document an existing receipt route for a wait. No listener is installed.

Evidence references are text. Optional files map absolute paths to SHA-256 digests. Check trusted paths with repeatable `--check-root`. A wait item can name an expected file in expect. Presence triggers reconciliation on the next read. Changed inputs invalidate advice. Keep these private files local. No report approves, dispatches or accepts anything.

For a pre-delivery comparison, see the [fictional example](../examples/preflight_demo.py). The coordinator selects original UTF-8 passages and relevant job IDs. Use `handoff --preflight selection.json --check-root DIR --draft --out start.json` before editing. Read `--preflight start.json` with the same roots before refreshing the draft to a new file. Record a current excerpt in `keep`, a replacement excerpt and rationale in `replace` and `why`, or a reason in `defer` under each generated check. Read the updated file again. A missing passage prompts review. A matching passage still requires a judgment. Inspect `review_count` for coordinator work and use the separate `--decisions` view for user questions.

To catch omissions, save an independent [goal snapshot](#按独立原始目标查漏) before choosing checks. Use `{"version":1,"source":"Notebook brief","revision":"r1","goals":{"print":"Preserve page layout"}}` and pass `--goals goals.json` on every preflight and draft. Only exact IDs in `constraints` or `topics` count as selected. Extra checks and `--related` candidates cannot fill a gap. An empty selection lists every goal. `goal_coverage.missing` and `review_count` include omissions even in `--next`, which shows the first pending item. Select the missing ID, refresh the draft and record a judgment. An explicit deferral keeps its reason in the full report. Zero pending checks does not certify delivery or acceptance. Missing required inputs stop the command. Adding or changing a goal snapshot requires fresh judgments.
