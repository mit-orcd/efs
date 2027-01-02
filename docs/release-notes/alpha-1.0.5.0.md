# EFS alpha 1.0.5.0: release notes

**Alpha 1.0.5.0, tag `v1.0.5.0-alpha`.** Use disposable data on a trusted network, as with [alpha 1.0](alpha-1.0.md). It brings the
isolated metadata engine, faster reads and writes on a mount, and repairs. **It does not open the stores of 1.0.4 or earlier.** The code
tested is that of commit `5b7c4a916bc1`; the tagged commit has the same source, Makefile and tests and differs in documents and
measurement scripts only. The [1.0.4 notes](alpha-1.0.4.md) stay true unless this page says otherwise.

## Upgrading from 1.0.4

- **Stores of 1.0.4 and earlier are not opened.** A server refuses them at start with "identity.bin is of another version
  (16, this build reads 19)" and changes nothing in them. There is no take-over: format a new cluster (D265). The
  identity version is 19 (`src/server/member_store.c`).
- **The protocol number is 35** (1.0.4: 32; `include/efs/protocol.h`).
  As in 1.0.4: stop every mount and every server, install 1.0.5.0 everywhere, then start the servers and mount again.
  There is no rolling upgrade and no mixed cluster.
- **The RDMA segment version is 2** (1.0.4: 1; `include/efs/rdma_message.h`). An older build is turned away over RDMA too.

## Changes

- **Metadata engine.** 1.0.5.0 starts using the isolated metadata engine (D264), with the repairs of the consolidation (D266, below).
  For a cluster that stores files:
  - Nothing new to configure: servers and mounts start and stop with the same commands and options as in 1.0.4. The stores are new
    (see above).
  - The exit record of a server, `log/efsd.exit` under its storage root, has one more field: `metadata_persist=done` after an orderly stop.
  - K671 (what was left in 1.0.5) is in 1.0.5.1 (D264).
- **New: a cluster that holds only metadata** ([guide](../using/metadata-only-cluster.md)). `efsd --metadata-only` runs three members with
  one control directory each and no file data, to try or measure the namespace and Raft alone. It cannot be mounted and cannot store file
  content. The mode is fixed once a member has joined: a full member cannot become a metadata-only one, or the reverse, and the
  two do not join one cluster. It is for tests and measurements, not for storing files.
  On the merged version its unit tests passed, and one cluster of three `efsd --metadata-only` members was run on one host over TCP
  (`tests/test_d173_cycle.py`): start, create names, stop all, start again, stop one member, create more, start it again. Every name was
  found with the same inode number, all three members held the same rows, and every stop was orderly. The longer cases of
  `make test-meta-live` (kill, leader transfer, snapshot image, spread directory, missing membership) were not run on it.
