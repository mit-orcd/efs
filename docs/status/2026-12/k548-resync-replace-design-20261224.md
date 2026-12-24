# K548: resync merges through the damaged store's own reads; a rebuild design (not built)

For [K548](../k/K548.md), bucket 1.0.2. Verdict: **defect shown** (FAIL) on the Mac, by the red unit
`tests/test_k548_resync.c` (build line in its header): a planted store whose point lookups hide 300 rows that
its scan shows is resynced from an image of those rows; 0 rows are written and 300 lookups still differ. The same
image installed into an empty store differs in 0. Source `6bff6dad0647`, read on the Mac; no host run. The
product-damaged store was measured before on three members: 242 of 242 hidden rows left
(`claude/k543-resync`, `k543-resync-20261224.md`, not merged).

## What a resync does, by source

| Step | Where (`src/server/raft_host.c`) | What goes wrong on a damaged store |
| --- | --- | --- |
| `efs-mgmt raft-resync` marks the group | 19725 | |
| Flush, then export the group from the **local** store | 13344 (`host_snap_import_pass`) | a block that stays unreadable fails here; the request stays and the leader resends, without end |
| Diff local image against the leader's, write the difference | `src/kv/kv_snap.c:778` (`imp_build`) | a row the scan shows but a point lookup misses is equal, so not written; the segment layout that hides it stays |
| Failure | 5005 (`raft-snap: import failed ... cleared`), `kv_lsm.c:2706` (`kv-export: segment ...`) | repeated per attempt; `raft-status` shows `resync=1` and no reason |

The import itself leaves the store's **scan** equal to the leader's. What it cannot mend is how the store reads.

## Design

**1. Replace: rebuild the member on an empty store.** One new operator action, `efs-mgmt raft-resync --rebuild`
on a follower (a leader is stopped or steps down first; an import is dropped on a leader):

1. open a new, empty engine `mdraft/kv.new`; write both groups' import marks (`\xff\xffimpt`) into it and sync;
2. swap it in for `mdraft/kv`, keeping the old directory as `mdraft/kv.damaged` (never deleted by the server);
3. restart the replicas. The marks already mean "store partly at an image": they neither apply nor campaign,
   ask for a resync, and the existing import writes every row, the local image being empty.

The raft log and vote files (`mdraft/log`) are not touched. All groups of the member are rebuilt together, since
one engine holds them; meanwhile the cluster runs on the other two, so it is refused unless both are healthy.
No `src/kv` change. Node-local rows to recreate: the apply cursors (`\xff\xffraft`, raft_host.c:4279) and the
import marks; a grep of `raft_host.c` shows no other, **not traced further**. Not traced either: whether attach
accepts an empty engine beside an old log without replaying it before the marks are read.

**Not chosen:** writing every incoming row (the hiding segments stay); merging overlapping segments after the
import (K543 page's idea: `src/kv`, and no help for an unreadable block).

**Should plain `raft-resync` do this too?** Yes, if the rebuild cell passes: then one path, and no merge into a
store that is already suspect. The price is a full copy, and that the member loses its old rows before the new
ones arrive. A lagging follower that only needs a snapshot keeps today's diff.

**2. Say why, once.** The first failed export or import of a resync logs one line with the group, the segment and
rc and what to do (`rebuild`); repeats are counted, not printed. `raft-status` shows `resync_rc=` beside `resync=`
(a reply field: the protocol number goes up, no compatibility).

**3. Tested way to rebuild (the gate for this item).** A three-member cell, private stores: the planted copy, then
the rebuild, then every key compared by point lookup and by scan against a sound member (`resync.sh` does the
comparison); again with the block unreadable; again with the member killed between steps 1 and 3; and the refusal
when a second member is down. The unit's last line covers only the import into an empty store.

## Upgrade from 1.0 or 1.0.1

A fresh cluster (AGENTS.md). The store format does not change; the status reply does. Until this is built, the
safe way back stays as the row says: stop the member and bring it in again with an empty store directory.
