# Facts: four findings nobody had run (truncate beside writers, late PUT, `link()` size, dead appender; Nov 29 2026)

Purpose: turn four statements that existed only by reading the code (session notes of K190, K201, K204, K205) into
measurements. No product code changed, nothing fixed. Related rows: [K129](../k/K129.md), [K188](../k/K188.md),
[K204](../k/K204.md); decisions D70, D71, D72 ([decisions](../decisions.md)).

## In POSIX terms, with verdicts

| item | claim | verdict |
|---|---|---|
| 1 | a shrinking `ftruncate()` beside multi-chunk writes is nearly always refused | **PASS** (refuted): `ftruncate()` returned 0 in 4741 of 4741 calls |
| 1 | the writer beside another mount's truncates | **FAIL**: its next `fsync()` takes 2.4 to 3.2 s; with a truncate every 0.2 s and 1 MiB writes, one `fsync()` returned `EIO` after 30 s in 4 of 4 runs |
| 2 | a late PUT leaves cut bytes that a later extend shows: `ftruncate()` | not reproduced in the rounds run; the claimed window (a flush restarted between the truncate's flush and its apply) **NOTRUN** |
| 2 | the same with `write()` beside `open(O_TRUNC)` | **FAIL**: size 0, `fsync()` 0, and a later extend shows the written bytes (22 of 40 and 12 of 40 rounds, slow PUTs) |
| 3 | `link()` can show a short file after `fsync()` | **FAIL**: unflushed writes are cut off the file, `fsync()` returns 0 (120 of 120), when the mount still holds the new name |
| 4 | bytes another client synced beside a dead appender are lost | **PASS**: 70 of 70 present after the fence, 20 of them with that client killed too |
| 4 | `fsync()` 0 for bytes nobody can read | **FAIL** until the fence: size and `read()` on every mount, the writer's own included, stop at the old size |
| 4 | size after the fence | open question under D70: up to the end of the last touched 128 KiB record, 122880 and 65536 bytes past the last written byte, reading zeros |

## Tested

- Source: devel `5ec369398` (base tarball `6ede10a1e` plus `git diff --binary 6ede10a1e 5ec369398`), built with
  `make -j24 all tests/faults/efsd` (gcc 11.5.0). sha256: `efsd`
  `6ed8b7141b12755bba5c432ede6383b1a51d846bae21b59f8e283f8341f38629`, `efs-fuse`
  `59fc4d293b96d28d09816ca686ff21901e3b546ce127a380a8555d863fc507d4`, `efs-mgmt`
  `04cbc98523214df2c5fe2be320a3fdd15cb7fc4d0795ed33eac03a93689c76c4`, `tests/faults/efsd`
  `76c7cdcd33751eb20a0a09dd311c18bc1e779a5eaaf84bb96c2d3336ef4b5187`.
- Host `fcstor010` (24 cores, Python 3.9.25, private copy of libfuse). 3 members and 2 to 3 FUSE mounts on loopback,
  ports 19400 to 19499, TCP (RDMA not used), 64 GiB store quota, buffered I/O, harness `tests/k33_daemons.py`. The
  fault build runs items 1 to 4; only item 2 sets a fault variable (`EFS_FAULT_DEST_FILE`, slow PUT). Series of
  different items overlapped on the host.

## Reproduce

From the root of such a built tree, with `LD_LIBRARY_PATH` for libfuse and `TMPDIR` set. Each script's header states
its cells, options and counters. No script judges; each prints `FACTS ...` lines.

```
EFS_EVIDENCE_PORTS=19400-19499 sh scripts/evidence/facts/run_truncate.sh OUT_DIR
P='python3 -u scripts/evidence/k185/gate_ports.py'
EFS_EVIDENCE_PORTS=19450-19499 $P scripts/evidence/facts/late_put.py
EFS_EVIDENCE_PORTS=19450-19499 $P scripts/evidence/facts/link_size.py --rounds 20
EFS_EVIDENCE_PORTS=19450-19499 $P scripts/evidence/facts/dead_appender.py --runs 5
EFS_EVIDENCE_PORTS=19450-19499 $P scripts/evidence/facts/dead_appender.py --runs 5 --cells far,inside,straddle,nosync,killb-far,killb-inside,killb-straddle
EFS_EVIDENCE_PORTS=19450-19499 $P scripts/evidence/facts/dead_appender.py --runs 5 --cells straddle,killb-straddle,below
EFS_EVIDENCE_PORTS=19400-19499 $P scripts/evidence/facts/truncate_beside.py --seconds 60 --dbg --cells multi:same:0:above:1:8,multi:same:50:above,multi:other:0:above:1:8:ac,multi:other:20:burst,multi:other:20:burst,multi:other:20:burst
```

Scripts: [`lib.py`](../../../scripts/evidence/facts/lib.py) (3 members and mounts),
[`truncate_beside.py`](../../../scripts/evidence/facts/truncate_beside.py),
[`run_truncate.sh`](../../../scripts/evidence/facts/run_truncate.sh),
[`late_put.py`](../../../scripts/evidence/facts/late_put.py),
[`link_size.py`](../../../scripts/evidence/facts/link_size.py),
[`dead_appender.py`](../../../scripts/evidence/facts/dead_appender.py). They delete the member stores and stop their
processes themselves; delete `TMPDIR` afterwards.

## 1. `ftruncate()` beside writers

3 members, no fault, 60 s per cell. Writers `pwrite()` 1 MiB (8 chunks of 128 KiB, forming publication units) or 128 KiB
with `fsync()`; each `ftruncate()` shrinks 4 KiB far above the written bytes. Asked rates 5, 20, 50 per second held only
where the same mount truncated; from another mount the stall below slows the writer (2.5 to 11 writes per second in the
one-thread cells that `fsync()` every write, the 0.2 s cells aside; 15 to 33 with 8 threads).

- Healthy series, 22 cells: **every `ftruncate()` returned 0** (2467 calls, longest 64 ms). Multi-chunk and
  single-chunk alike, including 8 writer threads over two mounts, `ftruncate(fd, 0)` beside an appender, and a call
  every 0.2 s.
- Slow-disk series (5 ms added to every member `fsync`, `EFS_RAFT_DBG=1`): 744 of 744 returned 0 (longest 921 ms),
  8 cells up to 8 writer threads over two mounts and a call every 0.2 s. The server gave up on 159 truncate requests,
  all `-14` (state moved), none `-13` (busy); the client retried them. `write()`/`fsync()` reach 10.1 s in the 0.2 s cells.
- Healthy series with server reasons logged: 1530 of 1530 returned 0, including 8 unpaced threads on the
  truncating mount (106 writes per second, 6405 publication units, no request refused). Three more runs of the 0.2 s
  1 MiB cell: one writer `fsync()` `EIO` in each.
- After each truncate **from another mount** the writer's next `fsync()` takes 2.4 to 3.2 s (client
  `report-stale ... pull_ms=3151`), against a median of 2 to 8 ms. Same mount: no stall (max 3 to 54 ms).
