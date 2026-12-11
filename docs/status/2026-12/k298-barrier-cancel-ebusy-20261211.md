# K298: `ftruncate()` returned `EBUSY` for a truncate that had happened (Dec 11)

**Verdict: PASS for the fix on the cases run; the row is ready for VERIFY.** Row: [K298](../k/K298.md). Found by the [candidate 3 soak](candidate-3-tcp-20261210.md).

## In POSIX terms

- **Call:** `ftruncate(fd, n)`, here right after writing `n` bytes to an existing file.
- **Condition:** the leader of the metadata group that holds the file stops cleanly while the call is running. A quorum stays up.
- **Returned:** -1 `EBUSY`, about 0.4 to 0.9 s after the stop.
- **POSIX expects:** 0. `EBUSY` is not an `ftruncate()` error.
- **On disk:** the truncate had been applied. In every failure of the reproducer both mounts then read `n` bytes with the new data. No data was lost or wrong; the errno was.

## Cause

A size change is wrapped in a metadata barrier: begin, change the size, cancel the barrier. (The exception is a truncate to the size the file already has, under the mount's own exclusive cache rights.) The cancel is a separate command to the metadata group. Around a leader change it can be answered `BUSY`, and the client does not re-send that command. Which member answered it was not looked at. `efs_metadata_end()` (`src/client/efs_fuse/delegation.c`) put the cancel on its background cleaner's queue, which retries until it succeeds, **and also** returned the `BUSY` as the result of the call.

Instrumented run on devel: 7 of 7 failures were `BARRIER_CANCEL` answered `BUSY` with about 7 s of the call's 8 s unused, after a size change that had returned success. A first instrumented run gave the same barrier-end `BUSY` 12 of 12.

K282's later sweep changes are not involved. [K204](../k/K204.md) fixed the waits before the size change; this is the step after it.

## Fix

`efs_metadata_end()` returns success once a failed cancel is queued to the cleaner: the wrapped call keeps its own result. A fenced session is still returned as before. No retry, wait or limit was added.

Until the cleaner's cancel succeeds, another call on that file that needs a barrier waits for it, as before the fix.

## Callers of `efs_metadata_end()`

Before the fix, a cancel refused with `BUSY` after the wrapped step had succeeded gave these (by reading; only `ftruncate()` was run mounted):

| Caller | System calls | `BUSY` gave | `NOT_PRIMARY` gave | `NET`, `NO_QUORUM` gave |
| --- | --- | --- | --- | --- |
| `efs_fuse_truncate_ino` (`namespace.c`) | `truncate`, `ftruncate`, `open(O_TRUNC)` | `EBUSY` | `EIO` | `EIO` |
| `fuse_setattr_held` (`lookup.c`) | `chmod`, `chown`, `utimensat` | `EBUSY` | `EIO` | `EIO` |
| `ll_fallocate_run` (`ll_run.c`) | `fallocate` that grows the file | `EBUSY` | `EIO` | `EIO` |
| `efs_fuse_getattr_ino` (`getattr.c`) | `stat`, `fstat` | `EBUSY` | `EBUSY` | `EIO` |
| `lookup_regular_barrier` (`lookup.c`) | name lookup of a regular file (`stat`, `open` by path) | `EBUSY` | `EBUSY` | `EIO` |
| `truncate_same_size_own` (`namespace.c`) | same-size `ftruncate` | ignored; it holds local rights only, no cancel | | |

No caller relied on the value to repeat or undo anything: none of them re-sends the size or attribute change after a failed end. The one use of the return value for correctness is the shared observation (`observing_shared`, in `getattr.c` and `lookup.c`): `STALE` makes them read again. That branch returns before the cancel and is unchanged.

## Reproduce

Build on Linux with FUSE, then run with stores on the data volume:

```sh
make -j16 EFS_FAULTS=1 efs-fuse efs-mgmt tests/faults/efsd
EFS_STORE_ROOT=<run dir>/stores TMPDIR=<work dir> python3 tests/test_k298_trunc_leader_stop.py 20
```

Three members and two mounts on one host, TCP, four writers per mount. Each writer writes 1, 512, 4096 or 8192 bytes, calls `ftruncate()` to that size, then `fsync()`. Each round moves the group 0 leader to member 1 (writers paused), resumes them for 1 s, stops member 1 with `SIGTERM`, and starts it again after 3 s. Candidate group `K298`.

Deterministic case: `python3 tests/delegation_lifetime.py` (in `make test`) ends a barrier whose cancel answers `BUSY`, `NOT_PRIMARY`, `NO_QUORUM`, `NET` or `FENCED`. It aborts on the old code.

## Results

amd (Ubuntu 26.04, 32 cores, system fuse3), stores under `/data1/efs/runs/k298-20261210`, other sessions' load on the host. One copy at a time.

The deciding pair, back to back, same test file:

| Tree | Start (UTC, Dec 11) | Leader stops | Stops with `EBUSY` | Failed calls | Overwrites |
| --- | --- | ---: | ---: | ---: | ---: |
| devel `fb1e00e63` | 03:14 | 60 | 11 | 17 | 10,902 |
| `f12513cde` (that devel plus the fix) | 03:20 | 60 | 0 | 0 | 11,765 |

After the merge with devel `168d066d0`, on `3bd4cb725`, 04:07 UTC: 20 stops, 0 with `EBUSY`, 0 failed calls, 3,766 overwrites.

Earlier runs, Dec 11 02:40 to 03:12 UTC:

| Tree | Leader stops | Stops with `EBUSY` | Failed calls | Overwrites |
| --- | ---: | ---: | ---: | ---: |
| candidate 3, `2e855776f` | 20 | 4 | 5 | 3,751 |
| devel `6d86c7039` | 20 | 2 | 2 | 3,801 |
| devel `6d86c7039` plus the fix | 20 | 0 | 0 | 3,916 |
| devel `6d86c7039` plus the fix | 60 | 0 | 0 | 11,179 |

Eight copies at once completed 40 stops on candidate 3 with no failure: each copy ran only about 40 overwrites per stop, so few calls were in flight at a stop. Run one copy.

## The soak failure

- The soak's mount printed nothing around the failed call, as in the reproducer, and the failure came 0.9 s after the process started, across the leader stop. That it was this path is an inference: the soak ran without a trace.
- Inode 577537 in member 2's `report-busy` line belongs to the **other** mount (session `cfd719e9` is mount 0's; the failed call was on mount 1). That report succeeded on its third attempt and is not part of this failure.
- Candidate 2 passing the same schedule fits a failure that needs a call to be between the size change and the cancel when the leader stops. The group 0 leader was stopped twice in that soak before it ended.

