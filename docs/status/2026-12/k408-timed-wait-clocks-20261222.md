# K408: timed waits by clock, static reading of devel 0ccae8d46

Purpose: K408 (open, blocks alpha: no). Static reading only, no host run, no reproducer. Question: which `pthread_cond_timedwait` sites build their deadline on CLOCK_REALTIME, and what a caller gets when such a wait ends early or late. Verdict for this page: NOTRUN (no run; reading only).

## Source and method

- Commit: devel `0ccae8d46` (`git show 0ccae8d46:<path>`; reading done on that tree only).
- Enumeration: `git grep -n pthread_cond_timedwait 0ccae8d46 -- src include` gives 48 call lines. 4 are the macOS `pthread_cond_timedwait_relative_np` branch (`open.c:1018`, `open_retry_wait.h:37`, `progress.c:181`, `raft_host.c:10049`); 44 are absolute-deadline calls. K408's row says 43 absolute sites and 24 on the default clock; this reading finds about 22 default-clock sites confirmed on both the condition and the deadline (table below), plus 4 probable and 2 not traced. The row's count is from Codex's review-2134 (pinned caa526400) and is not re-derived here.
- Clock rule: the wait uses the clock the condition variable was initialised with (`pthread_condattr_setclock`), and the deadline must be read from that same clock. A site is K408 when its condition is on the default clock (static `PTHREAD_COND_INITIALIZER`, or `pthread_cond_init(..., NULL)`), or when the deadline is built from `CLOCK_REALTIME` (or from `host_deadline_us` in `raft_host.c:6518`, which reads CLOCK_REALTIME), whichever mismatches the setclock. Two helpers matter: `host_deadline_us` (raft_host.c:6518, CLOCK_REALTIME) and `receipt_deadline` (request_receipt.c:175, CLOCK_REALTIME).
- Correction to the K408 row: the row says `peer_conn_get` (peer_pool.c) and the writer admission (writer.c) are K393's two sites to fix. At 0ccae8d46 both are already on CLOCK_MONOTONIC: `peer_pool.c:147-148` sets the condattr to CLOCK_MONOTONIC for `g_peers[].cv`, and `writer.c:370-371` does the same for `waiter.ready`. The row's K393 piece is already done on this devel head, so those two are not K408 sites now.

## Sites on the default clock (K408)

Sorted: sites that can return an errno to a program first. "Errno" is what the wait's caller returns; "nothing" means the wait is a background loop or a void helper.

