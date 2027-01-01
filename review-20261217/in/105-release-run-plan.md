# 1.0.5.0 level 2 and release run: plan for the joined head (nothing started)

Jan 1, 2027. Replaces the earlier draft of this file. Nothing here starts a run; the scripts in
`scripts/evidence/level2-105/` are copies, not run.

## Heads and rulings

- **Joined head:** `1373b33dc8922804012c972326aa696ef49eebeb` (branch `claude/105-perf-join-trial`). It is not on devel
  yet. Devel is `0be44cf9ab` on this branch's base (`claude/105-runplan-2`).
- **Base of every diff:** tag `v1.0.4-alpha` (`eb7441bb28df`, the last release).
- **Rulings (checked at the joined head):** protocol 35 (`include/efs/protocol.h`), identity version 19
  (`src/server/member_store.c`, `IDENT_VERSION`), RDMA message version 2 (`include/efs/rdma_message.h`, `EFS_RMSG_VERSION`). POSIX: all five suites of the 1.0.4 level 2 (identity, posix-core, posix-extras, posix-2client,
  posix-durability), TCP and RDMA, about 2 minutes each in 1.0.4 (level 2 page, rows `posix-tcp` 1.9 min and `posix-rdma` 2.6 min).
- **One level 2, at the joined head.** The release run repeats nothing of level 2 that passes at the same source.
- **Hosts:** mounts only on fcstor003-006, fstor007, node9900, node9901. fcstor003, fcstor005, fcstor007 and fcstor008 are
  out while the performance series holds them (the tracker says which are free); fcstor004 and fcstor006 are the mount hosts to use then. RDMA only on fstor007 or node9900 (mlx5_0 is
  the device there; the 1.0.4 lists hard-coded `mlx5_2` and `172.16.223.59`, which are not these hosts). amd is soft RoCE
  (functional only) and is not used here. No tests on fcstor010. No nuc or xorinox long runs.

## What changed between v1.0.4-alpha and the joined head (src and include)

Source: `git diff --stat v1.0.4-alpha 1373b33dc8 -- src include`: 102 files, 7,001 insertions and 2,940 deletions
(include 17 files, src 85 files). The groups, with the files that carry them:

