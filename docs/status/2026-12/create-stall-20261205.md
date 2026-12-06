# A parallel small-file create load stalls every `close()` for about 26 s (Dec 5 2026)

**Purpose:** find why devel stalled under a parallel create load in another agent's K236 measurements (amd, three loopback
members, each thread `open(O_CREAT|O_EXCL)` + one 4 KiB `pwrite()` + `close()`). Facts only: no fix, no design.
**Verdict: REPRODUCED and explained on xorinox. nuc ran (section A) and did not reproduce it: its fsync-bound rate never filled the quota. amd not used (not allowed).**
No row, decision, known error or limit states this behaviour; [K151](../k/K151.md), [K147](../k/K147.md) and
[K176](../k/K176.md) cover its parts (section "Rows that touch it").

## Finding, in POSIX terms

- Load: a create load that writes one 4 KiB `pwrite()` per new file, on a cluster whose per-member quota is 1 GiB (the
  default of `tests/k33_daemons.py`), against a store that is still filling.
- `open(O_CREAT|O_EXCL)` and `pwrite()` return at normal speed (median 1.4 to 4 ms and 0.03 to 0.07 ms).
- `close()` of the written file blocks for **24.5 to 28.6 s** (the longest `close()` of every shape that stalled over 20 s;
  three shapes stalled less: 11.2, 10.7 and 3.0 s, runs 71 and 43, the end of an earlier stall), then returns 0. No call
  returned an error (0 errors in every shape of every run; no `ENOSPC`, no `EIO`).
- Every writer thread ends in its own `close()`: at the first sample taken after 2 s without any completed file, 8, 16 or
  32 of 8, 16 or 32 threads were in `close()` and none in `open()` or `pwrite()`. Files per second fall to 0 for 5 to 7 of
  the 8 s of a shape, so a stalled shape runs at 1 % to 50 % of its normal rate (30 to 1,926 files/s against 2,300 to 4,450).
- The data is intact afterwards: in the five runs that read back the first and last 10 files of every directory, 8,800
  files, 0 wrong, 0 read errors (one of the five had three stalled shapes).
- Not a property of a shape: 1 mount x 8, x 16, x 32 threads, 2 x 8 and 4 x 8 all stalled, in runs of different orders.
  A shape stalls when the store is full when it runs; the shapes that ran later in a run stalled more often.
- Without `pwrite()` it never happens (data is the only thing that fills the quota).

## Cause

One chain, each step measured on the page below.

1. A file with a 4 KiB write holds one 64 KiB fragment on each of the three members until it is packed (25.31 MiB used
   per member for 405 files on nuc: 64.0 KiB each; `frag_len=65536` in the stack). 1 GiB holds 16,384 such files.
   At 3,000 to 4,000 files/s that is reached in 4 to 6 s.
2. The packer packs the files in bursts and quota usage falls (for example 1,032 to 614 MiB, 1,024 to 545 MiB), the
   writers fill it again within 2 to 3 s, and each member reports 1,024 MiB used of a 1,024 MiB quota.
