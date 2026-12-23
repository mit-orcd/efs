# K497 landing gate (Dec 23)

Row: [K497](../k/K497.md). Verdict: **PASS**, with one intermittent red and one arm not run, both below.

**Tested.** `claude/k497-landing` f000422713 (1c45efd7b merged with devel f3ef950d96; only `tests/budgets.tsv`
conflicted, both rows kept), beside devel f3ef950d96. This page is a later docs-only commit. Plain `make` builds on
ORCD fcstor hosts (RDMA on mlx5_0), three members and the client on one host; trees under
`~/orcd/scratch/efs/f000422713-k497g/`, stores `/data1/01/k497g-*`.

## The row's cell changed on devel

With [K498](../k/K498.md) on devel, the emptied first server started again **exits** ("has no member identity"), so the
original arm of `seed_cell.py` and `mkdir_cell.py` cannot run on either tree. The trigger of the row's title (a drive
missing at boot) no longer reaches the client loop; only the control arm (server stopped) applies, and it passes.

The loop is still reached when an operator runs `efsd --init-cluster` again on the emptied store and starts it (the
server's message says not to). Run by adding `c._first.discard(1)` before the second `c.start(1)` of both cells:

| Arm, mounted through member 2 | devel | branch |
|---|---|---|
| 2 files: `fsync()`, `close()` | `EIO` after 60.6 s and 30.6 s | ok, at most 0.3 s |
| `mkdir()`, 3 calls | `EBUSY` after 38.1 s, no directory | ok, 0.2 to 0.3 s |

## Gate

| Part | Result |
|---|---|
| `make -i test`, both trees, fcstor006, one after the other | branch 900 commands, devel 898 (the two K497 units). Same `NOTRUN` lines. One branch-only red: `test_member_view`, below |
| ThreadSanitizer, list entries that read `inode_rpc.c`, `node_cache.c` or a changed test, fcstor008 | 30 of 30, both K497 units pass |
| AddressSanitizer, the same rule | 13 of 13, both K497 units pass |
| K106 halted member, 20 s, fcstor003 | 0 errors on both; 11232 and 10488 operations; degraded acknowledgements 1502 and 1500 |
| K109 stalled member, four variants with `--keep` | pass on both (4/4, 2/2, 2/2, 1/1) |
| One of 4 members killed and restarted (`test_r6_k383_mounted_restart.py --members 4`) | PASS on both |

**Intermittent red.** `tests/test_member_view` failed "member 2 moved" (line 92) and "mount refuses a table the record
contradicts" (line 346) once, in the branch's `make -i test`. Alone it passed 20 of 20 on each tree, and passed under both
sanitizers. Probable cause, not shown: the test takes "another endpoint" as `ports[2] + 1000`, which can equal another
member's ephemeral port. The branch only adds one function to `node_cache.c` that this test does not call.

**Not run.** `K106_TRUNC=1` (not in this head; it comes with ae5a02d6d), RDMA two-host, network faults, POSIX suites.

## Reproduce

`make -j24` in each tree, then with `EFS_STORE_ROOT` on the data volume and `TMPDIR` local: `make -i test`;
`EFS_SAN_ONLY="<names>" bash tests/sanitizer_check.sh tsan` (and `asan`); the two `tests/test_k497_*.py` with
`EFS_TEST_TSAN=1`, then `EFS_TEST_SANITIZE=1 EFS_SANITIZE=1`. Cells: `scripts/evidence/k497/cells.sh`,
`scripts/evidence/k497/seed_cell.py`, `scripts/evidence/k497/mkdir_cell.py`; K109 as in
`scripts/evidence/k497/cells2.sh`. Kept until the merge: the run directories on the hosts above.
