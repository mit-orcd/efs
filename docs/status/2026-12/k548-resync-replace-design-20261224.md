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

**A halted member must be rebuildable.** [K549](../k/K549.md) is to stop a member whose store holds an overlapping
pair, and K507's branch (`claude/k507-devel`, read at 4334eeea85 and 226d5aa1ba) halts a group on an unreadable block and answers an
image with BUSY, "this store cannot take an image"; that halt is in memory only (`halt_txn`, nothing stored). So the rebuild cannot be a request to a running daemon, and cannot
need the damaged engine to open. fable's ruling: K549 lands only with or after this.

**1. Rebuild offline, once:** `efsd --rebuild-kv STORAGE [ROOT...]` with the member stopped (the form of
`--init-cluster`). It reads `identity.bin` and never opens `mdraft/kv`:

1. open a new engine `mdraft/kv.new`, write both groups' import marks (`\xff\xffimpt`) into it, sync, close;
2. remove `applied.0` and `applied.2`;
3. rename `mdraft/kv` to `mdraft/kv.damaged` (the server never deletes it), rename `kv.new` to `kv`, sync `mdraft`.

The next ordinary start sees the marks ("store partly at an image"): it neither applies nor campaigns, asks each
leader for an image, and the **unchanged** import writes every row, the local image being empty. A fresh process
holds no halt state from the old engine, so K507's BUSY does not apply to it.

A crash part way: `efsd` refuses to start while `kv.new` exists ("unfinished rebuild; run --rebuild-kv again"), and
the command can be run again from any point. Without that refusal a start between the two renames would create an
empty engine with no marks.

Kept, unlike today's way: the member's identity (`identity.bin`, `boot.bin`), its vote and log (`mdraft/log`) and
its data fragments. Both groups are rebuilt (one engine), so the other two members must be up for the images; the
command cannot check that and its text says so.

**Image functions: none edited.** `host_snap_chunk`, the import pass and the mark functions are used as they are, so
this does not collide with K507's change to them. Touched: `efsd.c` (the option), one function beside the marks in
`raft_host.c`, the start refusal. No `src/kv` change. K507's "use ..." log line should name the command.

By source, startup with an empty engine goes on (the four callers of `efs_meta_apply_export_salt` are on demand or
return on NOT_FOUND): a missing membership row is skipped
(`host_membership_reconcile`, 11177), the cursor's absence with no `applied.N` gives index 0, and the marks are
read at attach (10926) before the pump starts. **Not proven:** that nothing else at startup needs a row from the
engine (the query tracking), that a log compacted past index 0 attaches with applied 0, or another
node-local row (a grep of `raft_host.c` shows the cursors at 4279 and the marks only).

**Not chosen:** `raft-resync --rebuild` on the running daemon (does not reach a member K549 stops); writing every
incoming row into the old store (it deletes nothing the store wrongly shows, and by source the hiding segments
stay); merging overlapping segments after the import (`src/kv`, and no help for an unreadable block).

**2. Say why, once.** The host logs one line at the first failed export or import of a request, with group, rc and
"stop this member and run efsd --rebuild-kv"; `raft-status` shows `resync_rc=` beside `resync=` (a reply field: protocol number up).

**3. Tested way to rebuild (the gate).** A three-member cell on private stores (NOTRUN, needs a host): the planted
copy, stop, rebuild, start, then every key by point lookup and by scan against a sound member (`resync.sh`
compares); again with the block unreadable; again with the command killed between each of its steps; a member halted
by K549 once that exists. Red-before: the same cell with plain `raft-resync`. Plain `raft-resync` stays as it is:
right for a sound store that is behind.

## Upgrade from 1.0 or 1.0.1

A fresh cluster (AGENTS.md). The store format does not change; the status reply does.
