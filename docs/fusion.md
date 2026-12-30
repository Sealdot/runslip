# 同题多解，择优融合 / Comparing independent variants

当同一个问题有多种合理答案，且另一版可能改变具体产品取舍时，协调者可以提议用 `fusion`。例如，离线地图的两份文案，一份说清了地点和动作，另一份说清了断网时能否使用。合稿保留两者。只需修复确定缺陷、已有在途工作或新增成本超过预期价值时，沿用原分工。

## 自动判断

新任务默认由协调者做初判。用户直接描述目标即可。已接入项目和新项目使用同一套规则，无需为项目单独开关。下面的命令只给建议。

```sh
python3 runqueue.py plan-draft "帮我开发这个产品的首页" --auto
python3 runqueue.py plan-draft "对比两种数据库架构的取舍" --auto
python3 runqueue.py plan-draft "按现有设计稿实现首页" --auto
```

| 建议 | 常见场景 | 协调者怎么做 |
|---|---|---|
| variants | 首页、游戏原型、核心交互、品牌视觉和营销文案 | 用相同约束独立出稿，按功能选择并复验 |
| design_only | 完整产品首版、技术路线选择、重构和高成本集成 | 先比较设计或技术方案，选定后只实现一次 |
| single | 日常功能、修复、按定稿实现、测试和数据核对 | 沿用常规分工，保留原审阅要求 |

`fusion_advice` 按任务编号列出策略、原因和主题。有开放任务适合多解时，`suggested_workflow` 为 `fusion`。严格检查、用户明确限制和已有授权保持有效。真正分工时，`assign` 只显示未开工且没有阻塞的多解建议。已指定执行者、已有回执、前置未完成、成本不低于收益或已拆成融合任务时不重复建议。建议本身不增加人选、任务、额度或外发权限。

在接入项目时，由协调者把 `plan-draft "本轮需求" --auto` 加入日常开工步骤。已有项目知识时携带 `--project ID --knowledge DIR` 和已知的 `--revision REV`。不要用旧计划代替本轮输入。正式分工使用相同档案并遵守原有审批。仅在任务进入这些入口时执行，不监听其他应用或对话。规则按中英文措辞判断，隐含上下文、混合意图和复杂否定需要结合原文复核。

### 哪些历史记录会影响建议

协调者将本项目的快照按 `fusion/case-*.json` 保存在知识目录下，凭据相对于该子目录。只在有相关任务和本项目档案时核对。排除虚构、事后复盘、不同项目、当前已知版本及失效原件。相同版本重复快照仅计一次，结论冲突的版本不计。历史按任务主题归类，两名以上执行者的设计被合稿实际采用才算互补。

同类交互曾有互补贡献时，含义较宽的体验优化也会被提议多解。至少两个同类版本都没有互补采用时，先缩到设计比较。这是可调整的初始判断，样本少时保留常规规则。没有已登记的收益与开销时，程序不会估算费用。请在分工前核对新增调用、合稿和复验的实际代价。历史不会替用户授权或变更模型评分。

## 先分工

以下示例使用虚构的 Atlas 文案，只在本机生成新文件。请在源码根目录执行，使用新的输出文件名。

```sh
mkdir -p .runqueue/atlas
python3 runqueue.py fusion examples/fusion/brief.json --plan --check-root examples/fusion --out .runqueue/atlas/plan.json
python3 runqueue.py assign .runqueue/atlas/plan.json --source-root examples/fusion --format text --lang zh
```

1. 从[题目](../examples/fusion/brief.json)起草。写明原目标、同一份输入、可观察的验收条件、负责人、原审阅者和至少两个方案编号。动作选 `draft` 或 `implement`。先约定比较方式、停止条件和投入上限。记录命令返回的 `basis`，它绑定题目和输入指纹。
2. 草稿可交给 `assign`，初始无授权。候选只读同一组输入，按列出顺序分别写 `variants/1`、`variants/2` 等独立目录。协调者等候各方案交回，再比较和整合，输出到 `variants/merged`。保留原审阅者。每轮使用独立工作目录，禁止覆盖已有产物。
3. 按[分工指南](assignment.md)核对实际模型与会话、预算、可见材料、读写范围和归属。已指定人选填 `owner`。有接力库时带原库与 `--relay`。已有知识绑定的项目按[知识交接](context-usage.md)核准新计划。分工草稿不授予权限或隔离进程，实际执行时分开工作区和会话。独立作答前不提供他人结果。
4. 用同一测试或用户任务逐版核对。先检查必需条件，再看差异。保留原稿，单列协调者补做的工作。若缺一版，先查原单和权限。无需追求全员采用，允许保留底版。合稿后复跑受影响的路径。

