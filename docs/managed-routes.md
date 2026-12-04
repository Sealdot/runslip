# 离线分工预览和人工批准

v0.2.0 的受管入口用于在本机验证分工和批准规则。它可以让虚构执行端检查声明的文件，并通过既有 SQLite 和 `runslip-review-v1` 完成冻结送审。真人或 GPT 审阅材料由操作者按授权传递。已有 v1 队列继续使用原命令。对实际 Codex CLI 的 v1 派单会消耗该入口的权益，`--watch-seconds 0` 也会尝试派单。

## 先看能力与分工

从解压的源码目录运行。安装后可将 `python3 runqueue.py` 换为 `runslip`。

```sh
python3 runqueue.py doctor
python3 runqueue.py doctor --snapshot examples/capabilities.json
python3 runqueue.py route-preview examples/route-plan.json --snapshot examples/capabilities.json --at 2026-12-04T03:00:10Z
```

`doctor` 在 PATH 中查找允许名单内的程序，输出安装事实、系统架构及采集时间。账号、版本或权限缺乏证据时保持 unknown。读取文件只接收版本化的脱敏字段，每项事实有状态和来源，可附时间及备选观察。`effective` 给出当前生效值、来源及冲突标记。目录和人工声明不能证明自动执行资格。按该证据的原生单位记录额度及重置时间。账户／模型通常按 15 分钟、额度按 60 秒、安装信息按 24 小时复核，并受快照自身有效期限制。真实套餐和模型须单独授权核实。

`route-preview` 先核对端点、账户、读写、外传、已知成本、模型和原生推理档、角色与所有权。合格候选按获准的档位偏好、端点优先级、增量费用、预计等待及稳定 ID 排序。硬性推理档需要账户证据，软性降档须列在该步批准的备选中。输出含每步人员、依赖、所选和被排除端点、选择理由、计划摘要及完整预算与边界。文件包人工步骤可没有模型观察值。旧运行、费用或资源归属不明确时保留 HOLD。

两个入口均可在没有账本的目录运行。`--at` 只用于重放预览，批准、派单和签收使用当前 UTC 时间。上述固定快照来自虚构端点。

## 练习一次受管派单

下例需要一个尚不存在的目录。`route-example` 显式创建新的虚构工作区、快照、v1 清单和已启用受管策略的账本。两个项目按 Atlas、Birch 顺序等待，初始均无批准。创建示例与后续批准、执行、导入回执都是显式写操作。

```sh
trial="$PWD/runslip-practice"
python3 runqueue.py route-example "$trial"
python3 runqueue.py route-preview "$trial/atlas-route.json" --snapshot "$trial/capabilities.json"
```

查看预览的 `plan_digest`、两步的 owner、工作区、候选文件、设备范围、外传和费用。下列 `DIGEST` 填刚核对的摘要，`EXPIRY` 填负责人同意的未来 UTC 时间，例如 `YYYY-MM-DDTHH:MM:SSZ`。命令中的 `fixture-operator` 与 `fixture-console` 仅用于此虚构练习。

```sh
python3 runqueue.py --db "$trial/queue.sqlite3" route-approve "$trial/manifest.json" "$trial/atlas-route.json" --snapshot "$trial/capabilities.json" --digest DIGEST --by fixture-operator --source fixture-console --expires EXPIRY
python3 runqueue.py --db "$trial/queue.sqlite3" run-plan "$trial/manifest.json" --route "$trial/atlas-route.json" --snapshot "$trial/capabilities.json"
python3 runqueue.py --db "$trial/queue.sqlite3" route-status atlas
python3 runqueue.py --db "$trial/queue.sqlite3" review-export atlas --out "$trial/atlas-review.json"
```

每次执行重查当前队首、v1 清单摘要、批准 revision、快照、有效时间、实际工作区和文件集合。`route-enroll MANIFEST` 可显式登记已核清归属的 v1 清单。登记前备份账本及同级证据目录。有活动运行、待审提交、未归还资源或缺失终态时，应先在原流程对账。

