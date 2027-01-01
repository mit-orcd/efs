# Source read of astra/ior-write-path-20261231 for 1.0.5.0 (D267), part 1

fable, Jan 1, 2027. Read: `git diff 7a1711b8fcea 15c3066e45` for `src/server/`, `src/common/protocol.c`,
`include/efs/protocol.h`, `include/efs/compact_inode.h` and all of `src/client/` (about 3,100 diff lines).
Not read yet (part 2): `src/common/rdma.c`, `src/common/rdma_message.c`, `include/efs/rdma*.h`, `src/kv/`,
`src/meta/meta_apply/sweep.c`, and every test. Nothing was built or run by me; every point below is from
reading.

## What the branch changes, by area

| Area | Files | Change |
|---|---|---|
| Wire | protocol.h, protocol.c, compact_inode.h, handler.c | Protocol 33 -> 35. LOOKUP, CREATE and their replies travel with a counted name (no 256-byte name field, directory totals optional). Headers are byte-identical to astra/meta-105 8b3465d29c; protocol.c differs by 15 lines. So the branch carries meta-105's wire form, not only four of its commits. |
| Server PUT fence | put_fence.c, put_upload.c, server_internal.h | The per-session stripe mutex becomes a rwlock: PUTs of one session share it, a seal or sweep takes it exclusively (writer-preferring, glibc). New: 4,096 slot mutexes so two deliveries of the same fragment still run one after the other. |
| Server admission | raft_host.c | One session read per ADMIT_BATCH instead of one per lane shard (batch GET with `UINT32_MAX` selector). A member that does not lead the group forwards the whole batch. REAP entries capped at 64 metadata-only completions. Snapshot export stops when the member stops. |
| Client admission | put_ticket_owner.c | Two ADMIT_BATCH calls in flight per group; four dispatcher threads; a PUT job can hand its ticket to the queue and give its worker back ("parked") instead of sleeping. |
| Client PUT pool | write.c | Parked jobs are resumed on their own worker or on a free peer; a pressure flush of patches prepares its chunks on the PUT workers. |
| Client read | read.c, ll_run.c | Zero-copy and cache replies are now allowed for a chunk WITH published spans and for a slice inside one chunk; a read straddling two chunks is served from two cached slices; span fragments are fetched two at a time; prefetch de-duplication. |
| Client metadata | ops.c, inode_rpc.c | Same-directory rename: a local miss of the destination is sent as "absent" and the member decides. Victim table 1,024 -> 16,384 slots. |

## Points

Blocking my go until answered or covered by a named test:

- **P1 read of peer-written spans (read.c, K212/K262).** `efs_rdcache_copy` and `efs_rdcache_pin` no longer turn
  away a chunk with spans; they accept it when `e->gen == efs_chunk_read_key(&ce)` and `e->published`. The
  removed comment named the case this protected: a cached image from this mount's own fold that hides another
  mount's span. read(2) must never return bytes older than a span another mount has published and this mount
  has seen in its map. Needed: the mounted peer-overlap tests by name (the K212 and K262 cells,
  `peer_overlap_pwrite_chunk_straddle`) PASS on the joined head with two mounts, and one sentence from the
  author on why `published` cannot be set on an image folded before a later peer span arrived.
- **P2 parked PUTs at unmount (put_ticket_owner.c, write.c).** A PUT worker leaves its loop only when
  `!sh->pending`. `efs_client_put_async_stop()` ends the four dispatchers; a dispatcher leaves when it finds
  no lane free, even with parked tickets still queued. If a parked ticket is queued at that moment nobody
  calls its `done`, and the worker never ends: umount(2) would not return. The comment says teardown follows
  the pool's drain; name the line that guarantees no ticket is parked when `efs_client_put_settle_stop()`
  runs (write.c:4880), and run one unmount during heavy writes under tsan.
- **P3 the consolidation's K413 repair in the parked path (join).** `park_admit()` calls
  `reroute_untried_fragments(j->ino, j->ci, j->nodes)` and `put_fragments_parallel_body()` skips the reroute
  when `admitted`. The consolidation changed that function (an `avoid` mask, `full_mask` from the run). The
  join must carry R1 into both places: a parked PUT that hears "full" must avoid that member on its next
  placement exactly as an unparked one does. This is the part of the join I read first.

To note, not blocking:

- **N1 `efs_recv_msg` with an empty body (protocol.c).** The early return for `plen == 0` is gone; the path now
  does `malloc(0)` and returns EFS_ERR_NOMEM if that is NULL. glibc returns a pointer, so Linux is unaffected,
  but the result is a non-NULL payload of length 0 where it was NULL before. Restore the early return.
- **N2 fast path taken less often (store_nvme.c comment, `server_put_stream_first`).** PUTs of one stream now
  run side by side; one that arrives with a lower sequence than a finished neighbour takes the ordinary walk.
  Correct, but it may cost part of the gain; worth one counter in the matched series.
- **N3 prefetch marks (read.c, `asked_data`).** A mark is cleared by the job that claimed it when it runs. A
  job dropped without running (pool stop) leaves it set. Only costs a prefetch.
- **N4 parked snapshots and the buffer budget.** Up to 2 x EFS_WRITE_PIPELINE snapshots stay charged while
  parked. Bounded; the client-memory tests (`tests/test_client_memory.py`, K170 family) decide.
- **N5 non-glibc build.** Without `PTHREAD_RWLOCK_PREFER_WRITER_NONRECURSIVE_NP` a steady flow of PUTs could
  hold off a seal. Linux only today.

Checked and found in order: the batch session read gives the same verdicts as the per-shard form
(`host_session_admit_verdict`); the forward of a batch cannot loop (`host_forward_refused`); the sealed-floor
caches are written only under the exclusive lock; `server_put_stream_first` has its own mutex; the REAP
buffers are set up anew each pass; the counted-name decoder bounds every read by the frame length and turns
a CREATE without identity into UNREGISTERED; a released ticket that was already sent is settled, not dropped
(`efs_client_put_release`); `struct efs_wait` is a plain value, so copying it into the resumed call is safe; the new two-slice read
of a range straddling two chunks jumps to `check_snapshot`, which is followed by the same
`read_round_check` on the content epoch as the other paths (read.c:3661-3668).

## Conditions for a go (unchanged, now with names)

Green tsan list and asan list on the joined head; K106, K109 and the one-member-stopped cell including a
member exit and restart during fsync; the K212/K262 two-mount cells (P1); an unmount under load (P2); the four
POSIX suites over TCP and RDMA as level 2 has them. RDMA source is part 2 of this read.
