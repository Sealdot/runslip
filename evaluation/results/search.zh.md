# GitHub 非品牌词检索实测

2026 年 12 月 4 日，项目名检索排名第 1。**四个不含 RunSlip 的固定查询，在 About 与 Topics 修改前和即时复测中均未进前十。** 两次检索时默认分支仍为 `479030d`，本候选首页尚未进入默认分支索引。

| GitHub 仓库检索，默认相关度 | 修改前 09:40 UTC | 修改后 09:56 UTC |
|---|---:|---:|
| `runslip in:name` | 第 1 | 第 1 |
| `codex simulator queue in:name,description,readme` | 前十以外 | 前十以外 |
| `codex independent review in:name,description` | 前十以外 | 前十以外 |
| `topic:workflow-orchestration topic:codex` | 前十以外 | 前十以外 |
| `模拟器 签收 in:readme` | 前十以外 | 前十以外 |

英文 About 已加入 AI 编程项目队列、Codex CLI、共享模拟器、离线路由、中断恢复和独立签收。新增主题为 `agent-orchestration`、`independent-review`、`offline-first`、`resource-management`。机器可读清单按英文、中文分别提供关键词。[仓库设置前后记录](repository-metadata.json) · [能力清单](../../runslip-capabilities.json)

两轮均通过已登录的 GitHub REST 仓库搜索执行同样 5 条查询，每次取 10 条，使用默认相关度，不限仓库所有者。原始数据保留 UTC 时间、返回顺序、总数及是否为不完整结果。索引与其他仓库变化都会影响排名。默认分支上线第 7 天、第 28 天，外部搜索及其他 AI 推荐效果均待测。[修改前](search-before.json) · [修改后](search-after.json) · [GitHub 检索说明](https://docs.github.com/en/search-github/searching-on-github/searching-for-repositories)

```sh
python3 -S evaluation/search_visibility.py
```
