# K548: resync merges through the damaged store's own reads; `efsd --rebuild-kv` replaces it

For [K548](../k/K548.md), bucket 1.0.2. Verdict: **defect shown** (FAIL) on the Mac, by the red unit
`tests/test_k548_resync.c` (build line in its header): a planted store whose point lookups hide 300 rows that
its scan shows is resynced from an image of those rows; 0 rows are written and 300 lookups still differ. The same
image installed into an empty store differs in 0. Source `6bff6dad0647`, read on the Mac; no host run. The
product-damaged store was measured before on three members: 242 of 242 hidden rows left
(`claude/k543-resync`, `k543-resync-20261224.md`, not merged). There a completed resync did remove the deleted rows
that had come back; what stays is the hidden rows, and everything when a block stays unreadable. The unit shows
the import's defect and exports with `efs_kv_group_export` (the server flushes and uses a view export); the design
below leaves the import alone, so the unit stays red under it.

## Built (Dec 24, after fable's go; branch claude/k548-resync-replace, not merged)

`efsd --rebuild-kv STORAGE` (`--meta-storage` as for a start; no `ROOT` arguments, only `mdraft` is read). The code is
`src/server/kv_rebuild.c`, not beside the marks in `raft_host.c`, so that its units run without the host; the mark key
moved to `kv_rebuild.h` for both. Order and cuts are the ones below, with two refusals more than the design had: a
store without `mdraft/kv` (move it back first) and any `kv.damaged` without the marker.

