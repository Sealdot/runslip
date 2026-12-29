# 开工时怎么分工 / Work allocation

在项目接入、恢复或准备换人时，由协调者对照用户目标和现有证据提出分工。已有执行者继续做主线。只有能单独验收且能改变决定的部分才值得交接。用户无需填写计划。

使用[知识交接](context-usage.md)时，分工和实际派单使用相同的 `--knowledge DIR`、`--check-root DIR` 及本机工具清单。分工计划 v2 强制绑定档案。工具名与职责分开，按本机核实的入口、能力与接收范围匹配。v1 原有用法保持有效。

需要从原话拆分、同一 AI 开多个会话或在升级后重新比较人选时，见[按任务选择模型和会话](adaptive.md)。普通分工仍按现有执行者和优先能力排序。对于文字已说明但计划未绑定的前置条件，先核实 `dependency_unclear`。

## 先看一例

虚构项目 Atlas 正在开发离线地图。图例已经冻结，可以独立对照源文件。离线重开测试则要等阅读器完成。运行以下命令只读两个示例文件。

```sh
python3 runqueue.py assign examples/assignment.json --snapshot examples/capabilities.json --at 2026-12-04T03:00:10Z --format text --lang zh
```

第一项留给原作者。第二项有两位合格候选，只有 fixture-worker 有图例核对记录。第三项需要等前置交付，且读到了原作者正在改的目录。把第二项的优先能力 legends 改为必需能力 skills，再移除对应实测记录，程序就不再建议交给其他工具。

## 界面审阅分工

用户只要求走查交互时也要考虑第二份意见。主责自己领下的 `inspect` 可以负责采集同版画面、阅读源码和检验实际动作。若它是唯一的交互检查，`assign` 会保留原任务，并另提一个无权限的静态审阅项。已分给独立人员的检查、独立回执和指定终审仍按原单办理。使用 `plan-draft --split` 时，“独立审阅交互设计，最后由主责汇总双方意见”会生成检查和依赖检查的汇总两项。收到原稿前不计为已汇总。

若 v2 档案仍绑定同项目的旧计划，普通分工仍会停止。缺少独立审阅时，用原参数追加 `--review-plan NEW.json` 可先存草稿。返回 `blocked: refresh_knowledge` 时没有人选，不得派发。已登记的审阅要先对原单，项目不符或档案损坏需先核对档案。按下列步骤准备新计划，在重新匹配前用它运行 `context-init`，逐项核准当前限制和目的地，执行 `context-save`。不要移除 `--knowledge`、继承旧授权或覆盖历史。

例如用户说“修改导出卡片的信息层级，避免把排队看成已完成”。`plan-draft --split` 会把界面审阅单独列成只读的 `inspect`。若手工计划只有一项已归属的实现工作，`assign` 也会检查目标、工作描述和验收项，保留实现者并在 JSON 中给出 `proposed_task`。已有独立审阅、已登记回执或明确要求跳过时沿用原决定。文字识别基于中英文规则，复杂否定、跨页面范围和隐含前置条件仍由协调者核对。

1. 用 `assign PLAN --review-plan NEW.json` 另存补齐审阅项的计划。保留原项目、版本和原单。该选项只写新文件，不能覆盖原件。v2 计划全程带上 `--knowledge DIR`，本机有接力库时沿用 `--db RELAY_DB` 和 `--relay`。新草稿需要重新核准交接范围。
2. 协调者选取最少的同版脱敏截图或文案，绑定 `read`、`files` 及必要的 `originals`。不要沿用实现者的源码目录、写权限或设备。缺少材料时显示 `review_inputs`。只把可外发的目标和内容写进接收方能看到的字段。
3. 核对 Devin Fable 和其他可用候选。用 `proof.ui-review` 指向实际审阅回执，图片另需 `proof.image-read`。也要有 `read`、`inspect`、本次事项的 `allow` 和有效的可用性核验。若有信息层级和交互设计回执，可补 `visual-hierarchy` 和 `interaction-design`。只在用户指定时填审阅项的 `owner`。
4. 重跑 `assign`。主责和实现者不参与自己的独立审阅。程序用同一套资格、冲突和批量匹配规则自动选人。开启 `--adaptive` 时比较获准的具体模型版本、效果和成本。没有合格人选就等待并显示缺口。执行前还要检查既有任务、输入和发送授权。选中 Devin 时使用[后台审阅入口](devin-review.md)。

建议、实际发送、读图、回稿、采纳与签收分别核实。界面反馈以“用户会误以为什么，哪个细节引起误读，如何复验”为准。静态图无法证明点击结果。

## 协调者操作

