# Four commands before and after

Both checkouts read the same inputs. Default JSON stdout matched byte for byte on all four invocations. The excerpts below come directly from the full captures.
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

Candidate · text

```text
Tool inventory · example-e32b47ef26039ea3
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
  Depends on  none
  Endpoint · account · model / effort  fixture-worker [fixture] · acct-fixture · fictional-code / medium
  Reason  access checks passed, native effort available
  First advantage over backup  endpoint priority
  Alternates  example-cli [provider] · subscription-scope · fictional-code / medium
  Excluded  example-api (data destination outside scope, billing or cost outside approval)
review  MANUAL  gpt-fixture-review (independent_reviewer)
  Depends on  inspect
  Endpoint · account · model / effort  manual-packet [manual] · review-scope · — / —
  Reason  send the review packet
  Alternates  none
  Excluded  none
  Budget (minor units)  0 / 0 USD · local, subscription
  Requested resources  fixture-device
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
  Queued  none
  Accepted  atlas
  Resource claims  none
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

Candidate · text

```text
atlas  queued  · head atlas
  Reviewer  gpt-fixture-review
  Approval  active · r1 · fictional-operator · fixture-comparison
  Expires / digest  2026-12-04T10:07:41Z / f82b05eded49c9f025db9eb6ad668b75404ec5068fab59d54d3be83a56f09fa1
  Resource claims  none
  Extra attempts granted  0
```

The doctor snapshot and approved managed ledger came from a new route-example directory. The status comparison used the bundled two-project history. The preview used route-choices.json and the fixed replay clock.

Reproduce using a checkout of the review baseline.

```sh
python3 -S evaluation/compare_cli.py --reference /path/to/479030d
```