| # | Site (file:line) | Condition init | Deadline clock | Bound | Early or late end | Errno to caller | Lane |
|---|---|---|---|---|---|---|---|
| 1 | src/common/request_receipt.c:233 `efs_receipt_run` | `pthread_cond_init(&t->cv, NULL)` (line 33) | CLOCK_REALTIME via `receipt_deadline` (line 177) | caller's `ms` | forward step: timeout at once, `EFS_ERR_BUSY` (line 242) for a join of a still-pending receipt; backward: waits past the bound | EFS_ERR_BUSY (REPORT receipt join, read by raft_host.c:34053) | 3 |
| 2 | src/server/status_batch.h:107 `host_status_forward` | `pthread_cond_init(&me.cv, NULL)` (line 94) | `host_deadline_us` = CLOCK_REALTIME (raft_host.c:6518), line 96 | `HOST_READ_TRIES * HOST_TICK_US` ms | forward step: ETIMEDOUT early, the request is abandoned; backward: waits past it | BUSY on timeout, returned via raft_host.c:6450 | 2 (header in raft_host) |
| 3 | src/server/read_proof.c:192 `host_remote_read_index` | `c->cv` init not traced | CLOCK_REALTIME via the helpers at read_proof.c:26-44 | caller's `end` | forward step: ETIMEDOUT with `!w.done` returns EFS_ERR_BUSY (line 195); backward: late | EFS_ERR_BUSY | 3 |
| 4 | src/client/efs_fuse/writeback.c:259 `wb_wait_idle_budget` | `PTHREAD_COND_INITIALIZER` (writeback.c:93) | CLOCK_REALTIME (line 255) | 50 ms slice (line 253) | forward step: returns early with rc 0; the deadline test uses `efs_client_rpc_past_deadline()`, which is the monotonic budget, so the errno is still right and only the pace changes | `EFS_ERR_IO` if rc is neither 0 nor ETIMEDOUT, else `EFS_ERR_BUSY` or `EFS_OK` (called from writeback.c:573, write path) | 3 |
| 5 | src/client/read.c:1665 `get_wait_budget` | `pthread_cond_init(&g_rdcache.cv[i], NULL)` (read.c:1082) | CLOCK_REALTIME (`until`, not traced to its line) | the caller's slice | same shape as row 4 | `EFS_ERR_IO` or `EFS_ERR_BUSY` (callers read.c:1698, 2065), i.e. the read errno | 3 |
| 6 | src/client/put_ticket_owner.c:517 `admit_batched` | `PTHREAD_COND_INITIALIZER` (g_admit, line 409) | CLOCK_REALTIME (`until`, set in the function at line 443) | the admit deadline | forward step: ends the wait early and the ticket moves on, or times out into the C2/C3 BUSY path | not traced to the return in this reading; the K347 C2/C3 lines show where this ends | 1 |
| 7 | src/server/raft_host.c:20814 and 20924 `host_lock_wait` | `pthread_cond_init(&w->cv,NULL)` (raft_host.c:20839) | CLOCK_REALTIME (`ts`, raft_host.c:20811) at 20814; 20924's `ts` not traced | `HOST_LOCK_WAIT_MS` | forward step: a lock waiter gives up early; backward: waits past it | returns to the lock reply path (rc from host_lock_wait, raft_host.c:21033, 21215); the errno it becomes is not traced here | 2 |
| 8 | src/server/raft_host.c:5560 `host_delegation_park` and 6160 `host_leader_hold` | `static pthread_cond_t deleg_park_cv = PTHREAD_COND_INITIALIZER` (line 5518) | `end` from `host_deadline_us` (CLOCK_REALTIME, line 6518) | `HOST_DELEGATION_PARK_MS` | forward step: wait ends early, the park returns to its caller; backward: holds longer | status to the mount's delegation reply; errno not traced | 2 |
| 9 | src/server/raft_host.c:18235 `host_delegation_view` | `static pthread_cond_t telling_cv = PTHREAD_COND_INITIALIZER` (line 18185) | CLOCK_REALTIME (`end`, lines 18212-18216) | `HOST_DELEGATION_PARK_MS` | forward step: loop ends early, then `efs_delegation_get` runs anyway | nothing from the wait; the rc comes from `efs_delegation_get` | 2 |
| 10 | src/server/raft_host.c:17460 `host_member_thread` | `pthread_cond_init(&h->mb_cv, NULL)` (line 16294) | CLOCK_REALTIME (`ts`, lines 17449-17453) | 200 ms tick | background loop | nothing | 2 |
| 11 | src/server/raft_host.c:20924 `host_lock_wait` (second site) | `w->cv` as row 7 | `ts` not traced | — | — | as row 7 | 2 |
| 12 | src/kv/kv_lsm_internal.h:489 `lsm_cond_timedwait` | `pthread_cond_init(&l->cv, NULL)` and `compact_cv` (kv_lsm.c:1698, 1705) | caller's `ts`; the one caller in the tree (kv_compact.c:1143) is fault-only and uses CLOCK_REALTIME | caller's | a wait that ends early wakes the compactor a little soon | nothing; the store's rc is decided elsewhere | 2 |
| 13 | src/server/store.c:1927 `put_sync_thread` | `pthread_cond_init(&r->cv, NULL)` (store.c:1990) | CLOCK_REALTIME (`until`, store.c:1919) | sync period | background loop | nothing from the wait | 3 |
| 14 | src/server/group_view.c:250 and 266 `host_waiter_sleep` | `pthread_cond_init(&gv->applied_cv, NULL)` (group_view.c:17) and `w->cv` (line 19) | `end`, caller's (not traced) | caller's | returns void | the caller re-checks state; errno not traced | 3 |
| 15 | src/client/efs_fuse/delegation.c:700 `pause_work` | `static pthread_cond_t work = PTHREAD_COND_INITIALIZER` (line 45) | CLOCK_REALTIME (lines 695-697, `ms` ms) | `ms` | a pause; early or late end only shifts the 50 ms retry | nothing | 3 |
| 16 | src/client/put_ticket_owner.c:1016 `settle_main` | `g_settle` static init (line 1003) | CLOCK_REALTIME (`ts`, line 1012) | one settle period | background | nothing | 1 |
| 17 | src/client/stage_evict.c:677 `stage_evict_main` | `g_evict_cv` static init (line 286) | CLOCK_REALTIME (`ts`, line 675) | 1 s | background pass; the wait ends at 1 s or early | nothing | 3 |
| 18 | src/common/metrics.c:168 `report_main` | `report_cv` static init (line 34) | CLOCK_REALTIME (`t`, line 167) | 1 s | background report | nothing | 3 |
| 19 | src/server/recovery.c:158 `rv_wait` | `rv` static init (line 101) | CLOCK_REALTIME (`until`, lines 149-153) | `ms` | the caller loops on RV_RETRY_MS | nothing (returns the stop flag) | 3 |
| 20 | src/client/write.c:12873 `dcache_reclaim_main` | `g_reclaim` (line 12799), init not traced | `ts` not traced | — | background | nothing | 1 |

