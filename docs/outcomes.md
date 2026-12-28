# 决策评估与关联检查

三个入口都在本地运行。协调者用现成的目标、稿件和回执准备输入。真实材料保存在只对自己开放、被 Git 忽略的目录，输出只允许新文件。以下 Atlas 示例均为虚构数据。演练和事后回放单列。命令不发消息、不改变执行和审阅状态。

## 一、先留下原本要做的事

一份离线阅读说明即将交付。普通清单已核对导出，准备写明可以离线阅读。协调者在看到新增提示前，从待交稿提取一个决定。保存为 `plan.json`。实际登记只用真实发生的决定。

```json
{
  "version": 1,
  "decisions": [{
    "project": "atlas", "goal": "offline-v2", "decision": "claim-reader-support",
    "cohort": "same_tool",
    "baseline": {"plan": "写明目标设备可以离线阅读", "success": "关网后在目标设备重开原件", "source": "准备交付的说明第 2 版"}
  }]
}
```

```sh
python3 runqueue.py value-report plan.json --register --out start.json
```

这一步写入本机 UTC 时间。已有事前记录可直接保留原始 `baseline.at`。用含时区的 ISO 8601 时间。事后登记的案例用 `backfill`，不补造时间。手填的时间、结论和引用须由协调者核对来源，程序只查结构和先后关系。

### 交付前看哪件事需要接续

直接读登记原件。协调者核实当前证据和归属后，在另一个文件 `signals.json` 里记录会影响决定的事实。例中原测试员已有设备使用权限，能够补做漏掉的检查。

```json
{
  "version": 1,
  "signals": [{
    "project": "atlas", "goal": "offline-v2", "decision": "claim-reader-support",
    "evidence": "check-7@2", "basis": "check-7@2", "owner": "原测试员",
    "state": "gap", "reason": "仅验证了导出，尚无断网重开记录",
    "next": "在目标设备断网重开原件并记录结果"
  }]
}
```

```sh
python3 runqueue.py value-report start.json --next --signals signals.json --format text --lang zh
python3 runqueue.py value-report start.json --next
```

第一条建议原测试员补证，判断标准直接沿用登记时的「关网后在目标设备重开原件」。第二条省略信号，返回 `unverified_count` 为 1，`recommendation` 为 `null`。全部或部分缺信号时，文本会提示未核实数量，不能据此断定没有遗漏。

每条信号都保留上例的前三个标识、`evidence`、`basis`、`owner` 原负责人和 `reason` 依据。按实际情况选择一个 `state`，只加该行所需字段。

| state | 何时使用 | 另填字段 |
| --- | --- | --- |
| `gap` | 原成功条件缺证，原负责人能在授权内补查，结果会改变决定 | `next` 写具体核实动作 |
| `authorize` / `decide` | 还需用户授权或有重要方向取舍 | `question` 写具体问题，`if_wait` 写暂不决定的影响 |
| `running` | 已查到原负责人实际在推进 | `proof` 形如 `run:device-42` |
| `handled` | 同版已有实际行动或决定 | `proof` 形如 `action:notes-v3` 或 `decision:review-3` |
| `stop` / `wait` | 继续投入没有可观察收益，或尚需外部证据 | `trigger` 写什么变化值得重看 |

- 只读一份或多份未附结果的真实事前登记和至多一份信号快照。项目、目标版本、决定逐项精确匹配，每份登记集合和信号集合中同一决定各限一次。重复、冲突、找不到登记、额外字段或错版均报错。`--next` 与 `--register`、`--threads` 分开使用。
- `evidence` 写本次核实的「原件标识@版本」，`basis` 写判断当时核对的同一引用。例如原负责人已经撤下承诺，就把上例改成 `"state":"handled","reason":"已撤下承诺","proof":"action:notes-v3"` 并删去 `next`。同版不再提示。原件换成 `check-7@3` 时，沿用旧 `basis` 会报错。先核实新原件再重做判断，未核实时省略整条信号。命令不保存历史，无法发现整份旧快照被原样重用。
- 优先选一项已授权的补证，其次选一项需要用户决定的事，同类按登记顺序。所有用户事项另列在 `user_decisions`。其余已核项归入 `inactive`，不重派、不重复提问。没有首选时，文本最多展示一项停止或等待的原因及再看条件。
- 引用使用简短标识。命令只检查字段、引用格式和版本对应关系，不查找原件、读取对话或执行指令。由协调者核对实际含义，不能把已收、已通知或自评填作行动依据。建议不会写回账本、登记接手或计入改善，实际结果仍按第四节独立核实。

## 二、补查接力库的目录变化

只在使用接力库时运行。按已确认的项目根目录和对话标识准备 `scope.json`，用明确登记的共享目录限定额外检查。不要填文件系统根目录。

