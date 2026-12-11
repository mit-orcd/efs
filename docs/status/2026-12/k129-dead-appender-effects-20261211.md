# K129 and K338: what other mounts get beside a dead appender (Dec 11 2026)

Purpose: measure, on current devel, every effect on other mounts of an `O_APPEND` writer that died and is not yet
fenced ([K129](../k/K129.md), D59), and whether the silent-success `pwrite()` also happens beside a live appender
([K338](../k/K338.md)). No product code changed.

**Verdict: FAIL** for K338 (`pwrite()` and `fsync()` return 0 and an immediate `pread()` on the same descriptor does
not return the bytes, beside a dead appender 40 of 40 and beside a paused live one 10 of 10). The other effects are
errors or delays, wider than the published K129 limit. In the dead-appender and paused-appender cases no byte that
`fsync()` had acknowledged was lost. The unpaused-appender case is **not classified** (below).

## Results

10 runs per case with the writer `SIGKILL`ed and 10 with it `SIGSTOP`ped (stands in for a vanished host: its
connections stay open and nothing answers; a powered-off host that stops acknowledging TCP was not tested). Both gave
the same outcome in every case; counts below are out of 20.

"Alone": the dead writer had the file to itself. "Shared": the other mount had the file open before the writer wrote,
and the writer died inside a `write()`. The reserved end is the end of that unfinished `write()`. "Odd/even block" is
the number of the 128 KiB block written: an odd block's metadata is in the other Raft group than the inode's.

| call on another mount, before the fence | result | after `raft-session fence` |
|---|---|---|
| alone: `stat()` | `EIO` after 30.0 s, 20 of 20 | works; size is the writer's last `fsync()` |
| alone: `open()` (read, append), `truncate()` down and up | `EIO`, 20 of 20; issued together with the `stat()`, they ended one after another at 60 to 150 s | |
| shared: `pwrite()` past the reserved end, **odd** block, `fsync()` | both **0**; `pread()` on the same descriptor returns 0 bytes, `fstat()`/`stat()` and a third mount show the old size; 20 of 20 | bytes there, 20 of 20 |
| the same, writing mount `SIGKILL`ed after `fsync()`, before the fence | both 0, hidden, 20 of 20 | **bytes there, 20 of 20**: stored, only hidden |
| shared: the same, **even** block | `pwrite()` `EIO` after 30.6 to 30.8 s, 20 of 20; the `fsync()` after it returns 0 | bytes not there (reported) |
| shared: `ftruncate()` below the size | `EBUSY` after 8.0 s, 20 of 20; file unchanged | retry returns 0, 20 of 20 |
| shared: `ftruncate()` above the reserved end | `EBUSY` after 8.0 s, 20 of 20 | retry returns 0, 20 of 20 |
| shared: `write()` with `O_APPEND` | `EIO` after 30.0 s, 20 of 20 | bytes not there (reported) |

Beside a **live** appender (K338):

| case | result |
|---|---|
| the appender paused (`SIGSTOP`) inside a `write()`; B `pwrite()`s an odd block past the reserved end, `fsync()` | both 0, `pread()` returns 0 bytes, 10 of 10; after the appender resumes the bytes are readable within 28 to 75 ms, 10 of 10 |
| the appender appending without pause; B 50 times per run: `pwrite()` an odd block 1 MiB or more past the size, `fsync()`, `pread()` once | 23 of 500 reads did not equal what B wrote; 477 did; no call failed. **Unclassified:** neither the length read nor its content was recorded and nothing was read again, so these may be short reads behind the size (K338), the appender's bytes at that offset, or bytes that never appear |

## Why (by reading, source `fb04d5d2f`; the block parity above agrees with it)

- Hidden bytes: one record travels as a plain publication to its lane's group (`host_pub_place`, `raft_host.c`). When
  that is not the inode's group (`lane_local`), `publish.c` skips the test that refuses a size past an open append
  reservation (`cur.nopen && new_size > watermark`); `stat()` then caps the size at the reservation
  (`meta_apply/attr.c`, `cur.frontier`).
- Even block `EIO`: that test (`publish.c`) answers BUSY and the client retries to its 30 s bound.
- `ftruncate()`: `truncate_lazy_inner` (`meta_apply/append.c`) answers BUSY while any reservation is open. Not the
  check of K335 (pinned staged set) or K282 (truncate history).
- `O_APPEND`: `append_foreign_open` (the published limit).
- Alone: not the reservation. The dead mount holds the file's cache rights, which have no expiry (D74, D78).
- Nothing could end this without an operator: a session record has no time or last-heard field, mounts send members no
  heartbeat, and a session ends only by a clean unmount or `raft-session fence`.

## Reproduce

Source devel `f5440f399` plus the script of this branch (`3278346f6`). Build on intel1 (Rocky 10.3, kernel
6.12.0-264.22.1.el10_3, 8 cores, Python 3.12.16) with `make -j8 EFS_FUSE_PREFIX=<libfuse> all tests/faults/efsd`,
private libfuse 3.18.3 (`libfuse3.so.3.18.3` sha256 `0f28fa6c060e…`, a copy of a prefix already on the host; the
`fusermount3` helper is the system's 3.16.2). sha256: `efsd` `e752ffa7e5b6…`, `efs-fuse` `817b571f9e50…`, `efs-mgmt`
`c696373e03e1…`, `tests/faults/efsd` (the members run it; no fault variable set) `18c246637fe3…`.

Per series: 3 members and the mounts on one host over loopback TCP, buffered I/O, 64 GiB quota, stores under
`/data1/efs/runs/k129-20261211`, mounts under `/data1/efs/mounts/k129-20261211` (XFS). The two series ran at the same
time, about 45 minutes.

```
export EFS_STORE_ROOT=/data1/efs/runs/<run> TMPDIR=/data1/efs/mounts/<run>
P='python3 -u scripts/evidence/k185/gate_ports.py scripts/evidence/k129/effects.py --runs 10 --cells'
EFS_EVIDENCE_PORTS=19400-19449 $P alone,shrink,grow,other,same,append,killb,live,natural
EFS_EVIDENCE_PORTS=19450-19499 $P alone,shrink,grow,other,same,append,killb --gone
```

[`effects.py`](../../../scripts/evidence/k129/effects.py) prints one `K129 {json}` line per run and judges nothing;
its header describes each cell
([`effects_data.py`](../../../scripts/evidence/k129/effects_data.py) holds the written bytes). A death inside a `write()` is retried until `raft-append-holders` shows an open row.
Tracebacks `ConnectionAbortedError` in its output are the writer process losing its killed mount. It deletes the member
stores and stops its processes; delete both run directories afterwards.

## Limits

One host, loopback, TCP, no member fault or leader change. Multi-block writes (staged sets) beside the dead appender
were not run. The 23 unpaused misses need a rerun that records what each read returned. Raw logs are not kept.
