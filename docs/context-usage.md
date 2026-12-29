# 项目知识交接使用指南

适用于分工计划和 Codex 清单。协调者整理证据与授权，程序组装材料、计算差异和复查版本。用户无需逐项填写。所有示例均为虚构数据。

需要根据实际模型版本决定会话时，按[自适应分工](adaptive.md)同时给分工和预览传 `--adaptive POLICY`。预览没有会话标识的文件交接标为 `session_unknown`，收到实际回执后再核对。已用过的会话须事先绑定，意外复用先对原单，禁止重发。

## 先试一次换人

在源码根目录或安装后的 `share/runslip` 目录运行。省略最后的目录时在临时目录演练，退出后清理。

```sh
python3 -BS examples/context_demo.py .runqueue/atlas-trial
```

看同一份 Atlas 任务在两份工具清单中的不同人选。首次给出完整说明。下次只补发回执和更新的硬约束。没有读回凭据时恢复完整说明。程序只用本地清单和虚构回执，不调用任何模型。保留的 `draft.json`、`knowledge/sources/export.json`、`packet.json` 可对照阅读。演练中的模拟读回不能充当真实凭据。

## 每台机器独立选人

```sh
python3 runqueue.py doctor --local --local-tools tools.json
python3 runqueue.py assign plan.json --local-tools tools.json --knowledge "$K" --check-root "$INPUT" --format text --lang zh
```

- 可选的 `tools.json` 如 `{"my-writer":"writer-cli","local-checker":"review-cli"}`。只查额外命令是否在 PATH，不调用它们，不允许覆盖内置入口。内置工具无需配置。各机器可使用自己的清单。
- `workers`、`lead` 和 `reviewer` 按[分工说明](assignment.md)配置。工具名不赋予任何能力。先核实本轮可用性、角色、授权、同环境实测、归属和依赖。再排除拿不到必需资料的候选，最后做整批匹配。优先能力只影响合格人选的排序。没有合适人选时保留原分工或等待。
- 已安装的任意 AI 可用文件方式交接。自定义命令不会被 RunSlip 自动执行。适配器只决定收发协议。指定 `transport: "file"` 也可以让已有原生入口的 AI 做经授权的文件任务。该授权不能用于原生派发。
- 使用既有接力库时，分工、自动选择预览和文字派单均带同一个 `--db RELAY_DB` 与 `--relay`。有原件绑定时同时提供 `--source-root PROJECT`。离线回放用 `--snapshot` 和 `--at`，不要混入真实清单。

## 首单与刷新

以下命令用项目专属的本机私有目录 `K`。资料存放在 `$K/sources`，交给执行者的冻结输入放在单独的 `INPUT` 目录。保持这些目录与项目可写工作区隔离。分工计划和 Codex 清单的 `version: 2` 要求显式提供知识目录，防止漏带。v1 可选带该参数，原有命令不变。不要把分工计划里的工具观察时间当成永久可用的授权。

```sh
umask 077
K=.runqueue/atlas
mkdir -p "$K/sources"
python3 runqueue.py context-init plan.json --knowledge "$K" --out "$K/start.json"
python3 runqueue.py context-save plan.json "$K/approved.json" --knowledge "$K"
python3 runqueue.py context-preview plan.json legend --knowledge "$K" --check-root "$INPUT" --out "$K/preview.json"
```

1. 首次建档时自动带入计划目标、事项和每项前置关系。确为新项目时加 `--new-project`，已有项目默认历史覆盖未知。可用 `--handoff FILE` 从已核实的本机交接副本提取当前目标、成功标准、暂缓范围、变化和缺口。只匹配本项目，不读取任意聊天。协调者在副本里提炼可分享的知识，另存为 `approved.json`。
2. 保存会核对计划摘要、上一版摘要和来源，向 `knowledge.sqlite3` 追加版本。并发修订只接收先保存的一份。再次 `context-init` 可起草新版本。计划变更需要重新核准各目的地，目标版变化要重新判断历史。每次另存新文件，不要直接改库。来源文件建议也按版保留。
3. 预览默认按当前机器实时匹配。显式 `--worker ID` 可离线检查指定去向，此时不判定账号登录、工具可用或是否已有在途任务。JSON 仅供本地复核，含摘要和未发送条目 ID。自动匹配文件任务时可加 `--body-out NEW.txt` 单独导出正文。预览与导出都不派发、不登记接收、不改变签收。

### 只看预算和版本

在已有预览命令后加 `--brief`。命令仍执行完整的权限、版本和预算检查，终端只打印包标识、正文摘要、接收工具、传递方式、模式、原因、条目数量和尺寸。预算按字节计算，含相应通道的封装或附件。正文字符数不可直接当作 Token。

```sh
python3 runqueue.py context-preview plan.json legend --knowledge "$K" --check-root "$INPUT" --brief --out "$K/next.json"
```

`--out` 仍将**完整私有预览**写到新文件，供原流程核对和 `context-record` 使用。省略时只看简报。简报无法登记回执。原有的 `--body-out` 限制继续生效。预览不会派发。核准时读完整原件，特别留意遗漏、替换和撤销项。简报只缩小本地展示，发送正文、摘要绑定和所需授权不变。

配套技能可按需单独使用。[交接预检](../skills/runslip-handoff-check/SKILL.md)用于核对预览。[重复任务核对](../skills/repeat-run-check/SKILL.md)用于重试前检查执行者与原回执。[对话增量回读](../skills/thread-read-delta/SKILL.md)用于反复查看同一对话。各技能由协调者在有权限的工具中使用，安装命令不会启动后台读取或改动其他 AI 的配置。

