# 按任务选择模型和会话

协调者负责核实原意、授权和实测。RunSlip 在每次分工时回答三个问题。哪些工作可独立验收，哪个执行入口和模型版本适合，交接时应使用哪个会话。普通 `assign` 不启用历史评分。新增的 `--adaptive` 输出建议，不启动 AI、不抢占在途工作。

## 在源码根目录试用

两个独立的离线示例均不调用模型。安装后也可在 `share/runslip` 下运行。

```sh
python3 -BS runqueue.py plan-draft '先根据 spec.md 修改 src/reader.py 的阅读器。同时核对 legend.txt 和 source.txt。等阅读器实现完成后，再运行 tests/reopen.py。验收：断网重开仍可读。不要外发。' --split --project atlas --revision r1 --lead example-cli --reviewer reviewer
python3 -BS runqueue.py assign examples/assignment.json --snapshot examples/capabilities.json --at 2026-12-04T03:00:10Z --adaptive examples/adaptive.json --format text --lang zh
```

第一条将阅读器、图例和重开测试分开，测试依赖阅读器。加 `--out NEW.json` 可另存一份没有执行者权限的分工计划。中英规则识别显式动作、文件、顺序、并行、限制和验收语句。复杂转述、否定、指代、隐含依赖和真实成本仍需协调者判断。核清 `waiting` 项和缺失的读写范围后，按[分工指南](assignment.md)补齐凭据。

第二条使用另一份已核准的虚构计划。主线保留，图例建议交给 example-api，测试等待。将[策略副本](../examples/adaptive.json)中 example-api 的版本改成 demo-2，再运行同一命令并指定副本。旧版三次成功不再计入，新版缺少实测，建议改为 fixture-worker。直接查看 JSON 可见各候选的样本量、质量估计、会话原因、容量和被排除的原因。

## 分配何时改变

每次接入、准备换手、发现新版本、权限或任务变化以及回收新结果后，由协调者更新已核实的事实，重新运行分工。预览和支持的原生发送会重读策略并重新匹配。原生发送在预留前再次核对，策略变更需要重审摘要。没有后台轮询。供应商在同名别名下静默换版且未提供新标识时无法自动识别。

1. 先核对现有任务号、依赖、输入指纹、读写冲突、共享资源、负责人、指定审阅者、本机能力、权限和知识范围。主责入口也可作为已核实的候选，独立审阅不能交给主责。明确的拒绝和过期证据优先。同一会话一次只接一个续办任务。
2. 再用[策略文件](../examples/adaptive.json)约束可用模型。顶层 `version` 为 1，`project`、`revision`、`goal` 与计划一致。只比较 `workers` 列出的入口。每个入口给出并行会话上限 `slots`（1 至 16）和 `models`。每个模型要有版本 `version`、本轮依据 `proof`、可执行的任务 ID 列表 `tasks`、支持的 `modes`（至少含 fresh）。模型证据随执行者本轮核验更新，执行者核验最多有效 15 分钟。单独附加模型 `observed_at` 时，该时间也须在最近 15 分钟内。已核实的模型清单不含该模型时排除。
3. `tasks` 按任务 ID 给出分类 `topic` 和可选字段，未列出时以动作分类，默认独立。用同单位的 `benefit` 和 `cost` 表达分工收益和交接开销。收益不足时保留原归属，已有负责人和指定审阅另行遵守。`budget` 表示本次入口费用上限，须有同单位的有效 `cost_minor` 证据。缺失时不能用历史均价代替。
4. 本批新建议最多 `max_parallel` 项（默认 3，上限 32）。同入口已有工作占用名额。按计划顺序安排，在不挤掉早先任务的前提下调整人选，尽量覆盖可独立交付的工作。多个会话需要入口真实支持，文件交接的执行仍由协调者办理。

## 会话与材料分别核实

| 场景 | 建议 | 交接 |
|---|---|---|
| 独立交付或无可接续会话 | fresh | 新会话，完整的获准材料 |
| 同一目标下继续修订，接收方可核实 | continue | 原会话，有精确读回才发增量 |
| 保留原方案并探索替代方案 | fork | 需支持分支且父会话允许继承，给出父标识，完整交接。缺能力则另开 |
| 目标、授权边界、模型版本变化或反复偏离 | restart | 使用干净会话，重发当前范围，保留原单 |

用 `intent` 表达 independent、followup 或 explore。接续或探索时在计划中明确 `owner`。同角色、同主题、同目标版本有唯一可用历史时可自动匹配，也可指定 `session`。选择 `pin` 可明确会话模式，强制接续或分支必须有明确父会话，不能绕过版本和权限检查。`signals` 可传 drift、stalled、noisy、goal_changed、scope_changed。噪声是协调者观察到的信号，程序不会扫描私人对话或以字数推断目标偏移。

只在授权实质未变且已核实的情况下，为知识档案的接收方设置稳定的 `grant` ID，允许范围描述改写。默认比较范围摘要。账号变化、撤掉旧材料或分支已继承的材料时不能沿用。文件交接未指定会话时实际身份未知。原生入口只支持新会话。

按[项目知识交接指南](context-usage.md)建档并冻结输入。下列占位符由协调者替换，真实任务沿用同一工具清单、原件根目录和接力库选项。

```sh
python3 -BS runqueue.py assign PLAN --adaptive POLICY --knowledge DIR --check-root INPUT
python3 -BS runqueue.py context-preview PLAN TASK --adaptive POLICY --knowledge DIR --check-root INPUT --out NEW_PACKET
python3 -BS runqueue.py context-record NEW_PACKET RECEIPT --knowledge DIR
python3 -BS runqueue.py context-status --knowledge DIR --delivery ABSOLUTE_DRAFT --check-root APPROVED_ROOT --goals GOALS
```