受管执行暂开放只读 `fixture-worker` 和 `manual-packet`。示例中的 `fixture-device` 是本队列的虚构占用。实际设备和供应商调用都在此适配器能力范围之外。计划预览可以描述其他端点，正式支持范围以实际适配器为准。

## 签收与重试

执行端在原账本持久预约，再向本地模拟接收端提交同一个请求。该接收端独立保存受理回执，用于覆盖“已受理、协调方尚未落账”的中断。相同请求只受理一次，未知归属保留原执行编号和占用。CLI 返回外部号、冻结候选和审阅包。操作者核查实际会话、候选清单及证据摘要。受管项目的 `response.source` 采用 `指定审阅者标识#消息引用`。该字段依赖操作者核实来源。请按原包填写 `packet_id`、`reviewer`、`source`、`receipt`、`decision`。

```sh
python3 runqueue.py --db "$trial/queue.sqlite3" review-import "$trial/atlas-review.json"
python3 runqueue.py --db "$trial/queue.sqlite3" status --brief
```

`changes` 保留 Atlas，按原验收项新建尝试并重新送审。同候选补证也有新送审号。`accepted` 要核对当前包、指定会话、冻结字节、接收端回执和批准，才能切换队首。重复完全相同的回执返回 `added=0`。Birch 需要自己的批准。执行者测试成功、协调方技术复核和独立签收分别保留。

过期或切换账户时先重做预览。需要续期时，新建更高的 `revision`，保留原审批历史。重新核实后的快照由新计划的 `snapshot_id` 和 `snapshot_digest` 绑定。示例若已过期，可在新目录重做练习。真实工作勿用虚构快照代替账户核验。

## 撤销、停止与回滚

```sh
python3 runqueue.py --db "$trial/queue.sqlite3" route-revoke atlas --digest DIGEST --by OPERATOR --reason REASON
python3 runqueue.py --db "$trial/queue.sqlite3" route-status atlas
```

撤销阻断该 revision 的新工作和签收。模拟接收端确定可观测、原操作已核清时，可用 `route-reconcile atlas --run RUN_ID --reason REASON` 关闭中断尝试。暂时断线或普通限流保留 intent 和资源。错签、重复真实派单、资源重叠、越权、超额或数据丢失时立即暂停派发，保存批准、事件游标、原执行号、接收回执、设备实况与冻结材料。

回到 v1 前暂停写入，保留 SQLite 一致性备份、同级 `.dispatch/` 和 `.artifacts/`。核对所有运行、物理资源、候选和审阅来源。在无派单能力的独立副本演练恢复，留意旧回执中的绝对路径。完成当前审阅、清空占用并对齐接收记录后，负责人可明确批准以下切换。

```sh
python3 runqueue.py --db "$trial/queue.sqlite3" route-retire --queue-id QUEUE_ID --by OPERATOR --reason REASON --confirm-v1
```

切换保留全部原事件、审批、绑定与退出受管模式的记录。随后可从单一权威账本使用 v1 命令。需要回退程序版本时把 PATH 切回单独的旧前缀。需恢复备份时先核对备份后是否已有真实外部动作，避免重复执行。受管期间旧 v0.1.1 客户端的事件写入受数据库触发器保护。拥有 SQLite 文件全部写权限的操作系统用户属于本机信任边界。

## 可复跑证据

```sh
python3 -S -m unittest discover -s tests -v
python3 -S evaluation/route_benchmark.py
python3 -S evaluation/coordination_model.py --seed 42 --batches 5
```

设置 `RUNSLIP_V1_REFERENCE` 指向固定 v0.1.1 源码，可加入历史客户端双向兼容验收。CI 在四个系统／Python 组合执行。真实第二端与真人试点按各自门槛另行验证。[试点与指标](evaluation.md) · [平台范围](compatibility.md)
