# Changelog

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
