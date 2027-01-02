# 1.0.5.0 level 2 and release run: plan for the joined head

Level 2 ran at `43eac116e879534960188d9a68ce58ce1ae5e3a6`, not at the id in the commands below; results:
[level2-105-results.md](../../docs/status/2027-01/level2-105-results.md). The release run's result is on the same page.

Jan 1, 2027. Replaces the earlier draft of this file. Nothing here starts a run. Of `scripts/evidence/level2-105/`, the
cells (`*.py`) and `host.sh` ran once as trials on node9900; `p1.sh`, `p2.sh` and `p3.sh` are copies, not run.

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
| direct and buffered read | `src/client/read.c`, `bufpool.c`, `efs_fuse/open.c` | buffered: `tests/test_k559_mounted.py` (TCP and RDMA form). O_DIRECT and plain read: `level2-105/paths_io.py` (TCP and RDMA; both run the same client path, every regular open is FOPEN_DIRECT_IO) |
| metadata RPCs and create | `src/client/inode_rpc.c`, `ops.c`, `node_cache.c`, `efs_fuse/lookup.c`, `namespace.c`, `find_res.c`; `src/meta/meta_apply/create.c`, `attr.c`, `lanes.c`, `pins.c`, `rows.c`, `txn.c`, `metadata.c`, `query_*.c`, `session.c`, `delegation.c`; `src/server/raft_host.c`, `group_view.c`, `handler.c` | read side of metadata RPCs: `tests/test_k684_mounted.py` (TCP, RDMA form with device). Create: `scripts/evidence/rename-over-dir/window.py even create` (TCP, and RDMA with `EFS_TRANSPORT=rdma`) |
| directory rollups | `src/meta/meta_apply/mtime.c`, `readdir.c`, `rows.c` | readdir after removals: `tests/test_k522_rewind_mounted.py` (TCP and RDMA). Query-index totals on a mount (`.efs/.query` stats, `src/meta/query_disk.c`), readdir, stat: `level2-105/paths_io.py`. The `src/meta/metadata.c` rollups: units only (`tests/test_k637_unlink_rollup.c`) |
| full store | `src/server/store.c`, `put_upload.c`, `put_fence.c`, `store_nvme.c`, `reclaim.c`; client `write.c` refusal path | `tests/test_k625_refused_append.py` (TCP; RDMA form `EFS_TRANSPORT=rdma`, device to confirm) |
| member restart and store open | `src/server/member_store.c`, `store.c`, `efsd.c`, `cluster.c`, `raft_disk.c`, `raft_log.c`, `src/raft/*`, `src/kv/kv_snap.c`, `kv_lsm.c`, `kv_compact.c`; `include/efs/raft.h`, `kv_*.h` | member restart mounted: `tests/test_r6_k383_mounted_restart.py --members 4` and `--members 6` (TCP and RDMA). Store open of 1.0.4 stores: release-run refusal cell (below), not a mounted cell |
| RDMA segmented transfer | `src/common/rdma.c`, `rdma_message.c`; `include/efs/rdma.h`, `rdma_message.h` | **GAP** as a mounted cell: not shown by `paths_io.py`. A send is split when it exceeds the frame (`src/common/rdma.c`, `efs_rdma_send_frame`; `physical=86016` in the mount log); a data fragment of a 128 KiB chunk is 64 KiB. Units: `tests/test_rdma_segmented.c` (needs a device; whether make test-all on fstor007 runs it with a device is not checked) |
| unmount | `src/client/efs_fuse/main.c`, `release.c`, `ll_run.c`; `src/meta/session.c`; `include/efs/session.h` | `tests/test_k614_second_signal.py TERM` and `HUP` (TCP, gdb at the destroy hook); `tests/test_k109_stalled_member_unmount.py` (TCP); SIGTERM during writes with efs-fuse under tsan (`client.sh stop` refuses a mount in use): `level2-105/tsan_unmount.py` |
| all paths (wire and protocol) | `include/efs/protocol.h` (35), `src/common/protocol.c`, `publication_ack.c`, `include/efs/opid.h`, `src/common/metrics.c` | covered by the five POSIX suites (TCP and RDMA) and by make test-all |