| path group | files (main ones) | mounted test that exercises it (TCP; RDMA form) |
|---|---|---|
| buffered write and flush | `src/client/write.c`, `put_window.c/.h`, `writer_state.c`, `data_commit.c`, `efs_fuse/write.c`, `efs_fuse/writeback.c`, `publication_writeback.c`; `include/efs/writer_ranges.h`, `writer_state.h`, `dirty_ranges.h` | `tests/test_k273_write_past_append.py` (TCP `EFS_TRANSPORT=tcp`; RDMA `EFS_TRANSPORT=rdma`, device to confirm: the test reads no device variable) |
| parked PUTs | `put_ticket_owner.c`, `publication_ack_owner.c`, `put_window.c` | `tests/test_k249_slot_put_mounted.py` (TCP and RDMA form, transport variable). The park itself is a unit only: `tests/test_k176_flush_park.py` (in make test-all) |
| direct and buffered read | `src/client/read.c`, `bufpool.c`, `efs_fuse/open.c` | buffered: `tests/test_k559_mounted.py` (TCP and RDMA form). Direct read: **GAP**, no mounted cell found; `tests/test_u1_flush_direct_mounted.py` is a direct write |
| metadata RPCs and create | `src/client/inode_rpc.c`, `ops.c`, `node_cache.c`, `efs_fuse/lookup.c`, `namespace.c`, `find_res.c`; `src/meta/meta_apply/create.c`, `attr.c`, `lanes.c`, `pins.c`, `rows.c`, `txn.c`, `metadata.c`, `query_*.c`, `session.c`, `delegation.c`; `src/server/raft_host.c`, `group_view.c`, `handler.c` | read side of metadata RPCs: `tests/test_k684_mounted.py` (TCP, RDMA form with device). Create: `scripts/evidence/rename-over-dir/window.py even create` (TCP, and RDMA with `EFS_TRANSPORT=rdma`) |
| directory rollups | `src/meta/meta_apply/mtime.c`, `readdir.c`, `rows.c` | mounted readdir after removals: `tests/test_k522_rewind_mounted.py` (TCP). **GAP**: rollup counts on a mount; the rollup code is covered by units only (`tests/test_k637_unlink_rollup.c`, a unit, in the TEST_BINS list of the Makefile) |
| full store | `src/server/store.c`, `put_upload.c`, `put_fence.c`, `store_nvme.c`, `reclaim.c`; client `write.c` refusal path | `tests/test_k625_refused_append.py` (TCP; RDMA form `EFS_TRANSPORT=rdma`, device to confirm) |
| member restart and store open | `src/server/member_store.c`, `store.c`, `efsd.c`, `cluster.c`, `raft_disk.c`, `raft_log.c`, `src/raft/*`, `src/kv/kv_snap.c`, `kv_lsm.c`, `kv_compact.c`; `include/efs/raft.h`, `kv_*.h` | member restart mounted: `tests/test_r6_k383_mounted_restart.py --members 4` and `--members 6` (TCP). RDMA restart: **GAP**. Store open of 1.0.4 stores: release-run refusal cell (below), not a mounted cell |
| RDMA segmented transfer | `src/common/rdma.c`, `rdma_message.c`; `include/efs/rdma.h`, `rdma_message.h` | **GAP** as a mounted cell. Units: `tests/test_rdma_segmented.c` (needs a device; in the Makefile's TEST_BINS; whether make test-all on fstor007 runs it with a device is not checked). Covered in part by the RDMA rows above (each RDMA mounted row moves data over RDMA) |
| unmount | `src/client/efs_fuse/main.c`, `release.c`, `ll_run.c`; `src/meta/session.c`; `include/efs/session.h` | `tests/test_k614_second_signal.py TERM` and `HUP` (TCP, gdb at the destroy hook); `tests/test_k109_stalled_member_unmount.py` (TCP). Unmount during heavy writes under tsan: **GAP** (see below) |
| all paths (wire and protocol) | `include/efs/protocol.h` (35), `src/common/protocol.c`, `publication_ack.c`, `include/efs/opid.h`, `src/common/metrics.c` | covered by the five POSIX suites (TCP and RDMA) and by make test-all |

Rows of `scripts/evidence/level2-105/paths-tcp.list` (13), `paths-rdma.list` (7) and `k106.list` (1) hold the commands of
the table; `paths.list` is all of them in one file. Each row runs with `rows.sh` (`level2-104/rows.sh`).

## Level 2 at the joined head (one run; parts in lanes)

| part | command | host class | ceiling (min) | expected (source) | lane |
|---|---|---|---|---|---|
| L2-1 build and `make test-all` | `bash scripts/evidence/level2-105/p1.sh 1373b33dc8 fstor007 [--small]` (`--small`: `tests/test_make_test_recipe.py` only) | mount host, no RDMA needed | 60 | 27.0 min for `make test-all` on fstor007, level 2 1.0.4 page (FAIL there on K208, K690) | A |
| L2-2 ThreadSanitizer list, whole | `bash scripts/evidence/level2-105/p3.sh 1373b33dc8 node9900` | x86 with libtsan (node9900) | 20 | 816 s list plus build, candidate_groups `SANT` (node9900, Nov 26) | B |
| L2-3 AddressSanitizer list, whole | `bash scripts/evidence/level2-105/p2.sh 1373b33dc8 node9900` | any host; run after L2-2 on node9900 to keep one build | 15 | 510 s list plus 68 s build, `SANA` | B |
| L2-4 POSIX, TCP, five suites | `bash scripts/evidence/level2-104/posix.sh 1373b33dc8 tcp <RUNDIR> <MOUNTROOT>` | mount host | 10 | 1.9 min, 1.0.4 level 2 | B |
| L2-5 POSIX, RDMA, five suites | `bash scripts/evidence/level2-104/posix.sh 1373b33dc8 rdma <RUNDIR> <MOUNTROOT> mlx5_0 <RDMA_IP>` | RDMA host: node9900 (after L2-4) | 10 | 2.6 min, 1.0.4 level 2 | B |
| L2-6a mounted paths, TCP, 13 rows | `RDMA_DEV= RDMA_IP= bash scripts/evidence/level2-105/host.sh 1373b33dc8 /data1/efs/runs/lvl2-tcp scripts/evidence/level2-105/paths-tcp.list` | mount host, node9901 | 25 | about 0.1 min per row (1.0.4 rows r01-r11 on fcstor003: 52 s for 11); test time for the rest is not measured | C |
| L2-6b mounted paths, RDMA, 7 rows | `RDMA_DEV=mlx5_0 RDMA_IP=<IP> bash scripts/evidence/level2-105/host.sh 1373b33dc8 <RUNDIR> scripts/evidence/level2-105/paths-rdma.list` | RDMA host, fstor007 after L2-1 | 25 | 0.1 min per RDMA row (1.0.4 level 2, fstor007-mgmt k136) except `member-stop-rdma` (held up to 60 s) | A |
| L2-7 K106 (30 runs) | `bash scripts/evidence/level2-105/host.sh 1373b33dc8 <RUNDIR> scripts/evidence/level2-105/k106.list` | mount host, fcstor004 | 25 | 1,125 s for 30 runs (candidate_groups K106, node9900 dry run Nov 26); row limit 1800 s | D |
| L2-8 one member stopped | `member-stop-tcp` (in paths-tcp.list) and `member-stop-rdma` (paths-rdma.list) | mount host (TCP); RDMA host | 10 | held at most 60 s (held_put.py); no timed figure | C, A |
| L2-9 K109 | `tests/test_k109_stalled_member_unmount.py` (in paths-tcp.list) | mount host | 15 | **not measured**; its own docstring: three unmounts under 5 s and a 15 s fence | C |
| L2-10 held-COMMIT cell | **GAP**: the cell ran from `node9900:/data1/efs/runs/lvl2` (log `commit-hold2.log`) and its script is not in the repo. Copy it into `scripts/evidence/level2-105/` before the run (see gaps) | node9900 | 10 | one run at `bb234b9d88d4`, about 5.4 s `fsync()` (K683 row) | B (after L2-2) |
| L2-11 unmount during heavy writes, efs-fuse under tsan | **GAP**: no cell in the repo. Build efs-fuse with `-fsanitize=thread` as tests/sanitizer_check.sh does, then write the cell | fcstor006 or node9901 | 20 | not measured | D (after L2-7) |

Lanes (they run at the same time; each lane is one host, in the order shown):
- **A (fstor007):** L2-1 (27 min) → L2-6b (RDMA rows, about 5 min) → L2-8 RDMA. About 35 min.
- **B (node9900):** L2-2 (about 15) → L2-3 (about 10) → L2-4 (2) → L2-5 (3) → L2-10 (gap). About 30 min.
- **C (node9901):** L2-6a (TCP, 13 rows) → L2-8 TCP → L2-9 (K109). About 20 min plus K109 (not measured).
- **D (fcstor004):** L2-7 (K106, about 19 min) → L2-11 (gap, tsan unmount). About 20 min plus the gap.

Shortest wall: about 35 min, set by lane A (make test-all). Moving L2-6b to node9900 after L2-5 would make lane B longer
(about 33 min); keep lane A.

## Release run (only what level 2 does not hold)

Level 2 holds the sanitizer lists, make test-all, the POSIX suites and the mounted rows. So the release run has:

| part | command | host class | ceiling (min) | note |
|---|---|---|---|---|
| R-1 docs and static lines | `make docs-check` on the commit | Mac | not measured | the 1.0.4 run's step 0 |
| R-2 old-store refusal (D265) | `EFS_OLD_DIR=<built 1.0.4 tree> python3 scripts/evidence/k398/refuse_old_store.py` from the joined tree's root, after `make tests/test_k88_chunk_hints` in the 1.0.4 tree | any member host, no mount, no RDMA, no root: fcstor006 | 15 | not measured; the 1.0.4 old-store cell (`upgrade104/part.sh`, 10 min) is not run: it tested 1.0.3 stores, which D265 now refuses |

Release-run parts do not start before the reviewer's read of the joined head and the tech lead's word.

### Does refuse_old_store.py take a built 1.0.4 tree?

Yes, with no code change needed to run it. It takes `EFS_OLD_DIR` as any built tree with `efsd`, `efs-mgmt` and
`tests/test_k88_chunk_hints`. It starts three members of the old build, writes files through the old tree's
`test_k88_chunk_hints`, stops them, starts the new efsd on the same stores, and asserts for each member: exit 1 and
"identity.bin is of another version" (1.0.4 stores: 16, this build reads 19, D265). Then it starts the old build again
and writes. The 1.0.4 tree has `--init-cluster`, so the default `EFS_OLD_INIT=1` is right. Before the run:
build `make tests/test_k88_chunk_hints` in the 1.0.4 tree (the script does not build it). Its docstring still says
"1.0.0-alpha or a 1.0.1 candidate" and "1.0.2"; that text is wrong for this use and may change later (not changed now).

## Gaps (a path or a part without a test or a command)

1. **Held-COMMIT cell script.** The cell that passed at `bb234b9d88d4` is not in the repo. `tests/k683_commit_wait.py`
   (the K683 unit) is a simulation: "No daemon or sockets" (its docstring). So the refused-dial branch of K683 is
   **not** covered by a mounted or daemon test; the earlier note calling it the unit's branch is right, but the unit
   uses no real connection. The level 2 copy of the cell must be taken from `node9900:/data1/efs/runs/lvl2`, which this
   plan has not read (no host access here).
2. **Unmount during heavy writes under tsan:** no cell. Needs writing.
3. **Direct read** on a mount: no cell.
4. **Directory rollups** on a mount: units only.
5. **RDMA segmented transfer** as a mounted cell: units only (`tests/test_rdma_segmented.c`).
6. **RDMA restart of a member** (`test_r6_k383_mounted_restart.py`): TCP only.
7. **RDMA device variables:** `test_k273`, `test_k625`, `test_k522`, `test_k109` read no device variable; their RDMA forms
   need a check on the host before the run.
8. **K109 and member-stop duration:** not measured; the ceilings are guesses (15 and 10 minutes).
9. **The 1.0.4 POSIX list:** the level 2 page names five suites; D268 said four. This plan uses five, per the ruling.
10. **The earlier plan's host claims** (p2 on fcstor006, p3 as "checker lists"): wrong. p2 is the AddressSanitizer list
    (default host fcstor004 in the copied script) and p3 is the ThreadSanitizer list (node9900). Both are now level 2.

## Scripts that need a 1.0.5.0 copy

Files that carry a hard-coded SHA, release or host, with the copy made (`scripts/evidence/level2-105/`):

| file (1.0.4) | hard-coded | copy | status |
|---|---|---|---|
| `gate101/p1.sh` (make test-all) | default host node9901; part name; ceiling | `level2-105/p1.sh COMMIT HOST [--small]` | written, `bash -n` clean |
| `gate101/p2.sh` (ASan list) | default host fcstor004 | `level2-105/p2.sh COMMIT HOST [--small]` | written, `bash -n` clean |
| `gate101/p3.sh` (TSan list) | default host node9900 | `level2-105/p3.sh COMMIT HOST [--small]` | written, `bash -n` clean |
| `level2-104/host.sh` (rows driver) | `R=/data1/05/104l2-c60d`, mount `/tmp/efs/mounts/104l2`, `104l2` branch | `level2-105/host.sh COMMIT RUNDIR LIST` with `RDMA_DEV`, `RDMA_IP` from the environment | written, `bash -n` clean |
| `level2-104/gen.py` (A and C lists) | 1.0.4 byhand page, `172.16.223.59`, `mlx5_2`, row numbers | not copied: level 2 at 1.0.5.0 uses `paths.list` instead | n/a |
| `level2-104/p1x.sh`, `k208_control.py` | fstor007; 1.0.4 SHAs and `fa53680e6cfe` | not copied: not in the level 2 list (K629 items, K208 control) | n/a |
| `level2-104/posix.sh`, `rows.sh` | none (takes SHA, tag, host as arguments) | not copied; used as they are | n/a |
| `gate101/common.sh` | none | not copied; the copies source `../gate101/common.sh` | n/a |
| `upgrade104/part.sh`, `cell.py` | 1.0.3 store, `cb0b11071875`, 1.0.4 SHA | not copied: replaced by R-2 | n/a |

The 1.0.5.0 copies use the same `gate_main` tracker gating as 1.0.4. For a release run, `GATE_RELEASE` must be set to
the release commit; level 2 is a TRIAL (no `GATE_RELEASE`).

## Schedule

Start order: L2-1 (A), L2-2 and L2-4 (B), L2-6a (C), L2-7 (D) at once. R-2 on fcstor006 when it is free. Then the
lanes in the table. Sum of ceilings on the critical path: 60 min (lane A worst case).

## Not done in this plan

- No host was used. Nothing was run. No script was changed (only copies were written).
- Protocol 35, identity 19 and RDMA message version 2 were read from the source at `1373b33dc8`, not from a run.
