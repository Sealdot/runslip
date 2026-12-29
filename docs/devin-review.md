# Devin Fable 后台审阅

适合让另一个会话对一份确定版本的截图、文案或代码做静态检查。由一名协调者负责查单、调用和收稿。指定审阅者决定是否采纳。真机交互、运行测试和改文件另行安排。

**先查原单。** 如果另一条对话已启动、已有原稿、有人领单或无法确定是否发出，沿原单核对。桌面侧边栏里有会话不代表它收到过请求。手工 `attach` 只登记领单。遇到 `session_locked` 不接管、关闭或重试该会话。

## 从项目调用

安装后可在任意项目目录运行 `runslip`。从源码运行时将它替换成 `python3 -BS /path/to/run-slip/runqueue.py`。下面是已配置 CodexDevinRelay、使用 v2 档案和主线副本时的例子。路径和事项用本项目的实际值，预览、发送和核对保持同一组参数。

```sh
RELAY_DB="${RELAY_STATE_DIR:-$HOME/Library/Application Support/CodexDevinRelay}/relay.sqlite3"
review_search_copy() {
  runslip --db "$RELAY_DB" devin-review "$PLAN" empty-search \
    --check-root "$FROZEN" --source-root "$PROJECT" --knowledge "$KNOWLEDGE" --relay "$@"
}
review_search_copy --status
```

- `--status` 不启动 Devin。核对 `previous` 的原编号、阶段和旧回执标记，同时查看 `local` 和私有目录 `reservation`。`has_process_record` 表示曾记录进程，`has_draft` 表示本地有原稿。`sent: false` 只说明本次查询没发。即使 `previous` 为空，也要查原对话、执行会话和未登记的手工作业。
- 本机有接力库就带 `--db` 和 `--relay`。默认检查上述路径。使用自定义目录时沿用同一 `RELAY_STATE_DIR`。发送依赖 `~/.agents/skills/codex-devin-relay/scripts/relay.py`。未配置接力库时同时省略两个选项，仍保留 RunSlip 本机查重。
- `--check-root` 是已获准交给 Devin 的工作目录，尽量只放最少的冻结文件。提取副本时用 `originals` 绑定原件并传 `--source-root`。若冻结文件本身就是审阅对象，可省略原件参数。v1 未建档时省略 `--knowledge`。有自定义工具清单时沿用 `--local-tools FILE`。
- 使用自适应分工时，预览和发送都带 `--adaptive POLICY --knowledge DIR`。当前原生入口只能执行新会话的 `claude-fable-5-2-medium`，模型标识、版本、策略和输入均纳入核准摘要。

### 工作区和冻结目录分开时

默认在冻结目录中启动。仅在获准从已明确信任的项目根目录启动、冻结件和原件都在其下时，可另加 `--cli-workspace PROJECT`。该模式要求接力库和知识档案。接力单仍登记在冻结目录，预览列出相对项目根的文件名。CLI 运行目录可能包含更多资料，命令不会授信，任务说明也不提供系统级隔离。

先查项目根的原单。只有核实是另一项已经交回、仍待签收的成果，且本次是独立范围，才可用 `--workspace-receipt JOB` 标明已核对的原单。原单版本和回执绑定到预览。未交回、归属不清、同一候选或回执有变化时停止核对，不重发、不替旧单签收。状态查询、预览和发送沿用相同参数。

## 准备和核准

1. 用 `runslip doctor --local` 发现入口，再按[分工指南](assignment.md)核对本机账号、额度、工作区信任、持有人和外发授权。只接收实时 `assign` 推荐给 `devin-cli` 的 `open`、`inspect` 事项。`read` 列相对路径，`files` 逐项绑定 SHA-256，禁止符号链接、写入、执行和独占资源。`work` 和 `accept` 只填可分享内容。v2 还要核准[知识档案](context-usage.md)中该任务对 `devin-cli` 的原生交接范围。
2. [虚构计划](../examples/devin-review.json)展示单项结构。文件内容可用 `printf '%s' 'Search: No results. [Clear all]' > screen.txt` 在空白练习目录生成。样例故意未授权。实用时保留项目、版本、事项的真实编号，填入当次 `proof.read`、`proof.inspect`、`allow` 和有效时间，核实可用性后才更新 `ready`。不要靠改时间消除旧拒绝。
3. 单独运行下面的预览。核对模型、工作目录、冻结文件、提示词全文和 `approval_digest`。`--prompt-out` 只能写入新文件，放在审阅目录之外的私有位置。仅查看摘要可省略它。预览没有模型调用。

