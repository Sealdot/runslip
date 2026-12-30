# v0.5 · 减少重复执行与回读

## 先查变化

在已有账本上运行 `runslip --db LEDGER handoff --since start`。保留 JSON 中的 cursor，后续用 `--since CURSOR` 和相同参数查询。内容相同只返回 `{"unchanged":true}`，保留旧游标。目标、状态、核准范围内的证据核对结果或所选视图发生变化时重新给出报告。需要核对文件时仍须提供 `--check-root DIR`。游标丢失从 start 重建。游标不授权、不签收、不影响队列。

调度程序先检查返回值，未变就等待，不把相同报告反复提交模型。需要核实结论时读原文。交接正文沿用[同会话读回约束](context-usage.md)，不能从一份预览推断另一个会话已经收到。仅判断版本和大小用 `context-preview --brief`。

## 分工和重试

可在普通 assign 任务上同时提供非负整数 benefit 和 cost，例如可节约 3 分钟、准备交接要 5 分钟。收益不高于开销就交原负责人保留。保留已有归属、必需独立审阅与授权检查。无估计时沿用原匹配。

Codex 清单的 run-plan 会检查连续两次尝试。候选指纹和退回意见均相同，或连续中断理由一致，下一次返回 stalled。核实工作区、原件和外部动作后，在原命令上加 `--change-strategy pilot-atlas-2 "改测目标设备上的离线重开"`，绑定返回的运行号。文字会随新请求发送，仅提供获准内容。中断仍需 --retry-blocked。新策略不增加尝试次数或预算。不同措辞、不同故障可能无法匹配，max_attempts 仍生效。

## 实测 Token

在新清单的项目中设置可选的 `"token_budget": 20000`。0 禁止首次启动。每次新开工前核对同一项目已完成的 Codex 原生回执和用量。总量达到阈值返回 token_limit，计量缺失或核验失败返回 usage_unknown，均不再启动。此阈值只限制下一次尝试，单次运行仍可能超出。已注册清单不可就地改写。受管离线夹具使用原策略，不接受此配置。

```sh
runslip --db LEDGER usage --project atlas
runslip usage --log coordination=coordinator.jsonl --log review=reviewer.jsonl
```

账本只覆盖 Codex 执行，首次及后续尝试分列。日志方式按显式指定的整会话归类，可选 execution、retry、coordination、review。不要给混合用途的会话强行归因，也不要将同一次执行的日志和账本相加。保留原始日志在本机，输出只含计数。缓存已包含在输入里，合计为输入加输出。缺值为 null。查看实际花费仍需服务商账单。

用同范围、同验收结果对照。另用[用户负担记录](outcomes.md)统计催办、重讲、传话、重复确认以及含维护和误报处理的人工时间。终端分词、命令数和程序运行秒数仅衡量流程开销。

# v0.6 · 从一条需求到一次交回

## 选择流程

`runslip plan-draft "查看 README.md" --auto` 只给建议，不开模型、不建账、不写文件。行动明确的单项查阅或起草优先交原负责人直接完成（direct）。需持续跟进或范围待核实的事项列出轻量任务（track）。需要换手或多人协作时给出任务关系（collaborate）。明确涉及上线、签收、指定审阅者等情况建议保留严格流程（strict）。按原文和关键词匹配，可能误判。已有权限、审阅和在途工作永远优先。要建立正式任务时仍核实原路径和执行者再用 --split。简单事项可跳过这个命令。

## 只读概览和交接

```sh
runslip --db LEDGER overview --format text --lang zh
runslip --db LEDGER overview --context CURRENT.json --check-root DIR --project atlas --focus
runslip overview --knowledge DIR --focus
runslip overview --registry weekly.json --format text --lang zh --save first.json
runslip overview --registry weekly.json --format text --lang zh --since first.json --quiet
```

- 队列视图复用原目标、原分工、当前候选和已有决策，按原目标合并相同问题。决策依赖已核准的 --context。接力库必须指定 --relay 和目标单号。--focus 给出本机交接详情，保留证据引用。只把核准部分交给接收方。正式发出仍用原版 context-preview 并检查权限。历史目标未补充时不要推断用户未提要求。
- 知识库视图读取一个 --knowledge 或复用周报已有的 --registry。最小登记文件示例为 `{"version":1,"projects":{"atlas":"/private/atlas"}}`。仅读取明确登记的知识库。使用 --project 限定范围。旧版交接按包计，缺可核冻结件按各阶段证据计，老记录未存冻结件也会列出。本版无回执任务可能尚未开工。待核项不代表需要重派。没有签收和用户效果依据时保持未知。异常升级到原 context-status 查看详细证据。
- --save 只向新文件写入项目名、范围和摘要。由调用方保留最后一次已处理的索引。下次同范围查询使用 --since，换范围或损坏时重读全量。变化时可同时 --save 一个新索引，处理后再切换。--quiet 在未变化时没有标准输出，只有退出成功才可当作无变化。应在程序中判断后再决定是否唤起模型。不会自行启动常驻监控。已知未解决的问题仍保留在上次报告，复查全部问题时去掉 --since。

## 本机审阅回收

仅当操作者确认目录里只有可信审阅渠道写入时使用。未使用该选项时保留原手工回传。仅支持 POSIX 普通 run-plan。使用与所有执行工作区分开的现有私有目录（当前用户、0700）。执行者不应有写入权限，特别注意同一系统账号下的进程不天然隔离。无可信渠道时继续手工核对来源。

```sh
runslip --db LEDGER run-plan PLAN --review-inbox TRUSTED_DIR --watch-seconds 120
```

待审时返回 expected_receipt 和原审阅包路径。指定审阅者核实原件后，通过可信渠道把填写完成的原包或仅包含 packet_id、reviewer、source、receipt、decision 的 JSON 放在 expected_receipt。文件名是包标识去掉 sha256: 前缀再加 .json。先写临时文件再原子改名，当前用户所有，0600，普通文件，无链接，最大 4 MiB。回收时校验当前包和原审批规则，登记一次并保留原件。返回 review_recorded 后停下。需要在观察期内等待文件并在回收后按原清单继续时才加 --follow-reviews，这可能启动下一次使用额度的任务。观察期限限制等待，不会终止已经启动的执行者。未识别的旧文件不导入，当前件损坏时返回错误，先核对原件。目录的可信度由操作者核实，不提供远程身份认证。

## 衡量实际收益

```sh
runslip usage --baseline-log coordination=old.jsonl --log coordination=new.jsonl --scope atlas-r2
```

仅比较同目标、同验收要求、计量范围完整且相互独立的会话。模型调用、失败、重试和合稿都要包括。相同会话不能同时作两侧。scope 为操作者声明的对照依据，程序不能确认任务等价。角色变化时先复核可比性。delta 是新版减原版，负数表示减少。日志文件必须明确指定，不自动遍历对话。真实费用、人工时间和终端输出各自核算。

符合条件时在原 value-report 决策的 result.metrics 中记录 after 的 cached_input_tokens、uncached_input_tokens、output_tokens 以及 before 的同名三项加 baseline_ 前缀。没有完整原始计量就省略。仅事前登记、复核材料齐全且安全检查通过的真实决策参与 Token 配对，跨工具需核实接手。按原记录同时核对 baseline_seconds、coordination_seconds 及协调次数，不把程序耗时当成人工用时。相同工作只能归入一个独立决定。历史回放和演练单列。
