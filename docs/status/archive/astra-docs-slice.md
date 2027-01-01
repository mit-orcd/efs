# Astra docs slice: codex/astra-alpha-integration docs-only commits

Purpose: the docs-only part of `codex/astra-alpha-integration` (source
4103c2893; 364 commits not in devel, 32 of them touching only `docs/`,
22 distinct files). The tech lead's rule for this slice: a doc lands only
when every sentence is true of devel's code and every link resolves on
devel. Doc text that describes code, files or tests existing only on codex
is held, not landed.

Result: nothing lands in this commit. Every added hunk depends on codex-only
code, tests, scripts or results, or contains a claim not verified on devel.
Devel's versions of all 15 existing pages are unchanged, and the 8 new pages
are not added. The held text is below; it can be released once the named
codex src, test or results commit is on devel.

Commit that first landed these files (superseded by this one):
`4213730b5`, on `claude/astra-docs-slice` from devel f46e5689a.

## Held until src lands

| File | Hunk | Depends on (codex-only) | K row |
|---|---|---|---|
| docs/how-it-works/put-lifecycle.md | all 5 added bullets: poll failure retires watches (POLLNVAL, ENOMEM/EAGAIN), retry pause checks the deadline before sending, reply-ready check under down mark, successful probe clears the skip bit, TCP writable wait and class 2/4 slots, replacement placement budget | write.c K393/K106 commits: c6425c60b, d2601361e, 6ee67adba, 72590fd47, 2f424a3a5, 285d84030, d0b093bd1, 779cbef66, 050166956; node_cache.c 779cbef66 | K393, K106 |
| docs/how-it-works/testing.md | hunk at line 36 (338 lines: test catalogue for K379 change_*/space/leader scripts, K384 report gate, K372 order, candidate and sanitizer runs) | scripts/evidence/k379/*, scripts/evidence/k384/*, scripts/evidence/k372/order.py (not on devel); tests/test_candidate_run.py `Plan.test_candidate_sanitizer_runtime_options` (name not on devel) | K379, K384, K372 |
| docs/how-it-works/testing.md | hunk at line 770 (33 lines: candidate runner groups, K384 Linux TSan check) | scripts/evidence/k384/report_gate.py, test_report_gate.py, cond_probe.c (not on devel) | K384, K049, K084 |
| docs/operations/operations.md | "Checking member recovery" section (21 lines) | links `results/k383-status.md` (not on devel); the link is part of the text | K383 |
| docs/status/2026-12/k379-fix-page-20261213.md | section 12, candidate acceptance procedure (77 lines) | ef99c58369 candidate, scripts/evidence/k379/test_mounted_step.py and test_space_return.py run commands, results/alpha-linux-845b6ffd0.md (codex-only K379 work: 04f0e54d2, 4c13e2f57, 1825c3cf2, 3a619671e) | K379 |
| docs/status/2026-12/k384-fsync-slot-20261213.md | "Mounted attempt, Dec 13" section (17 added lines) | tree 506ddd644 and the line references in src/client/write.c at 0ad8d106e and 506ddd644 (commit 506ddd644 not on devel); K384 slot fix f1edfef7a | K384 |
| docs/using/alpha-1.0-guide.md | "Usable (2+1 logical)" paragraph (6 lines) | link `results/logical-capacity-zero.md` (not on devel) | K383, capacity |
| docs/using/alpha-1.0-guide.md | recovery sample paragraph under `status` (14 lines) | link `results/k383-status.md` (not on devel) | K383 |
| docs/using/alpha-1.0-guide.md | df and status capacity paragraph (17 lines) | Checked against devel: the `Usable bytes`, `degraded (N/M nodes up)` strings (src/mgmt/efs_mgmt.c) and the 5 s statfs refresh (src/client/efs_fuse/namespace.c) are on devel. Held because the final sentence, "Unlink and truncate cleanup runs in the background", is not verified on devel. Release it once that sentence is checked or removed. | capacity |
| docs/using/alpha-1.0-surface.md | `status` row, recovery link | link to `operations.md#checking-member-recovery` (held) | K383 |
| docs/using/alpha-1.0-surface.md | `sync-status` row, "member's recovery phase and result after an unclean stop (K36)" | Not verified on devel: devel's recovery text is in `print_member_recovery` (status). Held until the sync-status recovery output is confirmed. | K36 |
| docs/evidence/k397-probe-rotation.md (new) | whole page | cites codex-only commits 8c16c6a31, a3fe80cfe (K397 probe-rotation tests and code) | K397 |
| docs/status/2026-12/k029-soak-assertions-20261217.md (new) | whole page | cites codex-only 8131f8ca0; `tests/soak_assertions.py` not on devel | K029 |
| docs/status/2026-12/k220-imported-g-20261217.md (new) | whole page | cites codex-only 43a511b9f, ac435055e; `test_imported_g_completion` not on devel | K220 |
| docs/status/2026-12/k387-checkout-local.md (new) | whole page | `efs_client_conn_checkout` not on devel; cites codex-only 0d74ccc85, 9930913d5, f988c50e4 (K387 local checkout) | K387 |
| docs/status/2026-12/k387-socket-origin.md (new) | whole page | `efs_connect_tcp_origin`, `checked_dial` not on devel; cites codex-only 300c5d1aa, 164e82ee9 | K387 |
| docs/status/2026-12/k393-drain-watch-20261217.md (new) | whole page | cites codex-only 1051b2878, 68300555c (K393 drain and watch changes) | K393 |
| docs/status/2026-12/k393-put-drain-eintr.md (new) | whole page | cites codex-only 287326a9d (K393 EINTR) | K393 |
| docs/status/2026-12/k397-classifier-20261217.md (new) | whole page | cites codex-only 378523d9b, 4cc9edc38, e856485ab (K397 classifier) | K397 |

## Landed

None.

## Skipped (not landed, devel newer)

| File | Reason |
|---|---|
| docs/how-it-works/raft-host-map.md | devel has newer pages on the same topic (08270c71c, cc69f4cea, 9ece9cf89). Codex edits not landed. |
| docs/using/alpha-1.0-posix.md | devel has newer POSIX-limit revisions (316be3b13, e0bf7d429, 3366ffec6). Codex P22 edits not landed; reconcile by hand if still wanted. |

## Excluded (row, decision and release-note edits; for the tech lead)

- docs/status/k/K378.md (1 commit)
- docs/status/k/K379.md (6 commits)
- docs/status/k/K384.md (1 commit)
- docs/status/k/K393.md (1 commit)
- docs/release-notes/alpha-1.0.md (2 commits)

No codex docs-only commit touches docs/status/decisions.md,
docs/status/alpha-1.0-2plus1-checklist.md or docs/status/known-errors.md.

## Not landed, but outstanding

- results/ files cited by the held text (results/k383-status.md,
  results/logical-capacity-zero.md, results/alpha-linux-845b6ffd0.md) are not
  in any slice. They are not brought in here.
- docs/status/README.md differs between codex and devel. It is outside this
  slice.

## Verification

Run after this commit: `make docs-check` and `python3 scripts/check_k_register.py`.
