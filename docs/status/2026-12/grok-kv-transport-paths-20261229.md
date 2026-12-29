# Repeated work in the key-value store and the transports: Grok's twelve points, checked in the source

Dec 29, 2026. Grok read the metadata key-value store (`src/kv/`), the RDMA and TCP transports (`src/common/`) and the
server's connection handling for work done more often than needed, and named twelve points. Fable had each point read in
the source at devel `0bfd36bb99` (three readers, each told to refute it) and checked six again by hand (`kv_lsm.c`
1564-1566, 1924 and 524-533, `kv_seg.c` 38, `rdma.c` 1656-1659, `server/cluster.c` 733-742). **Nothing was built, run
or measured.** Every count is a count of calls in the code, none is a time.

Grok's own note stands: the store splits its flush files by key range on purpose, for read locality, so point 3 is
measured before anything changes. Grok also names what is already lean (point reads with filters and range indexes that
drop the lock during disk I/O, grouped log syncs, scatter/gather TCP sends, lasting peer connections, an RDMA poller that
sleeps on events); none of that was checked here.

## Verdicts and rows

| # | Point | Verdict | Goes to |
|---|---|---|---|
| 1 | a scan sets up an iterator per segment, copies blocks and passes twice over its sources per key, under the read lock | partly; the lock part holds and matters most | new row [K645](../k/K645.md) |
| 2 | RDMA sends copy into a registered buffer, receives allocate and copy, then shift the payload by 5 bytes | partly | new row [K646](../k/K646.md) |
| 3 | a flush writes, syncs, renames and reopens one file per key range touched, up to 512, with new threads | holds | new row [K647](../k/K647.md) |
| 4 | every write is copied three times and merged under the exclusive lock | partly | [K616](../k/K616.md), new lines |
| 5 | one thread builds filters by reading whole segments; lookups go unfiltered until then | holds, and wider than claimed | [K611](../k/K611.md), new lines |
| 6 | TCP: a payload allocation per message, a copy for small frames, 2 to 5 receive calls | holds | [K596](../k/K596.md), new lines |
| 7 | RDMA: a device-wide mutex per repost, the global registry lock per completion | holds; both are held briefly | [K279](../k/K279.md), new lines |
| 8 | the block cache is direct-mapped, concurrent misses each read, scans do not cache | holds, per segment | [K463](../k/K463.md), new lines |
| 9 | packer and collector scans sleep 1 ms per page and rebuild their iterators | partly: the packer's scans, not the collector's main passes | new row [K648](../k/K648.md) |
| 10 | a get copies the value twice and hashes again per candidate segment | holds | row [K645](../k/K645.md), one line |
| 11 | each publish rewrites and syncs the whole manifest, a checkpoint and the directory | holds | new row [K649](../k/K649.md) |
| 12 | a thread per accepted connection and a slot scan; a thread per peer per heartbeat round | holds, the scan overstated | new row [K650](../k/K650.md) |

## What the source shows

**1 and 10, scans and gets ([K645](../k/K645.md)).** `merge_scan` allocates one iterator per scan for each segment that survives the
range tests (`kv_lsm.c` 1184, `kv_seg.c` 1277), not for every segment. A cached block is copied whole (`kv_seg.c`
1324); an uncached one is read straight into the iterator's buffer (1370). Each key costs two linear passes over the
sources (`kv_lsm.c` 1202-1208, 1235-1241), with no heap. The part that matters: a scan holds the shared view lock
across its disk reads and its callback (`kv_lsm.c` 1564-1566, 1886-1887), where a point get drops it around the read
(about 975-978). On glibc that lock prefers writers (about 1768), so one waiting writer, the apply, also holds back every
reader that arrives behind it for as long as the scan's disk read lasts. Scans never use the 1 MiB read-ahead (`set_seq`
is called only at 1026). A point get copies its value into a thread buffer and again to the caller (`kv_seg.c` 743 or
831, `kv_lsm.c` 1520) and computes the filter hash again at each segment it probes (`kv_seg.c` 1033).

**2, RDMA message path ([K646](../k/K646.md)).** `efs_rdma_send_frame` copies header and parts into registered send buffers for every
size (`rdma.c` 1636-1645), because `efs_rdma_send_buf` returns NULL (1656-1659); its comment: direct fill is off "so
TLS/client-slab lifetimes cannot outlive the operation". The GET handler's direct path (`server/handler.c` 546) therefore
never gets a buffer. A receive makes one `malloc` per message and one copy per segment (`rdma_message.c` 185, 190),
except an expected reply that fits one frame with nothing queued, which goes to the caller's buffer (171-183). The shift
by 5 bytes happens only where the caller takes ownership: `efs_rdma_message_take` moves `len - 5` bytes (`rdma.c` 1791),
called from `efs_conn_recv_msg` (`protocol.c` 514) and the segment reply (671); `efs_conn_recv_msg_into` does not shift.
[K594](../k/K594.md) and [K598](../k/K598.md) are the PUT path's copies, repaired for 1.0.2; this is the path every other
message takes.

**3, flush ([K647](../k/K647.md)).** `flush_write` writes one level-0 file for each key range present, up to `KV_RANGE_N` = 512
(`kv_lsm_internal.h` 140). Each file gets one `fsync` and a rename (`kv_seg.c` 335, `kv_seg_w_finish`) and is opened
again (`kv_flush_finish_jobs`). Threads are created per flush when a cohort has more than one file, cohorts of at most 16
(`kv_compact.c` 90, 112); only the finish runs side by side, the writes and reopens are serial. The directory is synced
once, with the manifest. So one flush can cost up to 512 syncs. By design for read locality; [K360](../k/K360.md) is what
happens to these small files afterwards.

