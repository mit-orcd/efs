# K121 (1.0.2): proposal A, what source and units show (no product code)

Ruled: stamp the other group's lanes in the shrink's pins; the host packs an uncut other-group record at the row's
current epoch and judges and packs again itself when the stamp refuses it. Lines are of `f6cfa91a19`
(`claude/102-decided` has since moved to `ddd13a71f3`).

Verdict: **point 1 does not hold as ruled**: the apply reads the epoch in one compare, and a set needs a rule of its own.
**Point 2 holds by source for pinned lanes**; the units cover part of the table (gaps listed under it).

## Point 1: what needs the captured epoch of an uncut record
| place | needs it? | line |
|---|---|---|
| unconditional full image against another writer's unseen span | **yes** | `publish.c:495` refuses when `d.content_epoch >= p->content_epoch && d.seq > base_seq`. Labelled later, the image replaces a span it is refused for today (unit `unconditional_span`) |
| a set of several chunks | a relabel rule, not a need: one epoch per set | `raft_host.c:32531` "one transaction, one content epoch": relabelling only the other-group records makes a set over both groups STALE |
| conditional base compare | no | `expected_gen` and the span list only |
| ticket, put order | no | ticket body has `content_epoch = 0` (`put_ticket.c:165`) |
| retried copy after a leader change, first copy applied | no | `publish.c:812` answers OK for a PUBLISHED ticket before any epoch check |
| receipt | no | keyed on session and publication id (`host_report_receipt_key`) |
| set prepared before the shrink | no | its commit skips the lane stamp (`publish.c:410`); the sweep waits for a stage below the target (`pub_stage.c:248`) |

Proposed amendments, apply unchanged, no new field:
- A relabelled record is packed with `unconditional = 0`: refused when spans exist or the base moved, and the client
  replays as today. Whether today's loss case is reachable depends on whether every unconditional image covers any span
  it could replace (the client marks them whole-chunk, `write.c:8642`, `:9136`, `:13235`); **not verified**. No bytes are shown
  lost: the unit shows the compare, not a loss. The same compare also passes an older span under an image whose writer
  captured a newer epoch by itself, with no relabel; if a partial image exists, that is a row of its own.
  The cost of `unconditional = 0`: the base compare and the exact span-list compare apply, and the pack's own comment in
  `host_pub_pack_inner` says such refusals after a truncate re-uploaded whole units. It counts against point 4's wait.
- All records of a set are relabelled or none (the member has shown each uncut). "All" relabels records of the inode's
  group too, which the ruling's "same result in either group" has to allow.

## Point 2: orders of one shrink and one record
Events: **P** the pack reads the row; **I** the shrink's inode entry applies; **R** the lane group's RESOLVE; **A** the
record applies. Fixed: P before A, I before R. Also fixed: the lane's pin (PREPARE, Q) applies before I is proposed
(`raft_host.c:28743`-`28803`). So a pack that reads the new epoch is proposed after Q in the lane's log, and a lane is
never "row new, not yet pinned".

| order | epoch in the record | result | decided by | unit |
|---|---|---|---|---|
| P, A before Q, I, R | old | applied, then cut by the shrink | history, sweep | `old_before_pin` |
| P, I, A, R (also P, A, I, R with A after Q) | old | BUSY, sent again (the unit asserts refused and prints -13; A before I) | the pin's intent, `meta_write_batch_as` (`publish.c:759`) | `test_k121_late_record_under_pins` |
| P, I, R, A | old | STALE; the host packs again: uncut is relabelled, cut goes back STALE | `publish.c:410` on the stamp | `old_after_resolve` **red** |
| I, P, A, R | new | BUSY, sent again | intent | `relabelled` |
| I, P, R, A and I, R, P, A | new | applied, visible | stamp equals its epoch | `relabelled` |

Two shrinks (Q2, I2, R2): a second capture cannot pin a lane while the first's intent stands. A record at the first
epoch: before Q2 it applies and is cut or kept by the second shrink; between Q2 and R2 BUSY; after R2 STALE
(`two_shrinks`, **red**), then packed again at the second epoch if uncut. An aborted shrink leaves the lane as it was.

A lane activated between the capture and the inode entry: the entry's compare is a digest of the whole row
(`efs_meta_pin_compare`), so the entry is refused and captured again. An entry that applies late, with RESOLVE done later
by the handler or by recovery: the stamped value is in the stored intent, and until RESOLVE the lane answers BUSY.

**Without a unit:** before Q2 and between Q2 and R2, the aborted shrink, the late activation, RESOLVE by recovery.

`lane_adopt` at `publish.c:412` moves a lane only when the record is newer than it. After R the stamp already holds the
new epoch; before R the intent keeps the record out, so RESOLVE never overwrites a value a record moved.

## Units (`tests/test_meta_apply`, fcstor004, `b59a193c4b`)
Four reds, the rest of the file passes: the original late copy, `old_after_resolve`, `two_shrinks`, `absent_row` (an
active lane with no row, its old-epoch bootstrap applying after the shrink, then the old record accepted). The gap for
absent rows was from reading and is now shown: the stamp must create the row.
```
make -j4 tests/test_meta_apply && ./tests/test_meta_apply
```

## The other questions, from source
- Apply does **not** compare a pin's value with its expected image for a truncate: only the `_ONCE` kinds are checked
  (`txn.c` `prepare_once_check`), and the truncate's context is zeroed (`raft_host.c:28743`). The change is the proposer's.
- Every place that raises `content_epoch`: `append.c:451` (the shrink, this repair); `attr.c:449`
  (`efs_meta_apply_epoch_fence`, called by the simulator only); `lanes.c:155` (content fence, called by tests only; a
  lane authority stamps that lane itself); `lanes.c:309` (`efs_meta_prepare_content_fence`, not called by the host). The last three were not
  run.
- A stamped lane (new epoch, `max_end` 0) met by append: size ignores nothing new (`append.c:164`), the captures find
  nothing to adopt (`:808`, `:982`), and `max_end` 0 is not past any offset (`:1275`). By mtime: `mtime.c:49` answers
  BUSY only for a lane ahead of the row it read, the existing race retry. Read, no unit.
- `truncate()`: entries and reads unchanged; a pin over an existing row already carries a full row, so no added bytes;
  an absent active lane adds one 96-byte row. From source, not measured.

## Not done
Also owed: size and `st_blocks` after stamp and sweep, the rows from an entry 1.0.1 writes, K208's three tests, K106/K109,
and `truncate()`'s counts measured.
Point 3 (both groups equal after sweep and fresh open), point 4 (host retry bound, count, K208's storm cells), point 5 (a
second copy judged once) have no units. A difference to keep in mind for point 3: the inode group judges a late record by
its size claim only, the member's repack by claim **and** whole chunk, so a record with an uncut claim in a cut chunk is
accepted there and STALE (then replayed) on the other group. Not read: the shrink's pin against a standing set stage on
one lane row. unlink and rename: a separate line, `unlink` with a holder keeps the row by reading; rename over an open
file not read.
