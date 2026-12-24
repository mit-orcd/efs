# K545: a leader that cannot apply gives the group up (design and red unit, Dec 24 2026)

For 1.0.2. Nothing here lands before the 1.0.1 cut. Source: devel `03dab82519`. Row: [K545](../k/K545.md).

## Where it stops (by source)

1. A failed flush or compaction sets `io_failed` in the metadata store (`src/kv/kv_compact.c`); only a restart clears it. Every later `lsm_batch` returns `EFS_ERR_IO` (`src/kv/kv_lsm.c`).
2. `host_apply` (`src/server/raft_host.c`) ends each entry with a batch that writes the apply cursor, so every entry now returns `EFS_ERR_IO`. An unreadable block met while applying returns the same.
3. `apply_committed` (`src/raft/raft.c`) returns without moving `last_applied` and retries the same entry on later messages.
4. The leader keeps leading: heartbeats and check-quorum need no apply, and the backlog exit (`low_capacity`: committed minus applied at 3/4 of `max_unapplied`) is not reached, because clients wait 30 s per call and add little. So no other member is elected.

Only an entry that cannot be decoded (`host_mark_incompatible`) makes a leader step down today.

## Red unit

`test_k545_apply_eio_leader_gives_up` in `tests/test_raft.c`, commit `ee2c19cd07`: three members, the leader's apply returns `EFS_ERR_IO`. On devel it keeps the group. On the Mac, without the Linux-only logger:

```bash
S=$(mktemp -d); printf '#include <stdarg.h>\n#include <stdio.h>\nvoid efs_telemetry_log(int l,const char*f,...){va_list a;va_start(a,f);(void)l;vfprintf(stderr,f,a);va_end(a);}\n' > $S/stub.c
for f in blake3 blake3_dispatch blake3_portable blake3_neon; do cc -c -Ideps/blake3 deps/blake3/$f.c -o $S/$f.o; done
cc -D_GNU_SOURCE -Iinclude -Isrc/common -Isrc/raft -Ideps/blake3 -o $S/t tests/test_raft.c src/raft/{raft,raft_mem,raft_log,raft_disk}.c src/common/{batch_obs,metrics,common,checksum}.c $S/stub.c $S/blake3*.o && $S/t test_k545_apply_eio_leader_gives_up
```

Devel: 4 failures (two checks in two fixture modes). With the prototype below: the case passes and the whole `test_raft` is OK.

## Design

In the raft core, so that it covers every cause of a failing apply:

- `apply_committed` remembers whether the last apply returned `EFS_ERR_IO`, and prints one line when that changes: which group, which index, that this member does not lead until apply works.
- `low_capacity` counts it like KV pressure. The existing exits then apply unchanged: the leader steps down after 4 election timeouts (so one failed apply that succeeds on retry moves nothing), the member holds its own campaigns, and retries the entry once per election timeout.
- The step-down line should name the reason `apply-failed`, not `low capacity` (not in the prototype).

The prototype is 10 lines in `src/raft/raft.c`; it is not committed (copy: the session notes, `k545-proto.patch`).

The member still votes and still stores log entries, so the other two commit and apply.

## If every member is in that state

The group has no leader. Calls fail after the client's 30 s, as they do today, `raft-status` shows no leader and each member's log says why. A cause that goes away (space freed for an entry that failed for it) heals by the retry. `io_failed` does not go away: the members need a restart after the drive is repaired. A single-member group is left as it is: it has nobody to give the group to.

## Not covered

- Only `EFS_ERR_IO` counts. `host_apply` passes `EFS_ERR_NOMEM` up the same way; a lasting one would leave the leader in place.
- The fault build's `host_apply` returns `EFS_ERR_IO` on purpose (a held group, `EFS_FAULT_TXN_APPLY_FILE`): with this change a leader in such a cell steps down. Those cells need a run.
- That clients add too little to reach the backlog exit is inferred; `max_unapplied` was not read.
- Not run on a cluster: no mounted case shows calls resuming. Local_95f118ec's fault cell on fcstor005 is the case to run.
- Not examined: what a member with a failed store answers on follower reads (K387).
- K545 also asks for a count of refused REPORT records in `raft-status` and notes lines for 1.0 and 1.0.1: not done.