3. The packer's next segment upload is refused as full. Its log says `packer: segment g0 id=... written degraded:
   fragment 2 for node 3 not acknowledged (rc=-11); marked for rebuild on return` (`rc=-11` is `EFS_ERR_QUOTA`). That
   path (the segment is written on two fragments because the third member refused as full) sets `pk.g[group].backoff_until_ns = now + PK_FAIL_BACKOFF_NS` ([`src/server/packer.c:1111`](../../../src/server/packer.c);
   the other four failure sites, 1009, 1023, 1096 and 1122, do the same; the pass is skipped while it runs at 1737). The code comment at that site speaks of an unreachable member; the member here was up and full. The back-off is
   **30 s** (`backoff_ms = 30000`, `packer.c:2096`; header comment `packer.c:53`).
4. While the group is backed off nothing frees space: no `packer: group=` line for 25 to 30 s (runs 72 and 73, `4x8:1`:
   lines at seconds 3 and 4 of the shape, the next at second 34; run 72, `2x8:1`: first line at 27, `1x32:1`: 27 and 28),
   then one burst packs 2,200 to 15,900 files in a second and usage falls (to 545 to 649 MiB, or 73.7 %).
5. Meanwhile every `close()` waits in the client's full-store loop. All threads sit in
   `usleep` in `report_retry_pause` ([`src/client/write.c:3107`](../../../src/client/write.c)), called from
   `put_fragments_parallel_run` (the `PUT_FULL_ASK_MS` = 50 ms ask; gdb did not print the line inside the inlined function, so the call
   is `write.c:5857` or `write.c:5901`, the two sites that pause on a full member; the mount's `put quota backpressure` line,
   `write.c:5811`, comes from the same function) through
   `chunk_put_worker` (`write.c:12472`), `put_pool_run` (12408) and `flush_pipe_drain` (9170). The loop asks the full
   member again every 50 ms. It ends when a fragment is accepted, when the members' verdict is final (30 s,
   `EFS_WAIT_B_MS`, `put_full_slots_final` `write.c:4619`; a quota refusal always says `wait=1`, `reclaim.c:869-883`), or
   at the call's deadline, which `close()` does not have ([put-lifecycle](../../how-it-works/put-lifecycle.md) section 2).
   The wait is a **fixed 50 ms pause in a retry loop on a full member**, not a lock and not the commit rate.

The 25 to 28 s is the packer's 30 s back-off minus the time between its failed pass and the writers' first `close()`.
What lets the `close()` return was not measured apart from the packer burst (see "Not determined").

## Numbers

All runs: devel `1adbb98c2`, three loopback members over TCP (`EFS_TRANSPORT=tcp`), `tests/faults/efsd`, mounts
`efs-fuse` on members 1, 2, 3, 1 (mount i on member 1 + i mod 3), directories of the threads' own, 4 KiB `pwrite()`,
per-member quota 1 GiB unless stated. Shapes are MOUNTSxTHREADS; `:1` is with `pwrite()`, `:0` without.

### Hosts and builds

| | xorinox | nuc |
| --- | --- | --- |
| CPU, memory | Ryzen 9 7940HS, 16 threads, 60 GiB | i5-1135G7, 8 threads, 30 GiB |
| OS, libfuse, Python | Linux 6.12.0-264.22.1.el10_3, fusermount3 3.16.2, 3.12.16 | same |
| `/home` | XFS on `rl-home` (NVMe) | XFS on `rl-home` |
| tree and build | `git archive` of the branch head at the time, `make all`, `make tests/faults/efsd`; source of `src/` = devel `1adbb98c2` | same |
| sha256 `efsd` (first 16 hex digits; the binaries were deleted with the trees) | `acd2b3cb9d9d6f69` | `17489f96842b2a5f` |
| sha256 `efs-fuse` | `563cd27c1f954065` | `5ee04236532a8bfb` |
| sha256 `efs-mgmt` | `c84b43ce7622adcc` | `cc021342e11c32b2` |
| sha256 `tests/faults/efsd` | `4e344cf161e7e01e` | `c1bab95181ec76bb` |
| ports | `EFS_EVIDENCE_PORTS=40100-40199` (`k33_daemons.free_port`); `efs-mgmt status` showed 40100 to 40104 | same; `ss -ltnp` showed only `efsd` on 40100, 40101, 40102 |

Both hosts were idle (load 0.00, no foreign `efsd`, no FUSE mount but the desktop portal) at the start. Ports 17000 to
17999, 27432 and 27433 were never picked (the range above; discovery off, `--discovery-port 0`; `ss` was run once, on nuc). Members' stores and the
mounts' working directories were under `TMPDIR`: `$HOME/efs-createstall-tmp` (XFS) for section A, `/dev/shm/efs-createstall-tmp`
(tmpfs) for everything after it. **`/dev/shm` is outside `$HOME`**: a deviation from the host rule, taken because the
XFS runs were disk-bound (section A); the directory was private to this work and is removed. The first tmpfs try under
`/run/user/1000` lost its files at logout (systemd removes it), so its raw data is gone; its stalled/not stalled pattern
is in section B.

### A. nuc and xorinox on XFS: no stall, the disk is the limit

Three fresh clusters, 4 s per shape, three shape orders (`step1.sh`). Files per second, run 1 / 2 / 3.

| shape | nuc `:1` | xorinox XFS `:1` | nuc `:0` | xorinox XFS `:0` |
| --- | --- | --- | --- | --- |
| 1x8 | 101 / 99 / 95 | 100 / 91 / 102 | 234 / 229 / 224 | 236 / 211 / 220 |
| 1x16 | 138 / 142 / 135 | 159 / 106 / 148 | 285 / 327 / 316 | 346 / 174 / 351 |
| 1x32 | 177 / 179 / 174 | 196 / 106 / 198 | 287 / 302 / 331 | 331 / 180 / 333 |
| 2x8 | 138 / 131 / 131 | 144 / 101 / 150 | 368 / 360 / 381 | 458 / 359 / 362 |
| 4x8 | 188 / 183 / 162 | 195 / 112 / 191 | 482 / 554 / 533 | 566 / 319 / 597 |

- Throughput rises with threads and mounts in nearly every run (the other agent saw 3,540 to 3,886 files/s at 1x8 on amd;
  here 91 to 102). The members commit 410 to 1,360 times a second (5.2 to 5.7 commits per file with a write, 3.1 without)
  and each `open()` and `close()` waits one commit: median `open` 35 to 42 ms at 1x8, `close` 40 to 45 ms. Both hosts are
  bound by the fsync of three members on one device.
- No shape ran at a small fraction of the one-mount rate. A file holds 64 KiB per member, so a run of five `:1` shapes
  (about 3,300 files on nuc) used about 210 MiB per member and the 1 GiB quota was never reached. **nuc was not run long
  enough to reach it** (at 177 files/s that takes about 95 s); I went to xorinox instead of making that run.
- Longest `open()` in any shape: 901 ms (xorinox run 2, 1x32:0). Longest `close()` in a `:1` shape: 536 ms (nuc run 3, 4x8).

### B. xorinox on tmpfs: the stall

Same three orders (`step1.sh`, 4 s per shape), in the `/dev/shm` run. Files per second; **bold** is a stalled shape
(longest `close()` over 10 s).

| shape | run 1 | run 2 | run 3 |
| --- | --- | --- | --- |
| 1x8:1 | 2,704 | 2,363 | 2,414 |
| 1x16:1 | **1,916** | 2,908 | 3,033 |
| 1x32:1 | 3,352 | 3,856 | 3,268 |
| 2x8:1 | **564** | 3,373 | 3,509 |
| 4x8:1 | **1,924** | 3,934 | 4,180 |

First tmpfs try (`/run/user`, raw files gone, summary printed at the time): run 1 no stall. Run 2: 2x8, 1x32, 1x8 and
1x16 stalled (1,914 to 1,926 files/s in a 4 s shape). Run 3: 1x8 and 1x32 stalled, and 1x16 ended with a late stall
(3,218 files/s, longest `close()` 24.9 s). The `:0` shapes of that try were never stalled: 5,889 to 6,006 (1x8), 6,852
to 6,940 (1x32), 8,306 to 8,584 (2x8), 11,118 to 11,598 (4x8), 7,552 to 8,018 (1x16) files/s, longest `close()` 1.2 ms,
longest `open()` 53.7 ms. (The `:0` lines of the `/dev/shm` run were not printed; run 31 below is a 30 s `:0` shape.)

Frequency, quota 1 GiB, default packer back-off, 8 s per shape, sequences of four or five shapes (`scripts/evidence/create-stall/step2.sh`; a run is
"stalled" when any `close()` took over 10 s): the batches were runs 1-3: 2 of 3; 41 and 43: 1 of 2; 51 to 53: 3 of 3;
61 to 65 (with read-back): 1 of 5; 71 to 73: 3 of 3; 81 and 82: 2 of 2; 92 and 94: 1 of 2. **13 of 20 runs.** The
differences between batches are not explained.

### C. Per-call latency, normal and stalled (xorinox tmpfs, 8 s shapes, ms)

| shape and run | files/s | open p50 / p99 / max | pwrite p50 / p99 / max | close p50 / p99 / max | files per second of the shape |
| --- | --- | --- | --- | --- | --- |
| 1x8:1 normal | 2,384 | 1.40 / 4.54 / 19.45 | 0.03 / 0.11 / 3.31 | 1.59 / 5.34 / 23.86 | 2614 2512 2464 2514 2131 1921 2398 2508 |
| 1x8:1 stalled | 957 | 1.40 / 2.52 / 20.98 | 0.03 / 0.10 / 0.21 | 1.40 / 2.03 / **25,756.94** | 2795 2701 2153 0 0 0 0 0 |
| 1x32:1 normal | 3,308 | 3.96 / 15.28 / 34.67 | 0.06 / 0.34 / 1.80 | 4.36 / 14.79 / 65.60 | 3539 2783 3813 3269 3767 2816 3731 2713 |
| 1x32:1 stalled | 471 | 3.41 / 9.91 / 27.16 | 0.06 / 0.28 / 0.48 | 3.77 / 28.97 / **24,535.90** | 3738 0 0 0 0 0 0 0 |
| 2x8:1 stalled | 958 | 2.07 / 3.40 / 12.94 | 0.04 / 0.14 / 0.28 | 2.04 / 3.38 / **26,078.35** | 3756 3686 205 0 0 0 0 0 |

Per mount and per thread (files per second per mount; files per thread over the 4 s shape):

| shape and run | files/s per mount | files per thread, min to max |
| --- | --- | --- |
| 4x8:1 stalled (`/dev/shm` run 1) | 480, 481, 483, 480 | 231 to 250 |
| 4x8:1 normal (run 2) | 982, 975, 976, 1,002 | 441 to 590 |
| 2x8:1 stalled (run 1) | 282, 282 | 136 to 147 |
| 1x16:1 stalled (run 1) | 1,916 | 467 to 490 |
| 4x8:1 on nuc (XFS, run 3, disk-bound) | 34, 34, 47, 46 | 7 to 52 |

All mounts and threads of a stalled shape stop together; none is spared.

It stalls after 2 to 5 s, not from the first second: the first seconds run at the normal rate until the quota is full.
At the sample after 2 s without a completed file, `efs-mgmt status` showed `used=1.00 GiB quota=1.00 GiB (100.0%)
available=0` on all three members and `Usable bytes: used=2147483648 free=0`; member 1 led groups 0 and 2, members 2
and 3 none; no member was down. The mount log repeats `put quota backpressure ino=... retaining object and ACKs within
existing retry budget`. Member 1's packer thread sat in its idle sleep (`pk_main`, `packer.c:2086`); the other members' backtraces were not read.

### D. Confirmation: the stalls move with the packer's back-off, and go away with room

One setting that the source already has: `EFS_FAULT_PACK_FAIL_BACKOFF_MS` (`packer.c:2103`, read by the `EFS_FAULTS`
build `tests/faults/efsd`, which `k33_daemons` runs), set for the members and mounts with `--env`. Quota 1 GiB, sequence
`4x8:1 2x8:1 1x32:1 1x8:1`, 8 s per shape. Longest `close()` over all four shapes:

| back-off | runs | longest `close()` per run | stalled runs |
| --- | --- | --- | --- |
| 30,000 ms (default) | 92, 94 | 275 ms; 25,268 ms | 1 of 2 (13 of 20 above) |
| 10,000 ms | 95, 96, 97 | 8,260; 7,025; 7,296 ms | 3 of 3 stalled, each 3.8 to 8.3 s, shorter than the 10 s back-off |
| 3,000 ms | 91, 93, 98, 99 | 1,405; 1,383; 585; 1,243 ms | 0 of 4 (zero-file seconds: 0 or 1) |

| quota | runs | result |
| --- | --- | --- |
| 4 GiB, five-shape sequence | 42, 44 | longest `close()` 36 ms and 35 ms; no zero-file second; peak used per member about 3.0 GiB of 4 |
| 1 GiB, same sequence, same batch | 41, 43 | run 41 none (216 ms), run 43 stalled (10,686 ms in `1x8:1`, 33 files/s) |
| 1 GiB, one shape `1x8:1`, 12 s | 11, 12, 13 | none (longest `close()` 260, 49, 36 ms); peak used 943 to 968 MiB: the packer kept the store just under the quota |
| 4 GiB, one shape `1x8:1`, 12 s | 21, 22, 23 | none (34, 43, 28 ms); peak used 1.7 GiB per member |
| 1 GiB, `4x8:0`, 30 s | 31 | none; 348,000 files; used 0 MiB; longest `close()` 2 ms |

## Rows that touch it

I grepped `docs/status/k/*.md`, `docs/status/decisions.md`, `docs/status/known-errors.md`,
`docs/using/alpha-1.0-posix.md` and `docs/backlog/work-items.md` for `put_fragments_parallel_run`, `report_retry_pause`,
`PK_FAIL_BACKOFF`, `fail_backoff`, `put_full_slots_final`, `EFS_WAIT_B_MS`, `quota backpressure` and `written degraded`.

- `put_fragments_parallel_run`: [K096](../k/K096.md), [K176](../k/K176.md). K176 (VERIFY) says a full cluster gives
  `ENOSPC` to `write()`, `fsync()` and `close()`; here `close()` waits 26 s and then succeeds because room came back, which
  that row does not describe.
- `written degraded`: [K041](../k/K041.md) (a segment written degraded on a member stopped 27 s earlier; fixed by probing
  destinations) and [K036](../k/K036.md) (restart windows). `quota backpressure`: the log line is named in
  [K176](../k/K176.md) and [K177](../k/K177.md). None says it can hold a writer.
- `report_retry_pause`, `PK_FAIL_BACKOFF`, `fail_backoff`, `put_full_slots_final`, `EFS_WAIT_B_MS`: **no match** in any of
  the five places. The 30 s packer pause is
  described in [gate-profile-20261104](../2026-11/gate-profile-20261104.md): item 2 (a fixed 30 s pause per group after any
  failed or degraded upload, then `EFS_PACK_FAIL_BACKOFF_MS`, now `EFS_FAULT_PACK_FAIL_BACKOFF_MS`; the K37 and B6 tests set
  2 s) and its table line for `EFS_B6_MODES=full`: "packer waits with node 3 at quota (30 s backoff per failed upload)".
  So the pause on a full member is known as a **test-time cost**; nothing there says that a client waits for it.
- [K151](../k/K151.md) and [D56](../decisions.md#d56--k151-the-packers-remaining-lag-is-a-known-limit-for-alpha-user-nov-23)
  (known limit, `alpha-1.0-posix.md` line 164): the packer trails a create load by tens of seconds and "catches up when
  the load drops or quota pressure rises". Here the packer ramped to its full rate (`rate=5000 pressure=1.00` in every
  telemetry line) and still sat idle for 30 s, because of the failure back-off, not its busy-rate floor. The limit does not
  say a writer waits for that.
- [K147](../k/K147.md) (FIXED): the quiet age shrinks under quota pressure; "Owed: a faster creator can still fill a 4 G
  quota". This is that case, with the visible cost named.
- [K170](../k/K170.md) (client cache full, `ENOMEM`) and [K172](../k/K172.md) (slow store, `EAGAIN`): not this; no packer or quota in them.

I would not call it a new defect on my own: it is the sum of K151's limit, K147's open note and K176's wait. It is a
behaviour no page states: **a mount can have every `close()` blocked for about 26 s while the members and the packer are
idle.** The coordinator decides whether that is a new row.

## Reproduction

Prerequisites: a Linux host with FUSE (`fusermount3`), `make`, `gcc`, Python 3.9 or newer, a private tmpfs directory.
Ports: only the kernel-picked ones in the range given. Raw output stays outside Git.

```bash
# on the host: copy the tree (git archive, not a piped macOS tar), build
git archive <head> | ssh HOST 'mkdir -p $HOME/efs-createstall && tar -x -C $HOME/efs-createstall'
ssh HOST 'cd $HOME/efs-createstall && make -j8 all && make -j8 tests/faults/efsd'
# the stall, in a screen on the host (tmpfs TMPDIR, five shapes at 1 GiB, 8 s each, read-back, snapshot on a stall)
ssh HOST 'mkdir -p /dev/shm/efs-createstall-tmp; cd $HOME/efs-createstall; export TMPDIR=/dev/shm/efs-createstall-tmp
  SECONDS_PER_SHAPE=8 bash scripts/evidence/create-stall/step2.sh 1 "4x8:1 2x8:1 1x32:1 1x8:1 1x16:1" --quota 1G --verify
  python3 scripts/evidence/create-stall/summarize2.py 1'
# the confirmations
#   back-off:  ... step2.sh N "4x8:1 2x8:1 1x32:1 1x8:1" --quota 1G --env EFS_FAULT_PACK_FAIL_BACKOFF_MS=3000
#   quota:     ... --quota 4G     (step4.sh and step4b.sh run the single-shape and the 1G/4G batches above)
#   XFS runs of section A: TMPDIR under $HOME, bash scripts/evidence/create-stall/step1.sh, then summarize.py
```

A run is a stall when `scripts/evidence/create-stall/summarize2.py` shows `close_max_ms` above 10,000 or `zero_seconds` above 2. About half of the runs at
1 GiB stall; run until one does. Each shape's JSON line also has the per-second file counts, the per-call latencies, the
used bytes per second of every member, the packer's telemetry per second and, after a stall, `snapshot` (who waits in which
call) and the files `snap-N/sK-*.bt` (gdb backtraces of the three members and the mounts) and `sK-status.txt`. Cleanup: kill
nothing by pattern; the script stops its own cluster (`Cluster.stop_all`); then `~/bin/edelete --force --delete
/dev/shm/efs-createstall-tmp $HOME/efs-createstall`, and check `grep efs-createstall /proc/mounts` is empty.

Scripts: `scripts/evidence/create-stall/create_saturation.py` (adapted from `ad2bedd77:scripts/evidence/k236/create_saturation.py`:
per-thread counts, per-call latencies, errno counts, stuck-call report, used bytes per second, packer series, read-back,
gdb snapshot, `--quota`, `--env`, `--fsync`, `--size`), `scripts/evidence/create-stall/step1.sh`, `step2.sh`, `scripts/evidence/create-stall/step4.sh` (single shapes at 1 GiB and 4 GiB, and the 30 s no-write shape),
`scripts/evidence/create-stall/step4b.sh` (the five-shape sequence at 1 GiB and 4 GiB), `scripts/evidence/create-stall/summarize.py` and `summarize2.py` (all in that directory). Raw outputs were read on the hosts and deleted with them; the numbers above are the summary.

## Not determined

- **amd.** Not used (not allowed). That the K236 agent's `4x8` and `1x32` stalls were this one is the best fit, not shown:
  its shapes ran in the order 1x8, 1x32, 4x8 on one cluster, 4 s each, 16,384 files fill the quota, and its `1x32`
  stalled in 1 of 3 runs, which fits a stall that occurs in about half of the runs.
- Whether `close()` can return `ENOSPC` in this state: none was seen, but the client's verdict (30 s, `EFS_WAIT_B_MS`)
  and the packer's pause (30 s) are the same length, and a stall that outlasts the verdict ends the wait with
  `EFS_ERR_QUOTA` (put-lifecycle section 3). Not tried with a back-off above 30 s.
- A segment written degraded because a member is full, not unreachable: the packer's own upload is refused while the
  writers' retries hold the freed room. Listed as a follow-up, not studied.
- What ends the writers' wait: a fragment accepted after the packer burst, or the 30 s verdict. Not measured separately.
  The closes all returned 0 and the data was intact, which points to room coming back.
- Which of the three packer back-off sites fired in each stall. Only run 81's log shows the line (`written degraded ...
  rc=-11`); I kept the first and last four non-telemetry lines per member, and the others were elided.
- Why the packer's own segment upload is not admitted when the store is full, and why a pass that frees space then waits
  30 s. Source of the back-off is read; its reasons are not studied.
- Larger quotas: 4 GiB did not stall in two five-shape runs and three single-shape runs, but K147 records that a faster
  creator can fill 4 G; not tried. RDMA, more than three members and a real device were not tried (tmpfs).
- Why the stall rate differs between batches (1 of 5 in runs 61 to 65, 3 of 3 elsewhere). The read-back and the
  `--verify` listing add time before the next shape; it was not isolated.
- nuc: the stall was not reached (section A); no long nuc run.