### 档案字段

`items` 以稳定 ID 为键。每项含 `kind`、`body`、`source` 和 `state`。目标 `goal` 与生效规则 `rule` 自动必选。背景 `background`、决定 `decision` 和状态 `status` 按任务挑选。撤销用 `withdrawn`，新条目可用 `supersedes` 指向它。存在分歧的项标 `conflict`，必选时暂停。可用 `file` 指向 sources 中的 UTF-8 原文，此时保存时定位原句，使用时复查 SHA-256。无文件的摘要由协调者对照原件负责。避免在可见 ID、正文、回执编号和限制说明里写入私有信息。

下例为一项任务在 `tasks` 下的记录。允许范围只针对本项目、本目标版、本计划和这项任务。账号用本地不透明标识，`scope` 写实际授权依据。账号观察值可用时核对匹配。真实 CLI 登录身份和数据去向仍需协调者派前核实。

```json
{
  "needs": ["decision"],
  "optional": [],
  "dependencies": {"export": "export-result"},
  "destinations": {
    "local-checker": {
      "transport": "file", "account": "team-a", "scope": "fictional exercise only",
      "allow": ["goal", "tablet", "decision", "export-result"],
      "budget": 4096, "reserve": 512
    }
  }
}
```

- `dependencies` 中每条前置关系初始为 null，待分类。只依赖顺序用 `"order"`，依赖成果写对应的条目 ID。程序沿成果关系追溯，不扩展纯顺序依赖。只有状态为 done 才能使用，仍需核实来源和未验证项。
- 上例 `export-result` 可写成 `{"kind":"result","state":"active","source":"原单 E17","task":"export","file":"export.json","body":"M17 已成功导出。"}`。原始回执由协调者复核后归一为以下记录。程序校验一致性，真实性由原回执和原审阅流程保证。

```json
{
  "project":"atlas","revision":"export-r3","task":"export","receipt":"E17",
  "candidate":"M17","summary":"M17 已成功导出。","limitations":"尚未验证断网重开。"
}
```

- 要求签收时在条目加 `"signed":true`，回执另含 `"review":{"reviewer":"atlas-reviewer","decision":"accepted","candidate":"M17","reference":"review-7"}`。要求使用原件时在条目加 `"original":"map.txt"`，回执另含 `artifact_sha256`，并把同一文件列入下游的 `read`、`files`。只支持明确声明的同项目成果。
- 预算和回复预留以字节计。计算实际文字正文，Antigravity 计入消息封装，Devin 计入任务说明、验收项和冻结材料。超出时从后往前移除可选项。不会截断必需项。预算未包含服务商内部提示词或模型自行阅读的工作区内容。

## 各入口

| 入口 | 如何使用 |
|---|---|
| 文件交接 | 先核对实际接收方和权限。只传 `--body-out` 的正文，回收时核实原会话。 |
| 豆包与 Antigravity | 在原预览、`--send DIGEST` 命令上同时带 `--knowledge DIR` 及相同的本机清单参数。仍需当前匹配成功，授权绑定到请求和档案版本。发送前复核，回稿后源文件变更则进入 attention。内置样例不可混用。 |
| Devin | [`devin-review`](devin-review.md) 预览和发送均带 `--knowledge DIR`。按 `devin-cli` 的原生授权组装本轮说明，复查冻结文件、字节预算和档案版本。若已走 `assign --relay --relay-card TASK --check-root DIR --knowledge DIR` 手工交接，沿用原单，勿另发。 |
| Codex CLI | 对原 `run-plan` 清单建档。任务 ID 为 `main`，目的地为 `codex-cli`。在 `run-plan` 加 `--knowledge DIR`，每轮启动新会话，实际请求还包含该轮退回意见或中断原因。回收和签收时再查同版。多项目时建档和预览加 `--project ID` 并用 `DIR/ID`，运行传父目录 DIR。受管离线路由和独立 `dispatch` 继续用原机制。 |

## 接收、采用与增量

```sh
python3 runqueue.py context-record "$K/preview.json" "$K/received.json" --knowledge "$K"
python3 runqueue.py context-status --knowledge "$K"
```

`received.json` 包含 `packet`、`worker`、`account`、`session`、`run`、`stage`、`evidence`、`sha256`。证据指向 sources 中的原件。按实际证据依次登记 delivered、understood、adopted。发现错误可登记 disputed。重复登记相同记录不重复计数。

- delivered 用文字适配器的原回执（run 取 job），或由本机协调者从接收渠道核实并整理包含前五项的 JSON。后续阶段还需提供 `checked_by`、`assessment`、`quote`。程序会定位原句，协调者判断是否真正理解或采用。缺证据保持未知。签收和用户收益独立统计。
- 仅文件会话可在首次和后续预览中使用同一个 `--session ID`。后续加 `--retained FILE`，提供接收端实际读回的 `{"packet":"上次摘要","session":"实际会话","run":"原运行号","items":{}}`。items 填接收端保留的全部条目原值。禁止用发送方的预览伪造读回。前一轮至少有经复核的 understood，且身份、范围与读回均匹配时才省略已有条目。否则重发必要背景，授权缩小时改用干净会话。
- 这是本机信任模式，不是远程身份认证。四个原生入口默认每单完整交接。原生接口支持的会话连续性尚未验证。工具不能代替协调者判断知识是否完整或主动获取额外权限。
