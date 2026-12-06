# A parallel small-file create load stalls every `close()` for about 26 s on tmpfs (Dec 5 2026)

**Purpose:** find why devel stalled under a parallel create load in another agent's K236 measurements (amd, three loopback
members, each thread `open(O_CREAT|O_EXCL)` + one 4 KiB `pwrite()` + `close()`). Facts only: no fix, no design.

## Finding, in POSIX terms

`close()` of a file that was created and given one 4 KiB `pwrite()` blocks for **24.5 to 28.6 s** and then returns 0, when
many threads create such files in parallel on three loopback members whose per-member quota (1 GiB, the default of
`tests/k33_daemons.py`) is full, with the members' storage on **tmpfs**. `open(O_CREAT|O_EXCL)` and `pwrite()` stay fast
(median 1.4 to 4 ms and 0.03 to 0.07 ms). A caller expects `close()` to return promptly, with 0, or with `ENOSPC` if the
file system is full. Nothing on disk is wrong: the data is intact afterwards (8,800 files read back, 0 wrong). The same
wait ends with `ENOSPC` (or `EIO`) if a client bound that is 1.4 to 5.5 s longer than the measured stalls wins (section
"Cause", step 5). With the packer pause set to 40 s, so that the 30 s bound wins, `close()` returned -1 `ENOSPC` 8,179
times (after up to 30.0 s), -1 `EIO` once, and `pwrite()` returned -1 `ENOSPC` 49,118 times (section F; what the members hold for those files was not measured); at the default
pause no `ENOSPC` was seen. By the code that `ENOSPC` would come while the quota is filled mostly by 64 KiB fragments of not-yet-packed 4 KiB
files, so the file data stored is a small fraction of the quota; how much was not measured.

- Every writer thread ends in its own `close()`: at the first sample taken after 2 s without any completed file, 8, 16 or
  32 of 8, 16 or 32 threads were in `close()` and none in `open()` or `pwrite()`. Files per second fall to 0 for 5 to 7 of
  the 8 s of a shape (30 to 1,926 files/s against 2,300 to 4,450).
- Stall means a `close()` over 10 s. In 16 of 29 runs at the 1 GiB default (table in section B) at least one shape stalled;
  in the stalled shapes the longest `close()` was 24.5 to 28.6 s, except two shapes with 10.7 s and 11.2 s (runs 43 and 71,
  the end of an earlier stall). Not a property of a shape: 1 mount x 8, x 16, x 32 threads, 2 x 8 and 4 x 8 all stalled.
- Without `pwrite()` it never happens in the runs made (no data fills the quota).
- **It was not reproduced on a disk.** Fifteen runs under `$HOME` on xorinox (XFS) with the quota cut to 16 MiB to
  256 MiB: longest `close()` 0.3 to 4.2 s, no `written degraded` line, 0 errors (section E). Those runs do not show that
  tmpfs is required: with these quotas the segment reserve is its 16 MiB minimum, 6 to 100 % of the quota against 1.6 % at
  1 GiB, and at 70 to 180 files/s the used bytes at the one sample taken (run 105) were below the quota, which the stall needs (cause, step 3).

**Verdict.** Measured on tmpfs-backed members only. By the code it is not specific to tmpfs: no admission branch depends on
the file system; it needs a fill rate that holds used bytes at the quota while the packer's segments outrun the deleter.
Not reproduced on a disk, where the two hosts' fill rate was 13 to 64 times lower (XFS 70 to 180 files/s against 2,300 to
4,450 on tmpfs). A disk-backed run at a high fill rate with a quota of 1 GiB or more was not made. Measured: the stall, its
size, that every thread waits in `close()` in the client's retry on a full member, that the members and the packer log
nothing for 25 to 30 s while used bytes stay flat at the quota, one packer failure line (`written degraded ... rc=-11`),
and that the stall length follows `EFS_FAULT_PACK_FAIL_BACKOFF_MS` (3 s, 10 s, 30 s). Inferred: that the 30 s packer
back-off keeps space from being freed in every stall. Whether the segment reserve was used up at the refusal: Not shown: in two of four stalls the failure that starts the pause was not logged; silent back-off sites exist (`packer.c:1009`, `1023`, `1122`) (step 3, section F). Open: what ends the writers' wait, what `close()` returns
when the client bound wins (measured only with the pause set to 40 s, section F). No row, decision, known error or limit states this behaviour;
[K151](../k/K151.md), [K147](../k/K147.md) and [K176](../k/K176.md) cover its parts (section "Rows that touch it").

## Cause

Each step says whether it was measured or inferred.

1. **Measured.** A file with a 4 KiB write holds one 64 KiB fragment on each of the three members until it is packed
   (25.31 MiB used per member for 405 files on nuc: 64.0 KiB each; `frag_len=65536` in the stack). 1 GiB holds 16,384 such
   files (arithmetic), reached in 4 to 6 s at 3,000 to 4,000 files/s.