Rows of `scripts/evidence/level2-105/paths-tcp.list` (13), `paths-rdma.list` (11), `k106.list` (K106 and K109) and
`n9900.list` (2) hold the commands; `paths.list` is all of them in one file. Each row runs with `rows.sh`
(`level2-104/rows.sh`) in the built tree; `host.sh` exports `$L105` (its own directory: send that commit's `scripts` too)
and `$RUNDIR`. RUNDIR must be `/data1/efs/runs/<run>` or `/data1/NN/<run>` (`tests/store_root.py`).

## Level 2 at the joined head (one run; parts in lanes)

| part | command | host class | ceiling (min) | expected (source) | lane |
|---|---|---|---|---|---|
| L2-1 build and `make test-all` | `bash scripts/evidence/level2-105/p1.sh 1373b33dc8 node9900 [--small]` (`--small`: `tests/test_make_test_recipe.py` only) | mount host, no RDMA needed | 60 | 27.0 min for `make test-all` on fstor007, level 2 1.0.4 page (FAIL there on K208, K690) | B |
| L2-2 ThreadSanitizer list, whole | `bash scripts/evidence/level2-105/p3.sh 1373b33dc8 fstor007` | x86 with libtsan | 20 | 816 s list plus build, candidate_groups `SANT` (node9900, Nov 26) | A |
| L2-3 AddressSanitizer list, whole | `bash scripts/evidence/level2-105/p2.sh 1373b33dc8 fstor007` | any host; after L2-2 | 15 | 510 s list plus 68 s build, `SANA` | A |
| L2-4 POSIX, TCP, five suites | `bash scripts/evidence/level2-104/posix.sh 1373b33dc8922804012c972326aa696ef49eebeb tcp <RUNDIR> <MOUNTROOT>` | mount host | 10 | 1.9 min, 1.0.4 level 2 | B |
| L2-5 POSIX, RDMA, five suites | `bash scripts/evidence/level2-104/posix.sh 1373b33dc8922804012c972326aa696ef49eebeb rdma <RUNDIR> <MOUNTROOT> mlx5_0 <RDMA_IP>` | RDMA host: node9900 (after L2-4) | 10 | 2.6 min, 1.0.4 level 2 | B |
| L2-6a mounted paths, TCP, 13 rows | `RDMA_DEV= RDMA_IP= bash scripts/evidence/level2-105/host.sh 1373b33dc8922804012c972326aa696ef49eebeb /data1/efs/runs/lvl2-tcp scripts/evidence/level2-105/paths-tcp.list` | mount host, node9901 | 25 | about 0.1 min per 1.0.4 row; `paths-io-tcp` 64 s (trial, node9900) | C |
| L2-6b mounted paths, RDMA, 11 rows | `RDMA_DEV=mlx5_0 RDMA_IP=<IP> bash scripts/evidence/level2-105/host.sh 1373b33dc8922804012c972326aa696ef49eebeb <RUNDIR> scripts/evidence/level2-105/paths-rdma.list` | RDMA host, fstor007 after the lists | 25 | trial on node9900: `paths-io-rdma` 65 s, `full-rdma` 134 s, `restart-rdma-4` 15 s, `-6` 10 s, `readdir-rdma` 4 s, `w-flush-rdma` 7 s | A |
| L2-7 K106 (30 runs), then L2-9 K109 | `bash scripts/evidence/level2-105/host.sh 1373b33dc8922804012c972326aa696ef49eebeb <RUNDIR> scripts/evidence/level2-105/k106.list` | a free fcstor003-006 host | 40 | 1,125 s for 30 runs (candidate_groups K106, node9900 dry run Nov 26); row limit 1800 s | D |
| L2-8 one member stopped | `member-stop-tcp` (in paths-tcp.list) and `member-stop-rdma` (paths-rdma.list) | mount host (TCP); RDMA host | 10 | held at most 60 s (held_put.py); no timed figure | C, A |
| L2-9 K109 (TCP only: its driver sets tcp) | in `k106.list` | fcstor003-006 | 15 | **not measured**; its own docstring: three unmounts under 5 s and a 15 s fence | D |
| L2-10 held-COMMIT cell and L2-11 unmount during writes under tsan | `bash scripts/evidence/level2-105/host.sh 1373b33dc8922804012c972326aa696ef49eebeb <RUNDIR> scripts/evidence/level2-105/n9900.list` (`commit_hold.py`, `tsan_unmount.py`) | mount host with libtsan: node9900, after L2-5 | 10 | trial on node9900: build 25 s, `commit_hold` 8 s, `tsan_unmount` 26 s with its 7 s build; each has a hard limit (400 s, 900 s) | B |

Lanes (they run at the same time; each lane is one host, in the order shown):
- **A (fstor007):** L2-2 (about 15) → L2-3 (about 10) → L2-6b (RDMA rows, about 5 min; `member-stop-rdma` is L2-8). About 30 min.
- **B (node9900):** L2-1 (27 min) → L2-4 (2) → L2-5 (3) → L2-10/11 (1). About 33 min.
- **C (node9901):** L2-6a (TCP rows, L2-8 TCP). About 5 min; may start at once (TCP rows do not wait for the lists).
- **D (a free fcstor003-006):** L2-7 → L2-9. About 20 min plus K109 (not measured).

Shortest wall: about 35 min, set by lane B (make test-all).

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

1. **RDMA segmented transfer** as a mounted cell: units only (`tests/test_rdma_segmented.c`). `paths_io.py` does not
   show it: its data fragments (64 KiB) fit one frame.
2. **K109 over RDMA:** none (`tests/live/k109_stalled_member_unmount.py` sets `EFS_TRANSPORT=tcp`).
3. **K109 and member-stop duration:** not measured; the ceilings are guesses (15 and 10 minutes).
4. **K683 refused-dial branch:** the held-COMMIT cell records that a dial to the stopped member is refused; that the
   client took that branch is not asserted. `tests/k683_commit_wait.py` uses no real connection.
5. **Directory `st_nlink`, `st_size` and times**, and the `src/meta/metadata.c` rollups, are not checked on a mount.
6. **The 1.0.4 POSIX list:** the level 2 page names five suites; D268 said four. This plan uses five, per the ruling.
7. **The earlier plan's host claims** (p2 on fcstor006, p3 as "checker lists"): wrong. p2 is the AddressSanitizer list
   and p3 is the ThreadSanitizer list. Both are level 2.

The cells ran once each on node9900 at `1373b33dc8` (Jan 1, 2027), all PASS. Those were trials of the scripts, not
evidence for the release. The RDMA rows of `readdir`, `w-flush`, `full` and both restarts passed in the same trial.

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

Start order: L2-2 (A), L2-1 (B), L2-6a (C), L2-7 (D) at once. R-2 on fcstor006 when it is free. Then the lanes in the
table. Sum of ceilings on the critical path: lane B, about 90 min worst case.

## Not done in this plan

- Apart from the cell trials above, nothing of level 2 was run.
- Protocol 35, identity 19 and RDMA message version 2 were read from the source at `1373b33dc8`, not from a run.
