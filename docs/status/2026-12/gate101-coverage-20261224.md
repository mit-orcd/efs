# 1.0.1 gate: which part runs each "not run" item

Dec 24, 2026. Read from the scripts, not from the gate page. Read at:

| What | Commit |
|---|---|
| devel (release notes, [freeze page](alpha-1.0.1-freeze-20261223.md), K rows, `scripts/evidence/gate101`) | `150e406b47` |
| `claude/compat101-hosts` (the script that parts 8 and 8b run) | `a397e171a6` |
| `claude/k475-takeover-run` (part 9's script, not on devel) | `413f32991a` |

Nothing was run on a host. "Part 1 runs it" means the test is in the command list that `make -n` prints on the Mac.

## Read this first

1. **Part 7 runs one row, K488.** `p7.sh` marks every other row NOTRUN, whatever `part7-rows.tsv` says, and then exits 3.
   So part 7 cannot pass as written, and the mounted cells that the freeze page promises for K508, K501 and K465 with K518
   are run by no part.
2. **Part 9 is a stub at this devel.** `p9.sh` exits 3 until `scripts/evidence/k475/takeover.sh` is in the checkout that
   `p9.sh` runs from.
3. **Part 8b reports itself as part 9.** `p8b.sh` runs `gate.sh 9` from `claude/compat101-hosts`, which writes
   `RESULT p9 …`. The fix that writes `p8b` (`7d247e25b6`) is on devel only. `collect_results.py` expects `p8b`.
4. **No part runs a group named K387C or K398C.** The only group a part runs is K106 (`p6c.sh`).

## Scripts and commands

All in `scripts/evidence/gate101/`, run as `bash pN.sh COMMIT` (parts 8, 8b and 9 from the Mac).

| Part | What the script runs |
|---|---|
| 1 `p1.sh` | `EFS_TEST_TARGET=test-all bash scripts/make_test_summary.sh` (`test`, `test-long`, `test-slow`), plain build |
| 2 `p2.sh` / 3 `p3.sh` | `bash tests/sanitizer_check.sh asan` / `tsan` |
| 6b `p6b.sh` | `k22-snapshot-import-1gib` of `task-ey/controller/h/tcp-h15.cmds`: `scripts/evidence/k22/k22_snapshot_import.sh`, fault build, `EFS_RAFT_DBG=1` |
| 7 `p7.sh` | `K106_META=1 K106_QUOTA=16G python3 tests/test_k106_halt_fsync_live.py`, once |
| 8 `p8.sh` | `compat101/gate.sh 8`: `populate`, `copy`, `refuse ra new old`, `refuse rb old new`, `joiner rc`, `dnew dn` |
| 8b `p8b.sh` | `compat101/gate.sh 9`: `populate`, `copy`, `dnew dn`, `kill9 kl` |
| 9 `p9.sh` | `scripts/evidence/k475/takeover.sh COMMIT` (stub today) |

## Release notes (`docs/release-notes/alpha-1.0.1.md`)

"Asserted": the step fails without it. "Printed": it is in the run's log and a person has to read it.

| Line | Item | Part |
|---|---|---|
| 23 | Upgrade: a stopped 1.0 cluster opens with every entry equal | 8 (`dnew dn`) and 8b (`dnew dn`), TCP; asserted |
| 23 | The same over RDMA | none as called: TCP unless the caller exports `CELL_TRANSPORT=rdma CELL_RDMA_OK=1` |
| 26-39, no mark (line 5 covers it) | Fence after a killed mount | 8b (`kill9 kl`); asserted |
| 45 | New mount beside one 1.0 server: `refused protocol` line | 8 (`joiner rc`); asserted |
| 45 | The second line, `Cluster does not support client protocol 27` | 8 (`joiner rc`); printed |
| 52-54 | `declaration: refused the server at ADDR` from a mount given the **old** server's address | none: every refused mount uses the first server's address |
| 54 | The same line and "Could not discover" from a new mount on 1.0 servers | 8 (`refuse rb old new`); printed |
| 56-61 | `efs-mgmt status` shows the old server DOWN, DEGRADED, with the reason line | none: the step that prints this status (`alone`) is not in `gate.sh 8` |
| 84 | 1.0.1 mount on 1.0 servers says "upgrade the servers" | 8 (`refuse rb old new`); printed |
| 112 | [K508](../k/K508.md) on the final build | none for the mounted cell (`k508/plain_full_disk.py`, needs efs4). Units `test_k508_*`: 1 |
| 134 | [K514](../k/K514.md), "gate for the long tests" | 1 (`test_k500_stuck_whole.py`, `test_k122_report_loop.py`) |
| 164 | [K475](../k/K475.md): DEGRADED with "Not storing" or "Silent" | 9, stub today. Its cell asserts these words |
| 174 | [K498](../k/K498.md), "gate for the long tests" | 1 (`test_k498_init_once.py`, `test_k498_unformed_inbox.py`, `test_k494_empty_roots.py`) |
| 177 | [K503](../k/K503.md) mounted snapshot test | 1 (`test_k22_snapshot_import.py`, default sizes) and 6b (512 MiB window); the RSS bound is asserted |
| 192 | [K398](../k/K398.md) on the final build | 1 (`test_k398_reformat.py`) |
| 253 | [K531](../k/K531.md) (not landed) | none |
| 273 | "The release gate" | all parts |

### Printed lines: what to grep for

The run's `log.txt` on the mount host (`~/orcd/scratch/efs/gate101/<commit12>/p8/<run>/log.txt`). Fixed strings, so `grep -F`.
None of these was run. The `declaration:` line goes through `efs_telemetry_log()`; whether it reaches stderr in a mount
that is still starting was not checked.

| Line of the notes | Step in the log | Grep for |
|---|---|---|
| 45, second line | `joiner rc`, after "what it printed" | `Cluster does not support client protocol` |
| 54, 84 | `refuse rb old new`, after "what efs-fuse printed, attempt 1" | `declaration: refused the server at`, `upgrade the servers`, `Could not discover cluster from any bootstrap node` |
| [K523](../k/K523.md), released 1.0 mount | `refuse ra new old`, same place | `Could not discover cluster from any bootstrap node` |

Not counted as gate items: "calculated", "not measured" and "not tested" in the known limits, and line 154 (K473, not landed).

## Rows the release names, with something owed at the gate

| Row | Owed | Part |
|---|---|---|
| [K387](../k/K387.md) | group K387C (`scripts/evidence/k387/gate.sh`) | **none**. Its units: 1 |
| [K398](../k/K398.md) | group K398C; 1.0 beside 1.0.1 | 1 (the group's test); 8 |
| [K465](../k/K465.md), [K518](../k/K518.md) | release gate: frozen cell, load pairs | none (`k518/test_k518_frozen_cell.py`, `k465/pair_load.sh`). Units: 1; `test_k465_read_cap.py` also 2, 3 |
| [K470](../k/K470.md) | release gate | unit `test_k470_open_real.py`: 1, 2, 3. Mounted `k470/mounted_busy.py`: none |
| [K475](../k/K475.md) | take-over on distinct hosts, RDMA | 9, stub today. `tests/live/k475_silent_live.py`: none |
| [K482](../k/K482.md), [K485](../k/K485.md) | release gate | unit `test_k485_unreported_base.py`: 1. `k485/mounted_loops.py`: none |
| [K484](../k/K484.md) | release gate | **none**: `tests/test_k484_mount_full.py` is its only test and is not in `make` |
| [K488](../k/K488.md) | frozen-member cell; time of one `stat()` beside 1.0 | cell: 7. The time beside 1.0: none |
| [K491](../k/K491.md) | release gate | 1 (`test_k491_discard_gap.py`, `test_k403_discard_unit.py`) |
| [K494](../k/K494.md), [K500](../k/K500.md), [K514](../k/K514.md) | `test-long` on the head of the cut | 1; K500's `k171_progress` under ASan: 2 |
| [K497](../k/K497.md) | release gate | units `test_k497_*`: 1. `k497/seed_cell.py`, `mkdir_cell.py`: none |
| [K501](../k/K501.md) | release gate | unit `test_k501_after_answer.py`: 1. `tests/test_k501_mounted.py`: none |
| [K502](../k/K502.md) | first half, with K387 | unit `test_node_waiter_cut.py`: 1, 2, 3 |
| [K503](../k/K503.md) | create rate and compaction time beside devel, host held alone | none |
| [K508](../k/K508.md) | the same mounted cell on the final head | none |
| [K511](../k/K511.md) | release gate | 1 (`test_k485_unreported_base.py`, `test_k38_stale_span_replay.py`) |
| [K520](../k/K520.md) | the unlock part runs again with the gate | **none**: `k520/waiters.py` is in no part |
| [K523](../k/K523.md) | the lines both sides print | 8: the member's log line asserted, the mount's line printed |

## "NOTRUN, known" on the freeze page

| Item | Part |
|---|---|
| `tsan_tsd_destructor` | 3 runs it; NOTRUN by the toolchain |
| `test_cluster_stop.py`, `test_rdma_memcheck.py` | 1 runs them; NOTRUN on a host without the scripts or the header |
| `k249`, `k252` "need the fault build" | 1 runs them plain; part 1b (added Dec 24, wave 1943) runs them and the other fault-build tests, 54 commands |

Part 6 on the freeze page also names K108, K109, K111 and K113: `p6a.sh` and `p6b.sh` run the two K22 rows,
`p6d.sh` K109, `p6e.sh` K111. No script names K108 or K113.

## Promised by the freeze page or a row, run by no part

"Promised" is the freeze page's part 7 ("one cell for each row of the list above"), its part 6, or a row's own "owed".
Answer each line with a part, or withdraw the promise with a reason.

| Row | What no part runs | What a part does run |
|---|---|---|
| [K108](../k/K108.md), [K113](../k/K113.md) | no part 6 script names them | the two K22 rows of the SIT group (6a, 6b) |
| [K249](../k/K249.md), [K252](../k/K252.md) | their tests with the fault build | 1, plain build, NOTRUN |
| [K387](../k/K387.md) | group K387C (`k387/gate.sh`) | units (1) |
| [K399](../k/K399.md) | the mounted face (no hook yet); group K399C (the row calls it a placeholder that exits 1) | `test_follower_bound` (1) |
| [K465](../k/K465.md), [K518](../k/K518.md) | the mounted frozen cell, red before the fix; the load pairs | units (1, 2, 3) |
| [K470](../k/K470.md) | `k470/mounted_busy.py` | unit (1, 2, 3) |
| [K473](../k/K473.md) (not landed) | no cell in any part | |
| [K475](../k/K475.md) | the take-over (9 is a stub at this devel); `tests/live/k475_silent_live.py` | |
| [K482](../k/K482.md), [K485](../k/K485.md) | `k485/mounted_loops.py` | unit (1) |
| [K484](../k/K484.md) | `tests/test_k484_mount_full.py` | nothing |
| [K488](../k/K488.md) | time of one `stat()` with a member frozen, beside 1.0 | the cell (7) |
| [K497](../k/K497.md) | `k497/seed_cell.py`, `mkdir_cell.py` | units (1) |
| [K500](../k/K500.md) | `k500/forced.py` | units (1) |
| [K501](../k/K501.md) | the mounted cell `tests/test_k501_mounted.py`, red before the fix | unit (1) |
| [K503](../k/K503.md) | create rate and compaction time beside devel | snapshot test (1, 6b) |
| [K508](../k/K508.md) | the mounted cell `k508/plain_full_disk.py`, red before the fix | units (1) |
| [K520](../k/K520.md) | `k520/waiters.py` | nothing |
| [K531](../k/K531.md) (not landed) | no cell in any part | |

Rows of the list whose test a part does run are not above: K398, K474, K491, K494, K498, K502, K511, K514.

## Check again at the final head

```bash
grep -n 'row" != K488' scripts/evidence/gate101/p7.sh
```

```bash
git cat-file -e HEAD:scripts/evidence/k475/takeover.sh && echo part 9 has its script
```

```bash
grep -n 'name=8b' scripts/evidence/compat101/gate.sh; git show claude/compat101-hosts:scripts/evidence/compat101/gate.sh | grep -c name=8b
```
