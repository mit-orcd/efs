# K396: D64 clock units for the two source cases

Purpose: K396 (open, blocks alpha: no). Unit only, no mount. Run: `python3 tests/test_k396_wait_clock.py`.

**Now:** case i is fixed and **GREEN** (`efs_buf_reserve_request` stamps the grantee's record, `src/client/bufpool.c`); control **GREEN** (woken with no room and no ack, the wait still ends at 30 s); case ii is **still RED**, the test expects that and fails if it turns green. The `fsync()`/`close()` room wait is covered by the next section (branch `claude/k396-flush-room`).

The sections below record the reproducers as first run, red on devel 0ccae8d46, before the fix.

## The `fsync()`/`close()` room wait (append.c, `append_flush_room_run`)

`python3 tests/test_k396_flush_room.py`: the real flush room loop over the real `bufpool.c` and `progress.c`, fake clock, publish pass stubbed. Before the fix the upload after a room granted at 21 s was cut at 31 s. Now the first buffer after a granted wait counts as progress, at most once between two publishes of the call (the first PUT acknowledgement on any thread joined to the call's record, or a returned record). Uploads refused for ever still end (31 s with rooms every 5 s). Only the flush's waiter (request `UINT64_MAX`) is stamped; a `write()` waiting for admission is renewed by its queue's progress (unit case `admission`, red without the condition). Not covered: an acknowledgement or commit on a thread that did not join the call's record (the background reporter) does not re-arm it, so the wait can end sooner there.

When that flush ends without progress the caller sees, by source and not run: `write()` `EIO` (`ENOSPC` if the store is full), `write()` with `O_NONBLOCK` `EAGAIN`, `fsync()` and `close()` `EIO`, and `truncate()`, `ftruncate()`, `fallocate()` or `utimensat()` setting mtime `EBUSY`. The last group differs from Linux (D180) and is not fixed here.

Host run, PASS (2026-12-22): head 9deeeae83a7e against devel b2385a447b7b on fcstor005 and fcstor006 (x86_64, RHEL 9.8, private libfuse 3.18.3, no mount), trees from `git archive`, run directories under `/data1/04` as `TMPDIR` and `EFS_STORE_ROOT`. `EFS_TEST_JOBS=8 make -i test`, two alternating rounds, `scripts/test_compare.py`: no difference; head adds the two K396 units; 2 NOTRUN on both (`test_cluster_stop.py`, `test_rdma_memcheck.py`). `EFS_SAN_ONLY=<bufpool/progress entries> make tsan-check`: 37 of 38 PASS, `tsan_tsd_destructor` NOTRUN on both. `make asan-check` likewise: 43 of 43 PASS on both.

### On a mount (2026-12-22, fcstor004, shared, x86_64, TCP loopback)

PASS for the trace and for the fault cells. 3 members and one client, built `make EFS_FAULTS=1 efsd efs-fuse efs-mgmt`, `EFS_DCACHE_HARD_BYTES` 128 MiB, `EFS_DCACHE_DRAIN_BYTES` 32 MiB, `EFS_DCACHE_TRACE=1`, stores in `/data1/04/k396-room-<commit>`, mounts in `/tmp/efs/mounts/`. Head is `6f06c19fc453` plus the trace lines of branch `claude/k396-flush-room-trace` (commit `0b97ee9f426e`, not for merge); devel is `b2385a447b7b`. Command, per arm: `timeout -k 15 900 python3 scripts/evidence/k396/flush_room_mounted.py --tree TREE --out OUT --work /data1/NN/RUN --mount /tmp/efs/mounts/RUN --port-base 19100` (`TREE/.commit` holds the commit). Phases and checks are in the script's header. One run per arm.

| Phase | Head and devel |
|---|---|
| `clean`, `pulse` (16 writers) | every call succeeds; no file differs after a remount |
| `busy_fsync` (24 writers, 576 `fsync()`) | none fails |
| `refused`, `room_refused` (every upload answers BUSY) | `write()`, `fsync()`, `close()` end `EIO` at 30 s; `room_refused` `fsync()` 30 s |

Trace, head: the flush waiter (`flush=1`) is stamped 5 times and cleared 5 times, 4 of them by a PUT pool thread, around an `fsync()` that waited for room (33 passes) and succeeded. That head also stamped `write()` admission waiters (780 stamps), which the condition above removes.

Not shown: a refused upload inside a flush's room wait (`room_refused` and `refused` print no `flush-room-wait` line), so the bound for refused uploads rests on the unit.

Rerun of head with the flush-only condition (trace commit `4b740f6229ce`, same command, fcstor004): flush waiter 6 stamps, 6 clears, 4 by pool threads; admission waiters 0; the phase results as in the table; final stop rc 0 and no client left.

### Uploads refused while flushes wait for room

Phase `wait_refused` (24 writers, then every member answers PUTs BUSY under the drain pulses), fcstor004, one run per arm: head `ff2f6dbaf13e` (trace commit) and `afccb6613` without the change, same script (`--tree` set to each build).

| | head | `afccb6613` |
|---|---|---|
| writers stuck; failed calls | 0; 24, all `EIO` | 0; 24, all `EIO` |
| blocks covered by a successful `fsync()` that read back wrong, after the hook is off and a remount | 0 of 2276 MiB | 0 of 2120 MiB |
| longest refused room wait (`flush-room-wait`, `rc=-13`) | 150 s (`close`), 54 s (`fsync`) | 127 s (`delegation`), 120 s (`close`) |
| longest failed call: `fsync()`, `write()`, `close()` | 193 s, 81 s, 150 s | 240 s, 270 s, 210 s |

Head: after the refusal began, 8 flush stamps and no clear, so at most one stamp per waiting call. **Open:** on both arms a refused call ends, but minutes after the 30 s of D64; what keeps renewing those waits was not investigated, and it is not this change.

### The final stop that returned 1 (harness, not the client)

The first runs with `busy_fsync` ended with `unmount_rc: 1`, on head and devel: the cell script never closed `fsync.kick`. Run of 2026-12-23 00:04 EST (trace `54697d5dfce2`):

- Last calls before the stop: `write()`, `fsync()`, `close()` of `refused.bin`, each `EIO` after 30 s; the busy marker removed; `scripts/client.sh stop <mount>` at 00:04:32: rc 1 after 0.1 s, `ERROR: <mount> is in use by: python3(2918391); stop refused (stop --force-discard accepts loss)`.
- The cell then ran `fusermount3 -uz`; the members were stopped. The client stayed while the script lived (300 s).
- The script exit closed the file. Client log (UTC): `05:09:34.842 release ino=4097 begin`, `05:10:08.792 release ino=4097 rc=-5`, `05:10:39.048 unmount: session end gave up: revoke rc=-6 phase=begin shard=0 touched=0; the name may appear until the operator fences`, `05:10:39.051 unmount did not complete cleanly; exit 1`.

The refusal and the exit are what `client.sh` and the client say they do for an open file and stopped members. With the file closed the stop is rc 0.

### Open points for the row

- A commit handled by the background reporter does not re-arm the stamp: a flush can end 30 s after its start, its last queue progress or its one stamp even with a newer commit (by source, not run).
- `truncate()`, `ftruncate()`, `fallocate()` and `utimensat()` return `EBUSY` from a flush without progress; K465 does not change it (K478).

## Invariant (D64, as the row states it)

A call returns EIO only after 30 s in which no fragment it depends on was acknowledged and no wait of its own was granted.

## Case i: a room wait is granted, then an upload wait (bufpool.c 463-482, progress.c 334-350, 543-563)

Scenario (`tests/k396_wait_clock.c`, `case_i`): the write starts at 1000 ms; the pool is full; the room wait sleeps; the head turn grants the room at 21000 ms with no acknowledgement; the upload wait begins at 21000 ms.

Result: the upload wait ends at **31000 ms**. Its own start plus 30 s would be 51000 ms. It ends 10 s after the grant, not 30 s.

Mechanism, read from the source (not from a run):
- `efs_buf_pressure_wait` ends with `efs_wait_operation_stalled(&w->wait)` (bufpool.c:346), which sets `stalled_ms = advanced_at(rec, from_ms)` (progress.c:557-563).
- `efs_wait_begin` for the upload takes `from_ms = stalled_ms` while no event or moved stamp is later than it (progress.c:540-549).
- The grant stamps the grantee's record only when the shortfall falls (bufpool.c:119-121 sets `moved_ms`, read at bufpool.c:323-324). A head-turn grant (bufpool.c:177-178 sets `changed` with no shortfall change) stamps nothing. `efs_buf_reserve_request` stamps followers, not the grantee (bufpool.c:469-472).

So the carry is real for a head-turn grant. A grant that comes with room moving nearer is cut at the release time (not tested here; scope limit below).

## Case ii: a publish wait whose acks land on the file from another thread (write.c 1468-1470, 5031-5032, progress.c 1003)

Scenario (`case_ii`): the waiter waits on `pub_cv` with source = the publication holders (write.c:1468-1470, `pub_holders_locked` write.c:1352); the holder is silent; acks come at 5, 10, 15, 20, 25 s from another thread's record, with `efs_file_stored(ino)` (write.c:5032). The file stamp reaches only the per-file queue-lock source (progress.c:1003, `killable` records), not the publish wait.

Result: the publish wait ends at **30000 ms** with BUSY (rc -13). The last ack on the file was 5 s earlier. The row's claim holds for this path.

Same-thread case (not tested here): when the ack is processed on the holder's own thread, `efs_wait_event()` stamps the holder's record (write.c:5031), which the waiter sees through its source (progress.c:607-612). That path is green by source.

## Stubs, each against the source line it stands for

| Stub in `tests/k396_wait_clock.c` | Stands for | Notes |
|---|---|---|
| `efs_wait_now_ms` (fake clock) | progress.c:162-167 (CLOCK_MONOTONIC ms) | progress.c compiles this out under EFS_WAIT_HOOKS; the stub is the only clock |
| `efs_wait_sleep` (scripted events, then ETIMEDOUT at `until`) | progress.c:169-185; called at progress.c:763 with `state_mu` held | the stub releases `state_mu` around each scripted event, as the other thread would; ETIMEDOUT returns the sleep with the clock at the event or at `until` |
| `efs_net_deadline_ms` = 0 | src/common/network.c:31 | no RPC deadline in these paths (used at progress.c:603) |
| `efs_client_rpc_past_deadline` = 0 | src/client/inode_rpc.c:4498 | not on the two paths; defined here to link |
| `efs_rdma_zc_region_add` = 0 | src/common/rdma.c:207 (bufpool.c:613) | slab registration, not reached |
| `efs_setting_u64` no-op | bufpool.c:381 (`budget_env`) | budget values are set directly by `buf_init` defaults |

Real functions used, not stubbed: everything in progress.c (wait scopes, `efs_wait_begin`, `efs_wait_operation_stalled`, `efs_wait_cond`, `look`, `efs_file_stored`, `efs_progress_event`) and bufpool.c (`efs_buf_pressure_begin/need/wait/end`, `efs_buf_reserve_request`). Case i's grant is modelled by setting the waiter's `changed` flag and `g_live = 0` at the grant time, the same two writes the head-turn path makes; the broadcast is omitted because the stub returns instead of sleeping.

## Answers to the tech lead's question: does the same clock explain K347, K348 and K397?

- **K348** (fsync EIO after the 30 s flush bound, data stored, seven mounts): plausibly yes. The mechanism is the carried stall of case i or the ack-on-file gap of case ii; fsync's wait is the one the qlock path (`qlock_source`) gives file stamps only when killable. Not shown on a mount; the row's one sighting does not say which path.
- **K347** (fsync EIO under seven mounts, 4 of 55 runs in its row): the same clock can explain it as a mechanism, but no run has shown it yet. The k347-busy lines from the running diagnostic print `bound=own-wait-B` and `now_ms` for every C1 end; a carried stall would show as a bound end that is earlier than the wait's own start plus 30 s. The current K347 runs have no EIO yet.
- **K397** (fsync does not return for minutes; up to 50 admission retries after each no-progress try): **no**. K397 is a per-try budget that restarts on each retry, not a carried stall, and its row describes a long hang rather than an early EIO. The carry does not produce K397's shape.

## Scope limits, stated

- Case i tested only the head-turn grant. The room-nearer grant (shortfall falls, `moved_ms` stamped at the release time) is cut earlier and is not reproduced here.
- Case ii tested only the other-thread ack. The same-thread path is green by source, not by run.
- Single thread, fake clock. Nothing here shows a timing on a host; no EIO is reproduced.
- The row's Owed list asks for the same-clock check on a mount. This page does not supply it.

## Row text proposed before the fix

K396: Source reproducers red on devel 0ccae8d46: (i) a room wait granted at 21 s carries its stall into the upload wait (`tests/test_k396_wait_clock.py` case i: upload wait ends at 31 s, D64 needs 51 s); (ii) a publish wait on a silent holder ends at 30 s with acks on the file at 5-25 s (case ii). Neither is seen on a mount. Fix is out of this row's scope; the row stays open as a defect with these two reproducers.
