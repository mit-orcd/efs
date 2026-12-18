# Astra docs slice: codex/astra-alpha-integration docs-only commits

Purpose: land the docs-only part of `codex/astra-alpha-integration` onto devel
(one of three slices: tests, docs, src). No K rows, decisions, checklist,
known-errors or release notes are touched here.

Source: `codex/astra-alpha-integration` at 4103c2893. Of its 364 commits not in
devel (`git cherry devel`), 32 touch only `docs/` (list: `git log --no-merges
--no-walk` over the commits whose files all match `^docs/`). Their 22 distinct
files were classified below.

Landing base: devel f46e5689a (branch `claude/astra-docs-slice`, created from
devel; the previous worktree HEAD was 12031 commits behind devel).

## Landed (15 files)

| File | Action | Reason |
|---|---|---|
| docs/evidence/k397-probe-rotation.md | new | no devel page on this topic |
| docs/status/2026-12/k029-soak-assertions-20261217.md | new | no devel page |
| docs/status/2026-12/k220-imported-g-20261217.md | new | no devel page |
| docs/status/2026-12/k387-checkout-local.md | new | devel's K387 pages are design/proofs; this is the checkout regression page |
| docs/status/2026-12/k387-socket-origin.md | new | no devel page |
| docs/status/2026-12/k393-drain-watch-20261217.md | new | no devel page |
| docs/status/2026-12/k393-put-drain-eintr.md | new | no devel page |
| docs/status/2026-12/k397-classifier-20261217.md | new | no devel page |
| docs/how-it-works/put-lifecycle.md | merged | devel has a newer one-line K385 bullet (acd4d9b26); 3-way merged, codex's rewritten missing-slot bullet kept, devel's K385 bullet kept after it (see below) |
| docs/how-it-works/testing.md | checkout | devel unchanged since merge base |
| docs/operations/operations.md | checkout | devel unchanged since merge base |
| docs/status/2026-12/k379-fix-page-20261213.md | checkout | devel unchanged since merge base |
| docs/status/2026-12/k384-fsync-slot-20261213.md | checkout | devel unchanged since merge base |
| docs/using/alpha-1.0-guide.md | checkout | devel unchanged since merge base |
| docs/using/alpha-1.0-surface.md | checkout | devel unchanged since merge base |

put-lifecycle.md conflict: codex rewrote the bullet "A missing slot that was not
sent, or not answered, for a local reason..." (base line 67) into K393 bullets.
Devel's K385 bullet "Which members failed hard is the last attempt's verdict
only (K385)..." is added after them. Nothing else changed.

## Skipped (2 files)

| File | Reason |
|---|---|
| docs/how-it-works/raft-host-map.md | devel has newer pages on the same topic: 08270c71c (K378 rebuild functions), cc69f4cea, 9ece9cf89 (K389 hold). Codex edits (K379 sweep targets, 7+/7-) not landed; re-check against devel if still needed. |
| docs/using/alpha-1.0-posix.md | devel has newer POSIX-limit revisions: 316be3b13 (K395/P14/P20), e0bf7d429 (P40), 3366ffec6 (P36-P47, D67 table). Codex edits (P22, K372 create retries, 12+/30-) not landed; the P22 part may still be wanted, reconcile by hand. |

## Excluded (not landed, for the tech lead)

Row and decision files, and release notes, per the slice rules:

- docs/status/k/K378.md (1 commit)
- docs/status/k/K379.md (6 commits)
- docs/status/k/K384.md (1 commit)
- docs/status/k/K393.md (1 commit)
- docs/release-notes/alpha-1.0.md (2 commits)

Not in the docs-only list: docs/status/decisions.md, docs/status/alpha-1.0-2plus1-checklist.md,
docs/status/known-errors.md (no codex docs-only commit touches them).

Also not touched: docs/status/README.md differs between codex and devel; it is
outside the 22 files, so it is not landed. The new status pages above may need
index lines in it (AGENTS.md: update docs/status/README.md when an active status
page changes).

## Verification

See the commit message and the session report: `make docs-check` and
`python3 scripts/check_k_register.py` run after the commit (docs-check sees
tracked files only).