- A call every 0.2 s, 1 MiB writes: one `fsync()` `EIO` after 29,995 ms (`report-sync-fail ... stage=report`) in each
  of 4 runs (17 `fsync()` 0, 1 `EIO` per run); the 128 KiB twin, one run, 0 of 83. This breaks the invariant of
  [K38](../k/K038.md) (no `EIO` for a write on a healthy cluster) with another trigger. Cause of the stall not traced.
  The client log of one run shows the next report replaying 16 chunks, which suggests the failed 8 were kept; the bytes
  were not checked.
- No status command or log shows the age of the oldest publication mark or the retire latency. Polling pin keys with
  `efs-mgmt kvdigest` was too slow under load to measure a lifetime.

## 2. A PUT beside a truncate

256 KiB synced base, 4 KiB writes each into its own chunk above it, one truncating call to 4096 (`O_TRUNC`: 0), then
`fsync()`, `close()`, read on a third mount, `ftruncate()` upward from a second, read again.

| cell | rounds | result |
|---|---|---|
| `open(O_TRUNC)` beside a writer, small cache, PUT 200 ms | 40 | 22 rounds, 825 of 1285 overlapping writes read back after the extend |
| `open(O_TRUNC)`, a thread closing a dup in a loop, PUT 200 ms | 40 | 12 rounds, 672 of 1564 |
| `ftruncate()` with the same mount's flush in its PUT (3 s) | 20 | 0 after 2.3 s; nothing comes back |
| the same, PUT 12 s | 5 | **`EBUSY` after 8.0 s**, file not cut |
| `ftruncate()` beside the writer, same mount | 40 | nothing comes back (33 overlapping writes only) |
| `ftruncate()` from another mount (held, dirty, running writer) | 80 | 0; the writer's earlier unpublished writes land afterwards and the file grows back, the [K188](../k/K188.md) behaviour |

