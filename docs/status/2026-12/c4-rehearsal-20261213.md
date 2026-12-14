# Candidate 4 rehearsal: lanes A-D on fcstor003-006 (Dec 13)

**Verdict: FAIL as a rehearsal** (SANT red, SANA cut at its ceiling with three entries not run). Not evidence for any K row; no
row is changed. Purpose: run the [candidate 4 run book](candidate-4-runbook-20261213.md) (as of `8a30e1bd6`) on real hosts
before the cut. Lane E (amd) did not run: amd was held.

- **Build:** `2c78fd72a56c3b0b1399b6e4d0eeae372789179c` (devel; docs-only changes after `8a30e1bd6`; has K363, not K347 or
  K369), `git archive` trees `SRC` and `FAULTS` (`EFS_FAULTS=1`) under `/tmp/efs/src/2c78fd72a56c`, private libfuse 3.18.3,
  `EFS_GIT_BRANCH=rehearsal`.
- **Environment:** fcstor, one host per lane, every group a private loopback cluster, stores `/data1/08` (KIOXIA KCD6XLUL7T68),
  mounts `/tmp/efs/mounts`, RDMA on `mlx5_2`. Candidate 3 ran RDMA on fcstor012 (`/data1/02`, `mlx5_0`).

## Groups

Walls in seconds. c3 = [candidate 3 TCP](candidate-3-tcp-20261210.md) and [RDMA](candidate-3-rdma-20261210.md).

| group (lane) | rehearsal | wall | plan | ceiling | candidate 3 |
|---|---|---:|---:|---:|---|
| SR rdma (A) | PASS (RSS trend NOTRUN) | 14,601 | 14,614 | 16,200 (90%) | PASS 14,614 |
| K106 tcp (A) | PASS, 30/30 | 1,016 | 1,007 | 1,300 | PASS 1,007 |
| SIR rdma (B) | PASS | 6,175 | 6,966 | 28,800 | PASS 6,966 |
| Q3T tcp (B) | PASS | 5,070 | 4,577 | 5,700 (89%) | PASS 4,577 |
| Q9T tcp (B) | PASS | 3,232 | 2,997 | 4,800 | PASS 2,997 |
| Q6T tcp (B) | PASS | 3,191 | 3,147 | 3,700 (86%) | PASS 3,099; two other attempts FAIL (test, host) |
| Q3R rdma (C) | PASS | 5,027 | 4,525 | 5,700 (88%) | PASS 4,525 |
| Q6R rdma (C) | PASS | 3,109 | 3,260 | 3,300 (94%) | PASS 3,260 |
| Q9R rdma (C) | PASS | 3,191 | 3,126 | 4,800 | PASS 3,126 |
| OR rdma (C) | PASS | 4,636 | 3,845 | 5,650 (82%) | FAIL 3,845 (`k21-seven-clients`) |
| SANA tcp (C) | **timeout** | 910 | 815 | 900 | PASS 815 (node9900) |
| Hi tcp (C) | PASS | 175 | 156† | 3,600 | NOTRUN (`ior` missing) |
| SK tcp (D) | PASS, 33/33 events | 14,596 | 14,600 | 16,200 (90%) | FAIL, cut at 2,473 (K298; fix in this build) |
| SANT tcp (D) | **FAIL** | 1,187 | 1,018 | 1,200 (99%) | PASS 1,018 (node9900) |
| E3 tcp (D) | PASS | 192 | 456 | 475 | PASS 456 |
| K111 tcp (D) | PASS | 339 | 367 | 7,200 | PASS 367 |

## Reds

- **SANT:** `FAIL data_commit: 2 ThreadSanitizer reports (4s)`: a test stub's global (`tests/test_data_commit.c`), fixed on devel
  `bc6e2d2e4`; rerun under TSan 5 of 5 with 0 reports. `FAIL tsan_tsd_destructor: test rc=3, entry reported NOTRUN (0s)`: fcstor's
  TSan prints no report there, and the runner scores NOTRUN as FAIL. It will recur on fcstor.
- **SANA:** `TIMEOUT after 900 s`, no FAIL line; 139 of 142 ASan entries passed. Not run: `k109_stalled_member`,
  `k106_accept_starved`, `stop_blocked_stderr`. Build 125 s, entries 686 s; a full pass is about 1,050 s here (estimate).