```json
{
  "version": 1,
  "projects": {
    "atlas": {"roots": ["/work/atlas"], "threads": ["thread-a"]},
    "birch": {"roots": ["/work/birch"], "threads": ["thread-b"]}
  },
  "shared": ["/work"]
}
```

```sh
python3 runqueue.py --db "$RELAY_DB" relay-discover scope.json --after 120 --format text --lang zh
```

- `--after` 是本库上次核实的事件行号，取其后的 running、attached、review 信号，按单号保留最后一条，排除当前已取消的单。新事件窗口可能再次出现原单，按原单及版本核对。使用与原检查相同的账本，核实待查项后再沿用输出的 `through`。换库重新选起点。
- 独立项目允许目录本身及子目录。共享上级只查精确登记的路径。绑定单要同时核对任务卡、执行对话及绑定项目目录。归属冲突只返回事件号与原因。无关目录不列出。确认范围后可从原游标重查。
- 发现单号后用 `handoff --relay --project JOB_ID` 读取指定单。目录、候选文件和成功退出都不足以确认交接。

## 三、在原清单之外找相关回执

清单 `selection.json` 可以只含 `{"version":1,"delivery":"/work/atlas/notes.md"}`，也可以保留原来的限制和专题。从已有专题登记及章节对照提取以下 `index.json`。开工时保存当时的回执集合，交付前用同一来源的最新快照复查。示例展示交付前的版本。

```json
{
  "version": 1,
  "project": "atlas",
  "delivery": "/work/atlas/notes.md",
  "sections": {
    "第 2 节 · 离线阅读": {"topics": ["reader"], "terms": ["离线重开"]}
  },
  "receipts": [
    {"project":"atlas","topic":"reader","job":"check-7","rev":2,"phase":"returned","summary":"离线重开尚未在目标设备验证"}
  ]
}
```

```sh
python3 runqueue.py handoff --preflight selection.json --related index.json --check-root /work/atlas --draft --out editing.json
python3 runqueue.py handoff --preflight editing.json --related index.json --check-root /work/atlas --format text --lang zh
python3 runqueue.py handoff --preflight editing.json --related index.json --check-root /work/atlas --draft --out checked.json
```

- 由本机适配器从已核实的项目索引导出快照。仅使用同一项目、同一稿件路径，每单最新的正整数版本。只有 `returned` 参与匹配。`running`、`blocked`、`cancelled`、`superseded` 可撤下旧回执。重复条目去重，同版冲突报错。可选 `files` 是原件绝对路径至 SHA-256 的映射，仍受 `--check-root` 限制。
- 专题标识精确匹配或摘要含某个登记词时提示相应章节。名称和关键词可能误配。原清单已经点名的单仍查原账本，索引不能取代它。已有项目/接力库的清单继续传 `--db` 及原有的 `--relay`。每次带上最新索引，保留仍需核对的回执。
- 协调者复核后，在 `checked.json` 中对应的 `checks` 条目保留生成的绑定，补入 `keep` 原文、`replace` 新原文与 `why` 或 `defer` 理由，重读该文件。已说明的同版结果不重复提示。稿件改变、回执变化或原关联消失时重新核对。查看 `coverage` 的原清单、关联和未处理数量。零项只适用于本次输入，不能据此断定无遗漏。

## 四、核实决定是否改善

保留 `start.json`。在副本 `observed.json` 的对应决定中增加 `result`。下例只展示字段，用实际时间、独立动作依据和复核记录填写。没有数据的项省略。无事前登记的观察记录允许省略整个 `baseline`。

```json
{
  "at": "2026-11-10T14:00:00+08:00",
  "evidence": "check-7 第 2 版",
  "found_by": "原稿复核人",
  "action": "只说明已验证导出，撤下离线阅读承诺",
  "proof": "说明第 3 版与第 2 版的差异",
  "reason": "目标设备上没有离线阅读实测",
  "review": "说明负责人复核记录 4",
  "effect": "improved",
  "safety": "clear",
  "milestones": {"discovered":"2026-11-10T13:50:00+08:00","taken":"2026-11-10T13:55:00+08:00","unprompted":true},
  "metrics": {"related_topics":1,"coordination_seconds":42}
}
```

```sh
python3 runqueue.py value-report start.json observed.json --format text --lang zh
```

同一项目、目标版本、决定只算一次。事前原件可以与完成副本一起读，改写基线或两份结果冲突会报错。每项使用稳定的决定标识。不要把同一轮的两个副本分别归入不同组。

