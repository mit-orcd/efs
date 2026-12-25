# K354: a group image only when a member needs one (form for 1.1, Dec 24 2026)

No code. By source, nothing run. Read at `claude/k546-on-k545` `f870585dbb`; `host_maybe_snapshot`, `host_snap_open`,
`host_snap_export_pass`, `send_snap`, `snap_ensure` and `efs_raft_snapshot` are the same text on devel. Row:
[K354](../k/K354.md). Its Disposition names two forms: an incremental image, or export only on need.

**Pick: cut the log without an image; make the image when a member asks; keep the log while that image is in flight.**

## Today

`host_maybe_snapshot`, for every hosted group on every member, at each 512 MiB of new commands: flush, pin a view, queue
an export on the GC thread, cut the log to the last 512 MiB of covered entries. Leader or follower, lagging or not.

## Who needs an image

| who | today | with the pick |
|---|---|---|
| a follower behind the log's floor (away while more than the kept log was committed) | served the periodic file | asks |
| an empty member: join, wiped store, [K548](../k/K548.md)'s rebuild | same | asks |
| a member whose log was rejected to zero (resync, a cut-off import) | `snap_want`, an extra export | asks |
| a restart, a leader change, a member inside the kept log | nothing: restart takes its position from the KV cursor | nothing |

The one thing the periodic file buys: a leader can start sending at once. With the pick the first chunk waits for the
export (205 s at 2^27 files).

## Can the cut and the image be parted? Yes, with four changes

1. **The periodic cut** is `save_snap` alone, at `min(applied, cursor_durable)`: at restart `efs_raft_restore_applied`
   raises applied to the cut point, so a cut past the KV's durable cursor would skip entries.
   How to hold the cut there is to be ruled on the cut find's page (branch `claude/snap-cut-unsynced`), which proposes
   a KV WAL sync before the cut in place of the `min`.
2. **The ask does not cut.** It exports at the applied index X of that moment, and that X is held with the transfer
   until it ends; `send_snap` sends it, not an image named after the cut point (today it also sends nothing while
   `snap_idx` is 0). X is at or above the cut, so the floor is never past X + 1. A follower behind the floor must raise
   the ask whatever its `ni`; today only `ni <= 1` does (`snap_want`). Today's direct path in `send_snap` ("no file:
   export at the applied index") **does not converge while writes flow**: the next call asks for the cut point again,
   then for the newer applied index, and starts another export instead of sending the finished one. It is reached only
   after a restart, until the next 512 MiB. This is [K461](../k/K461.md), open.
3. **Only a peer that answers may ask.** `send_snap` is also reached for a silent peer; without this a dead member
   causes export after export. The image is deleted when no asking peer is left (today the newest file of each group
   stays on disk for good).
4. **No cut past an image in flight** (export, send, the receiver's import, until the peer's match passes the floor).
   Bound, in bytes and not time: release it when the held log is as large as the image, or the peer stops answering.

No wire change (a follower already takes an image at any index at or past its own) and no disk format change.

Change 4 has a price: restart reads the whole log, so while an image is in flight a restart reads up to an image's
size of it.

**Why 4 is needed, today as well as after.** After installing index X the member needs X+1 from the log. The log keeps
between 512 MiB and 1 GiB. With `T` = export + send + the receiver's own export and diff + import, and `R` command
bytes a second, it lands only if `R x T` stays inside that. The export alone is 205 s at 2^27 files: `R` under
2.6 MB/s, about **24,000 creates a second** in the group at [K354](../k/K354.md)'s 109 command bytes a create. At 2^32
(export about 1.8 h) it is under about 760 creates a second. With the pin it converges while `R x T` is under the image
size; above that the member cannot be caught up and the leader must say so.

**Seen on the way, since shown red** (branch `claude/snap-cut-unsynced`, its page). `host_maybe_snapshot` runs while the pump holds the KV WAL's fsync
(`efs_kv_lsm_sync_hold`; released later in the same cycle), and it cuts at the applied index, not at `cursor_durable`.
`efs_kv_lsm_flush_nowait` only freezes the memtable, or returns `BUSY` when it cannot, which `efs_raft_snapshot` takes
as "export queued". If the log's SNAP record reaches disk before that WAL does and the host then loses power, the
member restarts with applied raised past what its store holds.

## Bytes per 512 MiB of a group's commands, at 2^27 (134,217,728) files

Per member, per group it hosts. D184's fill page (branch `claude/d184-store-fill` `ea99d7e730`) measured the export on
a store with no Raft; **M** = measured there, **D** = derived.

| | today | pick, nobody asks | pick, one ask: leader | receiver |
|---|---|---|---|---|
| image bytes written | 34.4 GB (M) | 0 | 34.4 GB | 34.4 GB received, plus its own export for the diff: near 0 if empty, up to 34.4 GB if returning (D) |
| store bytes read | about the whole shared store, 69 GB (D) | 0 | about 69 GB | about 69 GB |
| GC thread busy | 205 s (M) | 0 | 205 s | export and import, not measured |
| image kept on disk | 34.4 GB, twice during an export (D) | 0 | until the peer is caught up | until imported |
| log rewritten by the cut | at most about 1 GiB (D) | the same | the same | the same |
| changed rows written into the store | 0 | 0 | 0 | up to the whole group for an empty member |

Today that is **64 image bytes for each command byte**, on every member, for each group; at 2^32 files about 1.1 TB an
image (D184's extrapolation). With the pick the steady cost does not depend on the store.

## A member that was away long, and what still grows with the store

- Inside the kept log: entries only, as today.
- Past it: the whole group's image, as today. **That cost still grows with the store.** For an empty member it cannot be
  otherwise. For a member that only missed some changes it could:
  - **Incremental image (not proposed now).** The store keeps no change index per row, compaction drops tombstones, and
    two members' segments share no identity, so "what changed since X" needs a new store format. It helps only the
    returning member, not the steady cost, which the pick already removes.
  - **A longer kept log** is that list of changes already. A window as large as the image would serve any member for
    which replay is cheaper than copying. It costs disk, and restart reads the whole log, so startup would grow with the
    store. Not proposed; the question is open to the reviewer.

## A limit both forms share: K352

The export counts rows in 32 bits ([K352](../k/K352.md)). At D184's 5.02 rows a file over two groups, one group passes
2^32 rows at **about 1.7 x 10^9 files**, below the 2^32 target. Beyond that no image can be made: a new, rebuilt or
long-away member never catches up. Today a periodic export fails there and shows it; with the pick it shows only when a
member asks. K352 has to be fixed with or before this. The export's second descriptor per segment
([K353](../k/K353.md)) is unchanged.

## Order to build, red units first

1. The ask and the pin (changes 2 to 4), with the periodic export still there. Red: a lagging follower under a moving
   applied index is never sent an image right after a restart; a cut drops the log under an image in flight; a silent
   peer starts exports.
2. The cut without an export (change 1). Red: no file is written with every member current; a cut past
   `cursor_durable`. The no-log-bytes path (`HOST_SNAP_MIN`) cuts the same way.
3. A mounted cell: a member stopped past the window under load rejoins (K113's cell), one wiped member, one K548 rebuild.

Tests that name the image path and must be re-read: `test_raft.c`, `test_raft_store.c`, `test_snap_import_host.c`,
`test_snap_import_pump.c`, `test_wire.c`, `test_k22_snapshot_import.py`, `live/k475_silent_live.py`,
`live/rdma_snapshot_lag.py`, `measure/k22_stalled_follower.sh`, `measure/raft_snap_state.sh`.

Not measured: import and diff time, replay speed against import speed.