## 保留依据并核对

```sh
python3 runqueue.py fusion examples/fusion/brief.json --record examples/fusion/choices.json --check-root examples/fusion --out .runqueue/atlas/case.json
python3 runqueue.py fusion .runqueue/atlas/case.json --check-root examples/fusion --format text --lang zh
```

[取舍记录](../examples/fusion/choices.json)按以下口径填写。由协调者从已有原件整理，用户无需填表。

| 字段 | 记录内容 |
|---|---|
| kind | 事前登记的真实任务用 live，并附原始 basis。事后还原用 retrospective，虚构示例用 demo。后两类省略 basis。 |
| variants | 与题目中的方案逐一对应。worker、唯一 run、原始 artifact 和 notes 必填。可加实际 model。把设计贡献、权限限制和执行补救分开写。 |
| comparison | method 写同题核对方法，evidence 指向依据，limits 交代提示、预算、设备或执行条件的差异。 |
| choices | 每个功能只记一次。sources 可含多个来源，decision 可为 use、skip 或 defer。why 解释依据，evidence 引用实物或相关检查。 |
| result | base 指向底版，artifact 是独立保存的最终文件，check 是复验记录，next 是下一项用户观察。可在顶层 support 中补充文件列表。 |
| metrics | 各方案和融合阶段可分别附 elapsed_ms、cost_minor、rework 的非负整数实测，至少一项，附 evidence。费用需给顶层 currency。缺测省略，只有实测为零才填零。 |

所有材料路径相对于显式指定的 `--check-root`，使用普通文件，单个不超过 128 MiB。先把原件留在本机私有目录，快照只保存记录和 SHA-256。文件不在、被替换或指纹不符时停止核对，先找原件。不要用新指纹替旧版本背书。摘要用于检测变化，无法验证身份、实验独立性、理由是否成立或功能效果。交付、原审阅者签收和用户收益分别核实。

同一根目录下可以一次传多个快照，按来源分类汇总采用的功能。每项目每版本只选一个快照。合作者共享一项贡献时只计一次。不得将此计数直接换算成模型排名或节省金额。

## 补记用户观察

在原始快照的 `files` 中找到底版与成品的指纹。下面的示意值须替换为原件的 SHA-256 和真实观察。

```json
{
  "version": 1,
  "base_sha256": "<base digest>",
  "result_sha256": "<integrated digest>",
  "before": {"observation": "首次使用时询问能否离线打开", "evidence": "before.txt"},
  "after": {"observation": "首次使用时直接找到离线提示", "evidence": "after.txt"}
}
```

`runslip fusion case.json --feedback observation.json --check-root DIR --out followup.json` 核对原件后另存。样本、设备、先后顺序与失败都写入依据，避免把练习效应归给设计。反馈内容由人判断。后续看同一案例时选用补记版，保留原快照。

## English quick reference

Use `plan-draft "Design the home page" --auto` for task-level advice. Ordinary requests can trigger variants, design comparison with a single implementation, or the existing workflow. Run the two command pairs above with `--lang en` for English reports. Start with a common brief. Give each author a separate workspace and the same acceptance checks. Review the generated assignment and authorize actual recipients through the existing workflow. Keep the original basis for a live case. Label reconstructed cases retrospective and examples demo. Record the base, feature sources, rejected alternatives, integration checks and observed costs. Use a private evidence directory and a fresh output path. Reopen a snapshot to verify its files or add paired observations with `--feedback`. Feature choices do not grant approval, establish user benefit or update routing scores.
