# Refused full-chunk PUT stays retryable (Nov 13 2026)

Verdict: **PASS (unit, mutant); live reproduction NOTRUN on unmodified devel.**
Fix ported from w123 commit `4713bed36` (branch `devel-w123-recovery`, read only).
Source tested: devel `8a70eb7c8` plus this change.

## Cause

`dcache_flush_slot_inner_budgeted` ([write.c:7401](../../../src/client/write.c)) snapshots a
dirty entry: it copies the body, then clears `e->dirty` and unlinks it from the dirty
list (7454-7456) while `e->data` stays (the body is kept until REPORT). For a full
overwrite (`full`, 7437) the PUT result `prc` is handled at 7559-7566: on failure only
`back && !back->data` (the entry lost its body meanwhile) re-dirties. In the usual case the
entry still holds its body, no branch matches, the copy is freed and the entry stays
clean with `dirty=0`. Nothing re-dirties it, so a later flush skips it (7415) and the
application's bytes are not retried. The partial branch (`else if`, 7576 before the fix)
already re-dirties; the full branch did not.

## Fix

One `else if (back && back->data && !back->dirty)` ([write.c:7576](../../../src/client/write.c)):
re-dirty the retained body and charge its length. A concurrent writer's dirty entry is
left alone (`!back->dirty`).

Other sites that clear `dirty` after a snapshot:

- `dcache_steal_dirty_budgeted` (write.c:7107): its callers re-dirty on every failure
  (`!base` and fetch failure 7126/7145; `dcache_flush_keep` 7222 for a failed PUT): not affected.
- Drop and retire sites (5587, 5827, 5932, 7858): intentional discard after a
  REPORT or a discard cause: not affected.
- 7454 (this function): fixed. Callers: `dcache_flush_slot_inner` only, reached by
  `dcache_flush_all_slots` (unmount, bench), `efs_dcache_maybe_reclaim` (inline reclaim) and
  `dcache_flush_slot`.

## Reproduction

`tests/test_put_window_callers.py`, scenario `fail`: new cases "failed full retained
body" (IO, QUOTA, BUSY, then a successful retry) and "concurrent full refusal"
(a writer dirties the entry during the PUT; its bytes must survive). Run
`python3 tests/test_put_window_callers.py fail`.

On unmodified devel: `Assertion failed: (g_dcache.e[0].data==retained && ... .dirty ...)`
(the entry is clean after the refusal). With the fix: PASS. Mutant (fix removed again): the
same assertion fails. The "concurrent full refusal" case passes on devel (the stub's writer
re-dirties the entry itself) and guards the fix against overwriting that data.

## Live check

`scripts/evidence/hc/put_refused_full_retry.py [fsync|unmount|reclaim]`: three members,
EFS_FAULTS build, every member refuses fragment PUTs (`EFS_FAULT_DEST_FILE`, `refuse put`);
write a full chunk, trigger a flush, remove the fault, read through a second mount.
Needs `make test-bins` and /dev/fuse. Host intel2 (see ledger entry): devel and branch both
read back exact in all three modes. The per-inode fsync/close pass uses the pipelined
flush (re-dirties correctly), and the `reclaim` mode with a 1 MiB cache limit did not
reach the buggy have_only=0 path in this run, so the live driver does **not** reproduce the
defect on devel. The proof is the unit case.

## Not verified

The defect live on devel (w123 saw it in the B6 room claimant test on merged source).

## Gates (intel2, tree = devel `8a70eb7c8` + this change, all exit 0)

`make -j8`, `make test-bins`, `make test`, `test_make_test_recipe.py`,
`test_put_window_callers.py`, `test_pub_stage`, `test_stale_recovery.py`, every
`test_k122_*` and `test_k38_*` entry of the Makefile, `test_k130_rewrite_after_span.py`,
`tests_for.py client/write --run`, `EFS_SAN_JOBS=8 tests/sanitizer_check.sh asan` and `tsan`.
(`make test` first failed on macOS AppleDouble `._*` files my tar copy planted; removed, rerun exit 0.)
Raw logs: `~/efs-artifacts/taskHC-20261113/` on intel2, `SHA256SUMS` sha256
`58041772cf4c1dfce80d71eb8673834f78f14a02818a5313e0465e6f684f9e41`. Reproduce: archive the commit to a host,
`make -j8 && make test-bins`, run the commands above.