2. **Measured.** The packer packs the files in bursts and used bytes fall (1,032 to 614 MiB, 1,024 to 545 MiB); the
   writers fill it again within 2 to 3 s, and each member reports 1,024 MiB used of a 1,024 MiB quota.
3. **One line measured, the rest inferred.** The packer's next segment upload is refused with `EFS_ERR_QUOTA`. Its log
   says `packer: segment g0 id=... written degraded: fragment 2 for node 3 not acknowledged (rc=-11); marked for rebuild
   on return` (run 81, the only run whose log kept it; `rc=-11` is `EFS_ERR_QUOTA`). That path sets
   `pk.g[group].backoff_until_ns = now + PK_FAIL_BACKOFF_NS` ([`src/server/packer.c:1111`](../../../src/server/packer.c));
   the four other failure sites (1009, 1023, 1096, 1122) do the same, five in all. The comment at 1118-1121 (an unreachable
   member) belongs to site 1122; site 1111 carries the K37 comment, and here the member was up and full. A group in
   back-off packs nothing: the check is at `packer.c:1499` and the pass is skipped at 1737. The back-off is **30 s**
   (`backoff_ms = 30000`, `packer.c:2096`; header comment `packer.c:53`).
   *Segment reserve (the code allows it; section F found 5.1 to 6.5 MiB of it free 75 to 95 ms before the logged failures, and Not shown: in two of four stalls the failure that starts the pause was not logged; silent back-off sites exist (`packer.c:1009`, `1023`, `1122`)).* Client
   fragments are admitted up to the quota (`src/server/store.c:3455-3458`); a segment up to the quota plus a reserve of
   1/64 of it, at least 16 MiB, at most 256 MiB (`src/server/segment_store.c:230-237`, check at `382-388`). The reserve is room above the quota that only the
   packer's segment writes may use; it is
   used by segment fragments written while the used bytes sit at the quota, and comes back only when the deleter removes
   the files those segments replaced (`reclaim.c:482-483`, `store.c:2452-2458`, `deleter_main` `reclaim.c:647`); clients
   take every freed byte at once. A segment fragment is at most 64 KiB (a segment image is at most 128 KiB, each member
   stores half: `erasure.h:38`, `common.h:28`, `packer.c:1000`), so 16 MiB is about 260 segment fragments, about 8,000
   files packed while deletes lag. The used bytes I have are 1,024 MiB flat during the pause (step 4) and 1,036 to
   1,040 MiB right at the end; quota plus reserve is 1,040 MiB, so the figure points to an exhausted reserve; it was not measured at the moment of the refusal, and it does not
   rule one out. **The physical-floor check cannot refuse here, and is no longer an open explanation:** the same
   `EFS_ERR_QUOTA` also comes from `server_phys_admit_locked` (`segment_store.c:385`), but that check is per member
   against the whole device's free space, with a floor of max(1/20 of the device, 1 GiB) plus the 256 MiB journal minimum
   (`phys_floor`, `src/server/reclaim.c:886-938`), resampled every 500 ms. On a 31 GiB tmpfs with a few GiB used, or on
   XFS with hundreds of GiB free, a refusal is impossible given those free-space figures; the tmpfs free space at the time of the stalls was not recorded. The count of `written degraded` lines per member in every
   stalled run (A2) was **not made**: the raw logs of those runs were not kept, and the new counters were only run on XFS.
   Step 4 rests on two runs (72, 73) and the first line of step 3 on one (81); the back-off is per group
   (`packer.c:110`) and member 1 led two groups, so one member's line does not describe all groups.
   *The five back-off sites, by the code (reviewer's reading).* 1111 logs (`packer.c:1105`). 1096 logs (`:1084`) but needs a
   spare member (`efs_pack_destinations_skip`, `:1081`), unreachable with three members. 1009 is silent and is not reached by
   a full member (`pk_place` fails only when `efs_pack_destinations_skip` fails, `:913`; a full member still answers the
   heartbeat probe, `:897`). 1023 is silent: the PACK_ADMIT raft propose failed (`admit_errors` counts it). 1122 is silent: two
   or three fragments refused (two members at quota plus reserve at once, no spare, so `:1084` is skipped and `nok < 2`), or
   one refused and `server_segment_mark`, a raft propose, failing (`:1104`), or a network error or timeout of a remote
   `pk_put_fragment` (`:831-832`). No other site sets `backoff_until_ns`. The code cannot choose between 1122 and 1023 for
   the silent stalls.
4. **Measured: silence and flat used bytes. Inferred: that the back-off is the reason.** During the pause there is no
   `packer: group=` line for 25 to 30 s (runs 72 and 73, `4x8:1`: lines at seconds 3 and 4 of the shape, the next at second
   34; run 72, `2x8:1`: first line at 27, `1x32:1`: 27 and 28), and used bytes stay at 1,024 MiB each second (run 72,
   seconds 7 to 34). Then one burst packs 2,200 to 15,900 files in a second and used falls (to 545 to 649 MiB, or 73.7 %).
   The 30 s fits the back-off and the setting changes it (section D); the one failure line is from another run.
5. **Measured stack; exits from the source.** Meanwhile every `close()` waits in the client's full-store loop. All
   threads sit in `usleep` in `report_retry_pause` ([`src/client/write.c:3107`](../../../src/client/write.c)), called from
   `put_fragments_parallel_run` (gdb did not print the line inside the inlined function, so the call is `write.c:5857` or
   `write.c:5901`; the mount's `put quota backpressure` line, `write.c:5811`, comes from the same function) through
   `chunk_put_worker` (12472), `put_pool_run` (12408, the inline single-batch path in the closing thread) and
   `flush_pipe_drain` (9170). The loop asks the full member again every 50 ms (`PUT_FULL_ASK_MS`, `put_full.h:53`). It
   ends at the first of these (`write.c:5853-5860`, `5898-5905`, `3099-3109`):

   | exit | condition and bound | result |
   | --- | --- | --- |
   | fragment accepted | room came back | OK |
   | the members' verdict is final (`put_full_slots_final`, `write.c:4619`) | 30 s (`EFS_WAIT_B_MS`) after the member's verdict last restarted: its first refusal, or the last rise of its reclaimed total (`put_full.h:31-36`, `45-49`); a quota refusal always says `wait=1` (`reclaim.c:869-883`) | `EFS_ERR_QUOTA` |
   | the PUT's own wait expired (`scoped && own_wait_expired`, `write.c:5856`, `5900`) | 30 s after the later of the PUT's start and its last new acknowledgement (`write.c:5997-5998`, `progress.c:584-585`; the start can be backdated, `progress.c:507-510`); not renewed by reclaimed room; `close()` runs in a wait scope (`efs_fuse/append.c:317-318`), so this exit applies | `EFS_ERR_QUOTA` |
   | the call's deadline (`efs_client_rpc_past_deadline`) | `close()` has none ([put-lifecycle](../../how-it-works/put-lifecycle.md) section 2, K171) | not reached |
   | cancel (`efs_wait_cancelled`, `write.c:3108`) | a stop of the mount | `EFS_ERR_QUOTA` (`write.c:5855-5858`, `5899-5902`) |
   | 128 attempts without an answer (`write.c:5862`; answered-full resends do not count, `5903`) | unanswered resends only | `EFS_ERR_QUOTA` |
   | a spare member (`put_quota_has_spares`, `write.c:5854`) | none with three members | not reached |

   `write.c:5859-5861` names [K171](../k/K171.md) for "none after the PUT's own wait: room reclaimed and refilled by
   others would keep the verdict open for ever". Every exit except an accepted fragment returns `EFS_ERR_QUOTA`, and
   `close()` then returns `-1` with `ENOSPC` (`efs_fuse/write.c:979`), or `EIO` if the inode's write-back is marked stalled
   (`efs_fuse/support.c:482`). **The measured 24.5 to 28.6 s is 1.4 to 5.5 s short of an error.** The race exists at the
   default back-off; every `close()` measured returned 0, so room came back before either bound. What lets the `close()`
   return was not measured apart from the packer burst. The wait is a **fixed 50 ms pause in a retry loop on a full
   member**, not a lock and not the commit rate.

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
| tree and build | `git archive` of the branch head at the time, `make all`, `make tests/faults/efsd`; `src/` = devel `1adbb98c2` (devel `0a82c15d5` differs in documents only) | same |
| sha256 `efsd` of sections A to D (first 16 hex digits; the binaries were deleted with the trees) | `acd2b3cb9d9d6f69` | `17489f96842b2a5f` |
| sha256 `efs-fuse` | `563cd27c1f954065` | `5ee04236532a8bfb` |
| sha256 `efs-mgmt` | `c84b43ce7622adcc` | `cc021342e11c32b2` |
| sha256 `tests/faults/efsd` | `4e344cf161e7e01e` | `c1bab95181ec76bb` |
| xorinox build of section E (branch head `26f0b82c9`; full sha256) | `efsd` `821d15d602f71bc15b38a14bc0bb6c5f16870e5a2db56a41833f18cab0a71dbc`, `efs-fuse` `3901e2ee62e45ca7ec6ec0d8db0bdc2018adf05d509cac4c0dd9e384a9ae918b`, `efs-mgmt` `06133b65e037eda3c25450cfdc28e4a777aa7a9298735f4b1750ed44908200d9`, `tests/faults/efsd` `833d78c6eb7668b493d6268cecb1df11b47cbff04909ff40e8724380a6b05ed4` | not run |
| xorinox build of section F (full sha256; `src/` = devel `1adbb98c2`, scripts at `3b704f982`) | `efsd` `ca6bb5e010abbdc727c8aa17f68ba6a1ae7828b84f4052a1e2ce3132499f1b56`, `efs-fuse` `f66ddb9feced4a43df90a58aede7e9ccaa176d6598d906cf56cece454977dfb4`, `efs-mgmt` `da132d87f01219258c688b1b4b3d41d8f69669fcfb7cfd136d5333d5a9d5509e`, `tests/faults/efsd` `9514cdeb1eabd3528597bbb3a3e083ac47722680368ddb69442eeabb068da648` | not run |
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

Frequency of stalled runs, all batches, tmpfs, one threshold: a run stalled when any `close()` took over 10 s. Quota
1 GiB and the default 30 s back-off unless the row says otherwise. (`step1.sh` runs: 4 s shapes; `step2.sh` runs: 8 s
shapes unless stated.)

| batch | runs | shapes | stalled |
| --- | --- | --- | --- |
| `step1.sh`, first tmpfs try (`/run/user`) | 3 | five `:1` and five `:0` shapes, 4 s | 2 of 3 |
| `step1.sh`, `/dev/shm` (table above) | 3 | same | 1 of 3 |
| `step2.sh` runs 1 to 3 | 3 | `4x8 2x8 1x32 1x8 1x16` | 2 of 3 |
| runs 11 to 13 | 3 | `1x8:1`, 12 s | 0 of 3 |
| runs 41, 43 | 2 | five-shape sequence | 1 of 2 |
| runs 51 to 53 | 3 | `4x8 2x8 1x32 1x8` | 3 of 3 |
| runs 61 to 65 (with read-back) | 5 | same | 1 of 5 |
| runs 71 to 73 | 3 | same | 3 of 3 |
| runs 81, 82 | 2 | `4x8 2x8` | 2 of 2 |
| runs 92, 94 (default back-off control) | 2 | same four | 1 of 2 |
| **1 GiB, default back-off** | **29** | | **16 of 29** |
| 4 GiB: runs 42, 44 (sequence), 21 to 23 (`1x8:1`, 12 s) | 5 | | 0 of 5 |

The differences between batches are not explained (runs 61 to 65 differ in having the read-back after each shape, which adds
time before the next shape; not isolated).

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
| 30,000 ms (default) | 92, 94 | 275 ms; 25,268 ms | 1 of 2 (16 of 29 above) |
| 10,000 ms | 95, 96, 97 | 8,260; 7,025; 7,296 ms | all three had a stall of 3.8 to 8.3 s (zero-file seconds 4 to 6 in four shapes), below the 10 s threshold and shorter than the back-off |
| 3,000 ms | 91, 93, 98, 99 | 1,405; 1,383; 585; 1,243 ms | none (zero-file seconds: 0 or 1) |

| quota | runs | result |
| --- | --- | --- |
| 4 GiB, five-shape sequence | 42, 44 | longest `close()` 36 ms and 35 ms; no zero-file second; peak used per member about 3.0 GiB of 4 |
| 1 GiB, same sequence, same batch | 41, 43 | run 41 none (216 ms), run 43 stalled (10,686 ms in `1x8:1`, 33 files/s) |
| 1 GiB, one shape `1x8:1`, 12 s | 11, 12, 13 | none (longest `close()` 260, 49, 36 ms); peak used 943 to 968 MiB: the packer kept the store just under the quota |
| 4 GiB, one shape `1x8:1`, 12 s | 21, 22, 23 | none (34, 43, 28 ms); peak used 1.7 GiB per member |
| 1 GiB, `4x8:0`, 30 s | 31 | none; 348,000 files; used 0 MiB; longest `close()` 2 ms |

### E. XFS under `$HOME`, small quotas, round 2 (A1, A3, A4)

xorinox, `TMPDIR=$HOME/efs-createstall-tmp` (XFS on NVMe), host idle at the start, build of the table above (head
`26f0b82c9`). `scripts/evidence/create-stall/step2.sh N "SHAPE" --quota Q` with `SECONDS_PER_SHAPE` 40 or 60. The
reserve is 16 MiB for every quota here (1/64 of the quota is below 16 MiB, `segment_store.c:230-237`). No tmpfs, no
`/dev/shm`, 15 clusters.

| runs | quota (reserve) | shape, seconds | files per run | longest `close()` | zero-file seconds | `written degraded` lines |
| --- | --- | --- | --- | --- | --- | --- |
| 101 | 256 MiB (16) | 1x32:1, 60 | 10,738 | 692 ms | 0 | 0 |
| 103 | 128 MiB (16) | 1x32:1, 40 | 7,162 | 436 ms | 0 | 0 |
| 102 | 64 MiB (16) | 1x32:1, 40 | 3,580 | 310 ms | 0 | 0 |
| 104 | 32 MiB (16) | 4x8:1, 40 | 4,729 | 2,973 ms | 0 | 0 |
| 105 to 112 (8 runs) | 16 MiB (16) | 4x8:1, 40 | 2,757 to 3,465 | 3,702; 3,094; 3,940; 4,182; 2,518; 2,470; 2,488; 1,401 ms | 2, 0, 0, 2, 0, 2, 1, 1 | 0 |
| 113 to 115 (3 runs) | 16 MiB (16), back-off 40,000 ms | 4x8:1, 40 | 3,276 to 3,319 | 4,517; 3,028; 3,757 ms | 2, 1, 0 | 0 |

- **A1: no stall on XFS.** 0 of 15 runs had a `close()` over 4.2 s. The XFS rates (70 to 180 files/s) filled the 16 MiB
  quotas in about 5 to 10 s. At 16 MiB and 32 MiB the rate ran in waves with dips to 3 to 20 files/s lasting 1 to 3 s
  (the packer reclaiming), not 25 s. At the one sample taken (run 105, after 2 s without a completed file, at 30.8 s)
  the members showed 15 MiB used each, below the quota. Section E does not show that tmpfs is required: with quotas of 16 to 256 MiB the reserve is its 16 MiB minimum
  (6 to 100 % of the quota, against 1.6 % at 1 GiB), and at 70 to 180 files/s the used bytes at the one sample taken (run 105) were below the quota. The
  physical-floor check cannot explain the difference (cause, step 3). A disk-backed run at a high fill rate with a quota of
  1 GiB or more was not made.
- **Both reproductions so far are on tmpfs.** The K236 agent's amd runs (reported by the tech lead, Dec 5) had the members' stores under `/tmp`, a 60 GiB tmpfs on amd; ours used `/dev/shm` or `/run/user` on xorinox and nuc. The XFS runs of this section are the only disk evidence, and they did not stall.
- **A2 (partly).** On XFS, `written degraded` lines: 0 per member in all 15 runs. Other packer lines counted: five runs
  had one or two, the two read (runs 114 and 115) were `packer: compact group=0 sources=N moved=N/N`, a normal compaction
  line, not a failure. For the stalled tmpfs runs the per-member counts and the segment bytes at the first stalled
  second were **not made**: those runs predate the counters and used tmpfs, which this round did not allow. What the
  tmpfs runs do give: used 1,024 MiB per member flat for 25 s (16 MiB below quota plus reserve) and 1,036 to
  1,040 MiB at the end (step 3 of the cause).
- **A3: not exercised.** With `EFS_FAULT_PACK_FAIL_BACKOFF_MS=40000` on XFS (runs 113 to 115) no segment upload failed,
  so no `close()` ever waited near 30 s; it did not show what `close()` returns when the client's 30 s bound wins. Not
  run on tmpfs. At the default back-off all 15 runs here and every tmpfs run returned 0 from every `close()`.
- **A4: short writes and errors.** `create_saturation.py` now checks the `pwrite()` return value (`pwrite:short`) and
  records the errno, seconds waited and time of the first five failing calls of each thread. Runs 101 to 115: 0 short
  writes, 0 errors of any call, read-back of run 101 (640 files) correct. The earlier tmpfs runs did not check the return
  value of `pwrite()`: their "0 errors" means no call raised, and **short writes were not excluded**; to restate it the
  tmpfs runs have to be repeated.

### F. One tmpfs batch with a 100 ms status probe (Dec 6, xorinox, `/dev/shm`, 299 s)

Purpose: the K255 "Owed" items (`phys_refused` and used bytes at the refusal; what `close()` returns when the client's
30 s bound wins). One batch, allowed by the user for one run of under 10 minutes in `/dev/shm` on xorinox: 3.1 GiB of
tmpfs at a time (one cluster of three 1 GiB members), `/dev/shm` 30,893 MiB free and 58.3 GiB of memory available at the
start. Shape `4x8:1` (four mounts, eight threads each, one 4 KiB `pwrite()` per file), the shape that stalled in its
first seconds in runs 72 and 73. Driver `scripts/evidence/create-stall/step5.sh`, probe and checks in
`scripts/evidence/create-stall/create_saturation.py` (`--probe`, `--recover`), view `scripts/evidence/create-stall/summarize5.py`.
Per member, every 100 ms (median gap 100 ms, longest 102 ms outside the stalls): that member's own `efs-mgmt status`
and `gc-status` (used bytes; `phys_refused`, `phys_avail_bytes`). Raw output was deleted with the run; this section is the
summary. Binaries: section "Hosts and builds". Not run again: one batch only.

**In POSIX terms.**
- Default 30 s packer pause, three clusters, quota 1 GiB: `close()` of a new file blocked 27.1, 28.7 and 28.3 s (longest
  per cluster) and returned 0; no call of any kind returned an error (0 errors, 0 short writes); `open()` and `pwrite()` did
  not wait; 640 files per cluster read back with correct content. Files completed per second fell to 0 for 26, 30 and 27 s
  of the 40.
- Packer pause 40,000 ms (fault setting `EFS_FAULT_PACK_FAIL_BACKOFF_MS`), one cluster, 75 s of load: from the 12th second
  no file completed for about 29 s, then `close()` returned **-1 `ENOSPC` 8,179 times and -1 `EIO` once**, and `pwrite()`
  returned **-1 `ENOSPC` 49,118 times**. Of the 400 earliest failed `close()` calls (all `ENOSPC`), the calls had started
  between 11.7 s and 41.8 s into the load and had waited up to 30.0 s (the longest exactly 30.0 s, the shortest 0.0 s); 42,490
  iterations had completed before the first of them started (a failed `close()` counts as a completed iteration). The
  times of the `pwrite()` failures and of the single `EIO` were not recorded; the iteration rate was 9,043 to 10,309 per
  second at seconds 44 to 47 (about 4,200 normally), which is what calls failing at once look like. Second window: 16 more
  seconds with no completed file, seconds 59 to 74.
- On disk after the load: the 8,180 files whose `close()` failed (8,179 `ENOSPC`, one `EIO`) all exist, all are 4,096 bytes
  and all read back correctly, read through the same mounts, which by the code serve them from the mount's cache (a failed PUT keeps its chunk dirty, `write.c:9138`); whether they were stored on the members is not shown. The first and last 10 files
  of every directory (640) also read back correctly.
- After the load ended, new files (`open`, `pwrite`, `close`, one after another on one mount): 716 attempts in 7.5 s; the
  last three succeeded, at 0.9 s (0.05 s call), 1.0 s (the call took 6.51 s) and 7.5 s; the earlier ones, at least the
  first three, returned `ENOSPC` in under 10 ms. So the first new file succeeded by itself 0.9 s after the load
  stopped (a 0.05 s call), and the next `close()` waited 6.5 s.

**Per cluster, default pause** (stall = seconds with no completed file; times in seconds since the load started):

| cluster | longest `close()` | seconds without a file | `written degraded` lines (member: count, first time) | other packer failure lines | first completed iteration after the pause |
| --- | --- | --- | --- | --- | --- |
| 1 | 27,125 ms | 13 to 38 (26) | member 1: 2, 8.79 and 8.79 | 0 | 39 (1,158) |
| 2 | 28,720 ms | 7 to 33 (27) and 37 to 39 | **none, on any member** | 0 | 34 (329) |
| 3 | 28,348 ms | 11 to 37 (27) | member 1: 1, at 38.5; member 2: 4, first three at 8.22 | 0 | 38 (36) |
| 4x8 at 40,000 ms | 30,046 ms | 12 to 40 (29) and 59 to 74 (16) | member 3: 2, first at 55.4; member 1: 7, first at 95.7; **none before 55 s** | 0 | first completed iteration at 41 (1,406), mostly failed `close()` calls (the client's 30 s bound) |

- **`phys_refused`: 0 on all three members in every sample of all four clusters** (118 to 960 samples per member), and
  `phys_avail_bytes` 25.0 to 25.1 GiB where read (floor: max(1/20 of the 30.2 GiB device, 1 GiB) plus 256 MiB, about
  1.75 GiB; `reclaim.c:886-938`). `/dev/shm` free: 30,893 MiB at the start, 27,296, 27,451, 27,368 and 27,345 MiB at the
  first stall of each cluster; memory available 58.3 GiB at the start, 54.1 to 54.4 GiB at the stalls. **The physical-floor
  check did not refuse, measured.**
- **Used bytes.** At the first stall sample (2 s without a completed file) every member: 1,073,688,576 to 1,073,741,824
  (the quota is 1,073,741,824; 0 to 52 KiB below it), flat for the pause on every member that was sampled (runs 1, 3 and the
  40 s run: 1,073,7xx,xxx for 25 to 30 s). The highest used value of every member in every cluster:
  1,090,465,792 to 1,090,519,040, that is quota plus reserve (1,090,519,040 = 1,040 MiB) to within 0.05 MiB; cluster 2
  reached exactly 1,090,519,040 on all three members. On the members whose probe answered, used stayed at the quota during the pause and reached quota plus reserve only at its end.
- **At the first refusal.** The newest sample before the first `written degraded` line (the line is in the log of the member
  that wrote the segment; the refusing member, node 3 in the one line read, was not recorded): cluster 1, 75 ms before:
  1,085,235,200 to 1,085,431,808 bytes (1,034.9 to 1,035.1 MiB, 5 MiB below quota plus reserve); cluster 3, 11 ms before:
  1,089,810,432 to 1,090,072,576 (1,039.3 to 1,039.6 MiB, 0.4 to 0.7 MiB below); 40 s run, member 3's line 95 ms before:
  1,083,686,912 to 1,084,080,128 (1,033.5 to 1,033.8 MiB). Each is one sample, so a segment burst between the sample and
  the refusal is not excluded. Reserve use at the moment of the refusal is therefore **not established in cluster 1 and
  the 40 s run, and close to it (0.4 to 0.7 MiB) in cluster 3**.
- **Clusters with a stall and no failure line.** In cluster 2 (28.7 s) and in the 40 s run before 55 s (the 29 s stall) no
  member logged a `written degraded` line nor any other packer failure line the counter looks for (`not built`,
  `fragment ... not acknowledged`, `written degraded`). Used bytes were at the
  quota from 3.6 s in cluster 2 and the first file came at 34 s (7 to 33 without); in the 40 s run the first stall second was 12
  and used bytes fell (to 498 MB, 475 MiB) at about 50 s. In clusters 1 and 3 the pause ends 30 s after a `written degraded` line (8.79 to 39, 8.22 to 38). In cluster 2 and the 40 s run the start was not logged, and the 40 s run's first stall ended at the client's 30 s bound. **The failure that starts the pause was not logged in two of four**; the silent sites are in cause, step 3; the code cannot choose between 1122 and 1023.
- **The members' own status calls waited too.** The probe of one member had a gap of 27.1 s (cluster 1, member 3), of
  28.7 s (cluster 2, members 2 and 3) and 30.0 s (the 40 s run, member 1): an `efs-mgmt status` or `gc-status` call to a
  member got no answer for 27 to 30 s (return codes not recorded; 30.0 s may be the tool's own timeout). By the code `STATUS` takes
  `g_server->lock` (`handler.c:911`) and scans a KV prefix; `GC_STATUS` does the same scan, then takes `rj.mu` and `s->lock`
  (`reclaim.c:1268-1283`); which call blocked is not determined. The flat used bytes come from the members whose probe still answered.
- **Host and files.** `/dev/shm` use peaked near 3.6 GiB; no process of anyone else was in the way. The tmpfs directory
  was removed by the driver by name (`edelete`, errors=0); xorinox is clean.

## Rows that touch it

I grepped `docs/status/k/*.md`, `docs/status/decisions.md`, `docs/status/known-errors.md`,
`docs/using/alpha-1.0-posix.md` and `docs/backlog/work-items.md` for `put_fragments_parallel_run`, `report_retry_pause`,
`PK_FAIL_BACKOFF`, `fail_backoff`, `put_full_slots_final`, `EFS_WAIT_B_MS`, `quota backpressure` and `written degraded`.

- `put_fragments_parallel_run`: [K096](../k/K096.md), [K176](../k/K176.md). K176 (VERIFY) says a full cluster gives
  `ENOSPC` to `write()`, `fsync()` and `close()`; here `close()` waits 26 s and then succeeds because room came back, which
  that row does not describe. The same call can end `ENOSPC` through the client's 30 s bounds (cause, step 5).
- `own_wait_expired`, `backoff_until_ns`, `PUT_FULL_ASK_MS`: no match in those five places either. K171 is named at
  `write.c:5859-5861` for the PUT's own wait and defines why `close()` has no total wait.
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

Prerequisites: a Linux host with FUSE (`fusermount3`), `make`, `gcc`, Python 3.9 or newer, `screen`, `gdb` with ptrace
permission for your own processes (`/proc/sys/kernel/yama/ptrace_scope` was 0; the gdb snapshot after a stall needs it), and a
private `TMPDIR` that **exists** (the scripts abort under `set -u` if it is unset, and nothing creates it). For the
stall itself a tmpfs directory (outside `$HOME` on these hosts: ask first). Ports: only ones taken from the
range given by `free_port` (`tests/k33_daemons.py:43`). Raw output stays outside Git.

```bash
# on the host: copy the tree (git archive, not a piped macOS tar), build
git archive <head> | ssh HOST 'mkdir -p $HOME/efs-createstall && tar -x -C $HOME/efs-createstall'
ssh HOST 'cd $HOME/efs-createstall && make -j8 all && make -j8 tests/faults/efsd'
# the stall: sent as a script on stdin (`ssh HOST 'bash -s' < run.sh`), run in the foreground; run.sh is
#   mkdir -p /dev/shm/efs-createstall-tmp; cd $HOME/efs-createstall; export TMPDIR=/dev/shm/efs-createstall-tmp
#   SECONDS_PER_SHAPE=8 bash scripts/evidence/create-stall/step2.sh 1 "4x8:1 2x8:1 1x32:1 1x8:1 1x16:1" --quota 1G --verify
#   python3 scripts/evidence/create-stall/summarize2.py 1
# step1.sh was started in a screen: mkdir -p $HOME/.screen; chmod 700 $HOME/.screen;
#   SCREENDIR=$HOME/.screen screen -dmS createstall env SCREENDIR=$HOME/.screen TMPDIR=$TMPDIR bash scripts/evidence/create-stall/step1.sh
# section E: TMPDIR=$HOME/efs-createstall-tmp (mkdir -p it), SECONDS_PER_SHAPE=40
#   bash scripts/evidence/create-stall/step2.sh 105 "4x8:1" --quota 16M; python3 scripts/evidence/create-stall/summarize3.py 105
# the confirmations
#   back-off:  ... step2.sh N "4x8:1 2x8:1 1x32:1 1x8:1" --quota 1G --env EFS_FAULT_PACK_FAIL_BACKOFF_MS=3000
#   quota:     ... --quota 4G     (step4.sh and step4b.sh run the single-shape and the 1G/4G batches above)
#   XFS runs of section A: TMPDIR under $HOME, bash scripts/evidence/create-stall/step1.sh, then summarize.py
```

A run is a stall when `scripts/evidence/create-stall/summarize2.py` shows `close_max_ms` above 10,000. At 1 GiB, 16 of 29 runs stalled; run until one does. Each shape's JSON line also has the per-second file counts, the per-call latencies, the
used bytes per second of every member, the packer's telemetry per second and, after a stall, `snapshot` (who waits in which
call) and the files `snap-N/sK-*.bt` (gdb backtraces of the three members and the mounts) and `sK-status.txt`. Cleanup: kill
nothing by pattern; the script stops its own cluster (`Cluster.stop_all`); then `~/bin/edelete --force --delete
/dev/shm/efs-createstall-tmp $HOME/efs-createstall`, and check `grep efs-createstall /proc/mounts` is empty.

Scripts: `scripts/evidence/create-stall/create_saturation.py` (adapted from `ad2bedd77:scripts/evidence/k236/create_saturation.py`:
per-thread counts, per-call latencies, errno counts, stuck-call report, used bytes per second, packer series, read-back,
gdb snapshot, `--quota`, `--env`, `--fsync`, `--size`), `scripts/evidence/create-stall/step1.sh`, `step2.sh`, `scripts/evidence/create-stall/step4.sh` (single shapes at 1 GiB and 4 GiB, and the 30 s no-write shape),
`scripts/evidence/create-stall/step4b.sh` (the five-shape sequence at 1 GiB and 4 GiB), `scripts/evidence/create-stall/summarize.py` and `summarize2.py` and `scripts/evidence/create-stall/summarize3.py` (per-member packer counts, error samples, used bytes at a stall; all in that directory). Raw outputs were read on the hosts and deleted with them; the numbers above are the summary.

## Not determined

- **Whether the segment reserve was exhausted at the refusal, and which site started the silent pauses.** Measured in
  section F: `phys_refused` 0 throughout; 5.1 to 6.5 MiB of reserve free 75 to 95 ms before the logged failures; two of four
  stalls with no logged failure. The deciding measurement, not run: the packer counters `put_errors`, `degraded` and
  `admit_errors` per member around each stall (`efs_mgmt.c:900-908`): `put_errors` up and `degraded` not is site 1122;
  `admit_errors` up is 1023. Which member refused was not recorded either.
- **Whether a disk shows the stall at a high fill rate with a quota of 1 GiB or more.** Not made.
- **What `close()` returns when the 30 s bound wins (A3).** Measured once, at a back-off of 40,000 ms (section F); the exact
  times of the `pwrite()` failures and of the one `EIO` were not recorded, and whether the failed files' bytes were read
  from the mount's cache was not separated. At the default pause the bound was not reached.
- What ends the writers' wait in the stalls measured: a fragment accepted after the packer burst, or one of the 30 s bounds.
  Not measured apart from the burst; the `close()` calls returned 0 and the data was intact, which points to room coming
  back.
- Whether nothing else frees space during the pause: used bytes were flat at 1,024 MiB (runs 72, 73), but code in
  `store.c`, `reclaim.c` and `segment_store.c` also frees quota; the back-off is the best fit, not the only reading.
- Short writes on the tmpfs runs of sections B to D (the return value of `pwrite()` was not checked then); section F checked it: 0.
- **amd.** Not used. That the K236 agent's `4x8` and `1x32` stalls were this one is the best fit, not shown: its shapes ran
  1x8, 1x32, 4x8 on one cluster, 4 s each, 16,384 files fill the quota, and its `1x32` stalled in 1 of 3 runs.
- A segment written degraded because a member is full, not unreachable: listed as a follow-up, not studied.
- Larger quotas: 4 GiB did not stall in five runs, but K147 records that a faster creator can fill 4 G. RDMA, more than
  three members and a real device with a fast fill were not tried.
- nuc: the stall was not reached (section A); no long nuc run. nuc and xorinox had no desktop trash daemon (`gvfs`,
  `trash`, `tracker`, `nautilus` by process name) when checked after the runs; during them it was not watched, and every
  load directory is below the mount root.