- Both re-runs are owed once the sanitizer runner change lands (tech lead); those walls become the plan figures.

## Where the time went (groups above plan)

RDMA columns compare two hosts as well as two builds (see the h01 comparison below), so they do not show that the code got
slower. c3's per-gate TCP logs were not kept.

| gate, wall s | Q3R c3 | Q3R | Q9R c3 | Q9R | Q3T | Q9T | Q6T |
|---|---:|---:|---:|---:|---:|---:|---:|
| `d4-progress` | 994 | 1420 | 1162 | 1298 | 1471 | 1310 | 1369 |
| `soak` | 1107 | 1098 | - | - | 1096 | - | - |
| `leader-placement` | 601 | 600 | 600 | 600 | 601 | 601 | 600 |
| `d3-efs-load` | 455 | 568 | 510 | 540 | 561 | 531 | 535 |
| `e4-scale` | 102 | 83 | 286 | 201 | 79 | 192 | 126 |
| `k14-torn-read` | 190 | 190 | - | - | 191 | - | - |
| `append-failover` | 170 | 186 | - | - | 182 | - | - |
| `d1-packing` | 163 | 153 | 164 | 162 | 163 | 161 | 161 |
| `gc-reclamation` | 156 | 152 | - | - | 152 | - | - |
| `d5-expiry` | 150 | 128 | - | - | 129 | - | - |
| others | 427 | 439 | 386 | 371 | 437 | 421 | 386 |
| **all gates** | 4515 | 5017 | 3109 | 3173 | 5062 | 3216 | 3177 |

OR, seconds by command, c3 → rehearsal: h01 `w52-20k` 364 → 812, `stepdown-8k` 179 → 365, `lostreply-2k` 76 → 158; `k42-e2`
541 → 618; h06 `gc-reclamation-posix` 84 → 112; `k33-growth` 534 → 521; all 27 commands 3,844 → 4,636.

## rdma-h01: build or host?

`lostreply-2k` on fcstor005, rehearsal harness for both builds, only `--rel` changed, libfuse 3.18.3, alternating. Per rep:
command seconds / harness `wall_seconds` (the difference is setup and cold restart). All PASS.

| pair | c3 build `2e855776f` | rehearsal build |
|---|---|---|
| 1 | 82.5 / 64.1 | 84.0 / 65.2 |
| 2 | 80.3 / 62.2 | 89.1 / 70.3 |
| 3 | 74.4 / 56.4 | 85.7 / 66.7 |
| 4 | 73.1 / 54.0 | 81.8 / 63.0 |
| 5 | 80.7 / 61.6 | 81.8 / 63.5 |
| 6 | 84.6 / 66.1 | 88.2 / 69.7 |
| mean | 79.3 / 60.7 | 85.1 / 66.4 |