1. **盘点可用入口。** 在源码根目录执行 `python3 runqueue.py doctor --local --format text --lang zh`。它检查白名单中的 CLI 和已知 macOS 内置可执行文件，不启动它们。仅有桌面应用、专用推理库或其他自定义入口时，按实际能力单列。安装不能证明登录、项目权限或能否执行任务。
2. **从真实任务提取候选。** 用原需求和当前分工整理 [本机计划](../examples/assignment.json)。保留在途部分作为冲突依据，注明能独立核对什么、接回来会影响哪个决定。协调者负责语义拆解。文件和资源检查依赖列出的范围，未列明的占用须向原执行者核实。
3. **按实测匹配。** 运行 `python3 runqueue.py assign PLAN --format text --lang zh`。有现成 CodexDevinRelay 时改用 `python3 runqueue.py --db RELAY_DB assign PLAN --relay --format text --lang zh`。它只按本项目、目标版本和事项组成的稳定编号查询原单。另查既有手工单、原端会话和当前项目的接续记录，不能从查无同号推断工作空闲。
4. **办理交接。** 只有 offer 值得进入派发前核对。keep 保留原归属，wait 等待指定条件，stop 结束本项。对照上次实际拒绝或成功的具体操作、队首、输入版本和授权，复用已批准的执行与回收入口。受管项目继续用已批准的路由和原账本，详见 [执行和恢复](managed-routes.md)。不要将建议当成审批。未配置接收渠道时由协调者在本轮收回，不能承诺离线自动续办。
5. **对结果负责。** 回收时核实执行会话、原件摘要、未决项与恰当的审阅者。重新对照当前版本，区分冻结件结论、已实施的变化和最终签收。发现原负责人已独立解决时保留实测，停止重复工作。用户收益需另有[决策依据](outcomes.md)。

### 计划里哪些字段会改变建议

- `version` 为 1。项目 `project`、目标版本 `revision`、主责工具 `lead` 和指定审阅者 `reviewer` 用稳定标识。主责工具须出现在本机入口中。审阅者可为外部角色。目标写在 `goal`。程序不调用模型，也不会读取聊天或推断授权。
- `tasks` 按优先顺序列出 `id`、`work`、`why`、`state`、`action`、`read`、`write` 和 `resources`。明确没有写入或独占资源时用空数组。路径用同一基准下的相对名，先统一别名和符号链接。已在做用 owned，不能独立交付或不值得交接用 coupled，外部条件未到用 waiting，已完成用 done。可独立处理才标 open，补上 `accept` 验收项，`depends_on` 只能引用前面的事项。只有真实完成才改为 done。
- 每个候选工具在 `workers` 中有本轮项目核验记录。协调者核实账号、可用额度、费用、数据边界、信任、可后台运行、队列及归属后才能将 `ready` 设为 true。有未知项就保持 false。`observed_at` 和 `expires_at` 使用 UTC。有效期取指定时间和观察后 15 分钟中较早的一个。账户或版本发生变化时重新核对。每项授权的来源写在 `allow`，键为本轮事项 ID。敏感内容只留在本机私有目录。
- `proof` 和 `blocked` 的键为能力，值为可回查的实测依据。核实最近同一环境的操作记录。拒绝优先，解除时提供新依据。每种动作都需要该动作和 read 两项证据。implement 还需 write 和写入范围，test 还需 run，其他声明写入的工作也需 write。inspect 用于静态复核，plan 用于规划。audit 仅匹配既定独立审阅者，其他任务排除该审阅者。指定审阅者本身不能通过推荐取得签收权。
- 额外必需能力写在 `skills`，优先能力写在 `prefer`。先排除能力不足、无权限、有冲突或不在本机的工具，再按任务顺序保留已能分派的事项，尝试调换尚未派发的候选，让更多任务得到合格人选。同等覆盖下优先让整批匹配到更多优先能力。标识排序让平局结果稳定。每个工具本轮至多领一项。存在读写、写写、父子目录或独占资源冲突时按原归属和任务顺序等待，读读可以并行。
- `--snapshot` 和 `--at` 用于离线回放。能力快照中明确的拒绝、冲突或过期不能被计划放行。无快照时，本机探测只证明安装，其他条件来自协调者核验的记录。工具推荐与需核准账号、模型、预算的 [route-preview](operator-guide.zh.md) 分开。

## 撰稿与核算如何分工

协调者把自然语言需求拆成有输入、交付物和验收条件的事项。RunSlip 对这一批事项自动选人。已指定人选时填 `owner`，已在执行的同时标记 `owned`。文稿起草用 `draft`，要求具备 `read` 和 `draft` 的实测记录。运行脚本验证用 `test`，还要有 `run` 记录。工具名不决定角色。

```sh
python3 runqueue.py assign examples/writing.json --snapshot examples/writing-inventory.json --at 2026-12-04T03:00:10Z --format text --lang zh
```