Not traced: the rows marked "not traced" are not proven default-clock; they need the init or deadline line read the same way. Row 20 (write.c:12873) is listed because its name matches the default-clock pattern; nothing in this reading shows its clock.

## Sites on a monotonic clock (not K408)

Each has `pthread_condattr_setclock(…, CLOCK_MONOTONIC)` before `pthread_cond_init`, or a `cv_init_monotonic` / `clock_cond_init` helper, and a CLOCK_MONOTONIC deadline:

- src/client/efs_fuse/delegation.c:1514 (`attr_ready`) and :1711 (`open_ready`), via `start_events` (line 1536).
- src/client/efs_fuse/open.c:1018 and :1020 (`g_pending_create_slot`, setclock at 984).
- src/client/efs_fuse/open_retry_wait.h:37 and :39.
- src/client/inode_rpc.c:438, 577, 640, 675, 5706 (setclock at 393 and 5730).
- src/client/node_cache.c:457, 538, 945 (`cv_init_monotonic`, lines 93-96, 137, 226). The earlier classifier had these wrong; they are monotonic.
- src/client/progress.c:181 and :183 (`clock_cond_init`, line 196).
- src/client/write.c:4628 (`meta_flush_cv`, setclock at 4669).
- src/server/cluster.c:610 (setclock at 625).
- src/server/efsd.c:646 (setclock at 631).
- src/server/peer_pool.c:419 (`g_peers[].cv`, setclock at 147-148). This is the peer_conn_get site; it is monotonic at this head.
- src/server/raft_host.c:1422 (`tx->cv`, init with the setclock attr at 16328-16333), :10049 and :10051 (setclock at 10095), :15190 (`rec_cv`, setclock 16312), :28732 (`host_turns.cv`, setclock 28653).
- src/server/writer.c:383 (`waiter.ready`, setclock at 370). This is the writer admission site; it is monotonic at this head.

## Errno-returning sites first

1. request_receipt.c:233 → `EFS_ERR_BUSY` to the REPORT caller (row 1). Clock: CLOCK_REALTIME deadline on a default-clock cond. A forward step makes a join of a pending receipt return BUSY early.
2. status_batch.h:107 → BUSY via raft_host.c:6450 (row 2). Clock: `host_deadline_us`, which is CLOCK_REALTIME.
3. read_proof.c:192 → `EFS_ERR_BUSY` (row 3). Clock: CLOCK_REALTIME on the deadline; the cond's clock was not traced.
4. writeback.c:259 → `EFS_ERR_IO` / `EFS_ERR_BUSY` (row 4). The pace shifts; the errno is decided by the monotonic budget.
5. read.c:1665 → `EFS_ERR_IO` / `EFS_ERR_BUSY` (row 5), same shape as row 4.
6. put_ticket_owner.c:517 → the C2/C3 BUSY path (row 6). Return not traced here.
7. raft_host.c:20814 / 20924 → the lock reply (row 7 and 11). Return not traced here.
8. raft_host.c:5560 / 6160 → the park's status to the mount (row 8). Return not traced here.

No site in this list returns a bare `ETIMEDOUT` to an application. The errno a program sees is always the wrapper's (BUSY or IO), so the K408 step effect is on when BUSY is returned, not on an errno value.

## Lanes

- Lane 1 (write.c, client_internal.h, put_ticket_owner.c): rows 6, 16, 20.
- Lane 2 (raft_host.c, handler.c, src/meta, src/raft, src/kv): rows 2 (header in raft_host), 7, 8, 9, 10, 11, 12 (kv_compact.c:1143 fault branch included).
- Lane 3 (the rest): rows 1, 3, 4, 5, 13, 14, 15, 17, 18, 19.
- peer_pool.c:419 is with test-k293 and is monotonic here; it is not listed as a defect.

## Proposed row text (for K408)

- Cause (corrected): at 0ccae8d46, 19 rows (about 22 call sites, some rows have two) are on the default clock or a CLOCK_REALTIME deadline, of 44 absolute call sites. The K393 sites (writer.c, peer_pool.c) are already monotonic at this head.
- Owed: the rows marked "not traced" (6, 7, 8, 11, 12, 14, 20) need their init and deadline lines read; the errno of rows 6-8 needs its return path traced; each default-clock site needs a unit that steps a stubbed clock (one per lane).
- Invariant (unchanged): every bounded wait in efsd and efs-fuse measures its bound on CLOCK_MONOTONIC.

Reproduce the enumeration: `git grep -n pthread_cond_timedwait 0ccae8d46 -- src include`, then `git show 0ccae8d46:<file>` for each site. No raw output is committed.