- **Running member (fable's condition 5):** the command takes `flock(LOCK_EX|LOCK_NB)` on `mdraft/owner.lock`, the
  lock `member_store_open` holds for a running `efsd`. A lock, not a pid file. `efsd` looks for the marker under it.
- **One unit per cut** (condition 1): `tests/test_k548_rebuild.py` stops the command after each of the five steps, twice,
  and compares the finished state with an uninterrupted run. Its live arm (a real `efsd` on a private one-member store)
  is the refusal beside a running server and the refused start on the marker.
- **Cut log, mark, older then current image** (condition 2): `test_resync_cut_log_empty_store` in `tests/test_raft.c`.
  The member starts at its cut over an empty store; the leader's older image is not installed and marks the leader
  wanting a new one; after the leader cuts again the image installs and both agree. The unit cuts where the host does on
  `efs_raft_snap_wanted`. It passes on devel: the core is unchanged.
- **The three items not read before** (condition 3), by source, `raft_host.c` and `cluster.c`:
  the pump reads no metadata row on a dirty follower (the applied cursor, absent gives 0, and a snapshot at an unchanged
  applied index returns without an export, `raft.c` `efs_raft_snapshot`); the query worker reads the commands policy,
  absent, and idles; the rejoin thread takes membership from the member store (`membership_copy`), not the engine.
- **Status line:** one `raft-snap` line after the first failed import names the command (once until an image installs). `resync_rc` in `raft-status` is
  not built (1.0.2's protocol number).
- **Linux, no mounts (fcstor011, fe96d08e5d, tree and stores under `/data1/06/k548b-185223`):** build ok, no warning
  in the touched files; `test_raft`, `test_snap_import_host`, `test_snap_import_pump` and `test_k548_rebuild.py` with
  its live arm rc 0; the three C entries under `sanitizer_check.sh asan` (`EFS_SAN_ONLY`) and the K548 test against
  that ASan library rc 0. Of the 225 `tests/test_*.py` that name `raft_host`, 223 rc 0. Not passed:
  `test_k389_held_slice` (link, `efs_raft_fault_*`; the same on 6bff6dad0647 on Dec 24, not in the Makefile) and
  `test_k22_leader_admission`, **NOTRUN**: it mounts, so it does not belong on this host; it stopped at its first
  daemon start (no `EFS_STORE_ROOT`) and mounted nothing. No tsan run.
  Reproduce: unpack the commit, `make -j16 FUSE_ROOTS=$HOME/efs/libfuse all tests/faults/efsd tests/test_raft
  tests/test_snap_import_host tests/test_snap_import_pump`, then run those with `EFS_STORE_ROOT` under `/data1/NN`.
- **Owed for the landing:** the mounted three-member cell with its red-before (plain `raft-resync`), rows equal on both
  groups by point lookup and by scan (condition 4). Not written.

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

1. create the file `mdraft/rebuild` and sync `mdraft`;
2. remove any `kv.new`, open a new engine there, write both groups' import marks (`\xff\xffimpt`), sync, close;
3. remove `applied.0` and `applied.2`;
4. rename `mdraft/kv` to `mdraft/kv.damaged` (the server never deletes it), rename `kv.new` to `kv`, sync `mdraft`;
5. remove `mdraft/rebuild`, sync `mdraft`.

The next ordinary start sees the marks ("store partly at an image"): it neither applies nor campaigns, asks each
leader for an image, and the **unchanged** import writes every row, the local image being empty. A fresh process
holds no halt state from the old engine, so K507's BUSY does not apply to it.

A crash part way: `efsd` refuses to start while `mdraft/rebuild` exists ("unfinished rebuild; run --rebuild-kv
again"). That file exists from before the first change until after the last one, so no cut leaves a start that is
allowed.

Kept, unlike today's way: the member's identity (`identity.bin`, `boot.bin`), its vote and log (`mdraft/log`) and
its data fragments. Both groups are rebuilt (one engine), so the other two members must be up for the images; the
command cannot check that and its text says so.

**Image functions: none edited.** `host_snap_chunk`, the import pass and the mark functions are used as they are, so
this does not collide with K507's change to them. Touched: `efsd.c` (the option), one function beside the marks in
`raft_host.c`, the start refusal. No `src/kv` change. K507's "use ..." log line should name the command.

**Startup with an empty engine, by source** (`raft_host.c`, read at `6bff6dad0647`, not run; fable's point 1):

- **The start needs no row.** `server_raft_host_start` takes `formed` from the member store (`identity.bin`), opens
  the engine, then reads: `host_membership_reconcile` (11177; NOT_FOUND is skipped), and per group `load_applied`
  (9595; NOT_FOUND and no file give 0) and `snap_import_mark_load`. `efs_kv_lsm_query_tracking` only turns on
  in-memory counters (`kv_lsm.c:1274`). **Not read:** the pump's first passes, the query worker and the rejoin
  copy on an empty engine; the gate cell is what shows them.
- **A log cut past index 0 does not attach with applied 0:** `efs_raft_new` sets applied and commit to the member's
  own snapshot index (raft.c:2624). Over an empty store **the import mark is the only thing that stops an apply
  from there**, so it must be durable before `kv.new` becomes `kv` (step 2). With it the group is `import_dirty`
  and asks for a resync: the host's apply returns BUSY (4351), reads are refused (6815), the core does not campaign
  (raft.c:1510, 1602) and rejects appends with match 0 (1726), which makes the leader send its image
  (raft.c:2193), for a cut and an uncut log alike.
- **The mark goes only with an install.** `snap_import_mark_clear` runs after the core recorded the image (5050).
  The other delete, after a failed mark write, is for a store that was not dirty (4860), never this one.
- **An image older than the member's own snapshot index** is not installed (raft.c:2353, 2455): the member stays
  dirty and applies nothing until the leader cuts a newer one. **Not shown** that it then does; a unit for this
  start state (a cut log, a mark, an older then a current image) goes with the code.
- **No other node-local row.** A key belongs to no group when its first two bytes are not a shard number
  (`efs_kv_key_in_group`, `kv_snap.h:23`). The server's direct writes are all in `raft_host.c`; such keys there are
  the applied cursor (`\xff\xffraft`, 4279) and the mark (`\xff\xffimpt`, 4665). The fault hooks (3347, 22133) and the
  close step (3433, written by apply, so the image carries it) use shard keys.

**Images come from the other two members and nothing protects an image in 1.0.2 (K469 open).** Both must be sound;
rebuilding from a damaged leader is **not covered**: it copies what that leader's scan shows. The command prints:

    rebuild: this member's metadata is taken from the other two members; both must be up and their stores sound.
    rebuild: the old engine is kept at <storage>/mdraft/kv.damaged and is never deleted by the server.
    rebuild: two engines are on this drive until you remove that directory by hand.

The release note says the same. `<storage>` is the path the command resolves (the metadata storage when set). If
`kv.damaged` already exists beside a `kv` and no `kv.new`, the command refuses and names it: it never overwrites
the old engine of an earlier rebuild. The drive needs room for both.

**The refusal and the re-run, one unit per cut** (fable's point 3; built, above).
The re-run does what the disk still needs:

| Cut | On disk beside `mdraft/rebuild` | `--rebuild-kv` again |
| --- | --- | --- |
| after step 1 | `kv` | from step 2 |
| after step 2 | `kv`, `kv.new` | from step 2 (`kv.new` remade) |
| after step 3 | `kv`, `kv.new`, no `applied.N` | from step 2 |
| between the renames | `kv.damaged`, `kv.new`, no `kv` | renames `kv.new` to `kv`, step 5 |
| before step 5 | `kv.damaged`, `kv` | step 5 only |

Every row: `efsd` refuses to start. Without `mdraft/rebuild`, a `kv.damaged` beside a `kv` is an earlier finished
rebuild, and the command refuses (above).

**Reclaim while the store is empty** (fable's point 5, by source): no verdict about a file or an object is given
while a group is dirty. `server_raft_host_inode_reaped`, `host_recovery_scan_local`, `server_raft_host_recovery_prove`,
`server_raft_host_pack_state`, the orphan proof and the degraded check all pass `host_read_index` first, and
`read_proof_read` refuses through `read_proof_host_gate` while `import_dirty` (read_proof.c:340, 355; K119). The
packer reads the engine directly (`server_raft_host_kv`); its pass starts only for a group this member leads
(`packer.c:2078`), and a dirty member does not campaign. `host_read_index` is being edited for K545; read here at
`6bff6dad0647`. Second guard for the deleter: an inode absent from an empty store has version 0, so `dead` stays 0.

**Gate (the mounted three-member cell) adds:** after the rebuild, the member's rows equal both other members', both
groups, row for row.

**Not chosen:** `raft-resync --rebuild` on the running daemon (does not reach a member K549 stops); writing every
incoming row into the old store (it deletes nothing the store wrongly shows, and by source the hiding segments
stay); merging overlapping segments after the import (`src/kv`, and no help for an unreadable block).

**2. Say why, once.** The host logs one line at the first failed export or import of a request, with group, rc and
"stop this member and run efsd --rebuild-kv"; `raft-status` shows `resync_rc=` beside `resync=` (a reply field: it rides on 1.0.2's one protocol number, not bumped here).

**3. Tested way to rebuild (the gate).** A three-member cell on private stores (NOTRUN, needs a host): the planted
copy, stop, rebuild, start, then every key by point lookup and by scan against a sound member (`resync.sh`
compares); again with the block unreadable; again with the command killed between each of its steps; a member halted
by K549 once that exists. Red-before: the same cell with plain `raft-resync`. Plain `raft-resync` stays as it is:
right for a sound store that is behind.

## Upgrade from 1.0 or 1.0.1

A fresh cluster (AGENTS.md). The store format does not change; the status reply does.

## The three-member cell (Dec 25): rebuild arm PASS; red-before NOT met

`tests/test_k548_three.py` on the 1.0.2 join `834f127326` plus the cell (run at `23d665fc51`, which changes only
`tests/`, `Makefile` and `tests/budgets.tsv`). fcstor009, shared, three loopback efsd (TCP, 256M quota, stores on
`/data1/06`), no mount; `--rebuild-kv` is `./efsd`, members run the fault build. 200 empty files per group.
Two runs of each arm with `EFS_FAULT_SNAP_BYTES=8192` (logs cut, snapshot index about 690 to 710 on all three) and
one with `EFS_FAULT_SNAP_BYTES=1073741824` (no log cut, snapshot index 0): all PASS. Raw lines:
`/data1/06/k548c-012142` on fcstor009: `log.run1`, `log.run2` (8 KiB), `log.nocut` (no cut), daemon logs in
`stores/k548-*/n*.log`; `log.first` is a NOTRUN at `0ee672618c` (the cell waited for a `halted:` line that a rows
halt does not print).
Both arms passed again (8 KiB window, `log`) at `df54fbd6e9`, which adds the assert that member 3 leads no group before
its image; the no-cut run's lines are then in `log.nocut`.

Reproduce: `make -j16 FUSE_ROOTS=$HOME/efs/libfuse all tests/faults/efsd`, then with `EFS_STORE_ROOT` and `TMPDIR`
in a run directory on the data volume, `python3 tests/test_k548_three.py` and `... test_k548_three.py resync`.

Damage: one inode row deleted from member 3's stopped store, so that applying an unlink meets "inconsistent rows".
The log line names `efsd --rebuild-kv STORAGE`; member 3 leads no group.

Two runs of each arm, both PASS. "Converged" means: images installed for both groups; key digests equal on the three
members for both groups; `raft-lookup` and `raft-getattr` of every name equal at members 1, 2 and 3 (each in turn
leading both groups); member 3 then led both and committed a create in each.

| Step | Result |
|---|---|
| Command beside the halted member, and beside a sound one | refused "owned by a running efsd", nothing written |
| Stopped after step 3 (old engine not yet moved) and after step 4 (between the renames) | start refused; the re-run completes |
| Second run before and after the start | refused, `kv.damaged` is left; engine untouched |
| Rebuild, start | converged |
| `kv.damaged` moved aside, second rebuild of the now sound store | converged: nothing but that directory stops a second rebuild |
| Member 2 down (member 1 leads) during the start | images installed from member 1; member 3 answered only NOT_PRIMARY for 30 s; converged after 2 returned |
| Member 2 down and it led both groups | images installed, a create committed within 30 s; converged after 2 returned |

The stop inside the rebuild is the shipped `kv_rebuild.c` compiled with its `REBUILD_CUT` hook, run on member 3's real
store; the refused start and the finishing run are the real binary. The command's warning says both other members must
be up; here one healthy member was enough in both one-down cases.

**Red-before: not met with this damage.** Plain `raft-resync` alone leaves member 3 unable to lead: group 2
installs an image, group 0 installs none in 30 s and rejects AppendEntries (165,514 and 278,611 rejects in two runs).
**Resync followed by a restart repairs it**, with and without a cut log: group 0 installs an image, digests are equal
and member 3 leads both groups. So the cell shows that the rebuild works, not that a dropped row needs it. Damage
that resync cannot repair (hidden rows, `tests/test_k548_resync.c`) is shown by unit only; a three-member cell for
it is not written.

Also seen: `raft-status` prints no `halted:` line for a rows halt, only for an unreadable block or an unsupported
entry. In the one-down starts member 3 never led a group before that group's image was installed (checked in every
start); it did grant a pre-vote before its images were in, with its log intact. Member 1 led both groups after the
window with the old leader down.

## The mounted three-member cell (Dec 25, landing condition 4): PASS, with its red-before

`tests/test_k548_mounted.py` on the join `834f127326` plus the cell, final run at `95fd463353` (changes `tests/`, `Makefile`
and `tests/budgets.tsv` only; binaries built at `98bdb8ef91`, same sources). fcstor005, shared, three loopback efsd
(TCP, 1G quota, stores on `/data1/06`), a mount through member 1, mounts under `/tmp/efs/mounts`. Members are the fault
build with `EFS_FAULT_MEMTABLE_BYTES=1048576` only; `--rebuild-kv` is `./efsd`.

Reproduce: `make -j16 FUSE_ROOTS=$HOME/efs/libfuse all tests/faults/efsd`, then with `EFS_STORE_ROOT`, `TMPDIR` in a
run directory on the data volume and `EFS_MOUNT_ROOT=/tmp/efs/mounts`: `python3 tests/test_k548_mounted.py`, `... down`,
`... resync`.

Damage (as K507 live): the data blocks of the running member 3's segments are overwritten, then files are removed until
it halts (`INCOMPATIBLE ... unreadable block`). A program on the mount, in its own process, creates, writes, fsyncs,
reads and closes 64 KiB files throughout and records every call.

**Red-before (`resync` arm).** Plain `raft-resync` of both groups: after 30 s member 3 is still halted and has installed
no image (`import failed group=0 ... rc=-7`); both are asserted. A restart then makes it **refuse to start**
(`committed membership record ... is unreadable or malformed; refusing to start`; a restart alone can do that too, so
the assert before it is the red). The rebuild from that state brings it back.

Final run of the three arms at `95fd463353` (binaries as above), all PASS:

| Arm | Calls recorded | Failed | Files acked | Read back through member 3 leading both groups |
|---|---|---|---|---|
| rebuild | 6,410 | none | 1,282 | equal |
| down (member 2 stopped while member 3 starts) | 9,410 | none | 1,882 | equal |
| resync, then rebuild | 14,875 | none | 2,975 | equal |

In every arm: the acked files and the 200 kept 4 KiB files read equal, the 1,150 empty files read empty, the 100
removed names give ENOENT, key digests are equal on both groups. The command was refused beside the running member, a
stop after step 3 and after step 4 left a start refused (the shipped `kv_rebuild.c` with its stop hook, not a killed
`efsd`), and a second run was refused. Each member holds the same number of fragment files at the end.

**One failed call in an earlier run** (`down` at `31c1c23eee`, binaries `98bdb8ef91`; 1 of 3 runs of that arm): `pread`
of 64 KiB at offset 0 of `w00894`, just written and fsynced, returned EIO after 0.48 s (`fetch published ... rc=-9`,
`decode error`, `reply-eio call=ll_read_body ms=478`). The data is one delta span, fragments 0, 1, 2 on members 3, 1, 2;
it was published without fragment 0 (member 3 stopped). During the read member 2 was stopping (store stopped clean
13.350, shutdown done 13.464) and member 3 was starting (process up 13.511, listening 13.531). The mount logs no
per-fragment answer for a span, so from source and timing: member 1 holds fragment 1; member 2 refused or closed the
connection; member 3 was not reachable or, once up, did not have fragment 0. Only member 2 could have given the second
fragment, and the test restarted it about 20 s later, past a `read()`'s 16 s bound (`LL_DATA_DEADLINE_MS`).

Why the call did not wait: `overlay_one_delta_ex` asks each holder once, probes a down-marked one again and then fails;
a refused connect is a verdict at once, and only a member that is connected and silent is waited for
([K449](../k/K449.md)). D64 (wait on progress) is a rule for writes and `close()`. `src/client/read.c`,
`src/client/node_cache.c` and `src/common/rpc.c` are the same at devel `8bf5a1cf3fb3` (not run there). The call table
files it under "member 3 stopped"; it falls where two members were out. My reading: it is within the documented limit of
two members out (`EIO` or timeouts); the ruling is the tech lead's. The arm counts failed calls and does not assert
none, so this does not turn it red.

`gc-health removed=200` on all three members in the longer arms is the packer: the 200 small files reach its 60 s age
(`packer: ... backlog=200`), are packed, and their standalone fragments are removed.

Raw lines: `/data1/06/k548m-014655` on fcstor005 (mounts were under `/tmp/efs/mounts/k548m-014655`): `log/<arm>.log`,
call records `tmp/efs-k548m-*/calls.jsonl`, daemon and mount logs `stores/k548m-*/`; earlier runs in `log.first`,
`log.short`, `log.three`, `log.four`. The loopback cell passed again there with its moved helper (`log.four/three.log`).

Found on the way:
- A halt for an unreadable block did not name `efsd --rebuild-kv`, nor did the "refusing to start" line (next
  section).
- That halt stopped one group (group 2); group 0 showed no halt line until a resync made it read.
- With the member stopped when its blocks are damaged, it can refuse to start at once (first try, `log.first`).
- Loopback only: the case with the leader member down, and the second rebuild of a sound store.

## Halt and start lines name the way back (Dec 25): PASS on fcstor012

The unreadable block is always in the KV store: `EFS_ERR_STORE` is raised by `kv_lsm.c` (a block that does not
validate, or a read error that lasts) and by a KV view export, never by the Raft log. So the rebuild is the way out of
that halt. These lines now name it (`src/server/raft_host.c`):

| Line | Advice | Shown by a run |
|---|---|---|
| `INCOMPATIBLE ... unreadable block` | stop the member, `efsd --rebuild-kv STORAGE` | line: unit; rebuild out of this halt: the mounted cell, with the old line |
| membership record unreadable; `refusing to start` | `efsd --rebuild-kv STORAGE`; for a newer encoding: run the cluster's build | line and rebuild: unit; the newer-encoding branch not run |
| `kv_lsm_open ... failed; refusing to start` (new words) | check the data drive and its free space first; the rebuild if the KV store is damaged | line, rebuild and the no-room start: unit |

The mounted proof of the new lines is NOTRUN: no run on the mount hosts during the 1.0.1 final run.

Left as they were, **for a ruling**: the two identity refusals (membership diverges; membership does not hold this node
with this token). A rebuilt KV store holds no membership record, so the start skips both checks, and I have not shown
what then stops a replaced or foreign store from taking part. Also `raft_disk_open ... failed`: the rebuild keeps the
log, so it is not the way out, and [operations](../../operations/operations.md#a-member-whose-store-is-lost) has no
repair for a lost store (keep the other members running).

Found by reading, not tested: `raft_log_replay` takes a record with a bad CRC as a torn tail wherever it lies, and cuts
the log there without a refusal.

Unit: `tests/test_k102_join_bad_block.py` (three loopback efsd, no mount) reads the halt line, damages every data block
and starts the member (membership refusal), rebuilds, then damages the table footers (open failure) and rebuilds again;
key digests equal at the three members after each. Red at `75d70a1200` (all three lines), PASS at `082963e4aa` (14 s; a first run of that build was NOTRUN after 128 s, its setup never placing the row where it can be damaged, before any line under test),
with the `row` control, `test_apply_unsupported.py` and `test_txn_apply_exact.py`
(those three at `5bdeb0bf3c`), and at `082963e4aa` `test_k548_rebuild_named.py`, `test_query_page_barriers.py`,
`test_shutdown_bounded.py` and `test_txn_stack_frames.py`; `test_k548_three.py` passed at `5bdeb0bf3c`. Run: build
`make FUSE_ROOTS=$HOME/efs/libfuse all tests/faults/efsd`, then `python3 tests/test_k102_join_bad_block.py` with
`EFS_STORE_ROOT` on the data volume. Raw output: `/data1/06/k548h-022205` on fcstor012.

### A start with no room (Dec 25, `6bb87ea176`, fcstor012): PASS

`tests/test_k102_join_bad_block.py full` (three loopback efsd, no mount, 4 s); the order of the advice is the tech lead's
ruling. No real drive was filled.

- No file can grow at all (file size limit 0): the start is refused at the data directory's O_DIRECT probe, before the KV
  engine, so the line is not printed; nothing under `mdraft` changed.
- No room in `mdraft/kv` only (`tests/k548_noroom.c`, `ENOSPC` by `LD_PRELOAD`): the write to `wal.1` and the creation
  of `wal.2` are refused and the line is printed. The failed start is not byte for byte neutral: it cuts `wal.1` to its
  used length (the reserved zero tail goes), removes the empty reserved `wal.2` and counts a boot in `boot.bin`. The next
  start with room serves the same store, key digests equal at the three members.

At the same head `test_k102_join_bad_block.py` (34 s) and `test_k548_rebuild_named.py` PASS. The bad-block run's setup
reports NOTRUN at times (no segment of member 3 holds the row outside a first block): 2 of the 4 runs on Dec 25 from
`082963e4aa` on.