All reappearing writes overlapped the `open()`; none that had returned before it came back (0 of 4831). Both `fsync()`
and `close()` returned 0 in all 80 `O_TRUNC` rounds. Which flush stored them was not traced.

## 3. `link()` and the size

20 rounds per cell and per length (4 KiB, 1 MiB, 8 MiB). Short size only when A's own table still named the new link
(A created it, B removed or renamed it) **and** A's bytes were unflushed: 60 of 60 after an unlink, 60 of 60 after a
rename; `stat()` on A is short at once, `link()` and `fsync()` return 0, every mount shows the short file after
`close()`. Extending from B shows the written bytes again in all 120: they are stored above the size. The other six
cells (including the same stale name with the bytes flushed first): 0 of 360. By reading, not instrumented: the
`link()` fallback in `efs_client_link` overwrites the cached size that bounds the next size report.

## 4. A dead appender

Session K184 ran the first row's shape on devel `35329a2ce` (3 of 3, intel2; its note `k184-e5-devel.md` is outside the
repository): no synced byte lost, the same result. The table below adds the other calls and offsets.

A opens `O_APPEND`, appends 1 MiB, `fsync()`, 1 MiB more, is SIGKILLed. 5 runs per cell; fence = `raft-session fence`
of the holder `raft-append-holders` names (A).

| B's call | before the fence | after |
|---|---|---|
| `pwrite()` above the published size + `fsync()` | both succeed; `fstat()` old size; `pread()` ends at it | bytes there, 70 of 70 |
| `pwrite()` under the size + `fsync()` | readable at once | unchanged |
| `pwrite()` at exactly the reserved end (2 MiB) | `fsync()` and `close()` `EIO` after 30 s | not there (reported) |
| `write()` with `O_APPEND` | `EIO` after 25.5 s (K129's published limit) | |
| `ftruncate()` up or down | `EBUSY` after 8.0 s (10 of 10) | retry returns 0 |

A's synced bytes were intact after every fence. Bytes above an old size read as zeros after an extend (D71 held).

## Limits and open

- One host, loopback, TCP; no member fault, no leader change. Item 2 rates need the injected PUT delay.
- Not forced: item 2's exact window (a flusher restart between a truncate's flush and its apply) for `ftruncate()`.
- Item 1 "never refused" does not say a call never met a publication mark.
- Raw logs: `fcstor010:~/efs-artifacts/facts-20261129/`, `SHA256SUMS` sha256
  `783c7cc3a3021adb3e85808b7a5e086103fcd72e016e93e6513689665d20e113` (series logs, and the member and mount logs of the
  runs as `item-logs-*.tar.gz`). Host run trees deleted. Scripts first committed in `71e63a9c3`; the killed-client cells
  and the `pread()` length in `dead_appender.py` were added after.
