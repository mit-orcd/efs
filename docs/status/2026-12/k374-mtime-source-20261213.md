# K374: where `st_mtime` and `st_ctime` come from (Dec 13, source only)

[K374](../k/K374.md), blocks alpha. Source of devel `a41921c46`. Nothing was run; NOTRUN for every case below. The
measurement it explains is the [visibility page](partial-chunk-visibility-20261213.md).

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

## Proposed fix (A)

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
