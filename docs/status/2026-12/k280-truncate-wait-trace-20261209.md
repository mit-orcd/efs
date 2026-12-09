# K280: where the 8 seconds of a same-size ftruncate() go (December 9)

**Verdict: traced, FAIL stands (not fixed).** The wait is the change barrier that `efs_fuse_truncate_ino` takes first, not the flush, not an upload, not the SETATTR. It waits for this mount's own cache rights to be surrendered, and the member refuses that while the file has a publication that is decided and not yet resolved on its 64 participant shards. No product change. Source: devel `05681147c` plus test-build-only step timers (`scripts/evidence/k280/trunc_probe.py`, applied to a scratch copy).

## In POSIX terms

After `fsync()` returned 0, `ftruncate(fd, 2147483648)` (the size the file already has) returned `-1 EIO` after 8.000 s. Nothing was wrong with the data (the file equals the source), the retry returns 0 after 0.2 s, and the on-disk state is unchanged. POSIX has nothing to wait for here; EFS waits because the call is not treated as a no-op.

## Which step holds the 8 s

Disk-load-only run 1 (device `/data1`, 8 synchronous `dd oflag=dsync` writers beside the 2 GiB `dd`; host load 113 to 146). Times are the client's wall clock, in seconds after 06:23:59; probe lines `k280 ...`.

| t (s) | Step | Result |
| --- | --- | --- |
| 0.000 | `efs_fuse_truncate_ino` begins; deadline set to +8 s | |
| 0.002 | `efs_client_stat_refresh` | ok, size already 2147483648 |
| 0.002 to 0.178 | `efs_metadata_begin`: view shows this mount's own EXCLUSIVE grant (phase 2, owner 1); BARRIER_BEGIN applied | view now PAUSING (phase 4), barrier 1 |
| 0.180 | the mount's own recall worker answers: flush report finds nothing to publish (rc 0), sends SURRENDER | |
| 0.18 to 8.00 | `efs_metadata_begin` loops on `metadata_step`: the view stays PAUSING | the truncate thread has done nothing else |
| 8.000 | deadline passes: `metadata_begin` returns `EFS_ERR_NO_QUORUM` (-8); `efs_fuse_truncate_run` never started; no flush, no SETATTR | `ftruncate()` returns EIO |
| 8.131 | the member's reply to SURRENDER arrives: BUSY (-13), after the member had driven the pin | too late by 131 ms |
| 8.13 to 8.6 | the cancelled barrier lets the surrender succeed on the retry; the mount's grant goes RECALL, OFFER, EXCLUSIVE again | |

What the member did in those 7.9 s (probe lines in `efsd`, `host_pins_finish`): SURRENDER is refused while `efs_meta_pub_pinned` finds a publication pin on the inode. The member found one pin: a **COMMIT-decided transaction with 64 participants**, born 15 s earlier by a REPORT whose first attempt had returned BUSY (`report-busy ... phase=unit fail_rc=-13`, `outcome=unknown`) and whose later attempts completed with new transactions. The decision sweep had looked at it twice (`txn-sweep ... age=5.6s`, `age=10.8s`, `dec=1`) without finishing it. `host_pins_finish` then re-drove its 64 RESOLVEs and the RETIRE inside the SURRENDER handler: 7.83 s (`pin-drive 0/1 dec=1 rc=0`), about 120 ms per participant, one Raft commit each on members whose disk is saturated or whose CPUs are starved, and answered BUSY afterwards. The truncate's 8 s began 0.2 s before the handler started. With CPU starved instead of the disk the same drive took 7.0 s for its first pin.

First failing run with the client probes only (both loads, run 4): same signature. `metadata_step` sat on PAUSING rev 7 for 8 s, the recall worker's SURRENDER (`answer-apply`) returned BUSY after 17 s, and the members logged three `txn-sweep ... parts=64 age=7.3s dec=1` lines at 31.7, 38.9 and 42.8 s. No server probe was in that build.

## Answers to the three questions

- **Which step:** `efs_metadata_begin(&barrier, &row, 0)` in `efs_fuse_truncate_ino`, waiting for the barrier to move from PAUSING to PAUSED. Not `efs_append_flush_report("truncate")` (it ran in the recall worker and found nothing unpublished), not `efs_client_truncate`/`resize_file` (never reached), not a lock, not an upload.
- **What it waits for and why it does not finish under load:** the mount's own recall worker must surrender the mount's cache rights (K236: the mount asked for them at its third data operation on the file). The member refuses the surrender while the file has an unresolved publication pin. The pin here is a decided 64-participant transaction left by a REPORT attempt that came back BUSY under disk contention. Resolving it is 64 serial Raft commits at about 120 ms each on a saturated disk. The deadline for everything is 8 s.
- **Why a truncate to the same size waits at all:** `efs_fuse_truncate_ino` takes the change barrier before it looks at the size, and a change barrier on a file with the mount's own exclusive rights recalls those rights from the mount itself (a surrender, a drain, a re-grant: about five Raft commits even when nothing is pinned). `resize_file` also treats equal local size as not authoritative ("a peer can have extended the file"), but with the mount's own exclusive grant held no peer can have. Nothing short-circuits the same-size case before the barrier.

