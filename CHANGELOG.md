# Changelog

## v0.7.0-rc.1 · Local candidate

- Recommend independent variants or a design comparison during intake and assignment. Respect scope, costs, existing owners and verified project history.
- Draft independent assignments from one brief with [fusion](docs/fusion.md). Verify feature choices and paired observations against local files.
- Include the v0.5 and v0.6 changes below in this local candidate. The latest public release remains v0.4.1.

## v0.6.0 · Local candidate

- Start with a lightweight intake recommendation. Read project changes and recorded decisions together with `overview`. Silence repeated checks using a caller-held index.
- Collect a matching response from an explicitly trusted local reviewer directory and compare separate Codex session logs. [Guide](docs/efficiency.md)

## v0.5.0 · Local candidate

- Check verified Codex usage before starting another attempt. Pause after the same rejection of identical content twice or two identical interruptions.
- Filter unchanged handoff reports with a cursor and compare delegation benefit with handoff cost. [Details](docs/efficiency.md)

## v0.4.1 · 2026-12-29

- Follow one developer across agents and projects in the [English](README.md) and [Chinese](README.zh-CN.md) guides. Three illustrated examples cover assignment, an interrupted handoff and a shared simulator.
- [Watch the 60-second tour](https://github.com/Sealdot/runslip/releases/tag/v0.4.1) in either language. The queue sequence uses output from the offline demo. The token comparison covers the Atlas preview only.
- Rebuild the six localized SVGs with `node tools/build_tour.cjs`. The CLI and installation requirements are unchanged.

## v0.4.0 · 2026-12-29

### Handoff previews

- Use `context-preview --brief` to check version, budget, changes and packet identity. Add `--out NEW.json` to retain the complete private preview for receipt checks. The original preview remains the default.
- Reproduce the [Atlas comparison](evaluation/results/preview-tokens.md). The fictional CLI example prints 212 tokens instead of 1,088 with the same 798-byte handoff. The measurement covers terminal output only.
- Ship three optional coordinator skills for [repeated work](skills/repeat-run-check/SKILL.md), [thread updates](skills/thread-read-delta/SKILL.md) and [handoff checks](skills/runslip-handoff-check/SKILL.md). The optional JSON helper inspects unfrozen data or writes a separate copy.

### Independent interface review

- Recognize UI and interaction-design work in Chinese and English. Keep existing owners, separate authors from reviewers, and check screenshot-reading evidence and frozen inputs.
- Save a missing review as a new, unapproved draft with [`assign --review-plan`](docs/assignment.md). When a knowledge edition belongs to a different plan, refresh the binding and permissions before making offers.

### Devin inspection

- Support a [pinned Fable review](docs/devin-review.md) in adaptive assignment. Bind the policy and a fresh session to the approval.
- Optionally launch from a trusted parent workspace with scoped knowledge, relay checks and explicit reconciliation of an unrelated pending return. Keep the frozen inputs, workspace trust checks and one-attempt rule.

## v0.3.0 · 2026-12-28

### Recovery and evaluation

- Check current acknowledgments and flag broken receiver bindings with [receipt-health](docs/recovery.md). Store private evidence snapshots and compare frozen and live files separately.
- Compare two weekly windows, unresolved receipts, reviewed outcomes and missing measurements using `weekly`. Keep live work separate from replay.
- Record native timings and verified delivery. Allow [paired alternatives](docs/adaptive.md) against an explicit control. Missing time or cost keeps the baseline.

### Notification delivery

- Add [local Codex wake diagnostics](docs/codex-wake.md) and a single-attempt notification helper for authorized integrations. Keep daemon readiness, queue acceptance and receiver acknowledgments separate.

### Project knowledge

- Add local knowledge editions, task-specific disclosure, source and dependency checks, scoped previews, receipt evidence and verified file-session readback.
- Match additional user-configured CLI names without launching them. Apply knowledge constraints before assigning workers. Include scoped context in Codex manifests, Devin inspection drafts and the two one-shot text adapters. Legacy v1 usage is unchanged.

### Work allocation

- Add [`devin-review`](docs/devin-review.md) for a single approved background Fable inspection. Check local reservations and existing relay jobs before dispatch. Keep uncertain attempts for reconciliation. Offline tests cover concurrent sends, changed inputs and lost receipts.

- Add [adaptive allocation](docs/adaptive.md) and inert bilingual task proposals. Recompute model, session and capacity choices from verified scope and versioned outcomes. Track actual session reuse, distinguish full and delta payloads, and check original goals against a draft. See the [historical evaluation](evaluation/results/adaptive.md).

- Match independent tasks as a batch, preserve named owners and reserve specialists for constrained tasks. Add a fictional writing and testing example.
- Add Doubao CLI discovery and an explicit text drafting adapter with a fixed sample, input hashes, one-shot reservations and local review receipts. Offline tests use a simulated CLI.
- Add Antigravity CLI discovery and a headless text handoff for inspection, planning and drafting. Check the session before sending. Both text adapters now check each other's pending requests and receipts.

- Add `doctor --local` and [`assign`](docs/assignment.md) to check installation, task boundaries and recent role evidence at intake. Optional local relay checks suppress repeat offers and support disabled inspection drafts. The existing managed execution policy is unchanged.

### Outcome handoffs

- Check the selected items against independently saved requirements with `handoff --preflight … --goals`. Link scoped conversation references to decisions with `value-report --threads`. Repeated reads and follow-up execution keep the same decision count.
- Add scoped relay discovery, optional preflight matching against a project receipt index, and decision reports separating evidence of action, review and user outcomes. [Usage and boundaries](docs/outcomes.md)

- Compare selected passages and receipts with a particular draft using `handoff --preflight`. The coordinator can record a retained passage, explain a replacement or defer with a reason. [Fictional example](examples/preflight_demo.py)
- Add a read-only `handoff` command for an existing RunSlip ledger or named CodexDevinRelay jobs. A local context records the user's goal, what would satisfy it, and how it changed. `plan-draft` can carry the stated purpose and deferred scope into a proposal.
- Use `handoff --next` for one recommended action with an owner and a criterion to check. Use `--decisions` for user choices and requests for authorization. Waiting items can record a verified receipt channel, and the report flags waits without one.
- Reconcile advice when a goal is replaced, queue state changes, or a referenced file changes. File checks are limited to explicitly selected local paths. The guide includes a fictional replay and criteria for observing real cross-tool handoffs. [Handoff guide](docs/handoff.md)

### Bilingual walkthroughs and evaluation

- Separate English and Chinese entry pages include localized architecture, flow, recovery and role diagrams, with actual PTY recordings of the offline example.
- Add opt-in text views to four existing JSON commands, a read-only local report export, and an inert natural-language inspection draft. An explicit Codex metadata probe reports account, rate-limit and model observations.
- Publish reproducible routing and paired-simulation charts, raw results, compatibility boundaries and first-use measurements. [Evidence report](evaluation/results/report.en.md)

## v0.2.0 · 2026-12-04

- Inspect allowlisted CLI installations or a sanitized capability inventory. Preview account, model, effort, permission and budget decisions without opening a ledger.
- Enroll an idle v1 manifest explicitly. Bind human approval to the plan, snapshot, queue and manifest. Exercise dispatch, recovery and independent review with an offline fixture receiver. Existing unmanaged v1 manifests, SQLite histories and review packets retain their entry points.
- Bind successful fixture inspection to the frozen file hashes. Route steps consider the remaining budget and background permissions. Operators can explicitly grant the current approved revision one numbered attempt after the manifest limit.
- Add 24 routing cases and 10 fictional shadow tasks, queue and simulation fixtures, installed-command checks and cross-version interoperability with the frozen v0.1.1 client. [Operation and rollback](docs/managed-routes.md) · [Evaluation](docs/evaluation.md)
- Hosted Intel/iOS 26.2 device observation remains open in [issue #1](https://github.com/Sealdot/runslip/issues/1). The 75.40 to 61.30 human minutes per batch result is a paired simulation. Human pilot and second-provider validation await separate approval.

## v0.1.1 · 2026-12-03

- Allow seven minutes for a fresh iOS simulator to finish booting. Preserve its last reported status if readiness times out and require an observed return before releasing the claim.
- Observe the device after a delayed shutdown command and preserve both readiness and return errors when the final state is unknown.
- Verify a release tag on either a standard Apple Silicon or an Intel GitHub-hosted Mac. The smoke test allows time for admission, boot and shutdown.

## v0.1.0 · 2026-12-03

- Run an ordered project manifest, dispatch one Codex attempt at a time, and resume from a persistent SQLite ledger. Bound attempts, timeouts and explicit recovery keep retries observable.
- Freeze the declared candidate files, export an independent review packet and import a decision tied to that submission. Rework carries the preceding feedback. Acceptance checks the frozen evidence.
- On macOS, reserve a specific iOS simulator across cooperating queues, record the host sample and verify its return. A separate hosted smoke test exercises real Xcode.
- Keep local notes, use the included coordination Skill, install the POSIX command under a chosen prefix, or run the portable manual event queue from source.
- Reproduce a fictional two-project example and the paired coordination-cost simulation. [Usage](docs/pilot.md) · [Evaluation](docs/evaluation.md) · [Support matrix](docs/compatibility.md)