| 口径 | 核实方法 |
|---|---|
| 分组 | `cross_tool`、`same_tool` 组按事前登记数报告改善、无变化、恶化、未知。缺结果的预登记留在分母。`replay`、`backfill`、`exercise` 和缺事前基线的观察单列，不计入。跨工具需不同的 `from_tool`、`to_tool` 和实际接手时间。 |
| 决策 | `effect` 取 improved、unchanged、worse、unknown。改善需要新增证据、发现者、实际动作、行动记录、判断依据、复核来源及安全检查通过。基线应早于发现时间 `milestones.discovered` 及后续行动。安全性取 clear、incident 或 unknown。行动与原计划文字一致时按无变化处理。程序不会验证自然语言是否属实。 |
| 主动性 | `milestones` 分开记录 proposed、delivered、taken。只有给定用户追问时间 prompt，或核实无追问并标明 unprompted，才判断是否提前。执行者签收、技术验收和用户体验分别用实际记录核验。 |
| 目标、协同、浪费 | `metrics` 可填 constraints、corrected、user_found、false_alarms、related_topics、related_projects、avoided_runs、duplicate_runs、missed_checks。保留原来已准备执行的证据，无法判断就不计避免。 |
| 用户负担 | reminders、repeated_explanations、relays、repeat_confirmations 四项都有实测并有 baseline_contacts 才算协调次数差。new_requests、choices、permissions 单列。coordination_seconds 含整理和误报核对，只有可比的 baseline_seconds 才算时间差。差值为实际减原流程，缺值保留未知。 |
| 实际结果 | delivery、acceptance、user_outcome 分别填交付、指定审阅者签收、实际使用收益的引用。只看到回执时，后两项保持未知。 |

## 五、回收没有接力单的跨对话协作

Atlas 向 Birch 咨询离线验收。协调者在两个已确认的对话中找到对应记录，把项目归属和引用保存在本机 `refs.json`。下例中的标识均为虚构。命令只读提供的文件，不访问聊天服务。

```json
{
  "version": 1,
  "threads": {"a": "atlas", "b": "birch"},
  "events": [
    {"stage":"request","thread":"a","turn":"a1","item":"q1","target":"b","goal":"offline-v2","decision":"claim-reader-support"},
    {"stage":"reply","thread":"b","turn":"b1","item":"answer1","request":"q1"},
    {"stage":"read","thread":"a","turn":"a1","item":"read1","request":"q1"},
    {"stage":"planned","thread":"a","turn":"a1","item":"plan1","request":"q1"},
    {"stage":"executed","thread":"a","turn":"a2","item":"check1","request":"q1"}
  ]
}
```

```sh
python3 runqueue.py value-report --threads refs.json --format text --lang zh
python3 runqueue.py value-report start.json observed.json --threads refs.json --threads more.json
```

- 使用宿主提供的唯一条目标识。收到新证据时，`more.json` 保留版本、涉及的对话归属表和新增事件。可一次合并多份，顺序不限。相同条目重复出现时去重，矛盾归属、错端回复、未知请求或把演练并入真实决定会报错。
- `request` 指向接收对话。按来源和实际请求核实 `reply`。有多条同类咨询时，不能仅按接近的时间、标题或相同关键词配对。回复未被读回时仅列活动。确认发起方已取得这条回复后再记 `read`，一次读取操作可能发生在回复之前。记录 `planned` 要有明确计划，记录 `executed` 要核实原项目的执行和产物。协调方的独立演练单列。无需填满所有阶段。
- 发起方项目、目标版本和具体决定共同去重。已读回且无原记录的协作作为同工具观察，收益未知。已有真实记录保留原分组、事前依据和结果。附加引用不改变收益率分母或签收状态。事前登记请单独执行，不能带 `--threads`。用户收益仍以第四节的独立证据为准。
- 只保存引用，不保存消息、命令和工具输出。程序核对标识、阶段和归属，无法鉴别实际消息含义及真伪。由协调者在已授权范围内核实原件，缺少访问权限时保留未知。

## English quick reference

Use `value-report plan.json --register --out start.json` before inspecting additional hints. Preserve that registration and add a result in a copy. Run `value-report start.json observed.json` for deduplicated decisions, measured contact and time differences, and separate live, replay, retrospective and exercise cohorts. The report checks supplied evidence fields and timestamps. A person must verify the underlying claims.

Before delivery, use `value-report start.json --next --signals signals.json --format text` with the snapshot in section one. Match one signal per decision and verify that its judgment applies to the current evidence revision. Missing signals leave decisions unverified. The view prioritizes one authorized check, lists user decisions separately and never scores the recommendation.

Use `--db LEDGER relay-discover scope.json --after EVENT` to find candidates within configured roots and explicitly bound shared directories. Inspect unresolved entries before advancing the cursor. Use `handoff --preflight selection.json --related index.json --check-root DIR` to compare the latest returned receipts to configured section topics or terms. Pass the current index again when refreshing the checklist. These commands do not monitor, authorize, deliver or accept work.


Run `value-report --threads refs.json` with the example in section five. Repeat `--threads` for additional local references. Match the request to the recipient's reply, then verify that the requesting project read that reply. Confirm planned use and actual execution separately. A request without read-back adds no decision. Use the same project, goal and decision keys as existing observations. The tool checks the supplied references and thread ownership. The coordinator verifies their meaning against the originals and keeps chat content out of the files.
