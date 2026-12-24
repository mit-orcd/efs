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

**Startup with an empty engine, by source** (`raft_host.c`, read at `6bff6dad0647`, not run; fable's point 1):

- **It reads three rows and needs none.** `server_raft_host_start` takes `formed` from the member store
  (`identity.bin`), opens the engine, then: `host_membership_reconcile` (11177; NOT_FOUND is skipped), and per
  group `attach_replica` → `load_applied` (9595; NOT_FOUND and no file give 0) and `snap_import_mark_load` (the mark).
  `efs_kv_lsm_query_tracking` only turns on in-memory counters (`kv_lsm.c:1274`); `desired` voters and `formed`
  are files; `host_retire_check` reads memory.
- **A log cut past index 0 does not apply from a hole.** `efs_raft_new` sets applied and commit to the log's
  snapshot index (raft.c:2624); `load_applied` returns 0, so nothing is restored; the mark then sets
  `import_dirty` and asks for a resync. While dirty the host's apply returns BUSY (4351) and reads are refused
  (6815); while a resync is requested the core does not campaign (raft.c:1510, 1602) and rejects appends with
  match 0 (1726), which makes the leader send its image (`snap_want`, raft.c:2193) whether or not its log reaches
  back to index 1. The same holds for an uncut log. The mark is written by the rebuild itself, so nothing depends
  on the old engine.
- **No other node-local row.** Outside the group key ranges `src/server` writes two keys: `\xff\xffraft` (applied
  cursor, 4279) and `\xff\xffimpt` (mark, 4665). The other direct puts are fault hooks (3347, 22133), the close
  step inside the group's range written by apply (3433, so the image carries it) and the cursor's rewind.
  By grep of `efs_kv_put`/`efs_kv_del`.

**Images come from the other two members and nothing protects an image in 1.0.2 (K469 open).** Both must be sound;
rebuilding from a damaged leader is **not covered**: it copies what that leader's scan shows. The command prints:

    rebuild: this member's metadata is taken from the other two members; both must be up and their stores sound.
    rebuild: the old engine is kept at <storage>/mdraft/kv.damaged and is never deleted by the server.
    rebuild: two engines are on this drive until you remove that directory by hand.

The release note says the same. `<storage>` is the path the command resolves (the metadata storage when set). If
`kv.damaged` already exists beside a `kv` and no `kv.new`, the command refuses and names it: it never overwrites
the old engine of an earlier rebuild. The drive needs room for both.

**The refusal and the re-run, one unit per cut** (fable's point 3; written with the command, **not built**):

| Cut | On disk | `efsd` start | `--rebuild-kv` again |
| --- | --- | --- | --- |
| after `kv.new` is synced | `kv`, `kv.new` | refuses | removes and remakes `kv.new`, goes on |
| after the `applied.N` files are removed | `kv`, `kv.new`, no `applied.N` | refuses | the same |
| between the two renames | `kv.damaged`, `kv.new`, no `kv` | refuses | renames `kv.new` to `kv` |

A start on the old engine with the `applied.N` files gone never happens: `kv.new` still exists then.

**Reclaim while the store is empty** (fable's point 5, by source): no verdict about a file or an object is given
while a group is dirty. `server_raft_host_inode_reaped`, `host_recovery_scan_local`, `server_raft_host_recovery_prove`,
`server_raft_host_pack_state`, the orphan proof and the degraded check all pass `host_read_index` first, and
`read_proof_read` refuses through `read_proof_host_gate` while `import_dirty` (read_proof.c:340, 355; K119). The
packer reads the engine directly (`server_raft_host_kv`) only as a group's leader, and a dirty member does not
campaign. Second guard for the deleter: an inode absent from an empty store has version 0, so `dead` stays 0.

**Gate (the mounted three-member cell) adds:** after the rebuild, the member's rows equal both other members', both
groups, row for row.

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