- **Performance code** (D267; figures under [Performance](#performance)).
  - Client, writes: an upload that waits for a server's permission is parked, and its worker goes on with other uploads. Partial
    writes are prepared in parallel.
  - Client, reads: a read is answered from the cache when the cached copy matches the file's current map, and the same read-ahead is
    not asked for twice.
  - RDMA: segments are sent in chains, and receive credits return with the data.
  - Servers: independent uploads share a session, and a batch of upload requests proves its session once.
  - Errno: a parked upload on a full cluster ends with `ENOSPC`, not `EIO` (`tests/test_k176_parked_full.py`, a unit with stand-ins for
    the servers).
- **EBUSY becomes EIO** ([K517](../status/k/K517.md)). Errno change: a reply that carried `EBUSY` where Linux lists none now returns `EIO`, for readlink(), readdir(), getxattr() and the other calls of the mount, when the servers gave no answer within the call's wait and when a client is stopping. unlink(), rmdir() and rename() are covered too. The one exception is the limit of two `.find` searches, which still returns `EBUSY`. Evidence: a mounted outage run with ten calls PASS, Astra's own run (Astra 107 closing page). The POSIX suites passed over TCP and RDMA in the [level 2 run](../status/2027-01/level2-105-results.md).

## Repairs from the consolidation (D266)

- **Full store, flush refused.** The exact refusal of a snapshot reaches the `fsync()` or `close()` that waits on it, and the
  owner keeps its retry. The 30 s wait that ends in `EIO` is not re-timed after the change: a full-store run returned `ENOSPC`, its time was not
  recorded. ([K481](../status/k/K481.md))
- **Placement after three "full" answers.** A `write()` or `fsync()` no longer returns `ENOSPC` when three servers
  answered full while another server that was not asked still has room; the next placement is tried, and a silent
  server renews no mark. ([K413](../status/k/K413.md))
- **`fsync()` with a refused connection.** A server that refuses a new connection while it holds a `fsync()` commit
  no longer holds the call for 60 s: the wait is cut on a fresh refusal, and a queued reply is still used. In the
  [level 2 run](../status/2027-01/level2-105-results.md) the held-commit case (TCP, three members, one stopped during `fsync()`)
  returned 0 after 5.0 s, with equal bytes on both mounts. The refused-dial branch is covered by its unit only, and nothing of this was
  measured over RDMA. ([K683](../status/k/K683.md))
- **Fragment read errors on a member.** A member that cannot read a fragment from its drive logs the error with its path
  and errno and counts it apart from "not found". The client that asked is still told "not found". ([K677](../status/k/K677.md))
- **Fragment longer than written.** Its bytes are read as before, and the extra length is reported once in the log
  rather than on every read. ([K592](../status/k/K592.md))
- **Background flush after a refusal for good.** A mount whose uploads a server refused for good parks its retry until
  progress (a successful store or a foreground write), instead of retrying without a pause. The rate of the retry
  before the repair is not re-measured. ([K429](../status/k/K429.md))
- **`efs-bench` with no server.** Network mode against a port with no listener prints `BENCH_FAIL` and exits 1; it no
  longer prints success. Over RDMA, network mode still sets up no connection to a formed cluster. ([K670](../status/k/K670.md))
- **Removing a name that shares a table.** A name removed from a table shared with other rows no longer runs on into the
  flat-table path. ([K674](../status/k/K674.md))
- **Stop with calls in flight.** A mount that gets SIGTERM while calls are in flight now reports the number of active FUSE callbacks once; before, it printed nothing for a minute and more. ([K483](../status/k/K483.md); Astra's own Linux unit run)
- **`fallocate()` at the file size ceiling.** `fallocate()` and `posix_fallocate()` past the size at which `ftruncate()` gives `EFBIG` now fail with `EFBIG` and grow nothing; before, the file could grow one byte past it. ([K676](../status/k/K676.md); Astra's own unit and mounted runs)
- **Timed waits on a wall clock.** Metrics, staging eviction, ticket admission and writeback drain now wait on a monotonic clock: a clock stepped by the system no longer shifts these five waits. Other waits still use the wall clock; the row stays open. ([K408](../status/k/K408.md); Astra's own run: 27 units, TSan and ASan PASS)
- **Invalid qualification modes (test tool, not the file system).** The qualification driver refuses two unsupported test-only modes before dispatch and exits with usage, status 2. ([K530](../status/k/K530.md); Astra's own unit run)
- **Still open from the consolidation.** These rows have a repair on devel but are not shown to be repaired, or a revert removed it:
  [K271](../status/k/K271.md) and [K356](../status/k/K356.md) and [K608](../status/k/K608.md) (their perf commits are reverted on devel);
  [K467](../status/k/K467.md) (repair not run; the unit fails as expected); [K464](../status/k/K464.md), [K551](../status/k/K551.md),
  [K588](../status/k/K588.md) (no named PASS); [K570](../status/k/K570.md), [K634](../status/k/K634.md) (speed or count, not timed); [K564](../status/k/K564.md) (two unit command failures); [K466](../status/k/K466.md) (log lines only).
  [K391](../status/k/K391.md) and [K505](../status/k/K505.md): the correctness parts of the fragment index are in, the restart upload
  and drive lookup speeds are not shown. [K355](../status/k/K355.md): the per-root delete cost is not shown on a cell.
  [K435](../status/k/K435.md) and [K638](../status/k/K638.md): repaired in part; the row's cost is not measured.
  [K568](../status/k/K568.md), [K581](../status/k/K581.md), [K553](../status/k/K553.md): written up, no repair.
## Known issues

- **stat() and rename() return ENOMEM on a mount that has written many files** ([K693](../status/k/K693.md),
  open; the repair is planned for 1.0.7, D269). With memory free, a client's 8 MiB metadata budget fills with
  directory-cache records left by earlier writes. Nearly all of them are free to go (17,452 of 17,454 at the first error of one run),
  but the clean-up starts only from `write()` and append calls that run short of room. A `stat()` or `rename()` that runs short does
  not start it and fails. Measured at `7a1711b8fcea` with 24 writers that keep every file: 4 to 31 failed calls per run, the first
  after 212,304 to 742,269 files written. `rename()` stops at its lookup, so no data is affected.
  Workaround: write a larger file on that mount (in one run a 64 MiB write cleared it), or unmount and mount again (one run). Waiting,
  `sync` and deleting files do not help.
- **A `write()` split by the kernel can mix with another mount's `O_APPEND` write()** ([K388](../status/k/K388.md), open).
  A `write()` of more than 1 MiB, or from an unaligned buffer, can be sent as several requests; against another mount's
  `O_APPEND` write() to the same file, bytes are lost or records torn, and all calls return success. This is a stated
  1.0 limit (D155, D156); the fix is planned for alpha 1.2 (D157). `test_k211_turn_content.py` is the known red of the
  same row and failed with this row's shape in the [level 2 run](../status/2027-01/level2-105-results.md).

## Performance

- **Large sequential writes, small unaligned writes and small unaligned reads on one mount are faster than in the build before the
  performance work** (D267). Large sequential reads are about the same. IOR, medians in MiB/s, from process start to exit:

  | Transport | Case | Before | 1.0.5.0 | Change |
  |---|---|---:|---:|---:|
  | RDMA | easy write | 759.69 | 1,436.62 | +89.1 % |
  | RDMA | easy read | 6,707.63 | 6,716.73 | +0.1 % |
  | RDMA | hard write | 50.14 | 135.65 | +170.6 % |
  | RDMA | hard read | 1,044.73 | 2,565.00 | +145.5 % |
  | TCP over IB | easy write | 717.88 | 1,411.91 | +96.7 % |
  | TCP over IB | easy read | 5,567.68 | 5,769.23 | +3.6 % |
  | TCP over IB | hard write | 42.13 | 124.19 | +194.8 % |
  | TCP over IB | hard read | 533.81 | 2,173.20 | +307.1 % |

  - **Conditions.** Measured Jan 2, 2027: three servers, 2+1 protection, 128 KiB chunks, one mount with 16 IOR processes, one NVMe
    drive per server, trimmed the same night. One server led both metadata groups. Two suites per build in alternating order, three
    repetitions each, so six per figure. The servers were reserved for the run. The host with the mount was also reserved for
    another session's test cluster (K380); how much it used is not known. Every byte was read back and compared after a new mount.
  - **Builds.** Before is `7a1711b8fcea`, a development build with protocol 33, **not 1.0.4**. 1.0.5.0 is `5b7c4a916bc1`. The figures
    compare whole builds, not single changes.
  - **Spread.** In the easy write, hard write and hard read cases the slowest run of 1.0.5.0 was faster than the fastest run before.
    In the easy read case it was not, so no gain is claimed there. Some runs of the build before were much faster than their
    neighbours (hard write up to 100.65, hard read up to 1,385.65); why is not known.
  - All runs, the conditions and how to repeat them: [IOR comparison](../status/2027-01/ior-confirm-105.md). An earlier run on the
    performance branch alone gave similar gains (Astra, `review-20261217/out/astra2-full-efs-three-20261231/ior-confirm/` on branch
    `astra/ior-write-path-20261231`).

## What was tested

- **Level 2, one full run on the joined head: nothing that blocks.** `make test-all`, both sanitizer lists, the POSIX suites and the
  mounted paths over TCP and RDMA, and one member stopped or stalled. What failed, what did not run and what the run does not show:
  [level 2 result](../status/2027-01/level2-105-results.md).
- **Stores of 1.0.4, one run on the merged version: refused as intended** (D265). On the three stores of a 1.0.4 cluster the new `efsd`
  exited 1 with the identity message above and left every file unchanged. The 1.0.4 servers then started on them again, and the
  cluster took writes.
- **Speed, the IOR comparison on the merged version: PASS** by the rule of D269 (see Performance;
  [IOR comparison](../status/2027-01/ior-confirm-105.md)).
- **Metadata-only cluster, one run on the merged version: PASS** (see Changes).
- Not tested: power loss and host failure, and a metadata-only cluster over RDMA or on three hosts.
