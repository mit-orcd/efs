# The final 1.0.1 gate run (Dec 25, 2026)

**Verdict: every part ran; NOT passed as a whole: parts 4 and 7c are red, part 5's card check needed an added run; at `e94194048dd9`, the [fourth head](#h4-the-release-head-e94194048dd9b801da88041f593f4d60bb63ca5a), which 1.0.1 is tagged from.**
Everything below that section's link is history of earlier heads.

**The second head:** Every part of the plan passed at `83754554ee21` (10b and 10c are out by D210). Part 1 ran
on two hosts. In the repeat from 17:35 on there was one red, `p1b/180126`, an environment red before any test; 1b was
repeated once, whole, and passed. The starts of 10:58 to 11:03 ended on the
[scratch quota](#the-orcd-scratch-quota-dec-25-1101) and do not count.
Known and allowed inside passing parts: K388 (part 1, both hosts), the K122 reading (fcstor004),
`tsan_tsd_destructor` NOTRUN (3), `k501-mounted` NOTRUN (7c); every NOTRUN of part 1 is covered by 1b, 1c, 7d or the
other host, and `test_cluster_stop.py` by a run on the Mac (rc 0; `scripts/` and `tests/` as at H2). No source and no gate script changed during the run.

H2 is the second release head, [`83754554ee21`](#h2-the-second-head-83754554ee21ec0f123dc0cd7e8381bc00bdc63f). The
sections before it are the run at the first head, `8bf5a1cf3fb3d401c8490465d66623904e9bb9c9`, kept as history: there
part 1 on fstor007 failed. Every `RESULT` on this page is of a release
run (`GATE_RELEASE`). Lines, hosts and holds: [the plan](gate101-final-run-plan-20261224.md).

Times are EST, from the first line of the run's `log.txt` (start) and the modification time of its `result.txt` (end).
Run directories are `~/orcd/scratch/efs/gate101/<head, 12 characters>/<run id>`; 7e's is `/data1/efs/runs/<run id>` on
efs4. One row per run: a later run of a part is a new row.
"none" means no `SKIP` or `NOTRUN` line that was found in the run's `log.txt`.

## Parts at 8bf5a1cf3fb3 (history)

| Part | Head | Host | Start | End | Run id | Result | Count | NOTRUN, SKIP, FAIL |
|---|---|---|---|---|---|---|---|---|
| 1 | `8bf5a1cf3fb3` | fcstor004 | 01:58 | 02:23 | `p1/015833` | passed | 1274 commands, 1258 passed | 14 NOTRUN ([below](#part-1s-notrun-at-8bf5a1cf3fb3)); K388 known red; K122 reading |
| 1 (AVX-512) | `8bf5a1cf3fb3` | fstor007 | 01:59 | 02:21 | `p1/015849` | **FAILED** | 1274 commands, 3 FAIL | [two reds](#part-1-on-fstor007-at-8bf5a1cf3fb3-p1015849-failed) and K388; 14 NOTRUN, the same names |
| 1b | `8bf5a1cf3fb3` | fstor007 | | | | no result | | no run directory |
| 1c | `8bf5a1cf3fb3` | fstor007 | | | | no result | | no run directory |
| 2 | `8bf5a1cf3fb3` | fcstor005 | 02:04 | 02:21 | `p2/020405` | passed | 185 run, 0 failed | none |
| 3 | `8bf5a1cf3fb3` | fcstor005 | 02:21 | 02:52 | `p3/022117` | passed | 178 entries, 177 passed | `tsan_tsd_destructor` NOTRUN, allowed: the toolchain does not show the case |
| 4 | `8bf5a1cf3fb3` | node9900 | 02:30 | 03:50 | `p4/023019` | passed | 28 gates, 28 passed | one SKIP inside a gate: `mmap_write_read`, `ENODEV` (mmap unsupported) |
| 5 | `8bf5a1cf3fb3` | node9901 | 01:58 | 03:19 | `p5/015841` | passed | 29 gates, 29 passed | one SKIP inside a gate, the same; `k13-tickets`, `fragment-integrity`, `d5-expiry` run on TCP (no RDMA mode) |
| 6a | `8bf5a1cf3fb3` | node9900 | 04:24 | 04:26 | `p6a/042414` | passed | `k22-leader-admission` 3 of 3 | none in the count lines |
| 6b | `8bf5a1cf3fb3` | fcstor006 | 02:27 | 04:12 | `p6b/022707` | passed | `k22-snapshot-import-1gib` 1 of 1 | none in the count lines |
| 6c | `8bf5a1cf3fb3` | node9900 | 04:26 | 04:44 | `p6c/042642` | passed | K106 30 runs, 30 passed | none |
| 6d | `8bf5a1cf3fb3` | node9900 | 04:45 | 04:47 | `p6d/044513` | passed | K109: 4 of 4, 2 of 2, 2 of 2, 1 of 1 | none |
| 6e | `8bf5a1cf3fb3` | node9900 | 04:48 | 04:54 | `p6e/044803` | passed | K111: arm 3 60 of 60 run, arm 5 60 of 63 run (target 60, failures 0) | none |
| 7a | `8bf5a1cf3fb3` | fcstor006 | 01:58 | 02:25 | `p7a/015825` | passed | 3 lines, 3 passed | none |
| 7b | `8bf5a1cf3fb3` | fcstor003 | 01:58 | 02:03 | `p7b/015833` | passed | 2 lines, 2 passed | none |
| 7c | `8bf5a1cf3fb3` | fcstor003 | 02:04 | 02:27 | `p7c/020418` | passed | 9 lines, 8 passed | K501 mounted NOTRUN: state reached 0 of 10; not a pass, the row passes by its units |
| 7d | `8bf5a1cf3fb3` | fcstor005 | 03:29 | 04:01 | `p7d/032903` | passed | 8 lines, 8 passed | none |
| 7e | `8bf5a1cf3fb3` | efs4 | 01:58 | 02:02 | `gp7e-8bf5a1-015840` | passed | 1 line (`k508`), 2 of 2 | none |
| 7f | `8bf5a1cf3fb3` | node9900 | 03:52 | 04:22 | `p7f/035204` | passed | 1 line (`k465-pairs`), 5 of 5 | none |
| 8 | `8bf5a1cf3fb3` | fcstor006; servers fcstor008, 009, 011 | 04:19 | 04:36 | `p8/g101p8-8bf5a1cf-041926` | passed | 11 steps, 11 passed | none |
| 8b | `8bf5a1cf3fb3` | fcstor006; servers fcstor008, 009, 011 | 04:37 | 04:44 | `p9/g101p9-8bf5a1cf-043720` | passed | 5 steps, 5 passed | none |
| 9 | `8bf5a1cf3fb3` | fcstor006; members fcstor008, 009, 011 | 04:13 | 04:19 | `p9/k475-20261225-041321` | passed | K475 take-over, 9 of 9 arms | none |
| 10a | `8bf5a1cf3fb3` | fcstor005 | 02:54 | 03:28 | `p10a/025322` | passed | 41 items, 41 PASS, 0 FAIL, 0 NOTRUN | none among the items; see note |

Note to 10a: `candidate_run-tcp.out` also prints a table of K rows in which 18 read `NOTRUN` (groups the attempt
skipped or did not run); those rows are not the part's 41 items.

## RESULT lines

From each `result.txt`, without its closing `log <run directory>`; the host names after the two p1 lines are added here.

```
RESULT p1 8bf5a1cf3fb3 passed, 1258 passed, 1 known red K388, 1 K122 reading, 14 NOTRUN to be covered (rc 0, 02:23)   fcstor004
RESULT p1 8bf5a1cf3fb3 failed (rc 1, 02:21)                                                                          fstor007
RESULT p2 8bf5a1cf3fb3 passed (rc 0, 02:21)
RESULT p3 8bf5a1cf3fb3 passed allowed: tsan_tsd_destructor NOTRUN (toolchain does not show the case) (rc 0, 02:52)
RESULT p4 8bf5a1cf3fb3 passed (rc 0, 03:50)
RESULT p5 8bf5a1cf3fb3 passed (rc 0, 03:19)
RESULT p6a 8bf5a1cf3fb3 passed (rc 0, 04:26)
RESULT p6b 8bf5a1cf3fb3 passed (rc 0, 04:12)
RESULT p6c 8bf5a1cf3fb3 passed (rc 0, 04:44)
RESULT p6d 8bf5a1cf3fb3 passed (rc 0, 04:47)
RESULT p6e 8bf5a1cf3fb3 passed (rc 0, 04:54)
RESULT p7a 8bf5a1cf3fb3 passed (rc 0, 02:25)
RESULT p7b 8bf5a1cf3fb3 passed (rc 0, 02:03)
RESULT p7c 8bf5a1cf3fb3 passed (rc 0, 02:27)
RESULT p7d 8bf5a1cf3fb3 passed (rc 0, 04:01)
RESULT p7e 8bf5a1cf3fb3 passed (rc 0, 02:02)
RESULT p7f 8bf5a1cf3fb3 passed (rc 0, 04:22)
RESULT p8 8bf5a1cf3fb3 passed (rc 0, 04:36)
RESULT p8b 8bf5a1cf3fb3 passed (rc 0, 04:44)
RESULT p9 8bf5a1cf3fb3 passed (rc 0, 04:19)
RESULT p10a 8bf5a1cf3fb3 passed (rc 0, 03:28)
```

## Part 1 on fstor007 at 8bf5a1cf3fb3 (p1/015849): FAILED

`TOTAL 1274 FAIL 3 NOTRUN 14 STATUS FAIL`. One of the three is the known red [K388](../k/K388.md); the judge names the
other two:

- `tests/test_k457_eio_mounted.py`, cell e: `b: 1 files wrong, first f5=Input/output error fsync=Input/output error`
  ([K457](../k/K457.md); the tech lead's reading: the test's race).
- `tests/test_k432_k425_mounted.py lazy`: `the old efs-fuse did not end after its last file was closed` (K566). The tech lead reports that 1.0 (`d6c2a095ec2a`) hangs in the same place
  under the forced case, 40 of 40, as `H` does (stacks: notes file `k566-v10-and-H-stacks-20261225.txt`, outside the
  repository), so it is no regression.

Kept: stores under `/data1/efs/runs/gp1-8bf5a1-015849` on fstor007.

## Part 1's NOTRUN at 8bf5a1cf3fb3

The same 14 commands on both hosts, with the same reasons in each run's `src/summary.txt`:

| Command | Reason |
|---|---|
| `test_efs_build.py` | the tree has no `.git` |
| `test_cluster_stop.py` | the cluster scripts (`EFS_CLUSTER_SCRIPTS`) are not on the host |
| `test_rdma_memcheck.py` | `valgrind/memcheck.h` is not installed |
| `test_declaration_gate`, `test_rdma_xprt`, `test_rdma_segmented` (7 forms) | no usable RDMA device |
| `test_k252_mounted.py` | plain build, no fault hook |
| `test_k249_close_slot_put.py` | driver exit 77 |

The plan covers 13 of the 14 by other parts: 1c the nine RDMA commands, `test_efs_build.py` and
`test_rdma_memcheck.py`; 1b the two that need the fault build. `test_cluster_stop.py` is a Mac run by the tech lead.
`test_cluster_stop.py` was run on the Mac at 8bf5a1cf3fb3 by the tech lead (Dec 25, rc 0), who reports the output
`cluster scripts: detached discovery, drain refusal retains servers, remount preflight PASS`. Neither 1b nor 1c has a
run at this head: the cover of the other 13 is open.

On fcstor004 the two `FAIL` of 1274 are K388 and the K122 reading (longest call 1.10 s, bound 1.00 s, not judged here,
K213).

## Lines and trees

The first line of `log.txt` and `run.sh` against the plan's line (host, slot, commit, `GATE_RELEASE`): compared here and
matching for 1 (both hosts), 4, 6a to 6e and 7a to 7f; for 9, which writes no `run.sh`, the first line of `log.txt` only
(host, commit, members and mount defaulted). Reported by `local_bac30908` for 5, and by `local_277c4315` for 2, 3 and
10a; not compared here.

Before 7f (the plan's hand step), the 1.0 tree `pairload/t-047beaae139948ba72bb2c132e571ab438aa4e3d` differed from
`v1.0.0-alpha` in one file, the expected one:

```
TREE-MISMATCH /home/erbmi1/orcd/scratch/efs/pairload/t-047beaae139948ba72bb2c132e571ab438aa4e3d
2138c2138
< c8e0e00734b75d80ef42cf1c6c36e0dd47798252 src/client/inode_rpc.c
---
> 4fae62e5f532efd9792cd59d4896a3e409cf10d3 src/client/inode_rpc.c
```

## Dead mounts on the gate hosts

FUSE mounts with no process behind them, seen before or during the run; none was unmounted.

| Host | Mount point | Directory above it last modified |
|---|---|---|
| node9900 | `/data1/efs/mounts/k498-tl/k432-t4ez5xqb/.m/c/race` | Dec 23 15:25 |
| node9900 | `/data1/efs/mounts/k510-172ee3e805/tmp/k432-z2critn3/.m/c/race` | Dec 25 01:34 |
| node9900 | `/data1/efs/mounts/k510-d051859e2379/tmp/k432-c5_7eq7y/.m/c/race` | Dec 25 02:16 |
| fcstor003 | `/orcd/scratch/orcd/001/erbmi1/efs/ac32822df97b-k489/tmp/efs-direct-required-zu3c006x/mnt` (`fuse.nodirect_fs`) | Dec 23 10:48 |
| fcstor005 | `/orcd/scratch/orcd/001/erbmi1/efs/2211f3c7bb8e-k503mt/tmp/efs-direct-required-z5p_zuhx/mnt` (`fuse.nodirect_fs`) | Dec 23 10:49 |

No node9900 mount is named in part 4's gate logs or in 7f's `log.txt` and `.out` files. Part 4's
`k14-torn-read` writer logs hold `Transport endpoint is not connected` lines, 20 each in `w-aligned` and `w-straddle`,
the same count as in the passed trial `8d2136228f2d/p4/131140`.

## H2: the second head, `83754554ee21ec0f123dc0cd7e8381bc00bdc63f`

K566's repair; the tech lead's word is that the whole final run repeats on it, chains and rules as at the first head,
and that no script has its first run here: the new K566 cell and the export test ran at `cafa0ee6ec56`. The run at
`8bf5a1cf3fb3` above stays as history, with its two reds (K457 cell e, K566).

| Part | Head | Host | Start | End | Run id | Result | Note |
|---|---|---|---|---|---|---|---|
| 7a | `83754554ee21` | fcstor006 | 11:01 | | `p7a/110052` | no result: environment | [quota](#the-orcd-scratch-quota-dec-25-1101) |
| 7b | `83754554ee21` | fcstor003 | 11:01 | | `p7b/110100` | no result: environment | the same |
| 1 | `83754554ee21` | fstor007 | 17:35 | 17:58 | `p1/173534` | passed | 1260 passed, 1 known red K388, 15 NOTRUN to be covered |
| 1 | `83754554ee21` | fcstor004 | 17:38 | 18:02 | `p1/173750` | passed | 1260 passed, 1 known red K388, 1 K122 reading, 14 NOTRUN to be covered |
| 1b | `83754554ee21` | fstor007 | 18:01 | 18:01 | `p1b/180126` | **failed** | red before any test, [below](#part-1b-p1b180126) |
| 1c | `83754554ee21` | fstor007 | 17:59 | 18:01 | `p1c/175853` | passed |  |
| 2 | `83754554ee21` | fcstor005 | 17:38 | 17:54 | `p2/173751` | passed |  |
| 7a | `83754554ee21` | fcstor006 | 17:35 | 18:02 | `p7a/173535` | passed | k503-rate 2/2, k503-compact 4/4, k503-memory 2+2 |
| 7b | `83754554ee21` | fcstor003 | 17:35 | 17:40 | `p7b/173541` | passed | k518-frozen reached 5 of 3-5, k500 2 of 2 |
| 7c | `83754554ee21` | fcstor003 | 17:41 | 18:04 | `p7c/174059` | passed | 8 of 9 lines; k501-mounted NOTRUN, reached 0 of 10 (the row passes by its units) |
| 4 | `83754554ee21` | node9900 | 17:36 | 18:55 | `p4/173547` | passed | 28 of 28 gates |
| 7f | `83754554ee21` | node9900 | 18:57 | 19:27 | `p7f/185703` | passed | k465-pairs reached 10 of 10, passed 5 of 5; pairload tree check: exactly one difference, `src/client/inode_rpc.c` |
| 7d | `83754554ee21` | fcstor005 | 19:01 | 19:33 | `p7d/190149` | passed | 8 of 8 lines (k475, k470, k520-waiters, k520, k473-nopause, k473-killed, k249, k252) |
| 3 | `83754554ee21` | fcstor005 | 17:55 | 18:26 | `p3/175531` | passed | `tsan_tsd_destructor` NOTRUN, allowed; session 277c4315's part |
| 5 | `83754554ee21` | node9901 | 17:35 | 18:55 | `p5/173541` | passed | 29 of 29; RDMA shown on 27 steps |
| 6a | `83754554ee21` | node9900 | 19:29 | 19:30 | `p6a/192905` | passed | 3 of 3 |
| 7e | `83754554ee21` | efs4 | 17:42 | 15:39 by efs4's own clock, which runs about two hours behind | `gp7e-837545-174246` | passed | k508 2 of 2 |
| 6b | `83754554ee21` | fcstor006 | 18:03 | 20:04 | `p6b/180321` | passed | `k22-snapshot-import-1gib` 1 of 1, 7205 s; 894 files read back exact through member 3 |
| 6c | `83754554ee21` | node9900 | 19:31 | 19:49 | `p6c/193125` | passed | K106 30 of 30 |
| 6d | `83754554ee21` | node9900 | 19:50 | 19:51 | `p6d/195007` | passed | K109 4 of 4, 2 of 2, 2 of 2, 1 of 1 |
| 6e | `83754554ee21` | node9900 | 19:52 | 19:57 | `p6e/195226` | passed | K111: arm 3 60 reached of 60 run, arm 5 60 reached of 63 run, 0 failures |
| 8 | `83754554ee21` | fcstor006; servers fcstor008, 009, 011 | 20:05 | 20:22 | `p8/g101p8-83754554-200541` | passed | 11 of 11 steps, TCP; the three 1.0 sums OK; 20,302 entries, 0 read errors, no difference |
| 8b | `83754554ee21` | fcstor006; servers fcstor008, 009, 011 | 20:23 | 20:30 | `p9/g101p9-83754554-202330` | passed | 5 of 5 steps, TCP; `kill -9` of three 1.0 servers and the mount, taken over by H2: 20,051 old entries equal, 17,317 operations whose `fsync()` returned 0, 9,333 names checked, 0 wrong; 5 files failed `stat()` before the fence of the old session, none after |
| 9 | `83754554ee21` | fcstor006; servers fcstor008, 009, 011 | 20:32 | 20:38 | `p9/k475-20261225-203228` | passed | 9 of 9 arms, RDMA `mlx5_2` on all four; first naming after 3.0 s; 391 files `fsync()`ed under the hold, 0 errors |
| 10a | `83754554ee21` | fcstor005 | 18:28 | 19:01 | `p10a/182750` | passed | 41 of 41 items |
| 1b | `83754554ee21` | fstor007 | 18:03 | 18:36 | `p1b/180334` | passed | the rerun; TOTAL 55 PASS=55 FAIL=0 NOTRUN=0 |

### The ORCD scratch quota (Dec 25, 11:01)

The ORCD scratch refused new files (`Disk quota exceeded`). The source trees did not unpack whole, the builds failed, and
neither run wrote a `result.txt`: these are not results of the head. `log.txt` held 7167 such lines in 7a and 7760 in 7b.
The first of each:

```
tar: src/common/packed_reader.c: Cannot open: Disk quota exceeded
tar: docs/status/2026-10/intel-opid-report-correctness-20261014.md: Cannot open: Disk quota exceeded
```

Their `LINE` entries read `failed: build`. Both screens had ended by 11:03; no process or mount of these runs was left;
the run directories are kept. 7c, 7d and 7f were not started.

### Before the repeat (17:34)

The 119 old source copies were deleted (119 of 119, rc 0; the yes typed by Mike). A create-and-remove probe on
`~/orcd/scratch/efs/gate101` at 17:34:10 was ok from fcstor003, 004, 005, 006, 008, 009, 011, fstor007, node9900 and
node9901; 20,000 new files were created and removed on fcstor009 without a refusal. Entries in `~/orcd/scratch/efs`:
1,888 before the deletion, 1,769 after (the tech lead's figures). The runs of the quota stop (p1/105844, p1/105846,
p2/105844, p7a/110052, p7b/110100; p4/110110 and p5/110103 never started) are environment reds and do not count.
A probe was made again before each of parts 7a, 7b, 7c, 7f and 7d, and each of their finished run directories was
searched for `Storage quota`,
`Disk quota exceeded` and `EDQUOT`: no log, output or result holds one (the source copies inside hold the words in docs
and tests).

### Part 1b, `p1b/180126`

A red before any test; the reason as the tech lead wrote it before the rerun: `run_fault_gate.py` refuses an existing
mount directory, and the trial `p1b/133302` of Dec 24 had left the fixed name `/data1/efs/mounts/fgrun` of `p1b.sh`
(55 empty directories, nothing mounted). It is renamed to `fgrun-b79b11-133302`, with no source change, and 1b runs
again whole. fable's ruling: only 1b repeats; 1 (`p1/173534`) and 1c (`p1c/175853`) stand.

1b ran twice: p1b/180126 ran zero tests, the gate's script refused a mount directory left by the trial p1b/133302; /data1/efs/mounts/fgrun was renamed to /data1/efs/mounts/fgrun-b79b11-133302, no script and no source changed. The rerun is `p1b/180334` (18:03).

`test_sparse_metadata` was NOTRUN on fstor007 (no free huge page given) and is covered by `p1/173750` on fcstor004, passed 18:02. K249 and K252 are covered by 1b and 7d.

### Part 6b, started three times

As the tech lead reports it: 6b was started three times by mistake on fcstor006 (`p6b/180321`, `p6b/180324`,
`p6b/180329`, 18:03; old copies of the chain script were still alive on the Mac). `180324` and `180329` were stopped at
18:34 without a result: neither reds nor passes. `180321` goes on alone and is the one that counts; it shared the host
and drive with the other two from 18:04 to 18:34. No source or script of the gate changed.

Why `180321` counts: the three copies had their own trees, stores, mounts and ports (180321: 45485, 45665, 46485;
180324: 35379, 39283, 60253; 180329: 50887, 51143, 52535); they shared the host, drive `/data1/09` and the time 18:04 to
18:34. The other two were stopped by exact pid (below). Cause: `chain.sh` copies on the Mac from 10:58 and 17:37 outlived
`screen -X quit`; there is now one per host with a pid file.

The stops, as session 277c4315 reports them: Dec 25 about 18:34 (between its listings at 18:33:42 and 18:34:54), all
`SIGKILL` by exact pid.

- `p6b/180324` (screen 984625): 984625 984627 984867 988055 988060 988066 988067 988068 988160 1974317 1978897 1979056
  1979338 1979342.
- `p6b/180329` (screen 984800): 984800 984802 984874 990724 990729 990735 990736 990737 990769 1976711 1980784 1980888
  1980960 1981238.

988160 and 990769 are each run's janitor; the 7-digit pids are short-lived children (`efs-bench`, `sleep`), not listed
one by one by role. Not killed by that session but gone by its next look, with their mounts: `efsd` 988159 988184 988185
and `efs-fuse` 989524 (180324); `efsd` 990768 990894 990895 and `efs-fuse` 992629 (180329). `180321` was not touched.

### Two reds outside the gate

`test_k384c_report_race` and `test_u1_flush_direct_mounted` are red at `83754554ee21` in a hand run on fcstor004. They
are **not parts of this gate**: the first is K384's cell under D150 (ruled Dec 18), the second an outdated test, repaired
after the cut.

### Part 9

The look before 9 stopped the chain once at 20:31 on 8b's own agent screen, still closing on fcstor008; at 20:32 all three servers were free and 9 started.

### Part 1's NOTRUN at H2

`p1/173750` (fcstor004) has the same 14 NOTRUN commands as [the first head](#part-1s-notrun-at-8bf5a1cf3fb3).
`p1/173534` (fstor007) has those 14 and two more, `test_sparse_metadata.py` (no free huge page given) and
`test_k190_unmount_hold.py` (its line begins `no background REPORT took the fi`); both ran on fcstor004, where neither
has a NOTRUN or FAIL line (`test_k190_unmount_hold.py` has an OVERBUDGET one).

### Parts 7a, 7b, 7c, 7f, 7d at H2: probes and the tree check

A probe was made and was ok before each: 7a and 7b 17:35:26 and 17:35:28, 7c 17:40:49, 7f 18:56:52, 7d 19:01:47. In the
five run directories every file holding one of the three quota strings is a copy of a repository file that holds it at
`83754554ee21`.

The pairload tree check before 7f, run again at 18:56:

```
TREE-MISMATCH /home/erbmi1/orcd/scratch/efs/pairload/t-047beaae139948ba72bb2c132e571ab438aa4e3d
2138c2138
< c8e0e00734b75d80ef42cf1c6c36e0dd47798252 src/client/inode_rpc.c
---
> 4fae62e5f532efd9792cd59d4896a3e409cf10d3 src/client/inode_rpc.c
```

P99 `open()` of the five K465 pairs (`p7f/185703`, `k465-pairs.out`): median 0.058 s at H2 (0.062, 0.045, 0.042, 0.058,
0.080) and 0.055 s for 1.0 (0.088, 0.055, 0.050, 0.059, 0.045); the ranges overlap.

The lines of 6b to 6e, 8, 8b and 9 are as the tech lead read them.

## 24adeffd6e5c: a run stopped by the scratch quota (Dec 26, history)

`24adeffd6e5c` is H2 with later repairs, the last of them the append repair (K574). Its run started at 12:26 on Dec 26. These parts passed: 1 on fcstor004
(`p1/122843`) and fstor007 (`p1/122631`, `p1/125518`), 1b (`p1b/131932`), 1c, 2, 3, 4, 5, 7a, 7b, 7c, 7e and 10a. At 14:03 the ORCD
scratch refused new files (`Disk quota exceeded`, the number of files): 7d (`p7d/134824`) and 7f (`p7f/134709`) ended on it, and 6b gave
no result. They do not count. 6a, 6c, 6d, 6e, 8, 8b and 9 were not started. `p1b/125247` was red before any test: the script at this head gives the
run and the mount directory different names, which `run_fault_gate.py` refuses. 1b then ran with the script of
`99b14b1145ca` (blob `1f7ce974f0`). The run was not continued: the K580 repair joined 1.0.1 ([D221](../decisions.md)).
**Nothing of it counts for the release.**

## H3: `f5568dc35f304c6ac9d0cce43da371ea7a0c8655`, withdrawn (Dec 27, history)

`24adeffd6e5c` with the K580 repair. Before its run, 278 old source and build folders were deleted from the scratch (the
user's yes) and a create-and-remove probe was ok from all ten hosts at 22:57 on Dec 26. The run was withdrawn: the K584
repair joined 1.0.1 ([D222](../decisions.md)). **Nothing of it counts for the release.**

## H4: the release head, `e94194048dd9b801da88041f593f4d60bb63ca5a`

`f5568dc35f30` with the K584 repair (`kv_wal.c`, `raft_log.c`), its tests and two pages; what ran before the merge is on the
[K584 page](k584-raft-log-20261227.md). Static checks at this head: 152 of 152, `docs-check` rc 0 (fcstor007, Dec 27, 21:51).
The whole run, no part carried over, ordered at 21:48 on Dec 27 after the user's yes. Part 1b runs with the script of
`99b14b1145ca`, for the reason above.

**Overall: not passed as a whole. Parts 4 and 7c are RED.** The user decided on Dec 28 to release 1.0.1 with them as known limits
([D224](../decisions.md)). Judged part by part from the kept output by the session that judged the run.

Run directories are under `~/orcd/scratch/efs/gate101/e94194048dd9/` unless a path is given. "None seen" means no left-out part came to my notice. Only part 5 was searched line by line for passes with a part left out.

| Part | Run directory | Verdict | What the verdict leaves out |
|---|---|---|---|
| 1 | `p1/215456`, `p1/225130` | PASS | `k211_turn_content` red (K388, the known one); 14 NOTRUN covered by 1b, 1c, 7d and the Mac run; output is kept only for failed tests |
| 1b | `p1b/232243` | PASS (55 of 55) | none seen |
| 1c | `p1c/231905` | PASS (21 of 21) | none seen |
| 2 | `p2/222013` | PASS | none seen |
| 3 | `p3/223716` | PASS | `tsan_tsd_destructor` NOTRUN, allowed |
| 4 | `p4/220524` | **RED** | 27 of 28 gates. `gc-reclamation` `peer_mkdir_exclusive_race`: `close()` EIO, `efs_rc=-36` (K587; the tech lead: forced test `a42fa5d97faa` shows the cause; I did not read or run it). The gate stopped before its PUT barrier step, which part 5 shows. `k14` phases 4 to 6 not run; `c5`'s forced stop returned non-zero and was ignored |
| 5 | `p5/230848`, `p5/230848-a13` | PASS with the added `a13` run (`fable`'s ruling); the script's own line stays `failed` | 29 of 29 gates; `a13` ran on `mlx5_0` in the part, on `mlx5_2` in the added run. `fragment-integrity` is listed TCP but its daemons logged `mlx5_0`: no RDMA claim. Not done: `k31` `port_xmit_data`; `k14` phases 4 to 6; `c5` forced stop (rc 1, ignored); `mmap_write_read`; `b6` refusing, full and slow members; `leader-placement` report only; `topology` host count and ports by construction; memory trend |
| 6a | `p6a/003149` | PASS | 3 of 3 with `efs-bench` running; the test never reads its exit code or output, so the load's success is not shown. `p6a/000148` had no `efs-bench` and is not a PASS |
| 6b | `p6b/215434` | PASS | none seen |
| 6c | `p6c/000407` | PASS (K106 30 of 30) | one summary line per run is kept; output inside a run cannot be checked |
| 6d | `p6d/002253` | PASS (K109 4/4, 2/2, 2/2, 1/1) | none seen |
| 6e | `p6e/002513` | PASS (K111 arms 3 and 5, 60 reached, 0 failures) | none seen |
| 7a | `p7a/215835` | PASS | none seen |
| 7b | `p7b/215445` | PASS | none seen |
| 7c | `p7c/220024` | **RED** | five `open()` (the writer's opens with `O_TRUNC`) EBUSY after 8.0 to 8.7 s, on five mounts, where D216 allows four failed calls; each is the wait of [K510](../k/K510.md); the raft logs show that the member that got the calls went round its truncate loop 8 or 9 times and every pin was aborted, and that no file was emptied; why each pass failed is likely: a forced test on the same code (member refused only the connections that carry its forwarded PREPARE to the other group's leader; three runs each of `open(O_TRUNC)` and `truncate()`, TCP) gives the same picture, one request, a pass every 0.81 s, every pin aborted, `EBUSY` at 8.0 s, the file whole. In this run itself no line prints the reason. Also `k501-mounted` NOTRUN, reached 0 of 10 |
| 7d | `p7d/225852` | PASS (8 of 8) | none seen |
| 7e | efs4 `/data1/efs/runs/gp7e-e94194-215618` | PASS (K508 2 of 2) | none seen |
| 7f | `p7f/003513` | PASS (10 of 10 reached, 5 of 5 pairs, all idle samples quiet) | `p7f/232733` stays NOTRUN (host load) |
| 8 | `p8/g101p8-e9419404-222625` | PASS | none seen |
| 8b | `p9/g101p9-e9419404-224405` | PASS | none seen |
| 9 | `p9/k475-20261227-230820` | PASS (9 of 9) | none seen. A first run, `p9/k475-20261227-225322`, is NOTRUN: the coordinator's Mac had no disk space for its result file. Its records, read whole afterwards: 407 writes, 0 errors; 8 of 9 arms pass (the return of the held member among them), the `rdma` arm was not read by the driver |
| 10a | `p10a/222401` | PASS (41 of 41) | none seen |
| 10b, 10c | none | not run | dropped by Mike (D210) |

**Red once outside the run, at the same commit:** `python3 tests/test_k133_orphan_bodies.py`, green in both runs of part 1 above
(`p1/215456`, `p1/225130`), failed in a whole `make -i test-long` of `e94194048dd9` on node9900 over RDMA (Dec 28, 02:00, run directory
`/data1/efs/runs/lists-a5dcbd9c/e94194048dd9`): one `write()` returned `EIO` after 30.0 s, 1,275 rounds of its REPORT, each refused because the
other mount had published first ([K386](../k/K386.md)). The same run had `test_k211_turn_content.py` (K388) and `test_k432_k425_mounted.py race` (K535), both known.

**Counted against 1.0 (same day, node9900 held alone, RDMA, the test's load in a driver, rounds in the order A B B A; measure named before the start: rounds
with at least one failed call):** 1.0 (`d6c2a095ec2a`) 0 of 10, `e94194048dd9` 0 of 10. Not reproduced on either, so the count shows no difference and
cannot rule out a small one. Calls over 8 s (only read off, not the measure): 1.0 30, longest 17.3 s; `e94194048dd9` 22, longest 23.7 s. Four more
rounds over TCP with `e94194048dd9`: 0 failed, longest 15.9 s. The red run shared its host with the rest of the list; these rounds did not. The driver leaves out the test's
counting of store files during the writes. A second set, named before its start, ran four clusters of one build at a time: 0 of 20 on 1.0 and 0 of 20 on
`e94194048dd9`, no call over 8 s; it also waited 60 s after forming, so load and age changed together. The red is not reproduced and not explained.

### Added cells at `e94194048dd9` (outside the parts)

| Cell | Run directory | Verdict | What it leaves out |
|---|---|---|---|
| `a13` on `mlx5_2` | `p5/230848-a13` | PASS | script rc 1 from `_identity-end` NOTRUN (`a13` selected alone) |
| `k14` phases 1 to 7, TCP and RDMA | `~/orcd/scratch/efs/gate101-missing/m101c2-e94194-002926` | PASS | fault build of `efsd`; phase 5 rests on three reads |
| `k14` "4 5 6" alone | same, and `.../m101-e94194-001830` | RED, kept | run out of order; 1.0.0 is red the same way |
| `c5` forced stop of a fenced mount | `.../gate101-missing/m101-e94194-001830` | PASS | the other `c5` steps were not run again |
| `sigkill-8k` x2 | fcstor004 `/data1/14/ot-e94194-a5dcbd9c` | PASS | TCP only |
| `k54-member-down-unmount` | same | PASS (20 of 20; with two down it failed closed, 1 of 1) | TCP only |
| `test_cluster_stop.py` | the tech lead's Mac run, Dec 28 00:58 EST | PASS as recorded | I did not read its raw log |

After `fsync()` returned EIO while the servers had not decided: on 1.0.0 and 1.0.1 alike the writer reads its own bytes at once; while another
mount asks for the file its `read()` is EIO after 16 s and its `fstat()` after 30 s; no wrong bytes in any order tried (D131, L37).

Two lines beside the table, in full:

- 7c, `k501-mounted`: "NOTRUN, reached 0 of 10, as in every earlier run; not a pass; K501 rests on its two unit tests (2 of 2)".
- 5: "script line failed stays; 29 of 29 gates passed, the card check closed by the added run a13 on mlx5_2, by fable's ruling".
