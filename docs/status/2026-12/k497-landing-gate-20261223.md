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
server's message says not to; this is what a plain start did before K498). Both cells now do that (one line,
`c._first.discard(1)`, committed after the gate; the cells now also exit 1 when a call fails). Run on fcstor006:

| Arm, mounted through member 2 | devel | branch |
|---|---|---|
| 2 files: `fsync()`, `close()` | `EIO` after 60.6 s and 30.6 s | ok, at most 0.3 s |
| `mkdir()`, 3 calls | `EBUSY` after 38.1 s, no directory | ok, 0.2 to 0.3 s |
| Mount log, lost-reply retries (2 files / `mkdir`), all to member 1 | 287 / 172 | 7 / 10 |

The emptied server's own log says "the cluster is not formed ... closing" for each.

## Gate

| Part | Result |
|---|---|
| `make -i test`, both trees, fcstor006, one after the other | branch 900 commands, devel 898 (the two K497 units). Same `NOTRUN` lines. One branch-only red: `test_member_view`, below |
| ThreadSanitizer, list entries that read `inode_rpc.c`, `node_cache.c` or a changed test, fcstor008 | 30 of 30, both K497 units pass |
| AddressSanitizer, the same rule | 13 of 13, both K497 units pass |
| K106 halted member, 20 s, fcstor003 | 0 errors on both; 11232 and 10488 operations; unmount counts `no-spare` 3700 and 3489, `unreachable` 0; every printed degraded line (rate-capped) names node 3 |
| K109 stalled member, four variants with `--keep` | pass on both (4/4, 2/2, 2/2, 1/1) |
| One of 4 members killed and restarted (`test_r6_k383_mounted_restart.py --members 4`) | PASS on both |

**Full lists, afterwards (fcstor006, branch).** ThreadSanitizer 150 entries: 149 PASS, `tsan_tsd_destructor` NOTRUN (the
toolchain cannot show its case; the gate counts it as failed). AddressSanitizer 158 of 158. `k106_accept_starved` under
ThreadSanitizer, 10 runs a tree: branch 10 of 10 (and once in the full list), devel 9 of 10, the red one `fsync()` `EIO`
after 32.8 s and 37.8 s (the known red, [K387](../k/K387.md)). No `Aborted` or core dump in either `make -i test`.

**Intermittent red.** `tests/test_member_view` failed "member 2 moved" (line 92) and "mount refuses a table the record
contradicts" (line 346) once, in the branch's `make -i test`. Alone it passed 20 of 20 on each tree, and passed under both
sanitizers. **Cause shown, afterwards.** The test took its "other endpoint" as `ports[2] + 1000`, which can be another
member's ephemeral port; the record then has a duplicate endpoint. Forced on devel fc7ac42ce0 (member 3 bound to that
port): the same two checks fail and no other (line 346 prints as 347, one line added above it). Repaired in the test
only (port 1, never a listener); 20 of 20 on the K398 join and on devel with the same repair.

**Not run.** `K106_TRUNC=1` (not in this head; it comes with ae5a02d6d), RDMA two-host, network faults, POSIX suites.

## Reproduce

`make -j24` in each tree, then with `EFS_STORE_ROOT` on the data volume and `TMPDIR` local: `make -i test`;
`EFS_SAN_ONLY="<names>" bash tests/sanitizer_check.sh tsan` (and `asan`); the two `tests/test_k497_*.py` with
`EFS_TEST_TSAN=1`, then `EFS_TEST_SANITIZE=1 EFS_SANITIZE=1`. Cells: `scripts/evidence/k497/cells.sh`,
`scripts/evidence/k497/seed_cell.py`, `scripts/evidence/k497/mkdir_cell.py`; K109 as in
`scripts/evidence/k497/cells2.sh`. Kept until the merge: the run directories on the hosts above.

## Joined with K398 (the head to land)

`claude/k497-landing` 61f1eb1c82 = the above, the test repair, and `claude/k398-landing` 6544d441c4 with devel
fc7ac42ce0 (only `tests/budgets.tsv` conflicted, both rows kept), beside devel fc7ac42ce0:

| Part | Result |
|---|---|
| `make -i test` (fcstor006 join, fcstor005 devel) | 896 and 890 commands (the K398 and K497 units); no ignored or aborted line on either; `NOTRUN`/`SKIP` lines identical |
| TSan, entries reading `inode_rpc.c`/`node_cache.c`/K398 files, plus `k106_accept_starved`, `k109_stalled_member` (fcstor004) | 32 of 32, K497 units pass |
| ASan, the same | 15 of 15, K497 units pass |
| Cells (fcstor003): K106, K109, one of 4 killed | pass on both; K106 0 errors, 11252 and 11136 operations |
| K497 seed and `mkdir` cells | join PASS; devel FAIL (`fsync()`/`close()` `EIO`, `mkdir()` `EBUSY`) |
| `tests/test_k398_{reformat,six_member,fsync_mounted,mount_beside}.py` | 4 of 4 PASS |
| `make docs-check`, `tests/test_make_test_recipe.py` | pass |

## Joined with the K465/K470 pair (current join)

`claude/k497-landing` fa677e19be = `claude/pair-k470-landing` 2308ffb39d (on K398) with K497; no conflict. Over the pair,
`src` differs only by K497 (`client_internal.h`, `inode_rpc.c`, `node_cache.c`). Gate run on c3bfd47ee0 (same code; the
later commit is the pair's sanitizer catalogue count), devel fc7ac42ce0 beside it:

| Part | Result |
|---|---|
| `make -i test` (fcstor006) | 904 commands; two ignored lines, both the pair's harnesses, below; devel had none; `NOTRUN`/`SKIP` lines identical |
| TSan / ASan, entries by name (fcstor004) | 32 of 33 and 15 of 16; the one red is `k410_setattr_busy`; the K497 units pass |
| K106, K109, one of 4 killed (fcstor003) | pass on both; K106 0 errors, 10172 and 10328 operations |
| K497 seed and `mkdir` cells | join PASS; devel FAIL |
| K398's four long tests | 4 of 4 PASS |
| `make docs-check`, `tests/test_make_test_recipe.py` | pass |

**Red, not K497's.** `tests/test_k410_setattr_busy.py` and `tests/test_k518_lock_window.py` do not compile: implicit
declaration of `LL_REPLACED`. `test_k410_setattr_busy.py` fails the same way on 2308ffb39d alone (the pair without K497);
it passed on the join of K398 and K497 without the pair. The repair belongs to the pair's branch.