## Which load

| Load beside the `dd` | Runs | `ftruncate()` EIO |
| --- | --- | --- |
| both CPU (64 busy loops) and disk (4 `dd oflag=dsync` writers) | 4 | 1 (run 4) |
| disk only (8 writers) | 1 | 1 (run 1) |
| CPU only (96 busy loops; host load 185 to 249) | 1 | 1 (run 1) |

Either load alone produced it on its first run, so the cause is not one resource: the members' Raft commits are slow when their disk is saturated and when their CPUs are starved. The CPU-only failure has the same signature: `ftruncate()` EIO after 8.003 s, `metadata_begin` returns -8, the member's `host_pins_finish` found three COMMIT-decided 64-participant pins and drove them one after another (7.0 s, then 2.2 s, then the third) before answering BUSY at 07.8 s; the first pin finished 0.7 s before the deadline, the other two after it. Counts are small; this page does not give a rate. The earlier series (K280 page) gave 9 of 36 under load.

A different face of the same state, seen once (run 1 of the first traced series): the `fsync()` itself failed `EIO` after 43 s because the client's REPORT RPC (1,432 records) timed out on receive after 30.7 s and the outcome was unknown; the file was complete and the retry returned 0.

## Red-before: design, not written

A test that fails on devel on an unloaded host needs a file whose own-grant surrender meets a decided publication whose RESOLVEs are slow. Without load that needs a hook: an `EFS_FAULTS` test fault that delays each RESOLVE of a publication transaction by about 120 ms (or holds the RESOLVE of a file under a fault file, as `EFS_FAULT_MKDIR_HOLD_RESOLVE_FILE` does for mkdir). Shape, on the model of `tests/test_k204_pin_finish.py`:

1. Three loopback members, one writer mount. Three `pwrite()` plus `fsync()` rounds so the mount holds cache rights.
2. Arm the delay, then a fourth `pwrite()` of enough chunks that the REPORT's transaction has 64 participants, and an `fsync()` that returns 0.
3. `ftruncate(fd, size)` with the size the file has.
4. Expected, on devel: EIO after 8 s (or a time over the bound). The test's bound is what a correct implementation needs, not a larger timeout.

Nothing is committed for this test. A fault hook is a product source change under `#if EFS_FAULTS`, so it waits for the tech lead.

## Directions, not decided, nothing written

- A same-size or no-op truncate under the mount's own exclusive rights needs no barrier and no recall (as a read of its own file uses `METADATA_LOCAL`).
- `host_pins_finish` resolves the 64 participants serially inside the SURRENDER handler and answers BUSY at the end; resolving them concurrently, or answering before the drive, changes the 7.8 s.
- Not a direction: a longer deadline.

Any of these touches `efs_fuse_truncate_ino` or the surrender path. K282 (`claude/k282-trunc-sweep`, head `7cbde9c9d`) changes only the member's sweep choice (`trunc_pick`, `tsweep.c`) and says it does not touch `efs_fuse_truncate_ino`; this trace found no K282 signature (no `trunc-sweep`, no history growth).

## Environment

amd (32 CPUs, other sessions' load 55 to 130 throughout), three loopback members on TCP (2+1), stores `/data1/efs/runs/k280v-*` (`EFS_STORE_ROOT`), quota 20 GiB each, mounts under `/tmp`, source 2 GiB random in `/dev/shm`, uutils coreutils 0.10.0 `dd`. Scratch build of devel `05681147c` plus the probe; libfuse 3.18.3 copied from another session's private build with the `.pc` prefix rewritten; build with the network blocked, nothing fetched.

## Reproduce

```bash
python3 scripts/evidence/k280/trunc_probe.py TREE      # on a scratch copy only; then: make efsd efs-fuse
LOAD=disk DISKW=8 STOP_AFTER=1 python3 scripts/evidence/k280/trace_run.py TREE /data1/efs/runs/k280v /tmp/k280w SRC 40 0.6
LOAD=cpu SPIN=96 STOP_AFTER=1  python3 scripts/evidence/k280/trace_run.py TREE /data1/efs/runs/k280v /tmp/k280w SRC 40 0.6
```

`LOAD=both` adds CPU and disk; the load processes are the driver's own and end with it. `k280-N.txt` in the mounts directory has the probe and strace lines of run N; `fail-N` keeps the client and member logs. Raw logs are not committed; the lines quoted above are from `fail-1` of the disk-only series and `fail-4` of the both-loads series.

## Not checked

a rate for either load alone (one run each);  why the first REPORT attempt returned BUSY; whether the 64 RESOLVEs are strictly serial (7.83 s over 64 is consistent, not measured per resolve); GNU `dd`; RDMA; separate client hosts.
