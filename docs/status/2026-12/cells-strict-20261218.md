# Cells strict lane: test and evidence summary (Dec 18)

Branch `claude/cells-strict`, lane 3 (strict-exit cells for the Codex review rows). Summary only; raw logs are on nuc under
`/data1/efs/runs/c3` and are not committed.

## Environment

- Host: nuc (Linux, FUSE, tracker-checked out for each run). Trees: `/data1/efs/src/ddd1c64c5477-cells3`, an archive of
  `f934ad87d` (later cells added by the same tar step). Client rebuilt with `make -B EFS_FAULTS=1 efs-fuse` for the mounted cells.
- Transport tcp; 3 loopback members (tests/k33_daemons.py); stores under `/data1/efs/runs/c3` (EFS_STORE_ROOT and TMPDIR set).
- Not a devel checkout: the cell verdicts apply to the tested sources above.

## Guard cells (pass 3 of 3, wired in test-long, budget from eight copies at once)

| Row | Cell | Solo | Eight copies | Budget |
|---|---|---|---|---|
| K135 | tests/test_k135_refused_full_put.py: refused full-chunk PUT keeps the write; lifted fsync stores; peer exact | 5 s | 6 s | 10 s |
| K146 | tests/test_k146_unlock_refused_window.py: close with refused UNLOCK returns; peer takes the lock (0.00 s, guard, not a red) | 4 s | 4 s | 5 s |
| K161 | scripts/evidence/k161/mkdir_create_loop.py: mkdir then create, 2400 rounds per run, 0 ENOENT | 9 s | 38 s | 50 s |
| K166 | tests/test_k166_after_rmdir.py: after rmdir returns 0, link and symlink fail ENOENT, nothing added | 3 s | 4 s | 5 s |
| K249 | tests/test_k249_close_slot_put.py: slot-flush foreign upload failure, close and fsync, 3 iterations each, no false 0 | 9 s | 11 s | 15 s |
| K252 | tests/test_k252_mounted.py: failed write -1 or true count; peer exact after flush (refuse and full arms) | 25 s | 27 s | 35 s |
| K363 | tests/test_k363_rebuild_bad_source.py: damaged source refused, control rebuilt | 6 s | 8 s | 10 s |

K249 runs as fsync and close with fresh work and out directories under TMPDIR (`efs-K249-<call>-*`, `k249-out-*`).

## Findings (red, not wired)

- K126 (row OPEN, blocks yes): unlink(f) returned EBUSY, a write through f was acknowledged, then the held unlink applied:
  the name f was removed after a failed unlink and a later acknowledged write; data kept under the other link. Source:
  src/server/raft_host.c:26023-26024 (link count above 1 skips the revision and size check). Three runs, `unlink-link` mode
  of tests/test_k121_dirop.py. nlink 1 (`unlink-solo`): RESULT B in three runs.
- K382 (OPEN): owner's clock 25 s ahead, B's open() waits 29.6 s; true clock 3.9 s (added 25.2 to 25.7 s, three runs). The
  owner's session is fenced by `efs-mgmt raft-session … fence <uuid>` before B's open. Host-run driver:
  scripts/evidence/k382/skewed_stage.py (not wired; red).
- K382 L30 note: the 60 s EIO in the earlier run is two 30 s attr-resume bounds
  (src/client/efs_fuse/delegation.c:1425-1446 and the resume at 1476, EIO print at 1486); not a recovery fence.
- MT (K374, K377, K376; scripts/evidence/mt/times_cells.py): red on devel, one run on nuc: K374 A's fstat st_mtime moved
  +1.111 s with no write; K377 utimensat to 2030 then write leaves st_mtime 1893456000 (+95,881,535 s from now); K376 with a
  process clock +1 h, st_mtime and st_ctime +3600 s. Host-run, not wired.
- K397 sixcut fsync budget (scripts/evidence/k397/sixcut_fsync_budget.py): host-run driver; an earlier run hit K106's own
  hand-over EIO; no verdict recorded.

## Checks and reproduction

- Commands per cell are the test's own `python3 tests/<name>.py` (or the scripts/evidence path above) with
  `TMPDIR=EFS_STORE_ROOT=/data1/efs/runs/c3`. Mounted cells need FUSE and an EFS_FAULTS=1 client.
- K121 strict exit: scripts/evidence/k121/strict_redcheck.py RUNNER (a no-op mutant named `sys.exit(2)` must not count as a kill).
  Not run in this session.
- Recipe check: `python3 tests/test_make_test_recipe.py` passes (1771 commands).

## Limits

- Budgets from eight copies on one host (nuc), not on xefs4-6 or amd.
- Guard cells assert the row's line only; they do not prove the row's full invariant.
