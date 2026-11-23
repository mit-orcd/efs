# K160: host_hosts read against attach_replica (TSan), Z2, Nov 22 2026

Verdict: FIXED on branch `claude/z2-k160-host-hosts-race` (code commits `ea51961c2`, test `e81a520a9`, fixture fix after it; the head is in the report). Linked row: `docs/status/k/K160.md`.

## Cause

`attach_replica` (`raft_host.c`, called from `host_learn_membership` under `h->mu`) builds the replica, stores `h->g[gi].r = efs_raft_new(&cfg)` and then
publishes the slot with `__atomic_store_n(&h->g[gi].hosted, 1, __ATOMIC_RELEASE)` (and the `voters` mirror). That RELEASE store of `hosted` is the
writers' discipline: a reader that has to see `r` without `h->mu` loads `hosted` with ACQUIRE first (`host_arc_read`, the group walks that test
`hosted` before `r`).

Three lookups on request threads did not: they test `s->r` bare, with no lock and no atomic.

| Site | Caller | What it read |
|---|---|---|
| `host_hosts` | every inode RPC entry (`server_raft_host_report`, submit, lookup, mkdir, rename, ...) | `s->r`, then `efs_raft_voters(s->r)` |
| `host_fwd_leader_pick` (voters of the group, to validate a noted leader) | forward routing | `s && s->r`, `efs_raft_voters(s->r)` |
| `host_pick_peer` (voters of each group of a batch) | peer choice for a forward | same |

`efs_raft_voters` itself is an atomic load (`raft.c`), so only the slot pointer was unordered. TSan reported the first: `host_hosts` read of the 8-byte `r`
(`server_raft_host_report` on a connection thread) against the plain store in `attach_replica` (`host_learn_membership`, `server_raft_host_submit`, mutex held).

## What a torn or stale read can do

- The pointer is aligned and 8 bytes: no torn value on the supported machines.
- A stale NULL: the group reads as "not hosted here"; the request is forwarded or answered not-primary and the client retries. Harmless, the state it describes
  (a replica being attached) is one the code already treats as not serving.
- A new non-NULL before the replica's initialisation is visible, on a weakly ordered CPU (the pointer store is not ordered before `efs_raft_new`'s stores for
  a reader that never acquires): `efs_raft_voters(r)` reads `app_old` of a half-built replica; a `hosts_group` answer from garbage is a wrong routing
  decision (serve a group the member does not host yet, or refuse one it does) and a wild pointer is a crash. On x86 (TSO) this cannot happen; the sanitizer
  flags it because the C model allows it. No misbehaviour was traced; blocks alpha: no, as ruled.
- The window is narrow: group 2's replica is attached once, when the member count is learned at formation or growth.

## Fix

`host_slot_raft(s)` (`raft_host.c`): `s && __atomic_load_n(&s->hosted, __ATOMIC_ACQUIRE) ? s->r : NULL`. The three sites use it. `hosted` is
stored RELEASE after `r` and after the `voters` mirror, so a reader that sees `hosted` sees a built replica; a slot that is not yet hosted reads as no
replica, the answer those sites already gave for a NULL `r` (`host_hosts` returns 0, the voter lookups fall back to the bootstrap voters). No lock, no
new atomic on a hot path beyond one acquire load on the slot the function already touches; no sleep, no suppression, no timeout.

Other `h->g[i].r` reads (`h->g[i].hosted && h->g[i].r` and the like) are under `h->mu`, the writer's lock, and are not touched.

## Evidence

Reproduction. The race is a window in a single learner attach: the lane did not show it in the loops below.

