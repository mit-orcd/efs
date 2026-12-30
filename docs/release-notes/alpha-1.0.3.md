# EFS alpha 1.0.3: release notes

**Alpha 1.0.3, tag `v1.0.3-alpha`.** Use disposable data on a trusted network, as with [alpha 1.0](alpha-1.0.md). It is a
performance release: two changes in the client's reading. The code tested is that of commit `b1e8ac72db`: the release
tests ran on `fa53680e6cfe`, which has the same `src` and `include` (`b1e8ac72db` changes tests only, with their lines in
the `Makefile` and the test budgets). The tagged commit differs from `b1e8ac72db` in files under `docs/` and `scripts/`
and in `README.md`. A build from the tag reports the tagged commit. What ran is under [What was tested](#what-was-tested).
The [1.0.2 notes](alpha-1.0.2.md) stay true unless this page says otherwise.

## Upgrading from 1.0.2

Servers and stored format are unchanged since 1.0.2 (no source difference); only the mount program differs (`git diff
v1.0.2-alpha fa53680e6c -- src/server src/common src/meta include/efs/protocol.h` is empty). A server refuses a server
of another build, so all servers change together; there is no rolling upgrade. A mount is checked by its protocol number
(28 in both), so a 1.0.2 mount is not refused: change every mount too. A 1.0.3 mount on 1.0.2 servers has not been run.

1. Unmount every mount, on every client host: `./scripts/client.sh stop /mnt/efs`.
2. Stop every server, on every server host: `./scripts/server.sh stop /data/efs`.
3. Install the 1.0.3 build on every server host and every client host.
4. Start every server with `./scripts/server.sh ADDR:PORT STORAGE`. **Do not use `server.sh init` or `--init-cluster` on an
   existing cluster.**
5. Mount again.

- **Coming from 1.0.1:** follow the [1.0.2 steps](alpha-1.0.2.md#upgrading-from-101) with the 1.0.3 build, and read their
  warning first. There is no supported way back to 1.0.1.

## Reading

In a comparison with 1.0.2, repeated reads of files that one mount has to itself were 1.4 to 7 times as fast. Measured:
buffered `pread()`, each file read many times over (each 64 MiB file 16 to 32 times); a single pass of those files was not
timed (the one single pass that was timed is the sequential read below, with no gain claimed). 3 servers and one mount on
separate hosts, 2+1 copies, TCP (25 Gb/s) and RDMA. The figures are rates (medians of six runs each); the factor is the
median of the six paired runs, not the quotient of the two medians. Other hardware and other reading patterns will differ.

| Reading | TCP, 1.0.2 to 1.0.3 | factor | RDMA, 1.0.2 to 1.0.3 | factor |
|---|---|---|---|---|
| the same 4 KiB file again and again, 1 thread (calls/s) | 11,579 to 85,098 | 7.2 | 11,338 to 82,089 | 7.1 |
| own 4 KiB file each, again and again, 8 threads (calls/s) | 54,230 to 334,623 | 6.2 | 63,250 to 323,972 | 5.1 |
| own 4 KiB file each, again and again, 32 threads (calls/s) | 118,846 to 278,688 | 2.4 | 133,431 to 268,559 | 2.0 |
| 64 KiB, 8 readers, 8 files of 64 MiB in one directory (MiB/s) | 915 to 2,210 | 2.4 | 1,042 to 6,629 | 6.4 |
| 64 KiB, 8 readers, 8 files in 8 directories (MiB/s) | 1,575 to 2,247 | 1.4 | 2,229 to 6,920 | 3.1 |
| 64 KiB, one file of 64 MiB read by all 8 readers (MiB/s) | 2,106 to 12,984 | 6.2 | 2,660 to 13,157 | 4.9 |
| one of 1,000 open 4 KiB files picked at random, 8 readers (calls/s) | 21,345 to 41,332 | 1.9 | 24,643 to 46,453 | 1.9 |

- **A file that another mount also has open is not read faster** (1 and 8 threads, TCP: factors 1.01 and 1.00).
- A sequential read of a 1 GiB file came out higher too (factors 1.68 TCP, 1.40 RDMA). It was measured only to see that it
  did not get slower; no gain is claimed for it.
- A file that only this mount has to itself, once the mount holds the places of its data, asks the servers for its
  attributes at most about once per second while it is read, not at every `read()` (K668). A file read less often than
  once per second gains nothing. It applies to a `read()` that ends inside the file and when the mount has nothing unsaved
  for the file; otherwise the mount asks as 1.0.2 did. A file that several mounts have open is read as before. A single
  pass through a newly opened file still asks about once per 256 KiB read (counted with 64 KiB reads over TCP).
  In a short run over 1,000 small files, each read about twice, the mount asked almost as often as 1.0.2.
- A mount remembers up to 1,024 files it has read instead of 64 ([K424](../status/k/K424.md), first part). The memory
  for this grows from 3.5 KiB to 56 KiB per mount. Two files can still share a place, by their inode numbers, and push
  each other out.

### Slower in this comparison

`rename()` by 16 processes over TCP came out slower in this comparison and **not** slower in a further comparison of that
one call.

- This comparison: 269 to 259 calls per second, median factor 0.958, the six paired runs 0.861 to 1.100. The bar fixed
  beforehand was 0.97.
- The further one had three times the calls and its rules fixed beforehand. The mount was on another client host with no
  second mount, and the cell ran alone, first after setup: median factor 1.019 (six pairs, 0.960 to 1.115). 1.0.2 against
  itself in the same run gave 1.007 (0.888 to 1.056). Both versions sent the same requests per `rename()`.

The same build against itself ranged from 0.888 to 1.056 in the six rounds, so this cell cannot show a difference of 4 %
with six rounds. No gain is claimed for `rename()`.

`rename()` by one process was not slower. The name calls were not run over RDMA.

`creat()`, `stat()`, `unlink()` and `ftruncate()` (over TCP), small files, `pwrite()`+`fsync()` and a sequential
write were not slower by the same bar. Details: [comparison page](../status/2026-12/speed-103-vs-102-20261229.md).

## One new limit

A mount that an operator shuts out (`efs-mgmt raft-session ... fence`) **while it is still running** may answer `read()`
of a file it had to itself with older bytes. The check of the mount's right is at most 1 s old when a `read()` begins to
be answered; the reply itself may come a little later. After that `read()` returns `EIO`. The longest time seen was 0.75 s
from the return of another mount's `write()`, over four runs over TCP and one over RDMA on one host, on `77081af75f`,
before the age limit below was added ([run page](../status/2026-12/k668-kept-view-20261229.md)). The same 1 s
(`EFS_READ_KEPT_ATTR_MS`) limits how old the attributes a `read()` answers from may be. A page of an `mmap()` mapping that
is read from the servers in that time is such a `read()` (by reading the code, not run).

`stat()` and `fstat()` on such a mount can answer from what it holds for up to 30 s, as in 1.0.2. No other mount sees wrong
data ([POSIX subset](../using/alpha-1.0-posix.md), P40).

## Also know

- A mount that has a file to itself may read a piece of it from the place where it was before the servers moved it, until that
  place is removed; the content is the same. The servers move no piece of an open file today.

## Known problems

Everything under [Known problems of 1.0.2](alpha-1.0.2.md#known-problems), and the limits it carries from earlier releases,
stays: this release changes no server code and repairs none of those entries. One of them can last a little longer:

- **K664** (the open part of [K631](../status/k/K631.md), under which the 1.0.2 notes list it): with 1.0.3 a wrong answer
  about an open file lasts at most 1 s longer than with 1.0.2. While a server takes over metadata from another it can give
  an older state; 1.0.2 asked again at the next `read()`, 1.0.3 may answer from what it noted. Seen in units only
  ([run page](../status/2026-12/k668-kept-view-20261229.md)).
- **K672:** an `open()`, `stat()` or other call that is already waiting for a server when the mount is shut out returns -1
  `EIO` only after up to 30 s. By the code it is the same in 1.0.2.

Eight readers of eight files ([K424](../status/k/K424.md), L63 in the [1.0 notes](alpha-1.0.md)) were not measured in the
conditions of that figure (64 KiB `O_DIRECT` reads over RDMA). The comparison above used buffered reads, so its rates are not
comparable with L63's.

## What was tested

The release run, on `fa53680e6cfe` ([run page](../status/2026-12/gate103-run-20261229.md)).

- `make test-all` on one host: 1,370 tests, 2 red. One is K388's known red (`test_k211_turn_content.py`). The other,
  `test_k398_reformat.py`, was changed (tests only, the release head `b1e8ac72db`) and passed there in one run, with
  `test_k398_reader_pass.py`. 16 tests did not run there; the run page says where they ran.
- The RDMA lines and the other lines of that part (1c): 21 of 21.
- Over TCP, the POSIX suites among its 28 gates (Q3T): 28 of 28.
- Over RDMA (Q3R): 31 of 31 gates, the four POSIX suites among them; 28 ran on `mlx5_2`. The base steps of `k13-tickets`
  and `d5-expiry` run over TCP and have RDMA steps of their own, which passed; `fragment-integrity` runs over TCP only.
  The one skipped case is `mmap_write_read`, a writable shared mapping, which EFS does not support (L11 of the [1.0
  notes](alpha-1.0.md)), as in 1.0.2. One gate, adding a node, first ran on the host's other card, as written down
  beforehand, and passed again on `mlx5_2`.
- Two client tests on a fault build of `b1e8ac72db` (K249, K252) and the test of the cluster stop script: passed.
- K109 (four forms), k14 over TCP and RDMA, c5: passed.
- The read rows K473 and K485/K482 and five two-mount items (K284, K236, Hb, Hi, K403-latch): passed, over TCP.

The comparison with 1.0.2: 24 of 24 runs counted, and 24 of 24 in the further one for `rename()`; results under
[Reading](#reading).

Everything else is cited from 1.0.2, because no server, common, metadata or protocol code changed.

- A `read()` held across another mount's recall of the file (K668): unit, no mounted form ([run
  page](../status/2026-12/k668-kept-view-20261229.md)).
