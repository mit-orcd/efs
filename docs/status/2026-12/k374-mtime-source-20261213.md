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

### Client: the write time (condition a)

The age is that of the last write the REPORT covers, so the time travels with the bytes, not with the file. No
per-file table. A `CLOCK_BOOTTIME` instant (monotonic, counts suspend) taken at `write()` entry (`ll_run.c:431`,
`447`), before any byte is accepted, is kept **per chunk mark**, not per file (a per-file value would give a held-back
unit's later time to the chunks that do go out). It moves along this chain, keeping the maximum at each step:

1. the write-behind job that carries the bytes (`struct efs_wb_job`, `writeback.c:18`, written at `writeback.c:360`
   through `write_chunks_no_replicate`, `write.c:13460`);
2. a new `write_ns` in `struct dcache_ent` (`write.c:6434`). The `dcache_set_dirty` callers, grouped by function
   name (not each read): new bytes set it (`dcache_patch_full`, `dcache_patch`, `dcache_patch_sparse`,
   `dcache_merge_owned`, the lane write, `efs_client_append_stage_commit`: `write.c:7784`, `8304`, `8347`, `8643`,
   `8926`, `11634`); a re-dirty after a flush, steal or look keeps it (`9282` to `10195`); a slot taken for another
   chunk starts at 0 (`8684`);
3. the PUT's snapshot, taken with `snap_seq` (`write.c:6566`), and passed to the chunk's dirty mark when the PUT lands
   (`write.c:7265`);
4. an array beside the chunk marks in `struct ino_dirty`, then in the `dirty_snap` that a REPORT takes
   (`write.c:1917`) and in `report_held`, and back on a re-mark or a held unit (`write.c:2015`, `11388`); a second mark
   of a chunk keeps the later time;
5. the file's size record, as the maximum over the chunks this REPORT carries.

A write accepted while a publication is under way goes to a slot and a mark that this REPORT did not take, so its time
goes with the next one. One gap: the chunk record's identity is read after the marks are taken, so it can name a newer
upload than the time covers; the next publication then moves `st_mtime` once, to that write's time. The age is computed
at each send (`inode_rpc.c`, where the records are copied out); a REPORT's receipt is keyed by session and publication
id, not by payload (`raft_host.c:33339`), so a resend with a larger age is the same request and keeps the first
decision. No time means age 0, today's stamp. A size-only record stamps nothing (only `publish.c` stamps a lane).
An extending `fallocate()` goes through the truncate path (K376).

### Member: the stamp and the clamp

On receipt, turn the age into an instant on the member's monotonic clock, and back to an age when forwarding, so time
queued in a member is not lost. Where the record is in hand (`raft_host.c:30509`):
`stamp = now - age`, 0 when the age exceeds `now`. Add `stamp` to `struct efs_meta_pub` beside `now` (8 bytes in the command:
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

About 170 lines for K374; no new table, and no member state beyond the 8 command bytes. K376 and K377 add to this
(see "Size" below). `protocol.h` (field, version) 10; `write.c` and the write-behind job 85; `inode_rpc.c` 10; `ll_run.c` 6; `handler.c` and `raft_host.c` (receipt, forward,
stamp, command) 45; `meta_apply.h`, `publish.c`, `pub_stage.c`, `efs_mgmt.c` 10. Fresh cluster: the command and the
wire change.

### Found on the way, both in today's code, not run

The truncate clock is now [K376](#k376-truncate-sends-no-client-time); the future `utimensat()` time is now
[K377](#k377-where-the-maximum-came-from-and-the-rule). The sections from here were read at devel `9a8e7b0a5`.

### What the member checks (condition b)

- `age_ns` is unsigned, so an age is never negative; an age above the member's `now` gives stamp 0.
- The stamp is `now - age`, never after the member's `now`.
- `st_ctime` never goes back: the lane takes the maximum (`publish.c:523`) and `stat()` the maximum with the row.
- Back-dating bound: `stat()` returns the maximum of the row and the lanes, so no age, however large, lowers a time the
  member has already returned; it can only leave it unchanged. K377 changes this for one case: a write after an explicit
  future time lowers `st_mtime` to the write's time, as POSIX requires.

### Setattr on a file with unpublished writes (condition c)

| call | publishes first? | source |
|---|---|---|
| `utimensat()` that sets mtime | yes, and fails if that fails | `namespace.c:669` to `append.c:490` |
| `chmod()`, `chown()` | expected, not confirmed: the change barrier (`lookup.c:561`) ends this mount's rights and a recall flushes (`delegation.c:353`); the chain between was not read, and `ops.c:1891` skips its own drain for mode and owner | confirm by case |
| `truncate()`, `ftruncate()`, `O_TRUNC` | yes | `namespace.c:725`, `ops.c:2026` |

So in the case "write at t=3, `touch -d` at t=5, publication at t=20" the write is published at t=5, before the
explicit time is set. `chmod()` needs no publish-first for `st_ctime`, which is a maximum. With two mounts, a write
on B and `touch -d` on A: whether A's `utimensat()` waits for B's publication was not read; K377's rule below keeps
the explicit time if B publishes later.

### K377: where the maximum came from, and the rule

No decision id found. Searched `docs/status/decisions.md` for `max`, `mtime`, `st_mtime`, `monoton`, `backward`,
`utimens`, `clock step` and `CLOCK_REALTIME`, and `docs/using/`, `docs/status/known-errors.md` and the release notes
for the same rule: no hit states it. `scripts/evidence/mtime-comparison/` and `results/soak/mtime-*-20261122.md`
measure the duration of `mtime_monotonic_many_writes`, not this rule. It is design text, [architecture](../../how-it-works/architecture.md)
"Times": implicit updates are clamped by `MAX` because `CLOCK_REALTIME` can step back, "a documented HPC-suited choice,
not bit-exact wall-clock POSIX" (commit fd0006b88, Sep 2). No record that the user was asked.

The member must know when an explicit time was set. New row field `explicit_at` (member's `now` at SETATTR of mtime,
0 = none). The 128-byte inode row has only 3 free bytes (57 to 59, `rows.c:318`), so the row format changes: 136
bytes (`EFS_META_INO_BYTES`, `meta_apply.h:25`, used by name; hard-coded 128s and the admission charge, `meta_apply.h:24`,
to be checked), one bump with the protocol's for K374, K376 and K377, fresh clusters. Lanes do not change.

- SETATTR of mtime: `base_mtime` = the given time, `explicit_at` = now (`mtime.c:32`).
- `stat()` (`attr.c:214`, `pack.c:405`): with `explicit_at` set, a lane's time counts only if it is later than
  `explicit_at`, and then it replaces the explicit time, future or not; otherwise the maximum as today.
- Every implicit update of the row (`lanes.c:157`, `311`, `append.c:465`, `create.c:279`, `664`, `namespace.c:55`,
  `452`, `675`, `800`, `readdir.c:636`, `txn.c:815`), if later than `explicit_at`: `base_mtime` = now, `explicit_at` = 0.
  One helper. This also fixes the same defect for directories (`touch -d 2030 dir`, then create a file in it).
- `st_ctime` keeps the strict maximum.

When it matters: a write made before `utimensat()` and published after it, for example mount B's write held by
`ENOSPC` or an outage while A runs `touch -d 2001 f`. Today, and with age alone, the later publication's maximum
replaces 2001.

Ruled (wave 624): `explicit_at` in the row, one format and one protocol bump for K374, K376 and K377.

The residual. Let D be the clock of the inode's leader, which sets `explicit_at`, minus the clock of the leader of the
lane that takes the write, which sets the stamp. A `write()` begun more than D after `utimensat()` returned always
counts. If D is positive, a `write()` begun within D of it can be judged earlier and leaves the explicit time until the
next write (the publication's travel time only narrows this). D is 0 when one member leads both, barring a clock step.
The other way round, a `write()` made before `utimensat()` and published after it (another mount, held) can replace the
explicit time if it was made less than the publication's travel time minus D before.

### K376: truncate sends no client time

`resize_file` stamps the client's `CLOCK_REALTIME` (`ops.c:2031`); the member uses it (`raft_host.c:27567`,
`append.c:465`). Delete that block and send 0, which already makes the member use its own clock. The reason in its
comment (a REPORT refused for an older mtime) no longer exists on the member. Extending `fallocate()` uses the same
function.

Same defect, folded into K376 (wave 624): `utimensat()` with `UTIME_NOW` (`touch f`) sends the client's clock
(`namespace.c:630`, `643`). Fix: two SETATTR mask bits, `MTIME_NOW` and `ATIME_NOW`, and the member fills its own
time; same bump. The permission rule for both `UTIME_NOW` (K253: owner or write permission) must keep holding.

The member routes `SIZE|MTIME` to the truncate path, and 0 there takes `now_ns()` (`raft_host.c:27565`, `27777`).

Red-before without touching a host clock: in the faults client only, an environment setting adds 20 s at the stamping
sites (`now_ns`, `ops.c:24` and `31`; `namespace.c:630` and `644`). Not an `LD_PRELOAD` shim: it would also move the
client's absolute timed waits (`read.c:1661`, `put_ticket_owner.c:441`, `1002`).

### Size

Estimates: K374 170 lines, K376 15 plus 25 for `UTIME_NOW`, K377 90, the faults hook 15: about 300 lines, plus tests.
D126 put write age in alpha 1.0 if small.

### P entry wording (condition e)

> `st_mtime` and `st_ctime` of a file are when the `write()` happened, in the clock of the member that stores it: its
> own time less the write's age. Unlike XFS, the value is stored at the first `fstat()`, `stat()`, `fsync()`, `close()`
> or other mount's look. It is later than the `write()` by the publication's travel time. Writes closer together than
> that plus the clock offset between members may show equal or reversed times, and a later write inside that margin
> may leave `st_mtime` unchanged. A `write()` begun within D after `utimensat()` returned may leave the explicit time
> until the next write, where D is how far the clock of the leader of the file's inode is ahead of the clock of the
> leader that takes the write (nothing when D is zero or negative). A `write()` made before `utimensat()` on another
> mount that is held up, and published after it, may replace the explicit time if it was made less than the
> publication's travel time minus D before the call (nothing when the travel time is at most D). While a flush is refused
> `ENOSPC`, the writing mount shows its own local time, which may move once when space returns.

### Added cases (K376, K377, the XFS comparison)

| case | check | devel |
|---|---|---|
| `skewed_truncate` | with the shim: `truncate`, 5 s, `write`, `fsync`: `st_mtime` moves | red |
| `skewed_order` | with the shim on one mount: truncate f1, then write f2: times in write order | red |
| `future_then_write` | `touch -d 2030 f`, write, `fsync`: `st_mtime` is now | red |
| `future_dir_then_create` | the same for a directory and a create in it | red |
| `explicit_survives_late_publish` | write at t=3, `touch -d` at t=5, `fsync` at t=20: the explicit time (flush-first; does not reach `explicit_at`) | green |
| `explicit_survives_other_mount` | B writes, its flush held by a fault hook; A: `touch -d 2001`; release: 2001 stays (see "Open step-2 cases") | expected red, if A does not wait for B |
| `touch_now_skewed` | with the shim: `touch f` is the member's now | red |

XFS comparison: the same script runs on the mount and on a local XFS directory of the test host; the expected values
(which time moves, which order, equal or not) come from the XFS run. It checks `stat -f -c %T` is `xfs` and is NOTRUN
otherwise. The tracker lists `tmp_fs: xfs` on intel1, intel2, nuc, xorinox, fstor007, node9900, node9901 and the
fcstor hosts (not checked on the host).

Step 2 still starts with the kernel GETATTR measurement (condition d).

Where EFS is not exact, the comparison reports these as "differs, bounded by", not as a pass for equality:

| sequence | XFS | EFS |
|---|---|---|
| `utimensat()`, then a `write()` within D | `st_mtime` is the write's time | differs, bounded by D: the explicit time may stay until the next write |
| `write()` on a held-up mount, then `utimensat()`, published later | the explicit time stays | differs, bounded by travel time minus D: a write made that close before the call may replace the explicit time |

D and the travel time are as above; the script's 5 s gaps are outside both bounds on a healthy cluster, so the other
cases expect equality.

### Open step-2 cases

Neither path was traced to the end in the source; both cases run in step 2, and a failure there changes the design.

| case | steps | the XFS run of the script expects |
|---|---|---|
| `chmod_publishes_first` (also `chown`) | write at t=0, no `fsync`; `chmod` at t=5; `fsync` at t=20; `stat` after each | `st_mtime` = t=0 in every `stat`; `st_ctime` = t=5 after the `chmod` and the `fsync` |
| `explicit_survives_other_mount` | B writes at t=0 and keeps the data unpublished; A: `touch -d 2001` at t=5; B: `fsync` at t=20; both `stat` | both: `st_mtime` = 2001, `st_ctime` = t=5, B's data is read back |

XFS has one kernel, so A and B are two processes there. "t=" is the instant the script reads before each call, compared
with a tolerance well under the 5 s gaps.