## Gates

Head `3bd4cb725` (the fix merged with devel `168d066d0`) against devel `168d066d0`. Later commits on the branch change this page and the generated docs only.

| Gate | Result |
| --- | --- |
| `tests/delegation_lifetime.py`, Mac | red on devel (aborts at the new assertion), green on the fix |
| Mac tests that slice `efs_metadata_end`, its callers or their files (27) | 26 PASS; `test_k150_collector` does not compile on macOS (`pthread_condattr_setclock`), on devel too |
| Mounted on amd, head: `test_k280_same_size_truncate`, `test_k236_cross_mount`, `test_k296_rights_holder` | PASS |
| `make -i EFS_FUSE_PREFIX= test`, amd, head | 3 `Error 1`: `test_build_libfuse.py`, `test_k33_setup.py`, `test_tmpdir_hygiene.py` |
| the same, devel | the same 3, and `test_k171_progress.py` ("stepped harness hung"), which passed on the head (one run each, not repeated) |
| `make docs-check`, Mac | PASS |
| New test and `delegation_lifetime.py` compile under Python 3.9.6, Mac | PASS |

## Not checked

- RDMA, and more than three members.
- The soak itself was not rerun.
- `chmod()`, `utimensat()`, `fallocate()` and `stat()` across a leader stop on a mounted file system.
- Whether the client should re-send a `BUSY` cancel inside the call; the existing cleaner sends it afterwards.
- How long the cleaner took to end a refused barrier. Later calls in the runs did not fail.
