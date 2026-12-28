# A log cut ahead of the KV WAL's barrier loses applied rows at power loss (Dec 24 2026)

**Verdict: FAIL (red unit) on `053dd76e95bb`.** A second path with the same order, `raft.c:2365`, is **red on the repaired `src`** (`f35d3fc961aa`); it is repaired only on `claude/snap-cut-callback` (1.0.2, not landing, below). The smallest repair is prepared on `claude/snap-cut-sync`: **PASS there, not landing** without fable's go. The code path is in 1.0
(`host_maybe_snapshot`, `efs_raft_snapshot` at `v1.0.0-alpha`, the tech lead's check); the unit was not run there.
Found while writing the K354 form (branch `claude/k354-image-on-demand`). Rows: [K562](../k/K562.md), and [K563](../k/K563.md) for the second path.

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

## The smallest repair (`claude/snap-cut-sync`, code at `823356de37`)

`host_maybe_snapshot` calls `efs_kv_lsm_sync_now(h->kv)` (`raft_host.c:5241`) before `efs_raft_snapshot` (5250). When
the sync fails there is no cut, and one line, once (`host_group.cut_sync_failed`):
`raft-snap: kv wal sync failed, log not cut group=N rc=R`. The cut stays at applied, so the image index and the cut
stay equal and [K461](../k/K461.md) is not made worse. Line numbers below are at `823356de37`.

**(a) Nothing applies between the sync and the index `efs_raft_snapshot` reads.** Both calls are consecutive on the
pump thread (`host_pump`, the only caller of `host_maybe_snapshot`, 10672), under `h->mu` taken at 10551 and released at
10710. Between them there is only the failure test. `efs_kv_lsm_sync_now` takes the WAL's mutex alone, and
`host_snap_open` takes `snap_mu` and store locks; neither releases `h->mu`. Every path that applies holds it (g).

**(b) The freeze in `host_snap_open`: the sync before it suffices.** The sync makes every appended record durable,
rows up to applied among them. The freeze (`flush_nowait`, 4583) only switches files and moves the memtable; a
replaced WAL file is kept until its rows are in segments and `MANIFEST` is durable (`kv_compact.c:239-262`). When the
freeze is refused (`BUSY`) nothing moves at all. Both are arms of the unit.
`kv_wal_sync_now` also covers a file `kv_wal_switch` already replaced: `kv_wal.c:235-240` syncs `old_fd` and then the
current file; at most one replaced file can hold unsynced rows (`kv_wal_switch` refuses otherwise, 401); only
`kv_wal_drop_old` closes it without a sync, after the segments; a new file's name is directory-synced (382) and replay
syncs what it reads.

**(c) With the raft sync hold on, the SNAP record is durable later.** It can reach the disk only after `save_snap` has
written it (by the release, a batch end, the rotation, or the kernel's own writeback), and `save_snap` runs after
`efs_kv_lsm_sync_now` has returned. So the order holds whenever the record lands; the repair does not depend on it.

**(d) A failed sync** skips the cut and is said once. The WAL stays failed, so every later cycle skips too, and the
pump's release fails and logs `raft-host: kv wal fsync failed at pump release`. Arm: two cycles, `EFS_ERR_IO` both, no
SNAP record, one line. A second arm adds a refused freeze to the failing sync: it is the only arm where the sync's
return code is what stops the cut. Elsewhere the freeze also fails on the failed WAL (observed with the mutant below,
not traced to its line).

**After a failed cut (by source, not run).** The pump drops the error, `(void)host_maybe_snapshot(h, i)`
(`raft_host.c:10672`), and asks again on every later pass while the window is full. Each time the sync fails, so there is
no cut until the process restarts: the KV WAL's failure is sticky (`kv_wal.c:243`, `io_failed`), and every later append
is refused (263), so this member's apply stops too (`apply_committed` leaves `last_applied` where it is,
`raft.c:682-689`).
- **The Raft log grows, but to a bound.** At `applied + max_unapplied` entries (memory budget / 256, `raft.c:3114`) a
  follower answers busy and appends nothing (`raft.c:1933`), and a leader refuses proposals (3133, 3181).
- **What ends leadership:** a leader whose committed, unapplied backlog stays at three quarters of that bound for
  4 election ticks steps down, "low capacity" (`raft.c:1470`, 2708), and it then does not campaign (`capacity_hold`,
  1478). Below that backlog, on a quiet group, **nothing here ends its leadership**: it keeps sending heartbeats while
  it applies nothing. Losing a quorum or a higher term would, as for any leader.
- **What ends the member:** nothing found. The raft log is a separate file and its store is not fenced by a KV failure;
  no exit on a failed KV WAL was found in `src/server`. It logs the line above once and
  `raft-host: kv wal fsync failed at pump release` (10729) when a release fails. What a client sees there: not traced.
This is what a failed KV WAL does with or without the repair; the repair adds only that no cut is made.

**(e) The unit** (`tests/test_snap_cut_unsynced.c`, five arms and the control; its header names what each stand-in
replaces). **Modelled:** the
pump's order is called by hand; the flusher's barriers are held during the window; `attach_group`'s restore lines are
repeated; power loss is the durable-content copy; no real `efsd` start.

**(g) Who reaches `apply_committed()`**, with `h->mu`. Public entries of `raft.c` that reach it, by a call graph of the
file (by name; callbacks are not followed): `tick`, `propose`, `change`, `read_begin`, `recv`, `recv_batch`, `durable`,
`snap_imported`. Callers searched in all of `src/`; `src/sim/` is the simulator, not `efsd`.

| entry | caller in `raft_host.c` (or `read_proof.c`) | `h->mu` |
|---|---|---|
| `efs_raft_tick` | `host_pump` 10641 | 10551 to 10710 |
| `efs_raft_recv_batch` | 9447 `drain_inbox`, from `host_pump` 10603 | the same, but see below |
| `efs_raft_snap_imported` | 5186, `host_snap_import_pump`, from `host_pump` 10604 | the same |
| `efs_raft_durable` | `host_durable_synced`, from `host_pump` 10663 | the same |
| `efs_raft_durable` | `host_mark_durable_covered`, from the propose path 7322 | held from the propose path's lock below |
| `efs_raft_propose` | 7286 | taken 7152, retaken 7184 (a fault build also retakes at 7302) |
| `efs_raft_change` | 11046 (`host_cfg`), 17571 (voter reconcile) | 11038 and 17564 |
| `efs_raft_read_begin` | `read_proof_begin`: 34314; `host_read_start_requested`: 6851, 9352, 10569, 10614, 10684, 16842 | 34308; trylock 6849, 16811; held at 9352 (`host_receive_persist`); the pump's |
| `efs_raft_recv` | `src/sim/` only | |

One place leaves `h->mu` inside `drain_inbox`: `host_receive_persist` unlocks around the store call of a received batch.
It cannot fall between 5241 and 5250: it runs on the pump thread inside the receive, which is over before the pump
reaches `host_maybe_snapshot`, and `efs_raft_snapshot` itself answers `BUSY` while `recv_persisting` is set.

**(h) Rows are in the WAL before `last_applied` moves.** `apply_committed` calls `r->apply` (`raft.c:682`) and sets
`last_applied` only after it returns OK (689). `host_apply` ends its scope with `efs_kv_lsm_apply_end` (4503), which
goes through `lsm_batch` (`kv_lsm.c:2135`) to `kv_wal_append` (1366) before the memtable.

**(i) `EFS_KV_LSM_NOSYNC`:** `efs_kv_lsm_sync_now` syncs nothing in that mode. `efsd` opens its store with
`EFS_KV_LSM_SYNC` (`raft_host.c:16498`); the unit asserts that mode.

**Cost and callers.** Under the hold and `h->mu` the sync waits for a barrier in flight and returns if that covered it;
else one more round (up to two `fdatasync`s). Neither barrier takes `h->mu` and the WAL mutex is dropped during the
`fdatasync`, so no lock order is reversed. It is not the memtable flush wait that `bbcbcb5ad7` took off the pump.
`efs_raft_snapshot` has this one caller. The other `save_snap` is `snap_installed` (`raft.c:2235`):
- after a finished import (`raft.c:2448`), behind the import's own `efs_kv_lsm_sync_now` (K108): safe in this order;
- **the same order, not repaired: `raft.c:2365`**, the "already applied" image: see the second path below.

**Owed**
- **The sync's length on the pump, measured once under load on a physical member.**
- `raft.c:2365`: built on `claude/snap-cut-callback` (below); fable's ruling on it, and landing it in 1.0.2.

- **The new log line shown printing on a mounted run.** It prints only when the KV WAL's sync fails: one member with an
  `fdatasync` failure injected on its WAL at a cut.
- **A fresh-tree pooled run for the new test binary**, with the whole `make test`.

**1.0.2, not here:** a start whose KV cursor lies below `snap_idx` should refuse to serve and ask for an image, instead
of the silent raise. That needs the import to write its cursor, durably, before the snapshot record; today it writes
none, and the refusal alone would stop a healthy member restarted after an install. **Constraint for that check, a second healthy case:**
`apply_committed` calls `r->apply` only for non-config entries with `clen > 0` (`raft.c:682`), so a cut that lands on a
no-op or config entry leaves the cursor below `snap_idx` too (a cut asked for right after a join can).

## Checks

Rows without a sha in them ran at `823356de37`. `src/` is the same at `95e0476154` and `6151289981`.

| check | result |
|---|---|
| unit, five runs, fcstor009 | PASS 5/5 |
| unit with the fifth arm, five runs at `6151289981`, fcstor009 | PASS 5/5, 0.86 to 0.88 s each (budget row 5 s) |
| ASan and TSan of the unit at `6151289981` | PASS, PASS |
| the same with the sync and its failure branch removed, one run | FAIL: 100 of 100 gone in the pump's order, with the freeze refused, and with the sync failing |
| at `95e0476154` (a fifth arm: the sync fails and the freeze is refused), the mutant that calls `sync_now`, ignores its result and cuts, fcstor004, one run | FAIL: that arm cuts (returns 0, `snap=101`) and 100 of 100 are gone. The other arms keep their rows: with no freeze refusal the failed WAL also fails the freeze, so there only the missing log line shows |
| `tests/test_k22_snapshot_import.py`, fcstor004, TCP, three daemons and mounts, at `95e0476154` | PASS, 61 s: node 3 installed an image, 834 files byte-exact |
| the same on `053dd76e95bb`, control | PASS, 59 s. It does not tell the two apart: no power loss in it |
| the same test on the merge, `d21129394c29`, and on `053dd76e95bb`, fcstor003, `/data1/07/k485-k22b/` | PASS, 60 s; PASS, 60 s (834 files byte-exact each) |
| the 222 `tests/test_*.py` that read `raft_host.c` and start no daemon | 221 pass. `test_k389_held_slice.py`: **NOTRUN**, not a pass: it exits 2 because it needs the fault-build `libefs.a` (`make EFS_FAULTS=1 all`), which these trees did not build |
| ASan, the 26 entries of its list that read or include `raft_host.c` | PASS 26/26 |
| TSan, the 15 of its list | PASS 15/15 |

**The mutant** of the fifth-arm row replaces, in `host_maybe_snapshot`, everything from `int rc =
efs_kv_lsm_sync_now(h->kv);` up to `rc = efs_raft_snapshot(h->g[gi].r);` with
`(void)efs_kv_lsm_sync_now(h->kv); int rc;`.

**The k22 runs** (`/data1/07/k485-k22/` on fcstor004; one tree per commit from `git archive`; `efs-fuse` links the
private libfuse 3.18.3 in both). In each tree:

```bash
make -j16 all tests/faults/efsd
```

```bash
TMPDIR=<run>/tmp EFS_STORE_ROOT=<run>/store EFS_MOUNT_ROOT=/tmp/efs/mounts EFS_EVIDENCE_PORTS=23100-23999 EFS_EVIDENCE_REUSE=1 K22_KEEP=1 timeout 3600 python3 tests/test_k22_snapshot_import.py
```

Mounts were under `/tmp/efs/mounts/k485-k22/`; none and no process was left.

**The selection.** Units: every `tests/test_*.py` with `raft_host.c` or a `csrc.…('raft_host'` read in its text, unless
it starts a daemon or a mount. Of the 256 test files that say `raft_host`: these 222; 3 unit binaries of the entries
below; 6 daemon, mount or recipe tests (below); 5 that only declare a stand-in struct or read `read_proof`; 8 that only
name it; 12 other C tests that do not compile `raft_host.c` into their text. `tests/test_make_test_recipe.py` (it
starts nothing) was run by itself: PASS, 956 Python tests and 117 unit binaries in the recipe, budgets within both
totals; `make -n test` builds and runs the new binary.

The sanitizer command, on x86, from the tree with `TMPDIR` and `EFS_STORE_ROOT` on the data disk:

```bash
EFS_SAN_LOGDIR=$PWD/../san-tsan EFS_SAN_ONLY="<names below>" bash tests/sanitizer_check.sh tsan
```

ASan (26):

```text
k383_recovery_forward deferred_close_route readindex_pair raft_ack_window host_outbox append_cohort
applied_interval checkpoint_worker cursor_checkpoint host_inbox k211_turn session_combined_group report_resolve
put_ticket_batch storage_fence_members k165_report_wait k171_fixture_barrier k379_trunc_unhosted k_trunc_pick
k381_stage_hint_unhosted snap_import_host snap_cut_unsynced snap_import_pump raft append_transaction k190_cut
```

TSan (15):

```text
k383_recovery_forward deferred_close_route append_transaction k379_trunc_unhosted k_trunc_pick
k381_stage_hint_unhosted apply_ring k165_report_wait k171_fixture_barrier put_ticket_batch storage_fence_members
k211_turn snap_import_host snap_cut_unsynced snap_import_pump
```

Sanitizer counts 184/177 to 185/178. **NOTRUN:** `make test` as a whole, the member cells (frozen, stalled, killed),
test-all and the gate parts (the tech lead places them after the ruling); the time window.

## Every place that moves `snap_idx`

The order to keep: a SNAP record at index N may reach the disk only after the KV rows through N have. Lines at
`95e0476154` (`src/` as at `823356de37`).

| place | what it does to `snap_idx` | KV sync before it | rows applied under the hold, unsynced, at or below the index |
|---|---|---|---|
| regular cut, `efs_raft_snapshot` (`raft.c:3407`, one caller `raft_host.c:5250`; a cut asked for by `send_snap` comes the same way) | advances to `last_applied` | `raft_host.c:5241` (the repair); **none in 1.0** | 1.0: yes (red unit). Repair: no |
| installed image, chunk path (`raft.c:2437`): `host_snap_chunk` answers OK only from a finished import | advances to the image | the import's `sync_now` on its last step (4877, K108) | no |
| installed image, finished on the pump (`raft.c:2462`, `raft_host.c:5186`) | advances to the image | the same, 4877 | no |
| `on_snap_req` "already applied", `snap_idx < incl <= last_applied` (`raft.c:2365`, from `drain_inbox` under the pump's hold) | advances to `incl` | **none** | **yes: red** (below) |
| `on_snap_req`, image at or below `snap_idx`, or below the applied index and `snap_idx` | none; answers success | | |
| restart: `efs_raft_new` reads it (`raft.c:2601`), and `efs_raft_restore_applied` raises `last_applied` to at least it (3351) | no advance: what an earlier cut or install wrote | | the loss shows here, silently |
| raft log replay and rotation (`raft_log.c:436`, 916) | the SNAP record as written | | |
| resync (K127): the request sets a flag; its image goes through the two install rows; `host_applied_rewind` lowers the KV cursor and syncs (10334) | advances only through an install; `save_snap` refuses to go back (`raft_disk.c`) | as the install rows | no |
| membership and retire (read path by path, below) | none | | no |

**The membership and retire paths, read** (question: can one create, copy or reset a log or a store so that
`snap_idx` is ahead of the store's cursor?):
- `host_cfg` (`raft_host.c:11004-11054`): **no**; it saves the desired set, attaches a replica only for a group that has
  none (11031) and appends a configuration entry (`efs_raft_change`, 11046).
- Voter reconcile (`host_voter_reconcile`, 17560): **no**; it only calls `efs_raft_change` (17571).
- Retired replica (`host_retire_check`, 11069-11087): **no**; it sets a flag, stops campaigning and steps down, and
  deletes no row and no file.
- Attach of a hosted group (`attach_replica` 10871-10944, `attach_group` 10946-10980, from start 16518-16520, a learned
  membership 11166 and `host_cfg`): **no**; it opens the group's existing log (10877), `efs_raft_new` reads its
  `snap_idx`, and `load_applied` (9607) reads the cursor; it writes neither.
- Deleting or resetting a group's raft files: **no code does**; the raft store renames a rewrite of the same state over
  `raft.log` (`raft_log.c:895-1016`, the SNAP record as held) and removes its own temporaries (`raft_disk.c:93`,
  `raft_log.c:1059`); `efsd` only makes missing directories (`efsd.c:1670-1675`), and start removes only image parts
  (`host_snap_drop_parts`, 13261). A founding or join cut short is retried only over a meta root with no log and no store
  (`efsd.c:1249-1270`).
- **Outside the code:** if `kv/` were removed by hand and `log/` kept, start would make an empty store under an old
  `snap_idx`.

A crash between an install and `host_applied_rewind` leaves the cursor above a rolled-back KV, but also the import
mark: `snap_import_settle` removes the mark only after the rewind returned OK, so the restart is dirty and asks for an
image (by source).

**Why the list is complete** (greps over `src` and `include`, `*.c` and `*.h`; the simulator's and `raft_mem.c`'s are
not `efsd`'s disk store: `src/server` names nothing of `raft_mem.c`):
- every assignment to `snap_idx`, `=`, `+=`, `++` or its address taken: `raft.c:2263` (`snap_installed`), 2601 (load),
  3412 (cut); `raft_disk.c:279` (`raft_group_snap`); `raft_log.c:876` (a rotation's copy);
- `save_snap`: called at `raft.c:2235` (`snap_installed`) and 3407; `raft_group_snap`: from `disk_save_snap` and the
  replay;
- `snap_installed`: called at 2365, 2437, 2462; `efs_raft_snapshot`: once outside `src/sim/`.
Text search only: a write through another name of the struct field would not show; none was found by reading these.

## The second path (`raft.c:2365`): red before the callback form

This section describes the tree without that form.

`tests/test_snap_offered_unsynced.c` (branch `claude/snap-cut-offered`, built by `make tests/test_snap_offered_unsynced`,
**not** in `make test`: red on purpose). A follower of three voters; one `drain_inbox` takes the leader's
AppendEntries (100 rows, committed) and then an InstallSnapshot at `incl` = 100, under the pump's KV WAL hold; then
power is lost. Real: `drain_inbox`, the wire decode, the receive batch, `on_snap_req`, `snap_installed`. The test tells the path was taken by the member's answer to the offer. Stand-ins are
named in its header (`host_receive_persist` among them). fcstor009 at `f35d3fc961aa`, three runs, each the same:

| arm | SNAP record | rows gone after the loss |
|---|---|---|
| no image offered (control) | none | 0 of 100 |
| image offered after the release (control) | 100 | 0 of 100 |
| image offered under the hold | 100 | **100 of 100**, KV cursor 0, member says applied 100 |

### When a leader offers such an image (by source)

Two things must meet. **The offer:** any `SNAP_REQ`, whatever its offset, at `snap_idx < incl <= last_applied` with
no resync pending takes this path. A leader sends one when it holds the peer in `snap_pending` or believes `next_index`
is below its log floor, so its knowledge of the peer is **behind** the peer. **The loss:** rows at or below `incl` must
still be unsynced. The pump takes the hold before `drain_inbox` (`raft_host.c:10601`) and releases once per cycle
(10726), or hands the release to the KV worker; so those rows were applied in the offer's own cycle, or in one whose
barrier is still running. An offer later than that loses nothing (the control arm).

- **AppendEntries delayed past the image.** They move the member past a queued image; the host drops the queued import
  (`raft_host.c:13432`, state back to idle), and the leader, still `snap_pending`, retries the chunk. The top of
  `on_snap_req` sends that retry here.
- **Replies lost or late** while the leader cuts: its `next_index` for a peer that did apply falls below its floor.
- **A stale AppendEntries below the follower's own `snap_idx`** is answered with hint = that `snap_idx`
  (`raft.c:1831`), which can lie below `incl`. The other rejections hint at or above what the member applied
  (`last_i`, or a walk that stops at the commit). `become_leader` clears `snap_pending`.
- A repeat of the image the member **installed** does not: then `incl <= snap_idx`, answered without a cut.
- The comment at `on_ae_rep` says a commit probe with a compacted prefix can rebase the leader to a snapshot; not
  traced.

**How often:** no number. In the two k22 runs above, with a stalled and resumed member, the daemons' logs hold 121 and
80 `on_snap_req` lines and **none** at `snap_idx < incl <= my_applied`.

### A form on paper, 1.0.2

**The member cuts nothing there**: at `incl <= last_applied` with no resync it answers success with
`match_index = incl` and returns, keeping its log `(snap_idx, applied]`; its own cadence cuts later. One condition
changes, no sync is added.

- **The leader** does the same as today: that reply is what an install sends (`vote_granted`, `match_index = incl`), so
  `snap_pending` is released, `match_index` rises, `next_index = incl + 1`.
- **What relies on `snap_idx = incl` afterwards:** one assertion, `test_resync_between_snapshot_and_applied`
  (`tests/test_raft.c:3188`, K127): "clean member: image 6 not imported ... `efs_raft_snap_index(r) == 6`". Its other
  halves (no import, applied does not move back) hold. No K127 or K113 repair path goes through it (excluded by
  `repair`, or installs). The D39 model already answers "no-import" without truncating (`tests/d39_model.py:805`);
  `src/sim/` has no such offer.
- **Run with the form** (a throwaway edit of the one call, fcstor009, not committed): `tests/test_raft.c` fails that
  line and no other, `tests/test_raft_store.c` passes, and the unit above is **PASS**, 0 of 100 gone.
- **Not looked at:** whether a member that keeps the longer log can hit its log bound sooner under repeated offers.

**The other form, a sync from the core before every `save_snap` at an index it applied itself:** one `cfg` hook,
called by `efs_raft_snapshot` (replacing the host's line) and by this path; `raft.c` and the host change, the simulator
and tests leave it unset. Cost: one `efs_kv_lsm_sync_now` on the pump under `h->mu` per such offer, the same as a cut;
offers were not seen in the runs above. It keeps K127's assertion. One place states the rule, and a third caller would
have to remember it either way.

## The callback form, built (1.0.2, `claude/snap-cut-callback`, not landing)

`cfg.snap_barrier`: the core calls it before every `save_snap` at an index the member applied itself, in
`efs_raft_snapshot` and on the already-applied image path. The host's `host_snap_barrier` is the sync and the log-once
line, moved out of `host_maybe_snapshot`; no direct sync call is left there. A failed barrier: no record, and for an
offered image no reply at all (the leader retries). Installed images keep the import's own sync. It sits before
`snap_open` in the cut, where the direct call was. The K127 assertion (`tests/test_raft.c:3188`) is kept.

The offered-image unit is now in `make test` and both sanitizer lists (counts 186/179), with a fourth arm: offered twice
with the KV sync failing: no success answer, no record, one line, 0 rows gone.

fcstor009 at `e0cd60f61c05`, `/data1/07/k485-callback/`:

| check | result |
|---|---|
| both cut units, `test_raft`, `test_raft_store`, three runs | PASS 12/12 |
| mutant: the cut does not call the barrier | cut unit FAIL (100 rows gone in each of four arms); offered unit PASS |
| mutant: the cut ignores its result | cut unit FAIL (100 gone, sync failing with the freeze refused); offered unit PASS |
| mutant: the offered path does not call it | offered unit FAIL (100 gone under the hold and with the sync failing); cut unit PASS |
| mutant: the offered path ignores its result | offered unit FAIL (100 gone with the sync failing); cut unit PASS |
| 224 `tests/test_*.py` that read `raft_host.c` or `raft.c` and start no daemon | 223 pass; `test_k389_held_slice.py` NOTRUN (needs the fault build) |
| ASan 28 entries, TSan 17 (those reading either file, `raft`, `raft_store` and both cut units) | PASS 28/28, 17/17 |

The form built is not the one on paper above (a success answer with `match_index` and no record): the path still cuts,
after the barrier. **Ruling on 2365's form and the sha: fable's.** What the leader does when a failed barrier sends it no
reply: not traced.

The two cut units set the callback themselves and the core takes none as no barrier, so
`tests/test_k367_retract.py` now asserts the host's wiring: red with the line removed.

**NOTRUN:** `make test` as a whole, any daemon or mounted test of this form, the fault-build units, the simulator.

## After the callback form: the failed barrier, a failed WAL, the start side

### What the leader does with the silence (by source, `claude/snap-cut-callback` `8a4acbcd84`; not run)

A failed barrier on the offered image sends no reply, and the step's error is dropped (`raft_host.c`, `(void)efs_raft_recv_batch`).
- **It resends, at heartbeat spacing, for good.** `send_snap` leaves the peer `snap_pending` and marked in flight; only a
  SNAP reply clears it. No give-up, no growing pause. Offset stays 0, so each round reads and ships chunk 0 (at most
  4 MiB; a smaller image whole). No new export: the handle is cached.
- **The member gets the image in place of entries**, so it appends and applies nothing new. `on_snap_req` resets its
  election timer before the barrier: it never campaigns.
- **Quorum: the core alone would not hear it; the server may.** No image reply means no `heard_stamp`. But the K367
  probe (`efs_raft_beat`, sent beside SNAP traffic, which does not count as a probe, `raft_host.c:1845`) is answered, and
  that reply does count, when the leader's `match_index` for the peer is 0 or still has a term. With a compacted
  match no probe is built, and the peer is absent from check-quorum. It proves no new match either way: no commit, no
  read.
- **A whole image every round** is possible once the leader cuts above the member's frozen applied index: that goes to
  the import, whose mark is a KV write, fails on the failed WAL, is reported "cleared", and the leader starts again.

### A member whose KV WAL has failed (`claude/wal-failed-halt`, from the join `b626d8c634`; not landing)

On the join, K545 halts service only after an **apply** fails (`apply_committed`), so with nothing proposed nothing
ends it, whatever the number of voters (by source). The branch halts it as for an unreadable store: the pump asks the
WAL once per cycle (`efs_kv_lsm_sync_covered`, lock only) and marks each group: no leading, no campaign, no apply, no
image; line `this member's KV WAL failed; apply halted, group not served`. Only a restart ends it.

`tests/test_wal_failed_halt.c`: the real `server_raft_host_start`, one voter, the KV's fdatasync failing once, nothing
proposed. fcstor009, `/data1/07/k485-walhalt/`, head `f7c02e37a6`:

| check | result |
|---|---|
| `raft_host.c` of `b626d8c634` | FAIL 3/3: both groups lead and serve; `efs_raft_apply_failed` 0 0, `host_store_failed` 0 (K545 not engaged) |
| with the halt | PASS 3/3: halted 2 of 2 |
| `test_k507_damaged_apply`, `test_raft` | rc 0 |
| 231 `tests/test_*.py` that read `raft_host.c` and start no daemon | 230 pass; `test_k507_import_halt.py` failed to compile (its stub lacked `EFS_ERR_IO`; added, then PASS on the Mac only) |
| ASan and TSan, entries `wal_failed_halt` and `raft_store` | PASS 2/2 each |

**Not covered:** the LSM's own failed flag (`kv_compact.c`, a failed flush or compaction) is not asked. **NOTRUN:**
`make test`; `test_make_test_recipe.py` asserts at `b626d8c634` itself on `tests/pattern_init_gate.py` (K416), so the new
unit's recipe and budget row are unchecked; a member of three; a daemon; the other sanitizer entries.

### The start side: design, no code

1. Invariant: when a SNAP record at N is durable, the store's durable cursor is at least N.
2. Regular cut and offered image: `host_snap_barrier` puts the cursor at `efs_raft_applied` (never lower), then syncs.
3. So a no-op or config entry at the cut, which writes no cursor, is covered at the one place that cuts.
4. Installed image: the import puts the cursor at incl in its last batch, synced before `snap_installed` saves the record.
5. A K127 resync installs at or above `snap_idx`: rule 4 applies; `host_applied_rewind` still lowers the checkpoints.
6. Start (`attach_replica`): compare what `load_applied` returns (the higher of KV cursor and `applied.N`) with `snap_idx`.
7. Below: say group, cursor and `snap_idx`; set the existing import-dirty state and request a resync: no serve until it.
8. An unreadable or malformed cursor fails the attach, as now. The silent raise in `efs_raft_restore_applied` becomes a refusal.
9. If every voter is below, none has an image to give: the group stays down and says why. That is intended.
10. No old stores: a fresh format. Red first: a cut at a no-op, restart, must serve; a lost row under a record, restart, must not.

## The other find on the K354 page

The restart-time `send_snap` path that does not converge is [K461](../k/K461.md) (open).

Owed with the repair: the unit in the test lists, its budget row and sanitizer entries.

## Gate part 5, the one part that cuts at the production window

node9901, one run each, all members on the one host, metadata group 0 only; `elapsed_us` of `raft-snap: advance`, members 1 / 2 / 3:

| | base `d051859e2379` (run 185640) | repair `a91858deaf7f` (run 202645) |
|---|---|---|
| cut 1, in `d4-progress` | 35,567 / 39,885 / 34,731 | 35,852 / 36,122 / 34,623 |
| cut 2, in `d3-efs-load` | 216,061 / 163,705 / 297,742 | 209,075 / 223,541 / 194,658 |
| `kv wal sync failed` | 0 | 0 |
| elections at or after a cut | none | none |
| `d3-efs-load`, longest I/O / query call | 0.6 s / 0.303 s | 1.024 s / 1.047 s |

The last row moved the wrong way and is not explained: one run each, not timed, so not tied to a cut nor cleared of it; the deadlines are
10 s and 8 s. Not covered: members on separate hosts, group 1, a client call log with times across a cut.

## Joined with the halt; three voters; the start side built

Branch `claude/102-halt-callback` (base `b626d8c634`, the server join): `claude/wal-failed-halt` plus the callback form. Code under test `a923599f78` (second-loss cells: test `018fe5208b`, same source). fcstor009, mount-free, stores and temporaries under `/data1/07/k485-join`. Nothing merged or pushed.

**Three voters, one member's KV WAL fails** (`tests/test_wal_failed_three.c`, in `make test` and both sanitizer lists; 3 s alone, row ceiling 5 s).

- Inside the log window the halted member is sent AppendEntries only: 600 in 200 heartbeats at one proposal a heartbeat (1,200 entry bytes), 200 (0 bytes) when quiet, no InstallSnapshot. It acknowledges and applies nothing. The other two go on. After a restart with a sound WAL it catches up from the log. The same with the failed member as leader.
- Quorum: two of three still commit, and the halted member still counts for commit, so losing a second member (follower or leader) does not stop writes while it takes entries, leaving one member that applies them; once it is at its unapplied-log bound, the second loss stops the group (unit, four cells; the bound is set small there).
- Way back: a restart once the WAL is sound catches it up from the log (shown here); a store that is not sound needs K548's rebuild, which is not built (today: bring the member in with an empty store directory).
- Below the floor (cell `image`, outside `make test`, red by design): 163 InstallSnapshot in 200 heartbeats, each answered "still importing" (3.0 MB in this run, up to 4 MiB a chunk). With the `raft.c` change of `claude/k515-resend-pause` applied as a throwaway: 10 in 200 heartbeats, one image after the restart. No second pause built: the join wants K515.
- By source, not in the unit: an offered image at or below the applied index of a halted member (a leader with a stale view) fails the barrier, so that member stays silent to it.

**The LSM's own `io_failed`** does not lead to this halt: the barrier reads only the WAL's flag, and `kv_compact.c` never sets that one. By source, after a failed flush or compaction a writing apply gets `EFS_ERR_IO` (on the join the leader steps down, "apply-failed"), reads go on being served, and with nothing proposed nothing happens.

**Start side.** The barrier and the import write the KV cursor, so each `SNAP` record has a cursor at or above it. At attach, a cursor below `snap_idx` sets the import-dirty state, logs `store cursor N is behind the log's snapshot point M` and asks for an image. It compares the KV cursor, not `applied.N`, which is written without the rows.

- Red (`raft_host.c` of `34de29c92e`): a cut on a no-op entry leaves cursor 0 under record 1; an installed image leaves cursor 0 under record 21; a store that lost a row under record 21 is served and the row never returns.
- Green: the first two restart served; the third is refused and an image brings the row back, with and without traffic.
- Removing any one of the barrier write, the import write or the start check turns the unit red.
- One promise changed: a forward install now raises an older cursor to the image (`test_snap_import_pump`, `INCL - 3` case); it used to leave it. Removing the lowering in `host_applied_rewind` still turns that unit red.

Not built from the ten lines: line 8 (the silent raise in `efs_raft_restore_applied` is unchanged) and a cell for line 9 (every voter below). The check runs only when there is no import mark, which already refuses.

**Checks.** 233 Python source-slicing units, 0 failed; the C units of `raft_host.c`, `test_raft`, `test_raft_store` pass; ASan and TSan on six entries pass. `tests/test_make_test_recipe.py` fails on the base's `tests/pattern_init_gate.py` (K416); with that one name excluded it passes (gate budget 1,431 s of 1,750 s). NOTRUN: daemon restart cells, `make test` and the new log line on a real mount (all need a mount host, after the gate).

Reproduce:

```sh
make -j16 tests/test_wal_failed_three tests/test_snap_import_pump && ./tests/test_wal_failed_three && ./tests/test_snap_import_pump
./tests/test_wal_failed_three image   # red without K515
```
