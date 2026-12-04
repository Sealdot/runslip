# GitHub discoverability

On 4 December 2026 the repository ranked first for its name. **None of the four pre-registered non-RunSlip queries placed it in the first ten**, either before or immediately after the public About and Topics edits. At both observations the default branch still served `479030d`. The candidate README had not entered that index.

| GitHub repository search, default best match | Before, 09:40 UTC | After, 09:56 UTC |
|---|---:|---:|
| `runslip in:name` | 1 | 1 |
| `codex simulator queue in:name,description,readme` | Outside top 10 | Outside top 10 |
| `codex independent review in:name,description` | Outside top 10 | Outside top 10 |
| `topic:workflow-orchestration topic:codex` | Outside top 10 | Outside top 10 |
| `模拟器 签收 in:readme` (Chinese) | Outside top 10 | Outside top 10 |

The English description now names an AI agent task queue, Codex CLI, a shared iOS simulator, offline routing, recovery and independent review. Added topics are `agent-orchestration`, `independent-review`, `offline-first` and `resource-management`. The machine-readable manifest includes English and Chinese search terms. [Metadata before and after](repository-metadata.json) · [Capabilities](../../runslip-capabilities.json)

Each sample issued the same five authenticated GitHub REST repository searches with `per_page=10` and no sort override or owner filter. The raw records contain UTC timestamps, returned order, total count and the incomplete-results flag. Rankings change with indexing and competing repositories. Day 7 and day 28 after landing, external search engines and AI recommendations remain unmeasured. [Before](search-before.json) · [After](search-after.json) · [GitHub search semantics](https://docs.github.com/en/search-github/searching-on-github/searching-for-repositories)

```sh
python3 -S evaluation/search_visibility.py
```
