# 四个命令改版前后

两个版本读取同一批输入。四次调用的默认 JSON 标准输出逐字节相同。下列节选直接取自完整实录。
[JSON](cli-captures.json)

## `doctor`

479030d · JSON

```json
{
  "inventory": {
    "schema": "runslip.inventory.v1",
    "snapshot_id": "example-e32b47ef26039ea3",
    "endpoints": [
      {
        "schema": "runslip.capability.v1",
        "endpoint_id": "fixture-worker",
```

本候选 · 人读输出

```text
工具清单 · example-e32b47ef26039ea3
包含虚构的能力观察
fixture-worker  [fixture]
  账户范围  acct-fixture
  已安装  是 [已核验 · fixture]
  登录  是 [已核验 · fixture]
  计费方式  local [已核验 · fixture]
  剩余额度  75 percent / 18000s [已核验 · fixture]
  模型／原生推理档位  fictional-code (low, medium) [已核验 · fixture]
```

## `route-preview`

479030d · JSON

```json
{
  "queue_id": "example-queue",
  "project_id": "atlas",
  "plan_id": "compare-fictional-endpoints",
  "revision": 1,
  "manifest_digest": "0000000000000000000000000000000000000000000000000000000000000000",
  "boundary": {
    "workspace": "atlas",
```

本候选 · 人读输出

```text
路由预览 · atlas · 可选路
离线回放，使用虚构的能力数据
inspect  已选择  fixture-implementer (implementer)
  依赖  无
  执行端 · 账户 · 模型／推理档  fixture-worker [fixture] · acct-fixture · fictional-code / medium
  理由  通过访问核验, 原生档位可用
  优先于备用端的理由  端点优先级
  备用执行端  example-cli [provider] · subscription-scope · fictional-code / medium
  排除原因  example-api (数据目的地超出范围, 计费方式或成本未经批准)
review  人工交接  gpt-fixture-review (independent_reviewer)
  依赖  inspect
  执行端 · 账户 · 模型／推理档  manual-packet [manual] · review-scope · — / —
  理由  人工传递审阅包
  备用执行端  无
  排除原因  无
  预算（最小货币单位）  0 / 0 USD · local, subscription
  申请资源  fixture-device
  审批  仅预览
  计划摘要  1dc78acab4782b84330c5a2ca54b9eca79ebb747543464d2406ca969f6387211
```

## `status`

479030d · JSON

```json
{
  "head": "birch",
  "phase": "working",
  "owner": "codex",
  "resources": {},
  "queued": [],
  "accepted": [
    "atlas"
```

本候选 · 人读输出

```text
当前队首  birch
  阶段／责任人  执行中 / codex
  排队中  无
  已签收  atlas
  资源占用  无
```

## `route-status`

479030d · JSON

```json
{
  "queue_id": "4f662602c1bc4a298f19db59caf62a40",
  "head": "atlas",
  "project": {
    "phase": "queued",
    "goal": "Inspect the frozen fictional candidate.",
    "reviewer": "gpt-fixture-review",
    "run": null,
```

本候选 · 人读输出

```text
atlas  排队  · 队首 atlas
  审阅者  gpt-fixture-review
  审批  生效 · r1 · fictional-operator · fixture-comparison
  到期／摘要  2026-12-04T10:07:41Z / f82b05eded49c9f025db9eb6ad668b75404ec5068fab59d54d3be83a56f09fa1
  资源占用  无
  追加尝试  0
```

doctor 读取新建练习目录里的快照，route-status 查询同一虚构账本的批准记录。status 使用仓库内双项目事件，route-preview 使用 route-choices.json 及固定重放时钟。

用审阅基线的源码副本复现。

```sh
python3 -S evaluation/compare_cli.py --reference /path/to/479030d
```
