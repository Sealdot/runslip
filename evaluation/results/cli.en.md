# Four commands before and after

Both checkouts read the same inputs. Default JSON stdout matched byte for byte on all four invocations. The excerpts below come directly from the full captures.
[JSON](cli-captures.json)

## `doctor`

479030d · JSON

```json
{
  "inventory": {
    "schema": "runslip.inventory.v1",
    "snapshot_id": "example-97195ba4b0cf8cd6",
    "endpoints": [
      {
        "schema": "runslip.capability.v1",
        "endpoint_id": "fixture-worker",
```

Candidate · text

```text
Tool inventory · example-97195ba4b0cf8cd6
Includes fictional observations
fixture-worker  [fixture]
  Account scope  acct-fixture
  Installed  yes [verified · fixture]
  Sign-in  yes [verified · fixture]
  Billing  local [verified · fixture]
  Remaining quota  75 percent / 18000s [verified · fixture]
  Models / native effort  fictional-code (low, medium) [verified · fixture]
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

Candidate · text

```text
Route preview · atlas · READY
Offline replay with fictional capability facts
inspect  SELECT  fixture-implementer (implementer)
  Action  inspect
  Depends on  none
  Endpoint · account · model / effort  fixture-worker [fixture] · acct-fixture · fictional-code / medium · cost 0 USD (minor units)
  Reason  access checks passed, native effort available
  First advantage over backup  endpoint priority
  Alternates  example-cli [provider] · subscription-scope · fictional-code / medium · cost 0 USD (minor units)
  Budget entering this step (minor units)  0 USD
  Backup scope  comparison for this step only. Switching requires plan approval.
  Excluded  example-api (data destination outside scope, billing or cost outside approval)
review  MANUAL  gpt-fixture-review (independent_reviewer)
  Action  audit
  Depends on  inspect
  Endpoint · account · model / effort  manual-packet [manual] · review-scope · — / — · cost 0 USD (minor units)
  Reason  send the review packet
  Alternates  none
  Excluded  none
  Workspace  atlas
  Allowed reads  candidate.txt
  Allowed writes  none
  Allowed actions  inspect, audit
  Allowed destinations  provider.example
  Local only  no
  Foreground allowed  no
  Ownership  clear
  Account scopes  fixture-worker → acct-fixture, manual-packet → review-scope, local-script → script-scope, example-cli → subscription-scope, example-api → api-scope
  Requested resources  fixture-device
  Budget (minor units)  0 / 0 USD · local, subscription
  Approval  preview only
  Plan digest  1dc78acab4782b84330c5a2ca54b9eca79ebb747543464d2406ca969f6387211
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

Candidate · text

```text
Queue head  birch
  Phase / owner  working / codex
  Current run ID  birch-r1
  Pending submission / candidate  none
  Queued  none
  Accepted  atlas
  Resource claims  none
```

## `route-status`

479030d · JSON

```json
{
  "queue_id": "43b5872515ce49c0ad4f076e90fd472d",
  "head": "atlas",
  "project": {
    "phase": "queued",
    "goal": "Inspect the frozen fictional candidate.",
    "reviewer": "gpt-fixture-review",
    "run": null,
```

Candidate · text

```text
atlas  queued  · head atlas
  Reviewer  gpt-fixture-review
  Current run ID  none
  Pending submission / candidate  none
  Approval  active · r1 · fictional-operator · fixture-comparison
  Expires / digest  2026-12-05T10:06:14Z / 487a79a0caa7f470ac2e0848bb19dee5c78cdbf55fa066b6e321425a9990085c
  Resource claims  none
  Extra attempts granted  0
```

The doctor snapshot and approved managed ledger came from a new route-example directory. The status comparison used the bundled two-project history. The preview used route-choices.json and the fixed replay clock.

Reproduce using a checkout of the review baseline.

```sh
python3 -S evaluation/compare_cli.py --reference /path/to/479030d
```
