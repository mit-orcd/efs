# A log cut ahead of the KV WAL's barrier loses applied rows at power loss (Dec 24 2026)

**Verdict: FAIL (red unit) on `053dd76e95bb`.** The smallest repair is prepared on `claude/snap-cut-sync`: **PASS there, not landing** without fable's go. The code path is in 1.0
(`host_maybe_snapshot`, `efs_raft_snapshot` at `v1.0.0-alpha`, the tech lead's check); the unit was not run there.
Found while writing the K354 form (branch `claude/k354-image-on-demand`). No K row yet.

**In POSIX terms:** after a power loss a member comes back without metadata it had applied (a created file is
`ENOENT` there, a written size is old) and nothing reports it. A leader elected from such a member answers from it.

## The rule, and where it was broken

`include/efs/raft_disk.h`: "never call efs_raft_snapshot() until the applied KV is durable through last_applied
(efs_kv_lsm_flush())". `bbcbcb5ad7` (Sep 28, a refused flush kept off the Raft pump) changed that call in
`host_snap_open` to `efs_kv_lsm_flush_nowait`. That commit is an ancestor of `v1.0.0-alpha`.

The import side had the same hole and was repaired with `efs_kv_lsm_sync_now`
([K108's page](../2026-11/k108-snapshot-import-memory-20261110.md), point 2; `test_snap_import_host` case 2).

## By source (`053dd76e95bb`)

1. The pump takes the KV WAL hold (`src/server/raft_host.c:10589`), applies, calls `host_maybe_snapshot` (10660) and
   only then gives the barrier (10710 `host_kv_dispatch`, or 10714). Between 10589 and 10662 the pump calls no
   `sync_now`, `sync_prefix`, `lsm_flush` or release (an image import's own `sync_now` aside).
2. The cut is at `last_applied`: `efs_raft_snapshot` (`src/raft/raft.c`, `save_snap` at 3407) takes the `BUSY` of
   `host_snap_open` as "export queued" (3389).
3. **The SNAP record is durable when `save_snap` returns:** `disk_save_snap` (`src/raft/raft_disk.c:512`) appends through
   `raft_log_append`, which ends in `log_sync_locked` (`src/raft/raft_log.c:318`) unless some thread holds the raft sync;
   then the next release or rotation syncs it.
4. **Nothing on the way syncs the old WAL:** `kv_freeze_locked` (`src/kv/kv_compact.c:1049`) and `kv_wal_switch`
   (`src/kv/kv_wal.c:394`) have no fsync; the switch writes a header and keeps the old descriptor. So the hole is there
   when the freeze succeeds as well as when it returns `BUSY`.
5. At start the core sets applied to `snap_idx` itself (`raft.c:2624`); `load_applied` (10919) can only raise it
   (`efs_raft_restore_applied`, 10922). A KV cursor below `snap_idx`, or absent, is not noticed. The entries are still
   in the log (the retained window) and are never applied.

## The unit

`tests/test_snap_cut_unsynced.c` (commit `d0d64fd1fd`, branch `claude/snap-cut-unsynced`): the real `raft_host.c`
functions, real `raft_disk` and LSM store, one voter, 100 rows applied under the hold, then the cut. The power loss is a
copy of the directory in which each file has only what its last `fsync`/`fdatasync` covered; names are taken as
durable, and the flusher's barriers are held (a flush that has not finished). Not in the test lists while red.

```bash
make tests/test_snap_cut_unsynced && ./tests/test_snap_cut_unsynced
```

fcstor009 (x86_64, RHEL 9.8, xfs under `/data1/07`, no daemon, no mount), one run:

| scenario | KV cursor after the loss | log `snap_idx` | member says applied | rows missing |
|---|---|---|---|---|
| loss, no cut | 0 | 0 | 102 | 0 of 100 (replayed) |
| loss, cut after the barrier | 101 | 101 | 102 | 0 of 100 |
| loss, cut in the pump's order | 0 | 101 | 102 | **100 of 100** |

The build and run logs are in `/data1/07/k485-snapcut/` (commit `d0d64fd1fd`, three scenarios).

## The window

**In time: not measured.** It needs a mounted run on a host with the pump's timings on: the time from the `save_snap`
return to the end of that cycle's KV barrier (`BH_KV_RELEASE_US` has the barrier's part; no committed page gives it).
By source it runs from the SNAP record's `fdatasync` to the first of: that barrier (the rest of the cycle and one WAL
`fdatasync`, behind the worker's previous one) or the flush of the just-frozen memtable.

How often: once per 512 MiB of a group's commands, about 4.9 million creates at [K354](../k/K354.md)'s 109 command
bytes a create (derived). What is lost is what was applied since the last finished KV barrier, not the whole 512 MiB.
Members cross the threshold at the same log position, so their windows are close together and one power cut over the
cluster is not three independent chances.

Not run: `attach_group` itself (its lines are repeated in the unit) and a real `efsd` start. The unit ran once, on one
host. The POSIX sentence above is derived; the unit asserts on store rows.

## The silent raise is a defect by itself

`efs_raft_restore_applied` (`src/raft/raft.c:3351`) sets `idx = r->snap_idx` when the caller's applied index is below it
(3367) and says nothing; with no cursor at all the core already starts at `snap_idx`. So a store behind its log, from
this hole or any other, serves. The other direction is refused (`raft_host.c:10924`, `EFS_ERR_PROTO`, after 3365 clamps
to the log's end). The K354, K469 and K507 rows do not mention the restore path or a restart.

## The smallest repair (`claude/snap-cut-sync`)

`host_maybe_snapshot` calls `efs_kv_lsm_sync_now(h->kv)` directly before `efs_raft_snapshot`, and does not cut when it
fails. Nothing else in `src`. The image index and the cut stay equal, so [K461](../k/K461.md) is not made worse.

- **A replaced WAL is covered.** `kv_wal_fsync_to_locked` syncs `old_fd` and then the current file
  (`src/kv/kv_wal.c:235-240`). Only one replaced file can hold unsynced rows: `kv_wal_switch` refuses while `old_fd` is
  unsynced (401). `kv_wal_drop_old` closes it without a sync only after segments and `MANIFEST` are durable
  (`kv_compact.c:239-262`). A new file's name is directory-synced before use (382); replay syncs what it reads.
- **A failed sync** latches the WAL, so the same cycle's pump release fails and logs
  `raft-host: kv wal fsync failed at pump release`. No line of its own: it would print on every cycle.
- **Under the pump's hold and `h->mu`** it takes only the WAL's mutex. It waits for a barrier in flight (the worker's or
  the flusher's) and then does its own `fdatasync`. Neither barrier takes `h->mu`, and the WAL mutex is dropped during
  the `fdatasync`; no lock order is reversed. At most two `fdatasync` waits, once per cut; **not timed**.
- **Other callers:** `efs_raft_snapshot` has this one caller. The other `save_snap` (`src/raft/raft.c:2235`, a received
  image) is reached after the import's own `efs_kv_lsm_sync_now` (K108). It still writes no local cursor.
- **Not in this repair:** the silent raise at restore, and the refusal of a cursor below `snap_idx`.

fcstor009, mount-free, `/data1/07/k485-snapsync/`. The unit now has four scenarios (the fourth: the KV WAL's
`fdatasync` fails at the cut; no SNAP record, rows replayed, the release reports `EFS_ERR_IO`).

| check | commit | result |
|---|---|---|
| unit, five runs | `5ba54b4037`, again `1b3c80c975` | PASS 5/5 both; 0 rows missing in all four |
| same with the sync line removed, one run | `5ba54b4037` | FAIL: 100 of 100 missing in the pump's order |
| ASan: this unit, `snap_import_host`, `snap_import_pump` | `1b3c80c975` | PASS 3/3 |
| TSan, x86: the same three | `5ba54b4037`, then `1b3c80c975` | one report in the test's own flag; then PASS 3/3 |
| `tests/test_sanitizer_run.py`, `make docs-check` | `5ba54b4037` | PASS |

Sanitizer counts 184/177 to 185/178. `make test` as a whole and a mounted run: not run.

## The other find on the K354 page

The restart-time `send_snap` path that does not converge is [K461](../k/K461.md) (open).

Owed with the repair: the unit in the test lists, its budget row and sanitizer entries.