Today's build took longer in all six pairs (mean 7% on command seconds, 9% on `wall_seconds`), but the two sets overlap (one c3 rep was slower than two of today's). c3's build ran first in every pair. Three more pairs with today's build first (today / c3, command seconds, then `wall_seconds`): 85.4 / 80.4 and 66.9 / 62.3,
77.3 / 80.4 and 58.4 / 61.3, 83.4 / 79.6 and 65.5 / 61.5. **Mixed:** today lost two of the three, the second run lost one.
Over all nine pairs today's build lost eight (mean 84.1 against 79.6 s, 6%; `wall_seconds` 65.5 against 61.1, 7%). Recorded, no
further action (fable's rule for a mixed result).

fcstor004, rehearsal build only, three reps: 78.1 / 60.2, 76.5 / 57.2, 87.7 / 68.5 (another host and drive of the same model).

c3 itself recorded 38 and 38 s on fcstor012: its build is about as slow on fcstor005 as today's, so the factor of two follows
the host, drive or device.

## Fixed-time loads (d3 300 s, d4 600 s)

Every file made was read back exact in d3; `verified` for d4 is made less unlinked. KV flushes and compactions are summed over
members (they sit on three or four of them). d3 records none, and no packing-pass counter exists.

| cell (members) | d3 files | d4 made | d4 verified | verify s | drain s | KV flushes | compactions | packed | peak backlog |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q3R (3) | 45,161 | 280,798 | 245,737 | 340.6 | 57.6 | 444 | 10,034 | 251,166 | 33,733 |
| Q6R (6) | 36,441 | 212,052 | 185,585 | 260.1 | 114.6 | 297 | 5,282 | 140,369 | 68,973 |
| Q9R (9) | 36,148 | 212,349 | 185,842 | 261.7 | 110.3 | 275 | 6,032 | 102,261 | 103,416 |
| Q3T (3) | 45,506 | 286,051 | 250,333 | 326.0 | 117.3 | 456 | 11,441 | 256,489 | 33,094 |
| Q9T (9) | 35,780 | 225,942 | 197,741 | 256.3 | 111.2 | 296 | 6,897 | 116,460 | 102,698 |
| Q6T (6) | 37,179 | 240,062 | 210,095 | 291.6 | 115.0 | 342 | 8,549 | 167,954 | 70,416 |

All members of a cell share one host and drive, so more members add processes, not hardware.

## SR memory: early reading for K183/K198 (rehearsal, not on the candidate)

Resident MiB per process group. No verdict: the plateau check needs 12 h (client cap 818.8 MiB).

| daemon | 0.25 h | 1 h | 2 h | 3 h | 4 h | peak | processes |
|---|---:|---:|---:|---:|---:|---:|---:|
| client-0 | 196 | 257 | 308 | 279 | 302 | 344 | 4 |
| client-1 | 195 | 293 | 283 | 298 | 301 | 343 | 4 |
| node-1 | 81 | 80 | 83 | 99 | 79 | 149 | 6 |
| node-2 | 123 | 124 | 109 | 138 | 97 | 177 | 7 |
| node-3 | 87 | 133 | 126 | 85 | 138 | 187 | 7 |
| node-4 | 73 | 76 | 84 | 110 | 109 | 137 | 5 |
| node-5 | 62 | 64 | 62 | 60 | 61 | 80 | 7 |
| node-6 | - | - | 66 | 66 | 66 | 81 | 1 |
| node-7 | - | - | - | 61 | 65 | 74 | 1 |

## Run book deviations

1. A lane cannot be run as written: one driver attempt is one transport, in file order. Used one attempt per group:
   `candidate_run.py --groups G --skip <all others> --src SRC --faults FAULTS --sha SHA --dir /data1/08/c4r/G --transport T`
   (RDMA adds `--rdma-dev mlx5_2 --rdma-ip 172.16.223.N`, N = 57..60 for fcstor003..006).
2. Built by hand per host, not with `efs-build.sh` (four binaries, into NFS `~/efs/src`, short id), from `git archive` trees:
   `make -j16 all efsd efs-fuse efs-mgmt tests/faults/efsd tests/faults/symlink-replay-client tests/faults/fullwait-client`
   with `EFS_FUSE_PREFIX`, `EFS_GIT_ID`/`EFS_GIT_DESCRIBE` = full SHA and, in `FAULTS`, `EFS_FAULTS=1`.
3. libfuse's library directory is `lib`, not `lib64`. 4. The fcstor RDMA device is `mlx5_2`, not `mlx5_0`.
5. The driver sets `EFS_GIT_BRANCH=candidate` for its own makes. 6. The quota note is stale (368k files free).
7. Used `EFS_STORE_ROOT=/data1/08`, `TMPDIR=/data1/08/c4r/tmp-G`, `EFS_MOUNT_ROOT=/tmp/efs/mounts`.
8. SANT leaves six store directories in the slot (`c-*`, `k110-*`, `race-*`), a Q cell one (`cluster-*`); removed by hand.

## h01 command, limits

`python3 tests/live/append_failover.py --root /data1/08/<run>/repN --port 19500 --rel <build>/FAULTS --records 2000 --writers 4
--peer-writers 1 --lose-reserve-every 97 --lose-reserve-max 4 --transport rdma` with `EFS_RDMA_DEV=mlx5_2`. Cleanup: delete the
run directory and its mounts by literal path, release the host. † Hi's plan figure is not a candidate 3 wall. Raw logs are not
kept; the figures above are what remains.