| Run | Tree | Result |
|---|---|---|
| `k38_swept_hint_live` TSan, 3 parallel workers x 20 = 60 runs, fstor007 | devel `620c46c37` | 0 TSan reports, 60 of 60 PASS |
| same | `ea51961c2` (the fix) | 0 TSan reports; 58 of 60 PASS, 2 FAIL `trigger not met: no round had why=image-base` (the test's documented rare miss, no sanitizer report) |
| Z2 K106 run (Nov 22) | devel `b5ba068df` | 1 report of 70 (`host_hosts` / `attach_replica`) |

So the full-cluster lane is not a reproducer: 1 report in 70 plus 1 in 130 sightings overall (gate lanes 70 of 70 five times, this loop 0 of 60 before). A cluster
stress that issues requests on node 1 during a join was tried and cannot be built: a lone node cannot be mounted (`Could not discover cluster`), the mount needs the
formed cluster, after the attach.

The deterministic demonstration is the unit test `tests/test_k160_hosted_slot.py`: it compiles the production text of `host_hosts`, `group_slot`,
`host_group_incompatible` and `host_slot_raft` with `-fsanitize=thread`, attaches 256 slots from one thread exactly as `attach_replica` publishes (`r`, then `hosted` RELEASE)
while another thread scans them with `host_hosts`. It requires the production text to be clean and the pre-fix read (`s ? s->r : NULL`, kept in the test as the mutant)
to be reported, and fails on the source if any lookup reads `s && s->r` bare again. On devel the test fails (no `host_slot_raft`).

Linux checks on the final code head (fstor007, tree exported from the commit; logs `k160b-*`, `k160c-*` in `~/efs-artifacts/z2-k160-20261122/`, `SHA256SUMS`):

- `python3 tests/test_k160_hosted_slot.py`: PASS 3 of 3; on the devel tree it fails (rc 1, no `host_slot_raft`).
- `make -j8 all efsd tests/faults/efsd` rc 0; `make -i test` rc 0, no failing recipe line. The first `make -k test` on the fix failed on
  `tests/test_query_target_route.py`, whose C fixture compiles the production text of `host_pick_peer` and lacked `host_slot_raft` and the `hosted` field; fixed in
  the commit after `e81a520a9` and that fixture's PASS is in the second run. `-k` stops a target at its first failing line, so the second run used `-i` to list every failure.
- `tests/sanitizer_check.sh tsan`: first run FAIL 1 of 70 (`k38_swept_hint_live`: `trigger not met: no round had why=image-base`, host load 23, no sanitizer report, the
  test's documented rare miss); final run VERDICT PASS (70 run, 0 failed, 850 s).
- `tests/sanitizer_check.sh asan`: VERDICT PASS (84 run, 0 failed, 523 s) on the tree before the query-route fixture fix (a test file; no product source changed after).

## Review round (Nov 22)

1. **Plain reads of `hosted`.** Three lock-free reads raced the atomic store in `attach_replica` the same way and now use the acquire load: `host_stored_decode_error`
   (decode-error callback, no mu), `host_gc_expiry_groups` (GC thread), and the `EFS_GC_DBG` line in `host_gc_thread`, which read `h->g[g].r` and
   `efs_raft_role(r)` outside mu: it now reuses the `r` and role read inside the existing mu section. `group_raft` (about 20 callers, some on request threads) goes through
   `host_slot_raft`. The other plain `hosted` reads are in functions documented "h->mu held" or inside the pump's, status's and the membership thread's mu sections
   (`host_pump`, `server_raft_host_status`, `_expiry_status`, `_kv_digest`, `_resync`, `_step_down`, `host_peer_silent`); the startup log at `server_raft_host_start` runs
   before any other thread exists. Not changed.
2. **The test fails closed.** The rule followed is W138 (`tests/test_apply_ring.py`, the TSan-lane comment "run or fail"): a TSan program that cannot be built or run is a
   failure of the test, never NOTRUN. `sanitizer_check.sh` exits 3 NOTRUN only for the whole lane when the runtime is missing.
3. **The source check is scoped.** It covers `host_hosts`, `group_raft`, `host_fwd_leader_pick`, `host_pick_peer`, `host_stored_decode_error`, `host_gc_expiry_groups` and
   `host_gc_thread`; it removes every `h->mu` critical section and fails on any remaining `s->r`, `g->r`, `dg->r`, `h->g[i].r` (so `s ? s->r : ..` and `s && s->r` too)
   or a `hosted` read that is not an `__atomic_load_n(&...)`. Reads under mu (for example the membership thread's `g && g->r`) are not flagged.
4. **Trace: `server_raft_host_stop` frees `r` and leaves `hosted` 1.** No finding in the orderly path. `efsd.c` runs `shutdown_bounded`: `server_handlers_begin_stop`,
   `conn_wake_readers`, `shutdown_drain` (waits for `g_live_conns` to reach 0, which each `conn_thread` decrements after its handler and TLS cleanup), then the
   teardown phases; `raft-host` is phase 9 (`sd_raft`: `server_stop_heartbeat`, `server_raft_host_stop`). A drain that times out goes to `shutdown_forced`, which ends the process
   without calling stop. Inside stop, the query thread, membership thread, GC reaper, recorder, fin thread and the pump are joined and the senders stopped before
   `efs_raft_free`. The other callers are startup failures (`raft-host` start, packer start) before the accept loop exists. So no request or GC thread is live at the free.
   Not covered: a thread of this process that is not counted in `g_live_conns` and not joined above (a detached worker spawned by a handler); none was found by reading,
   and none was exercised. Setting `hosted` to 0 before the free would not help such a thread (it reads `hosted` then `r`), so no change was made.

Linux checks on the review-round code (commit `618c6ba2c`, fstor007, tree exported from it; logs `k160d-*`): `tests/test_k160_hosted_slot.py` PASS 3 of 3;
build rc 0; `make -i test` rc 0, no failing recipe line; `tests/sanitizer_check.sh tsan` VERDICT PASS (70 run, 0 failed, 866 s); `asan` VERDICT PASS (84 run, 0 failed, 537 s).
The commits after it change the page and the graph only.

## Reproduce

```bash
git archive <commit> | ssh <host> 'mkdir -p /tmp/efs-k160 && tar -x -C /tmp/efs-k160'   # fstor007 or node9900, via the checked orcd helper
cd /tmp/efs-k160 && export EFS_FUSE_PREFIX=<libfuse prefix> TMPDIR=/tmp
python3 tests/test_k160_hosted_slot.py                                          # the deterministic check
EFS_SAN_ONLY=k38_swept_hint_live bash tests/sanitizer_check.sh tsan             # the lane entry; loop it with EFS_SAN_BUILD=<kept build>
make -k test; bash tests/sanitizer_check.sh tsan; bash tests/sanitizer_check.sh asan
```

Cleanup: `~/bin/edelete --force --delete /tmp/efs-k160*`.

## Text for the K row

K160: FIXED (Nov 22). Cause: three request-thread lookups (`host_hosts`, `host_fwd_leader_pick`, `host_pick_peer`) read the hosted slot's replica pointer `r` bare, while
`attach_replica` stores it under `h->mu` and publishes it with a RELEASE store of `hosted`. A stale NULL is harmless (not hosted, retry); a pointer seen before the
replica is built is a wrong routing answer or a crash on a weakly ordered CPU, not on x86. Fix: `host_slot_raft` acquires `hosted` before reading `r`. Gate:
`tests/test_k160_hosted_slot.py` (production text under TSan fails on the pre-fix read). The full-cluster lane did not reproduce it in 60 runs before the fix; the
sighting was 1 of 70.

## Not verified

- The race on the real daemon: 0 of 60 before the fix, so no before and after pair from the lane; the fix is shown by the unit test and by reading the writers' discipline.
- Weakly ordered CPUs (ARM): not available.
- node9900: not used.