```sh
review_search_copy --prompt-out "$PRIVATE/preview.txt"
```

4. 只有本次材料、用途、账号和费用均已获准，且同一事项没有其他执行者时，才用上一步核准的摘要执行一次。摘要绑定计划、文件、提示词、模型、CLI 和接力设置。不要用管道自动把预览摘要传给发送命令。

```sh
review_search_copy --send "$APPROVED_DIGEST"
```

协调者可在后台终端任务中运行这条命令。RunSlip 等待本轮返回，Devin 在独立进程会话中运行，关闭标准输入，输出写入本机私有目录。没有侧边栏操作、`--resume`、自动换模型或自动重试。发送前核对登录、模型列表和相关目录的活跃会话。工作区信任检查始终开启，不代授信。

实际调用使用 `--process-model=in-process --respect-workspace-trust true --permission-mode normal --model claude-fable-5-2-medium --prompt-file FILE --print`。这些参数用于核对日志，**不要另跑一遍**。只读范围由任务说明约束，`normal` 不提供操作系统级只读隔离。按实际权限准备工作区。内容可能送达当前账号配置的服务。

## 查重和回收

| 看到的情况 | 协调者的下一步 |
| --- | --- |
| 同号、有其他持有人，或同一目录下已有未关闭的手工单 | 以原对话和原单为准。`planned` 也可能有上次回执或处于返工，先核对 `has_receipt`。 |
| `review` 或已有 `draft.md` | 核对原稿、输入摘要、未读材料和待验证行为。只有获准后才将摘要与证据位置同步给原对话一次。另记签收和用户效果。 |
| `attention`、超时、锁定、空输出、输入变化或回执提交失败 | 保留编号和目录，复查进程、日志和接力库。必要时在原单核收已有输出。不要删记录、另建编号、改派工具或重复发送。 |
| 真正不同的新版本或新范围 | 先核对旧结论是否仍适用。只给会改变决定的新增部分建项。 |

本机按 `project + revision + task` 保留唯一编号，和豆包、Antigravity 共用最终检查锁。Fable 另按来源目录、文件摘要、工作内容和验收条件查重。换任务名仍会指向原单。锁只覆盖最后复查和占号。已配置接力库时，先登记禁止通用派发的任务卡，再启动模型，核对原件后只向同一单 `submit`。不要另做 `add`、`dispatch` 或 `attach`。本机锁无法发现其他机器、未登记的调用或改写后的同义任务。

在 `~/.local/state/runslip/devin/编号/` 查看 `request.json`、`prompt.txt`、`process.json`、`stdout.log` 和 `stderr.log`。成功收稿后有 `draft.md` 和 `receipt.json`。回执保留候选、原稿摘要和时间。`--print` 没有提供可核实的会话号时 `session_id` 留空，不能把进程号当会话号。原稿和日志只留本机。

## English quick reference

Use `runslip devin-review PLAN TASK --check-root FROZEN --status` first. With CodexDevinRelay, put `--db RELAY_DB` before `devin-review` and add `--relay` on **every** call. Include `--source-root PROJECT` for pinned originals and `--knowledge DIR` for v2. Check previous owners and any manual work. The [example](../examples/devin-review.json) carries no live grant.

Remove `--status` to preview a live inspection offer. Optionally save the exact prompt with `--prompt-out NEW`. Only after checking scope, quota, trust and approval, use `--send DIGEST` once in a background terminal. A fresh Fable CLI session uses normal permissions and a read-only brief. Use a suitably isolated workspace. Review the private draft and receipt separately. A timeout, lock, old receipt or uncertain outcome calls for reconciliation with the original owner. Never retry by changing the task ID.

The [offline tests](../tests/test_devin.py) run simulated commands in temporary homes. They do not call a paid model.