- 自动匹配时不手动传 `--worker` 或 `--session`。只有 continue 且有真实读回时加 `--retained FILE`。材料超过预算时先移除可选信息，必需信息仍超限就缩小任务或换入口。仅把获准的正文交给对端。策略、预览、来源和回执保留在私有目录。
- 文件派发由协调者核实对端执行。交付原件在已有 packet、worker、account、session、run 字段外，须带实测的 `"actual":{"model":"fictional-code","version":"demo-1","mode":"fresh","parent":null}`。接续和分支填实际父会话。核对数据来源，不能从建议复制实测。意外沿用旧会话或版本不符时停止登记，先对原单，禁止重复发送。旧记录仅提示 `reconcile`。
- `antigravity` 原生文字任务和 `devin-review` 原生静态审阅支持该策略。使用 `--knowledge` 和原有发送审批，模型名和版本均填写同一具体标识。Devin 原生入口只接受 `claude-fable-5-2-medium` 和全新会话。分工、预览和发送须使用同一份 `--adaptive POLICY`，策略变动后重新预览。豆包和手工接力卡沿用原有流程或获准的文件交接。
- `context-status` 区分实际会话是否出现过、计划模式、材料全量或增量、旧版记录、未核实回执和没有本版交接的任务。可选的独立目标文件沿用[交接检查](handoff.md)格式。仅对活动目标、规则和原始要求做逐字核对。改写可能误报，出现原句也不足以证明功能完成。原审阅者另行签收。

## 反馈怎样进入下一次判断

只从已绑定实际版本、原件仍可核实的采用或争议回执提取结果。同一交接只算最后一次，争议替代先前采用。可在结论回执写入实测的 `"metrics":{"cost":20,"seconds":90,"rework":1,"parallel":false}`。用同一成本单位和一致的返工口径，缺测留空。使用本地材料的采纳率衡量本次交接表现，不能据此推断用户收益。

可选的 `history` 仅导入经核实且评价标准可比的记录，字段见示例，另可附 `mode` 和上述四个指标。时间为 UTC，run 唯一。导入依据由协调者核实，程序不会访问依据链接。演练和公开回放应独立运行，不混进项目成绩。

- 按入口、模型、版本和动作分组。默认最近 90 天，可设 `window_days` 为 1 至 3650 天。少于 3 条显示未知。同主题至少 3 条时，把主题成功率和同动作总体成功率加权，后者权重相当于 20 条样本。排序优先可比较的实测。没有同版实测时依靠当前准入证据和优先能力。
- `tolerance_pp` 默认为 0。提高后，允许在与领先者相差指定百分点的候选中优先选历史成本低的模型，要求范围内每位都有完整成本记录。其余依次参考效果、优先能力、返工、成本和耗时。阈值是决策规则，无法保证实际质量差距。
- 同版、同动作和主题下，接续与干净会话各至少 3 条，接续成功率低至少 20 个百分点时建议重启。同一入口、模型和版本的并行与串行结果各至少 3 条，并行低至少 20 个百分点时限制为一个会话。规则每次重算，升级后重新积累证据。这些阈值是可检验的初值，样本很少时应查失败原件。

## English quick reference

Run the two offline examples above from the source root or installed bundle. The split plan is inert. Review dependencies, file scopes, permissions and acceptance before matching. Recheck current model versions and receipts at each change. Adaptive assignment is opt-in. Model updates do not inherit earlier scores. Only verified readback enables a smaller packet. File-based suggestions require an operator to carry out and verify the actual session action. No background watcher or automatic external dispatch is installed.

## 用同一批任务比较备选和固定方案

在策略的某项任务中可选填 `"control": {"worker":"fixture-worker","model":"fictional-code","version":"demo-1"}`。指定基准当前不合格时等待，不降级使用未批准的人选。先按权限、版本、容量和成本上限筛选。仅对有真实依据的同动作、同主题、同会话模式和同一案例比较。每方每案只取唯一记录，重复不明确的案例排除。公开回放、演练与真实项目分开运行。

新预览按项目、版本、任务内容、输入、背景和验收项在本地生成 case。获准使用独立对照时，可在 adopted 或 disputed 回执提供已核实的共同 case 标识。只有既有对照才能引用，禁止仅凭标题、时间或同属一个项目凑对。文件交接可在交付原件提供实测 actual，包含 model、version、mode、parent，以及 measurements 中的 seconds、cost、rework。耗时取实际运行秒数，费用在同一项目用同一最小货币单位，返工取观察到的次数。缺测省略。未采用自适应策略时，仅支持有可核对实际版本的全新会话，按原动作作为主题。核实原生会话时使用初始化确认的版本化模型标识，不推断内部构建版本。未核实实际版本不能依据请求值补录。

当前准入要求至少三组配对，质量在原容差内，耗时和成本齐全且都未增加，已测返工未增加，质量、费用、耗时至少一项改善。配对不足或存在退步就保留固定方案。此规则用于保守选择，不能由三组样本推断统计显著性。查看分工 JSON 的 comparisons。差值为备选减固定，质量单位为基点，时间与成本为配对合计。只在原有选模授权内给建议。

源码可用 `python3 -BS evaluation/paired_replay.py --cache DIR` 对已核实的公开缓存离线复算。156 个留出任务中固定方案解出 119 题，动态方案解出 120 题。来源没有耗时，故没有自动切换。仅用于历史回放，不代表本机实测节省。
