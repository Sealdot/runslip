# Product decision and independent review brief

**The designated GPT returned `changes` for `fed5399`.** Identify the revised candidate by its full commit ID. The four findings below are the scope of the next independent review.

| Finding | Previous behavior | What to verify on the revised candidate |
|---|---|---|
| RS-03-01 · P1 | The text preview omitted the authorized paths and destinations. | Change a write path, destination or foreground permission. Both languages show the change, each step’s action and cost, and the budget used to compare backups. [CLI capture](../evaluation/results/cli.en.md) |
| RS-03-02 · P1 | A concurrently committed approval could be reported as outside its validity window. | Commit an approval just before the report opens, revoke one after its snapshot is pinned, and check the exact instant of expiry. [Report regression tests](../tests/test_managed_routes.py) |
| RS-03-03 · P1 | A retry could display the previous submission as current. An empty receipt hid whether reconciliation had closed the dispatch. | Follow a returned submission through retry, interruption, closure and final acceptance. Check the pending and last-reviewed IDs, receipt state and bound digest. [Lifecycle tests](../tests/test_managed_routes.py) |
| RS-03-04 · P2 | Missing effort and pagination fields could appear as an empty list and a final page. | Compare missing fields with explicit empty values, a continuation, malformed rows and a timeout. Verify that known sibling fields survive and the routing inventory stays independent. [Metadata tests](../tests/test_product_views.py) |

A developer with two projects and one shared device should be able to see who owns the machine, which candidate is awaiting review and what allows the next project to start. The first screen shows the architecture, the first command demonstrates the answer, and the route preview explains a decision offline. English is the default entry and Chinese has its own page and assets.

| Decision to review | Evidence for the reviewer |
|---|---|
| Can a new user distinguish returning the device, submitting evidence and accepting a project? | Follow Atlas and Birch in the [English homepage](../README.md) or [Chinese homepage](../README.zh-CN.md). Compare the native recording with the source command. |
| Can another agent identify action, owner, dependencies, cost boundary, backup and exclusions? | Inspect the machine manifest, replay the fixed preview, then try an expired clock. [Capability manifest](../runslip-capabilities.json) · [Real CLI comparisons](../evaluation/results/cli.en.md) |
| Is the local report a faithful read of the same queue? | Compare the reported head, resources and approval against the existing JSON commands and try to export over an existing file. [Captured report](../evaluation/results/run-report.en.txt) |
| Are provider calls, simulated outcomes and human evidence attributed correctly? | Check the route labels and duplicate inputs, native metadata sources, historical receipts and human sample count. [Evaluation](../evaluation/results/report.en.md) · [Tool facts](../evaluation/results/tools.en.md) |
| Can the v0.1.1 client still interoperate and can an old receipt advance the wrong project? | Review the cross-version tests, receiver replay and frozen-file verification. [Regression log](../evaluation/results/regression.txt) |

Return one decision for that exact candidate, `accepted` or `changes`, plus the reviewer/source reference, evidence examined, agreed scope and any open items. The coordinator owns code review and evidence collation. New-user timings require independent participant observations. A CI result, metadata observation or simulated review has its own scope. [Participant protocol](../evaluation/results/walkthrough.en.md)
