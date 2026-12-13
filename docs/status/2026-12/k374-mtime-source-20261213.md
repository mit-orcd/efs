# K374: where `st_mtime` and `st_ctime` come from (Dec 13, source only)

[K374](../k/K374.md), blocks alpha. Source of devel `a41921c46`. Nothing was run; NOTRUN for every case below. The
measurement it explains is the [visibility page](partial-chunk-visibility-20261213.md).

fable chose option B (K374, wave 601): see [Scope](#scope-option-b). The options and option A below are the earlier analysis.

## Answer in one paragraph

A mount stamps `st_mtime` from its own clock at `write()` and shows that stamp while the data is unpublished. The
publication carries the stamp, but the member never reads it: it stamps its own clock when it packs the publication.
Once published, the mount drops its stamp and shows the member's. So `fstat()` moves from "time of `write()`" to "time
of publication", whatever caused it: another mount's look, `fsync()` or `close()`. `st_ctime` is wrong earlier: the
writer's `fstat()` does not move it at all until publication.

## 1. A's `fstat()` before publication: a client stamp

- `write()` on cached bytes: `dcache_note_size` (`src/client/write.c:8491`) grows the local size, which stamps the
  local `mtime` with `CLOCK_REALTIME` (`src/meta/metadata.c:3214-3220`), or, at the same size, sets it at
  `write.c:8517`. The path that stores data first does the same (`write.c:13507-13514`); `O_APPEND` at `write.c:11656`.
- The kernel keeps no time of its own: writeback cache is off (`src/client/efs_fuse/plock_init.c:882-885`).
- `fstat()` on a file whose rights this mount holds goes to `efs_client_stat_open` (FUSE `getattr`,
  `src/client/efs_fuse/getattr.c:291`; the member's reply is served bare only when it proved no mount holds rights,
  `getattr.c:281`). That asks the member (`src/client/ops.c:1422`, getattr at 1431) and, while the file has unpublished data
  (`write.c:1686`), lays the local size and `mtime` over the reply (`overlay_local_size`, `ops.c:1370-1404`; the times
  at 1401-1402). `st_ctim` is filled from that row's `ctime` (`efs_fuse/support.c:1007-1021`). **`ctime` is not overlaid and `write()` does not set
  it locally** (`set_size_common` sets `mtime` only).

## 2. What the publication carries

Each inode size record has `size`, `mtime`, `mtime_nsec`, `flags` (`EFS_INO_REC_F_TIMES`) and `atime`
(`include/efs/protocol.h:1975-1992`). The client fills them from its local row (`write.c:3653-3656`, `3684-3687`; for a
row it does not hold, from a getattr, `3710-3713`). Chunk records carry no time.

## 3. What the member stamps

Its own clock, chosen by the leader when it packs the command: `p.now = now_ns()`
(`src/server/raft_host.c:30509`, the REPORT path; `33624`, the single publication). The apply takes
`ln.max_mtime = max(ln.max_mtime, p->now)` and the same for `max_ctime` (`src/meta/meta_apply/publish.c:511-523`).
This is by design (`include/efs/meta_apply.h:416`: "the leader-stamped time the lane's mtime/ctime marks take").

**The member reads none of the record's time fields.** `raft_host.c` uses only `size`, `owed_end` and `owed_epoch`
(`host_size_claim`, `raft_host.c:29921`); no server or apply code reads `mtime`, `mtime_nsec`, `atime` or `flags` of
an inode size record. A size record does not itself stamp a time; the other stamps that take the member's `now`
(`src/meta/meta_apply/lanes.c:157-165`, `311-319`) are the truncate fence, not the REPORT.

## 4. What is read afterwards, and why the local stamp goes

getattr reduces `max(row base time, each lane's time)` (`src/meta/meta_apply/attr.c:149-218`). After publication the
file has no unpublished data, so the overlay no longer applies (`ops.c:1377-1379`) and `fstat()` returns the reply as
it is (`ops.c:1481-1482`); the local row adopts it too (`take_mtime` when clean and different, `ops.c:1272-1308`).
B's `stat()` makes the member recall A's rights, A publishes, the member stamps then, and both mounts read that value.

## 5. `st_ctime`

Never stamped by the writing mount. Before publication A's `fstat()` shows the member's old `ctime` (for a new file
the create time, `src/meta/meta_apply/create.c:239-241`) beside a newer `mtime`. At publication it jumps to the
member's `now`. POSIX requires `write()` to mark both; a `fstat()` after `write()` must show `ctime` advanced. This half
is wrong even when nothing looks from another mount, and was not measured by the probe.

## 6. `fsync()` and `close()`: yes, they move it too

- `fsync()`: `ll_fsync` (`efs_fuse/main.c:343`) → `efs_fuse_fsync_ino` (`efs_fuse/write.c:1086`) → `fuse_fsync_run`
  → `efs_append_flush_report` (`write.c:1043`) → dcache flush and `efs_client_report_dirty_ino(ino, 1)`
  (`efs_fuse/append.c:235-238`), which packs with `now_ns()`.
- `close()`: `ll_flush` → `efs_fuse_flush_ino` → the same function (`write.c:1114`).

So `write()`, 60 s, `fsync()` or `close()` leaves `st_mtime` at the `fsync()`/`close()` time. K374 is every deferred
publication, not only the two-mount recall. An application sees a value change only if it read the time in between.

Proof case: A `write()`s 64 KiB, `fstat()`s (T1), waits 3 s (the wait is the stimulus), `fsync()`s, `fstat()`s; B
`stat()`s. Expected all equal T1 to the nanosecond; devel should give T1 + 3 s for the last two.

## 7. Monotonicity

Today: lane and row times only grow (`max` in `publish.c` and `attr.c`), so a published `mtime` never goes backwards;
only `utimensat()` lowers it, through `mtime_gen` (`meta_apply.h:336-346`). A later write need not advance it if its
leader's clock is behind. Client clocks never reach a stored time. Cases: `mtime_monotonic_many_writes`
(`tests/posix/posix_suite.py:3996`), `peer_mtime_no_regress` (`tests/posix/posix_2client.py:1918`),
`peer_utimens_visible`, `tests/test_mtime_barrier.c`.

The unpublished overlay already breaks it if A's clock is behind the member: A's `fstat()` after `write()` can show an
`mtime` earlier than the create's (from source, not run).

Storing A's raw clock does not keep it: a slow client's write would not advance the time (`max` keeps the create's), and
a fast client would push it into the future until `utimensat()`. Clamping it at the member changes the value A already
returned. So a client stamp is usable only if it is taken in the member's time.

## Options

| | What | Keeps "set at `write()`" | What it breaks or costs |
|---|---|---|---|
| **A (proposed)** | the writer stamps in member time and the member stores that value | yes | wire and command formats change; needs a member time at the client; where the clamp of point 3 fires (leaders' clocks further apart than the slack) the value moves as today |
| B | `fstat()`/`stat()` on a file with unpublished data publishes first; no format change | no: time of the first look, `fsync()` or `close()` | a REPORT per `fstat()` after `write()` (append and `tar`-like loops); POSIX permits it, the row's invariant does not |
| C | store the client's own clock, clamped | partly | monotonicity or the equality above, as in 7 |
| D | a P entry | | only if A and B are both refused |

B also fixes `ctime` and needs no clock reasoning; it is the smaller change if the invariant may be read as POSIX's
"marked, then updated before `stat()`".

## Proposed fix (A): superseded, fable chose B (see Scope)

1. **Member time at the client.** A reply the writer gets before it can cache (create, and the rights reply) carries
   the member's `now`. The client keeps `member_now - monotonic_now`; the estimate is never ahead of that member (the
   reply was sent before it arrived).
2. **Stamp at `write()`:** `T = max(estimate, held mtime + 1 ns)`, into local `mtime` **and** `ctime`; overlay both
   (`metadata.c`, `write.c`, `ops.c`). Under D74 no other mount writes while A holds unpublished data, so the held
   value is current; truncate and `utimensat()` drain first.
3. **Carry and store:** the publication takes `T` from the inode size record into a new command field beside `now`
   (`raft_host.c` pack and decode, `meta_apply/pub_stage.c`, `publish.c`, `meta_apply.h`). `now` stays as it is for pack
   epochs and GC. Lane stamps take `max(lane, min(T, now + slack))`. `T = 0` (repair path, `write.c:3710`) means `now`.
4. `O_APPEND` publications and the units path (`raft_host.c:9865`) need the same field; `append.c:465` stamps from the
   transaction's time and must be checked in the design.

To settle before code: the slack (leaders' clocks differ; I found no written bound); how a mount that only opens an
existing file gets a member time; `ctime` when a `chmod()` happens between `write()` and publication; the `mtime` pin
`utimensat()` leaves (sent as `F_TIMES`, cleared at `write.c:13386` and `13429`): once the member reads the record's
time, any `write()` path that misses those two would store the pinned time.

## Red-before cases

A new mounted test on the `tests/k33_daemons.py` harness, two mounts, each cell comparing `st_mtime_ns` **and**
`st_ctime_ns` of A's `fstat()` before, A's `fstat()` after, and B's `stat()`, all equal and inside the `write()` call's
window:

1. B `stat()`s after N = 3 s; the same with B `open()`+`read()`; 64 KiB and 1 MiB.
2. A `fsync()`s after N; A `close()`s after N (one mount is enough).
3. `ctime` alone: `write()` then `fstat()` at once: `ctime` greater than the create's. Red today.
4. Clocks (`EFS_FAULTS` hooks, to add): shift the member that packs the publication against the member that gave the
   time, by less and by more than the slack; and shift A's wall clock by ±1 h, which must change nothing.
5. Unchanged and green: the four monotonic cases of section 7.

## Scope (option B)

Source at devel 7f8147418. No code yet. "Publish" means: store this mount's completed writes of the file and wait
for the member to stamp them.

### Rulings (wave 605)

1. **Full store.** D98 stands: while the mount's flush is refused `ENOSPC`, `stat()` returns 0 with the local size and
   mtime, so it never stops `rm` freeing space. The stat publication's own `ENOSPC` result selects this answer as well
   as the refused flag (`delegation.c:360` sets the flag only for a recall's flush). The P entry names the one
   exception: `st_mtime` may move once, when space returns and the data is stored.
2. **A LOOKUP publishes nothing.** Its reply for a file with unstored writes must carry attribute timeout zero, so that
   the kernel sends the GETATTR, which publishes.

### Reply timeouts today: already zero, no change

Every attribute and entry timeout the client sends is 0: `fill_entry` sets `attr_timeout` and `entry_timeout`
(`lookup.c:21-22`) for LOOKUP, CREATE and the other entry replies, and GETATTR and SETATTR reply with 0.0
(`ll_run.c:94`, `119`). Nothing else assigns either field, and writeback cache is off (`plock_init.c:885`). So ruling 2
needs no code. That the kernel then sends the GETATTR is its behaviour, not shown by this source: `stat_by_path`
proves it.

A LOOKUP reply for a file this mount holds unstored writes of gives, today, the write-time local mtime: the reply row
goes through `adopt_lookup` when the mount holds the file's rights (`lookup.c:331`), which copies the local mtime
(`ops.c:1401-1402`). After option B it gives the member's stored mtime, from before the write, with the local size.
`statx(AT_STATX_DONT_SYNC)` can show that reply.

### The one place

`efs_fuse_getattr_ino` (`getattr.c:180`), at the top, before the first row is fetched from the member and before any
barrier. One new helper, `efs_fuse_publish_for_stat`, in `efs_fuse/write.c`, the shape of the `utimens` drain
(`append.c:489`): flush and REPORT through `efs_append_flush_report("stat", ino)`, which returns at once for a clean
file and a directory (`append.c:202`). Every later branch (`proved`, own rights, barrier) then reads a row that has the
writes. What the helper needs beyond that call:

- the interrupt watch for `EINTR` (`write.c:596-617`, static there);
- the stop gate `ll_fsync` has and `ll_getattr` lacks (`main.c:347`): a stopping client answers `EIO` for a dirty file;
- `"stat"` among the `own` callers (`append.c:320`), which by that comment stores what was written before the call, so
  a mount that keeps writing cannot hold `stat()` for ever;
- no `efs_delegation_flush_begin` (`delegation.c:916`): it serves the last handle's `close()`.

A getattr that parks for a barrier and resumes runs the helper again; it then publishes only what arrived meanwhile.

| path to user space | file:line | what it needs |
|---|---|---|
| `stat()`/`fstat()`/`statx()`: GETATTR | `ll_run.c:77` to `getattr.c:180` | the call above |
| `create`/`link`/`mkdir`/`.`/`..` entry replies | `lookup.c:243` to `getattr.c:180` | covered (so `link()` of a dirty file publishes) |
| LOOKUP by name | `lookup.c:288` | publishes nothing (ruling 2); its reply already has timeout 0 |
| SETATTR reply | `lookup.c:547`, `getattr.c:167` | nothing: the change barrier already takes this mount's rights back, which publishes (confirm by case) |
| CREATE reply for a new file | `ll_run.c:823` | nothing: no writes yet |
| readdir | `getattr.c` `fuse_add_direntry` | nothing: `d_ino` and `d_type` only |
| readdirplus, a `statx` op | `main.c:415` ops table | neither is registered |
| local reply after a committed change | `lookup.c:271` | nothing: the kernel asks again before answering `stat()` |

The kernel may send GETATTR by itself (`O_APPEND` write, `lseek(SEEK_END)`); each would now publish. Not verified;
measured below.

### What is removed

The overlay leaves the GETATTR path: `efs_client_stat_open` (`ops.c:1439`, `1482`) returns the member's row, size and
mtime, except while the flush is refused (ruling 1). Keeping the size there would pair this mount's size with the
stored mtime, and the next look would show the same size with a later mtime. The other callers keep the size, because
`read()`, `lseek()`, truncate and the kernel's end of file after a LOOKUP need it, and copy the mtime
(`ops.c:1401-1402`) only while the flush is refused:

| caller of `overlay_local_size` | line | after |
|---|---|---|
| `efs_client_stat_open` (GETATTR; truncate's size check, `namespace.c:744`, after its own flush) | `ops.c:1439`, `1482` | removed |
| `efs_client_adopt_lookup` (LOOKUP reply, `stat_refresh`) | `ops.c:1583` | size |
| `efs_client_data_view` (`read.c:2613`, `release.c:237/245`) | `ops.c:1412` | size |
| `efs_client_size_unpublished` (`read.c:2778`) | `ops.c:1547` | size |
| `lookup_walk` (only `efs_bench`) | `ops.c:1706` | size |

The owner's quota snapshot (`delegation.c:375`) goes through `adopt_lookup` while the flush is refused, so it is
unchanged. One more local value: `efs_client_stat_open` answers success with the local row when its getattr fails
(`ops.c:1448`); it returns the error instead. The unlinked-open fallback (`ops.c:1484`, no row on the member) stays.

### Errors

`stat()` waits as `fsync()`'s flush does: no deadline of its own, it ends when the publication makes no progress
(K171; `ll_getattr` sets no RPC deadline either). It does not COMMIT data; durability stays with `fsync()`.

| publication ends in | `fsync()` today | `stat()`/`fstat()` |
|---|---|---|
| success | 0 | 0, stored values |
| member down, no quorum, busy past its bound, I/O error | -1 `EIO` | -1 `EIO` (K204: no `EBUSY`) |
| refused, store full | -1 `ENOSPC` | 0, local values (ruling 1, D98) |
| signal while waiting | -1 `EINTR` | -1 `EINTR` (needs the watch above) |

A failed `stat()` leaves the bytes buffered and does not call `efs_file_sync_error` (`support.c:476`), so the next
`fsync()` or `close()` still reports the failure. Two `stat()`s at once: the second waits for the first's publication,
finds nothing to send (`write.c:3723`, no commit), and reads the same row. A `write()` running during a `stat()` may
show in the size and not in the mtime; POSIX leaves their order open.

## Test plan (option B)

**Step 2 first: measure the kernel's own GETATTRs** on `O_APPEND` writes and on `lseek(SEEK_END)`, before any code.
Devel is enough: one mount, 1,000 of each with no `stat()`, counting GETATTR requests in libfuse's `-d` log (not tried
with `efs-fuse`; failing that, the `RPC-PROF` `getattr=` delta). If there is one per call, each appended line becomes a
publication and cost case (a) decides.

`tests/test_k374_stat_publish.py`, new, in `test-long` with a `tests/budgets.tsv` row: `k33_daemons` cluster, A on
member 1 and B on member 2, as `test_k236_cross_mount.py`. "Times" means `st_mtime`, `st_ctime` and `st_size`.

| case | check | devel |
|---|---|---|
| `fstat_then_peer_look` | A writes, `fstat`; 2 s later B `stat`, and again: all equal | red |
| `fsync_keeps_times`, `close_keeps_times` | A's `fstat` equals A's and B's after | red |
| `fstat_moves_ctime` | `write()`, `fstat`: ctime later than before the write | red |
| `stat_by_path` | A's `stat(path)` with the file open equals B's | red |
| `second_write_moves_mtime` | next `fstat` is later | green |
| `clean_stat_publishes_nothing` | 100 `stat()`s: REPORT count unchanged | green |
| `two_processes_one_value` | two processes `fstat` one dirty file at once: equal | green |
| `publish_fails_then_fsync` | fault on: `fstat` `EIO`, `fsync` `EIO`; off: `fsync` 0, B reads every byte | red |
| `signal_during_publish` | slow publication, signal: `EINTR`, next `fsync` 0 | red |
| `full_store_owner` | a flush refused `ENOSPC`: `stat()` returns 0 with local values; `unlink()` of another file succeeds; space returns; `stat()` shows the stored time | green |
| `chmod_dirty_file` | A `chmod`s with unstored writes: A's `fstat` and B's `stat` equal | green |
| `stat_under_writer` | a second thread appends while A and B `stat`: the same size never comes with two mtimes | red |

`publish_fails`: the faults client's `EFS_FAULT_WITHHOLD=ALL`, switched through the `EFS_FAULT_REPORT_FILE` file, drops
the chunk records so a publication fails (`write.c:3155-3200`); not run, so confirm it ends `fsync()` in `EIO`.
`signal_during_publish`: `SIGSTOP` two members and signal the caller. Keep green: `mtime_monotonic_many_writes`,
`peer_mtime_no_regress`, `peer_utimens_visible`, `test_mtime_barrier.c`. Also run the 15 files that
`grep -ln 'overlay_local_size\|efs_client_stat_open\|efs_fuse_getattr_ino\|lookup_regular_barrier\|efs_client_adopt_lookup\|read_attrs\|quota_attrs' tests/*.py tests/*.c`
lists, `python3 scripts/tests_for.py client/efs_fuse --run` and `client/ops --run`, then `make test` and
`make test-long`.

### Cost measurement, amd

`scripts/evidence/k374/stat_publish_cost.py`, new: three members, TCP, one mount, stores under
`/data1/efs/runs/<run>` (not `/tmp`, tmpfs), quota 16 GiB, `EFS_RPC_PROF=1` on the client; devel and head alternate,
5 runs each. It first checks its counters (one write and `fsync()` must move `report=` by one and `put_chunk` by the
three fragments) and stops if they do not. Workloads: (a) 10,000 80-byte lines with `fstat()` after each, once with
`O_APPEND` and once with plain writes at end of file (an `O_APPEND` write stays unstored until the 32nd write or 1 s,
`append.c:1295`, so each `fstat()` publishes); (a0) the same without
`fstat()`, for the kernel's own GETATTRs; (b) 1 GiB in 4 KiB and in 64 KiB writes with a `stat()` once a second;
(c) `ls -l` of 1,000 files while a writer keeps appending to them. Report lines/s, GiB/s, `ls` seconds, and:

| count | source |
|---|---|
| fragment PUTs, store bytes written | `efs-mgmt io-stats` `put_chunk` ops, `disk_write` bytes, deltas summed over members (`efs_mgmt.c:620`) |
| client PUTs | `put-record` lines with `EFS_DCACHE_TRACE=1` (`write.c:7250`), in a separate counting run: the trace slows it |
| REPORTs (publications), GETATTRs, appends | client `RPC-PROF` `report=`, `getattr=`, `append=` (`inode_rpc.c:212`); printed at most every 2 s and only on an RPC, so wait 2.1 s and `stat` a clean file before reading |
| fragments reclaimed | `efs-mgmt gc-status` `removed_fragments`, `reclaimed_payload_bytes`, `reclaim_deleted` (`efs_mgmt.c:776`, `814`); the GC loop runs each second (`raft_host.c:11053`): read until `reclaim_pending_bytes=0` and two reads 5 s apart agree |

Missing: a member-side count of publications (the Raft index also counts other commits). If (a) collapses, report the numbers for a metadata-only
stamp; it is not built.

## B plus write age

Fable's addition, so that `st_mtime` is when the `write()` happened, as on XFS, and not when it was published. Source
at devel 2c78fd72a (`src/` is the same at 219396a92). No code.

The publication carries the age of the file's last write; the member stores its own clock minus that age.

### Wire

`struct efs_ino_size_rec` (`protocol.h:1975`) carries `mtime` and `mtime_nsec` from the client's wall clock
(`write.c:3655`, `3686`, `3712`); no member reads them. Replace both with `age_ns` (nanoseconds) and raise
`EFS_PROTOCOL_VERSION` from 25 (`protocol.h:488`), so an old client is refused and its seconds are never read as an
age. Members forward the records (`raft_host.c:8085`). `efs-mgmt raft-publish` (`efs_mgmt.c:3566`) must send age 0.

### Client: the write time

New client-only table, inode to the `CLOCK_BOOTTIME` instant of the last write (monotonic, and counts suspend). No
existing place fits: `ino_dirty.since_ms` is the oldest mark and a same-size overwrite makes no mark at `write()`
(`write.c:8507`); `mtime_pin` drops entries past 256 (`write.c:1696`); `struct efs_inode` is shared with the member
(`metadata.h:108`). Set at write entry, before the bytes are accepted (`ll_run.c:431`, `447`), and by `fallocate`
(`ll_run.c:515`); freed with a clean inode at forget. The REPORT builder reads it beside the size. The age is computed
at each send (`inode_rpc.c`, where the records are copied out), so a retry is not stale: a REPORT's receipt is keyed
by session and publication id, not by payload (`raft_host.c:33339`), and a duplicate keeps the first decision. A
write accepted after the builder read the table goes in the next publication. No entry means age 0, today's stamp.

### Member: the stamp and the clamp

On receipt, turn the age into an instant on the member's monotonic clock, and back to an age when forwarding, so time
queued in a member is not lost. Where the record is in hand (`raft_host.c:30509`):
`stamp = now - age`, not below 0. Add `stamp` to `struct efs_meta_pub` beside `now` (8 bytes in the command:
`raft_host.c:126`, `3795`, `8343`, `pub_stage.c:40`, `86`). `now` stays, because the packer's candidate key uses it
(`publish.c:739`). The staged publication path (`raft_host.c:33624`) has no record and no active client caller
(`src/client/README.md:29`): its stamp is `now`.

The clamp is already there. A lane takes `max(its mtime, stamp)` (`publish.c:520`) and `stat()` takes the maximum of
the lanes and the row (`attr.c:149-218`), so `st_mtime` never goes back; the age is never negative, so the stamp is
never later than the member's now. The branch that assigns without a maximum (`publish.c:515`) is for a lane value a
`utimensat()` already cancelled. `st_ctime` takes the same stamp (`publish.c:523`); a later `chmod()` or `rename()`
still wins by the maximum.

### What it does not give

- Two files keep their write order only if the writes are further apart than the difference in the two publications'
  transit plus the clock difference of the members that lead their lanes.
- Transit is not counted, so a stamp can be late. If it is later than the next write's stamp, that write does not move
  `st_mtime`; XFS would.
- With D98's full store, the one move when space returns shrinks to the two clocks' offset.

### Cases

In `test_k374_stat_publish.py`; one host shares one clock, so clock differences between members are not tested.

| case | check | devel | B alone |
|---|---|---|---|
| `order_follows_writes` | write f1, 2 s, write f2, 5 s, look at f2 then f1: f2 is about 2 s later | red | red |
| `held_write` | write, 30 s, `fstat`: the time is the write's (between two marker files written around it) | devel's A sees it, B sees +30 s: red | red |
| ctime in both | same bounds | red | red |
| `mtime_monotonic_many_writes`, the K374 cases | unchanged | as above | green |
| lane clamp, beside `test_mtime_barrier.c` | an older stamp does not lower a lane; a `utimensat()` generation still does | new | new |
| retry | the first send fails, the second 5 s later: the time is still the write's | red | red |

### Cost beyond B

About 120 lines and one new client table; no new member state on disk beyond the 8 command bytes. `protocol.h` (field,
version) 10; `write.c` table 35; `inode_rpc.c` 10; `ll_run.c` 6; `handler.c` and `raft_host.c` (receipt, forward,
stamp, command) 45; `meta_apply.h`, `publish.c`, `pub_stage.c`, `efs_mgmt.c` 10. Fresh cluster: the command and the
wire change.

### Found on the way, both in today's code, not run

- **Truncate stores the client's wall clock.** `truncate()`, `ftruncate()` and `O_TRUNC` send the client's
  `CLOCK_REALTIME` (`ops.c:2031`, sent by the `setattr` RPC below it), the member uses it (`raft_host.c:27567`) and
  keeps the maximum in mtime and ctime (`append.c:465`). A client N seconds ahead makes later writes leave `st_mtime`
  unchanged for N seconds, and breaks the order case. The reason in the comment (a REPORT refused for an older mtime)
  no longer exists on the member. Proposal: send 0, which makes the member use its own clock.
- **A future `utimensat()` time survives a later `write()`.** The row's time and the lane's are combined by maximum
  (`attr.c`), so after `touch -d 2030` a write leaves `st_mtime` in 2030. Linux sets it to now.
