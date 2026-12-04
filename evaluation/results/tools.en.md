# Real tool observations and the second executor

On 4 December 2026 a macOS host performed metadata reads against its installed CLIs. The probe started zero inference or project tasks. Its public record contains field availability, catalog counts, CLI versions and evidence sources. Names, account identifiers, workspace paths and quota balances stay out of the published capture. [Observed fields](tool-observations.json)

| Surface | Observed in this run | Still requires a separate check |
|---|---|---|
| Codex CLI 0.173.0-alpha.4.1, `account/read` | Signed-in account type and plan type were present. The request set `refreshToken=false`. | Permissions for a particular repository, cost of a job and an approved account scope. |
| `account/rateLimits/read` | The default primary window supplied a remaining percentage derived from the returned used percentage. The CLI preserves window duration and reset timestamp when returned. | Other windows or products, currency, and budget for an actual task. |
| `model/list` | One page returned eight models with six distinct native labels across the catalog: `low`, `medium`, `high`, `xhigh`, `max`, `ultra`. No continuation was returned. | Which model and effort a specific generation actually used. Support is per model. |
| Devin CLI 3000.16.16 | The binary bundled with Devin Desktop reported a login and listed 57 model families / 796 variants. The PATH-only doctor missed the bundled location. | No project trust entry was present. The listing supplied variant UIDs and cost labels. An independent effort field, remaining quota, plan entitlement and applied model pin were unverified. |
| Historical Codex + GPT | Two macOS Codex jobs returned frozen files for separate GPT reviews via the operator. | A new execution and this candidate’s final GPT sign-off each need their own evidence. [Release trial](https://github.com/Sealdot/runslip/releases/tag/v0.1.0) |

## Devin admission decision

The installed CLI exposes noninteractive execution and resumption by session ID. The external cloud API is a separate path with its own account, org permissions and billing. The current RunSlip managed receiver admits the local fixture and a manual review packet. This candidate leaves native Devin execution planned. [CLI commands](https://docs.devin.ai/cli/reference/commands) · [Devin API](https://docs.devin.ai/api-reference/overview)

On the first PR head, GitHub's automatic Devin Review status explicitly reported that full review was skipped because its trial had expired and no credits remained. That observation covers the PR review integration. The local CLI's task allowance and a designated GPT decision both remain unverified. [Commit status](https://api.github.com/repos/Sealdot/runslip/commits/31101123ebf8fffa5061e07e36d01d51f22862e4/status)

For a separately authorized trial, agree on the specific workspace, candidate files, egress, account, cost cap and trust settings. Hand over only after the former executor’s final state and resources are reconciled. Bind the chosen variant and attempt to one durable request ID. Record the provider session, observe its terminal receipt, repeat the same request and verify one execution. Exercise interruption and return, compare the frozen bytes, then send the original acceptance criteria to a separate reviewer. A logged-in account or a model label alone supplies none of those receipts.

## Reproduce the observations

The default doctor is offline. The following commands explicitly read metadata. Use the installed Devin CLI path as the argument when it is outside PATH. `evaluation/probe_tools.py` outputs only the public projection and never runs a generation.

```sh
python3 -S runqueue.py doctor --codex-metadata --format text
python3 -S evaluation/probe_tools.py --devin /path/to/devin
```

The Codex client exchanges only initialization, account, rate-limit and model-list messages. Individual unavailable responses appear as unknown. The human view shows per-model native values and currently returned windows locally. Read operations do not create a dispatch approval. [Client](../../codex_metadata.py) · [Protocol and redaction tests](../../tests/test_product_views.py)
