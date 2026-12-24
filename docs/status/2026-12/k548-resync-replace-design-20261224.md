# K548: resync merges through the damaged store's own reads; a rebuild design (not built)

For [K548](../k/K548.md), bucket 1.0.2. Verdict: **defect shown** (FAIL) on the Mac, by the red unit
`tests/test_k548_resync.c` (build line in its header): a planted store whose point lookups hide 300 rows that
its scan shows is resynced from an image of those rows; 0 rows are written and 300 lookups still differ. The same
image installed into an empty store differs in 0. Source `6bff6dad0647`, read on the Mac; no host run. The
product-damaged store was measured before on three members: 242 of 242 hidden rows left
(`claude/k543-resync`, `k543-resync-20261224.md`, not merged). There a completed resync did remove the deleted rows
that had come back; what stays is the hidden rows, and everything when a block stays unreadable. The unit shows
the import's defect and exports with `efs_kv_group_export` (the server flushes and uses a view export); the design
below leaves the import alone, so the unit stays red under it.

## What a resync does, by source

| Step | Where (`src/server/raft_host.c`) | On a damaged store |
| --- | --- | --- |
| `efs-mgmt raft-resync` marks the group | 19725 | |
| Flush, then export the group from the **local** store | 13344 (`host_snap_import_pass`) | a block that stays unreadable fails here; the request stays and the leader resends, without end |
| Diff local image against the leader's, write the difference | `src/kv/kv_snap.c:778` (`imp_build`) | a hidden row is in the scan, equal, so not written; the segment layout that hides it stays |
| Failure | 5005 (`import failed ... cleared`); `src/kv/kv_lsm.c:2706` (`kv-export: segment ...`, the kv lane's) | repeated per attempt; `raft-status` shows `resync=1` and no reason |

The same request is made by the operator (19739), by recovery on a replica that missed a row (19785), by an
import cut off or not installed (4724, 5012, 5047, 5055) and by the deferred form (raft.c:291). A lagging
follower's ordinary snapshot takes the same diff; on a sound store that is right, and stays.

## What exists today for a damaged member

Since K498 an emptied store does not come back as the same member: the operator removes it and joins a **new**
node with `--join-with-member-down`; the old member stays listed DOWN, its data fragments are not rebuilt and no
command removes it (`tests/test_k498_lost_member.py`, K495). So the row's "safe today with an empty store
directory" costs the member and redundancy. No tested way keeps the member.

**Warning, by source, not run:** moving only `mdraft/kv` aside today is unsafe. `load_applied` (9595) then takes
the index from the `applied.N` file, and the replica would skip the log up to it over an empty store.

## Design

**1. Rebuild in place.** `efs-mgmt raft-resync --rebuild` on a follower (a leader is stopped first):

1. open a new engine `mdraft/kv.new`, write both groups' import marks (`\xff\xffimpt`) into it and sync;
2. remove `applied.0` and `applied.2`, swap the engine in for `mdraft/kv`, keep the old one as `mdraft/kv.damaged`
   (the server never deletes it);
3. restart the replicas: the marks mean "store partly at an image", so they neither apply nor campaign, ask for a
   resync, and the existing import writes every row, the local image being empty.

Kept, unlike today's way: the member's identity (`identity.bin`, `boot.bin`), its vote and log (`mdraft/log`) and
its data fragments. All its groups are rebuilt together (one engine), so it is refused unless the other two
members are healthy. No `src/kv` change. Order of 2 matters: a crash between must leave either the old store whole
or the new one with its marks; that is a test case below.

By source, startup with an empty engine goes on: a missing membership row is skipped
(`host_membership_reconcile`, 11177), the cursor's absence with no `applied.N` gives index 0, and the marks are
read at attach (10926) before the pump starts. **Not proven:** that nothing else at startup needs a row from the
engine, or another node-local row (a grep of `raft_host.c` shows the cursors at 4279 and the marks only).

**Not chosen:** writing every incoming row into the old store (it deletes nothing the store wrongly shows, and by
source the hiding segments stay); merging overlapping segments after the import (`src/kv`, and no help for an
unreadable block).

**Plain `raft-resync`** should use the same path once the cell passes, for the operator's and recovery's requests;
the price is a full copy of the engine's groups.

**2. Say why, once.** The host logs one line at the first failed export or import of a request, with group, rc and
"use --rebuild"; `raft-status` shows `resync_rc=` beside `resync=` (a reply field: protocol number up).

**3. Tested way to rebuild (the gate).** A three-member cell on private stores (NOTRUN, needs a host): the planted
copy, rebuild, then every key by point lookup and by scan against a sound member (`resync.sh` compares); again with
the block unreadable; again with the member killed between steps 1 and 3; the refusal with a second member down.
Red-before: the same cell with plain `raft-resync`.

## Upgrade from 1.0 or 1.0.1

A fresh cluster (AGENTS.md). The store format does not change; the status reply does.