[虚构图书馆周会](../examples/writing.json)中，Codex 已在整理议题。两名候选都能写稿，只有 Devin 可以跑汇总测试。整批匹配会将正文交给豆包，给 Devin 留出测试时间。三项交回后再审稿。把豆包的 `ready` 设为 false 后，优先级较高的正文会推荐给 Devin。若那项已指定由豆包处理，则保留原归属。示例中的工具权限和回执都是虚构的。

### 豆包文本派发

在 POSIX 系统上单独配置[豆包 CLI](https://www.npmjs.com/package/@bytedance/doubao-cli)。运行 `doubao auth status --verify` 确认当前账号。安装、登录、能够回稿、文稿适用是四项独立核验。命令默认仅预览。以下操作不会发送材料。

```sh
python3 runqueue.py doubao-draft --sample
python3 runqueue.py --db RELAY_DB doubao-draft PLAN TASK --relay --check-root FROZEN_DIR --source-root PROJECT_DIR
```

- 首次测试可使用 `--sample`。它只接受内置的虚构图书馆材料，不读项目文件。判断是否首句给结论、120 字以内、分清人次与人数、保留试点范围和预估成本。
- 真实项目使用当前分工计划。选择 `draft`，把获准外发的 UTF-8 材料单独放在冻结目录，将 `read` 中的相对路径及对应 SHA-256 写进 `files`。提取副本时另用 `originals` 和 `--source-root` 复核原件。已有本机接力库时两次都带上 `--db RELAY_DB` 和 `--relay`。此入口只接收实时匹配到豆包、无执行、写文件或独占资源要求的文本工作。沿用项目数据权限与原受管审批，涉及禁止外发的材料时停止。
- 对照本次授权核对发送给豆包的写作要求 `work`、验收条件 `accept` 和按 `read` 顺序排列的材料全文。确认后在同一条命令后加 `--send DIGEST`，DIGEST 取预览的 `approval_digest`。运行会使用当前豆包账号及额度。适配器用临时空目录和标准输入，设置 `ask_always`，不替用户批准工具操作。工作目录本身不提供系统隔离。
- 同一项目、版本、事项在本机有唯一编号。回执放在 `~/.local/state/runslip/doubao/编号/`，含请求摘要、会话 ID、`draft.md` 和回稿摘要。登录检查失败时没有派单。超时或回执异常时保留原预约，核对原会话和文件，禁止盲目重试。保持回稿原件不变，另存修订稿。回稿进入 `review`，不触发发布或签收。原审阅者通过后由协调者更新计划为 `done`，再评估后续依赖。

### Antigravity CLI

在 POSIX 上使用 [Google Antigravity CLI](https://antigravity.google/docs/getting-started/)。`doctor --local` 只检查 PATH 中的 `agy`，桌面应用和 `gemini` 命令不算这个入口。可在终端用 `agy login --status` 确认账号，用 `agy usage --json` 查额度，用 `agy models` 核对可选模型。个人免费方案也有[每周额度](https://antigravity.google/pricing/)。本地启动 CLI 仍会将请求交给配置的服务。先核对数据去向和计费方式。

以下命令仅预览。第一条只用内置虚构材料。第二条核对真实计划和文件，不会启动模型。

```sh
python3 runqueue.py antigravity --sample
python3 runqueue.py --db RELAY_DB antigravity PLAN TASK --relay --check-root FROZEN_DIR --source-root PROJECT_DIR
```

1. 实际任务须由当前 `assign` 推荐给 `antigravity-cli`。支持静态核对 `inspect`、规划 `plan` 和起草 `draft`。要求 `read` 按顺序列出 UTF-8 文本，`files` 绑定对应 SHA-256。提取副本时加 `originals` 和 `--source-root`。不接受写入、执行、独占资源或代为签收。没有接力库时省略 `--db RELAY_DB` 和 `--relay`。
2. 核对获准发送的 `work`、`accept` 和材料全文。要指定模型，预览和发送都带同一个 `--model MODEL`。只有本次内容已授权并核实账号后，才在原命令后追加 `--send DIGEST`，使用预览返回的 `approval_digest`。默认使用 CLI 当前模型。预览不展示材料正文，核对时看原件。
3. RunSlip 从空临时目录启动新会话，核对严格权限、目录及指定模型后，通过标准输入发送一条消息。本次会话关闭额外 AI 积分消费。此设置不涵盖另配的 API 密钥或云计费。临时目录不能隔离本机全局配置。会话出现工具调用、转派或错误时不采纳结果。
4. 在 `~/.local/state/runslip/antigravity/编号/` 查看请求摘要、`session.json`、`draft.md` 和 `receipt.json`。超时或未确认时先对照原会话，不能重发或换给豆包。两种文字入口按同一项目、版本和事项查重。回复进入 `review`，指定审阅者判断通过后才在计划中标记 `done`。

一次虚构样例实测中，`agy 1.5.32` 返回了两项正确修正，东馆周末到馆合计 80 人次，无法据此推断全市人数或独立访客数。回复含标点、不含空白共 103 个字符，超过 100 字的要求。这里验证了收发和静态核对，篇幅仍需复核。[离线测试](../tests/test_antigravity.py)使用模拟命令行。

### Devin Fable 独立后台审阅

选中 `devin-cli` 时按[后台审阅指南](devin-review.md)先用 `devin-review PLAN TASK --check-root REVIEW_DIR --status` 查原单。有本机接力库时加上全局 `--db RELAY_DB` 和子命令选项 `--relay`。获准后由 `devin-review` 统一办理登记、独立调用、收稿，保留原审阅者的签收权。下方的手工接力是另一种交接方式，同一事项只能选一种。豆包、Antigravity 和 Devin 共用事项编号查重。

### 可选的本机接力单

已有独立且获准的复核目录时，只在目录中放最少的冻结输入。为任务提供 `files`，逐个将 `read` 的相对文件名映射到小写 SHA-256。仅当实时建议为 devin-cli 的 inspect，且无写入、运行和独占资源要求时可以起草。

从在改的项目提取副本时，同步在任务的 `originals` 中绑定原始文件的相对路径和当时的 SHA-256。每次评估与起草均加 `--source-root PROJECT_DIR`。即使复核目录中的副本没变，原文件变化、缺失或无法在限定目录里核对时也会暂停。只有冻结件本身就是验收对象时才省略原件绑定。原始路径和私有理由不进入草稿。发出前和收到回执时仍需重新核对主线。

```sh
python3 runqueue.py --db RELAY_DB assign PLAN --relay --relay-card TASK --check-root REVIEW_DIR
```

命令按指定目录复核摘要，通过标准输出交回未放行的草稿。工作说明与验收项会进入草稿，只填可分享内容。私有理由、其他任务和能力凭据留在计划中。草稿没有自动回传对话，`safe_to_resume` 为 false。协调者用另行配置的本地接力工具核实状态和信任，确认无在途操作、旧执行者已交出本项、目录仍一致并有授权后，才能更新检查点并办理派发。原单存在时查收原回执，不换 ID 重发。只读要求写入任务范围，执行隔离和权限由实际执行端提供。

## English quick reference

For a scoped Fable inspection, follow [the background workflow](devin-review.md#english-quick-reference). Check `devin-review ... --status` first. Use one delivery path per task. A manual relay card for the same work blocks a fresh session.

Run `python3 runqueue.py doctor --local` to check CLI installations without launching a provider. At intake the coordinator scopes independent tasks and records current authorization, availability, evidence and known denials for each worker. Replay [the example](../examples/assignment.json) with the first command above and `--lang en`. The active author keeps the reader. A worker with verified legend experience can check the frozen sample. Reopening the map waits for the reader.

Run `python3 runqueue.py assign PLAN` for a local proposal. Only open work with observable acceptance, disjoint file and resource scopes and completed dependencies can be offered. Each task needs evidence for its action, read access, any required write or run access and all mandatory skills. Prefer the most verified optional skills. A worker can take one task per round. A negative observation overrides positive evidence. Ownership and data sharing remain subject to the actual project rules.

Use `--db RELAY_DB assign PLAN --relay` to reconcile previously generated job IDs. The optional `--relay-card TASK --check-root DIR` emits a disabled inspection draft for a separate local relay. The coordinator still verifies the live session, workspace, permissions, version and original receipts. This command never grants approval, starts an agent or updates a ledger.

Use the [fictional writing plan](../examples/writing.json) with `--snapshot examples/writing-inventory.json --at 2026-12-04T03:00:10Z` for a batch example. The coordinator defines the tasks and any fixed `owner`. Pending offers can be rearranged to keep a qualified tester available while another worker drafts the text.

`doubao-draft --sample` previews fixed fictional material. `doubao-draft PLAN TASK --check-root DIR` requires a current Doubao offer and frozen text. Include the same relay and original-file checks used at intake. Only append `--send DIGEST` after verifying authorization for the specific outgoing task, acceptance conditions and file contents. A live call uses the current Doubao account. Review receipts under `~/.local/state/runslip/doubao`. Check the original session before handling any uncertain dispatch.

On POSIX, verify `agy login --status`, `agy usage --json` and `agy models`. Use `antigravity --sample` for a fictional preview. For an `antigravity-cli` offer, use `antigravity PLAN TASK --check-root DIR` with the same relay and source checks. Only frozen text for inspection, planning or drafting is supported. Optionally pin `--model MODEL` on both calls. Append `--send DIGEST` only after checking the exact contents and authorization to share them with the configured service. RunSlip disables extra AI credits for this session. Separate API or cloud billing may apply. Review the original session and response under `~/.local/state/runslip/antigravity`. Pending reservations block repeat offers across both text adapters.