**4, writes (K616).** Inside the apply scope a write is copied three times: staging (`kv_lsm.c` 1468), the log record
(`kv_wal.c` 204-207) and the pending table (`kv_lsm.c` 1382); outside it twice. The third copy and its merge run under
the exclusive lock (taken at 1369); the log append (1366) is before it. The later merge into the memtable moves pointers.

**5, filters (K611).** K611 says a start reads every segment again. It is wider: no segment gets its filter when it is
written, and the filter is not stored in the file (`kv_seg_w_finish` writes index and footer only). Every new segment,
from every flush and merge, is queued (`kv_lsm_internal.h` 200-204) for one process-wide thread that reads all of its
blocks (`kv_seg.c` 873, 944); until then `kv_seg_probe` skips the filter for it (1031-1033).

**6, TCP receive ([K596](../k/K596.md)).** `efs_recv_msg` reads a frame of up to 2,048 bytes into a stack buffer, then allocates and
copies (`protocol.c` 202-216); a larger one is read into an allocated buffer. That is 2 receive calls for a small frame
and 3 for a large one; `efs_recv_msg_into` makes 3 for a status and 5 for a full reply and allocates nothing.

**7, RDMA locks (K279).** `post_recv` takes the per-device `recv_handoff_mu` around one `ibv_post_recv` (`rdma.c`
762-765); the same mutex covers `ibv_poll_cq` (773-775). `harvest_recv_wcs` takes the global `g_reg_lock` once per
receive completion (851-881), for a slot lookup and a push that may write an eventfd.

**8, block cache (K463).** 256 slots per segment, index `block % 256` (`kv_seg.c` 38, 1040, 1101), blocks of about
8 KiB: within one segment, blocks 256 apart replace each other. Readers that miss the same block each read it
(`kv_lsm.c` 964-987). A scan reads cached slots but installs none; only a seek installs its first block (`kv_seg.c`
1347, 1406-1412).

**9, paged scans ([K648](../k/K648.md)).** `efs_kv_lsm_scan_yield` sleeps 1 ms after every page, whether or not a writer waits
(`kv_lsm.c` 1924; the comment: to let the apply make progress), and each page runs `merge_scan` again. A page is 128 or
4,096 merged keys. Callers: `pk_compact` (`packer.c` 1426, 128 keys), `pk_backfill` (1578, 4,096), `pk_group` (1852
and 1858), `host_pack_retire_pass` (`raft_host.c` 11684, 128). At 128 keys a page that is at most 128,000 keys a second
before any work, so the time of such a pass grows with the rows it walks. The collector's two main passes use another
call and do not sleep (`raft_host.c` 11722).

**11, manifest ([K649](../k/K649.md)).** `manifest_store` rewrites the whole manifest and makes 3 `fsync` calls per publish: the new
manifest (`kv_lsm.c` 522), the checkpoint file (404) and the directory (532). The checkpoint step reads the new manifest
again to hash it, and its result is discarded (`(void)query_checkpoint_write(...)`, 527). The manifest grows with the
number of segments, so the cost of one publish grows with the store.

**12, server threads ([K650](../k/K650.md)).** One detached thread per accepted connection (`server/efsd.c` 2166). The slot search
stops at the first free slot (261-270), so it walks the occupied prefix, 4,096 at worst. `heartbeat_thread` creates and
joins one thread per peer in every round (`server/cluster.c` 735-741), every 2,000 ms; the probe connections themselves
are kept.

## The six rows

All: State OPEN, Kind performance by reading, not measured, Blocks alpha no, release not decided (Mike's). [K645](../k/K645.md), [K647](../k/K647.md), [K648](../k/K648.md)
and [K649](../k/K649.md) belong to the metadata store beside [K360](../k/K360.md) and [K361](../k/K361.md); [K646](../k/K646.md) and [K650](../k/K650.md) to the transports
and the server. Each owes a measurement on a physical host before a repair. The TCP receive point has no row of its own: it is
[K596](../k/K596.md).

| Row | Title | Invariant |
|---|---|---|
| [K645](../k/K645.md) | a scan of the metadata store holds the shared lock across its disk reads, so a waiting apply and every reader behind it wait for the scan's disk; each key costs two passes over the sources | a scan gives the lock up around disk reads, as a get does |
| [K646](../k/K646.md) | every RDMA message except a PUT is copied into a send buffer, and a received one is allocated, copied and, where the caller takes it, moved by 5 bytes | one copy per message at most on each side |
| [K647](../k/K647.md) | a flush of the metadata store writes and syncs one file for every key range it touched, up to 512 | measured first: the number of syncs per flush against the read locality it buys |
| [K648](../k/K648.md) | the packer's paged scans sleep 1 ms after every page of 128 or 4,096 keys, whether or not a writer waits | a scan waits only when a writer is queued |
| [K649](../k/K649.md) | every publish of the metadata store rewrites the whole manifest with 3 syncs, and the checkpoint's result is discarded | the cost of a publish does not grow with the number of segments; a checkpoint that was not written is reported |
| [K650](../k/K650.md) | a member starts a thread for every accepted connection and one per peer in every heartbeat round | no thread is created per connection or per round |

By the user's rule that a cost growing with the data is a defect, [K648](../k/K648.md) and [K649](../k/K649.md) are the two to place first; [K645](../k/K645.md) is the one that
can hold up the apply. In [K649](../k/K649.md) the discarded result is a question of its own: what reads that checkpoint, and what happens
when it is stale.
