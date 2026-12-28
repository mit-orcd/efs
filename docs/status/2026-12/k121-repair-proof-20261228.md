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

Now with units (below): two stamped shrinks with records before the second pin and between it and its RESOLVE, the aborted
shrink, two shrinks captured from one row, the late activation, RESOLVE by recovery.

`lane_adopt` at `publish.c:412` moves a lane only when the record is newer than it. After R the stamp already holds the
new epoch; before R the intent keeps the record out, so RESOLVE never overwrites a value a record moved.

## Units (`tests/test_meta_apply`, fcstor004, `2bb02c3cb8`)
Four reds before the repair, the rest of the file passes: the original late copy, `order_old_after_resolve`,
`order_two_shrinks`, `order_absent_row` (an active lane with no row, its old-epoch bootstrap applying after the shrink,
then the old record accepted). They use the real capture and turn green when the product stamps the pins.
The `design_*` cells put the stamp into the captured pins by hand (`lane_adopt`, an absent row created) and run the real
PREPARE, entry, RESOLVE and publish: they pass, and test the design, not product code.
```
make -j4 tests/test_meta_apply && ./tests/test_meta_apply
```
The member side (relabel, `unconditional = 0`, the host's repack, a set as a whole) has no unit yet: it is product code.

| unit | shows |
|---|---|
| `design_second_shrink` | before the second pin the first epoch applies and is cut; between pin and RESOLVE both epochs BUSY; after it STALE |
| `design_recovery` | the entry recorded COMMIT; resolving from that record stamps the lane |
| `design_late_activation` | a lane activated after the capture: the entry is refused |
| `design_second_copy` | a second copy after a later shrink answers OK, size and `alloc` unchanged |
| `design_101_entry` | pins as 1.0.1 writes them leave the lane row byte-equal under this apply |
| `design_stat_sweep` | with and without the stamp: size 8388708, `alloc` 8 after RESOLVE and 4 after the sweep, both ways |
| `design_standing_stage` | the pin goes in beside a set's stage; the set's commit is BUSY until RESOLVE, then applies and takes no size |

**Can a partial image be unconditional today? No.** A slot's length is always the chunk size (`write.c:9048`), a full store
happens only for `off == 0 && n == cs` (`:8960`; `dcache_patch_full` refuses `len != cs`), and the two other sites
(`:7469`, `:13235`) mark a slot unconditional only while it has no partial-write record (`dcache_full_overwrite`,
`:7731`: `have_base && !own`). So such an image covers any span it replaces, and replacing one is an order of concurrent
writes. No row. (`:13235` rests on "no record means every byte was written here", read, not tested.)

## Second round: the lead's and fable's points
| point | answer | line | unit |
|---|---|---|---|
| stamp only a shrink | the capture runs before the kind is decided: stamp after `t.kind`, before the pins are prepared, only for SHRINK | `raft_host.c:28671`, `:28727`, `:28767` | `design_abort_extend` (the capture's output for an extend) |
| new epoch | captured row's epoch + 1, under the same row digest | `append.c:427` | |
| a second shrink from the same row | its pin is refused (the lane moved), its entry too (the epoch moved) | exact-value PREPARE; `append.c:427` | `design_two_captures` |
| pins of an earlier copy | `host_pins_finish`, `host_trunc_own_marks` resolve by the decision; the value comes from the intent. Only the `_ONCE` kinds and the session row compare value with expected | `raft_host.c:12696`, `:28475`; `txn.c` `prepare_once_check`; `raft_host.c:24595` | `design_abort_extend`: after ABORT the lane is byte-equal |
| stamped row without an authority row | not a new state: the REPORT path's bootstrap writes the lane row only. A late bootstrap at the old epoch changes nothing, later records and the durable bootstrap's capture work | `chunk.c` `efs_meta_apply_bootstrap_lane`; `lanes.c` `efs_meta_capture_lane_bootstrap` | `design_absent_row` |
| row and history, one reading | not needed: the history is read after the row and `efs_fence_uncut` judges every newer entry, so a newer shrink only makes it stricter; a record labelled with the older row then meets the stamp | `raft_host.c:31402`; `fence_view.h:114` | |
| what the client keeps | the old epoch: the reply carries a status only. The next publication of the same object sends it again and is judged anew | `write.c:8242`, `:11053` | |
| conditional packing | `expected_gen` = the generation the member reads at the pack (the client sent the UNCOND sentinel); `delta_base_n`, `delta_base_seq` the writer's own, never the member's swept list | `host_pub_pack_inner` | `design_conditional` |
| common cases pass at once | chunk without a row, whole image over a base without spans: yes, both kinds of lane. A base with spans or their tombstones is refused and replayed | `publish.c` span-list compare | `design_conditional` |
| second copy | a PUBLISHED ticket answers OK before the pack judges; the same object answers OK before the base compare and the stamp. A cut record's second copy gets STALE from the preflight, as today | `raft_host.c:31889`, `:33977`; `publish.c:373`, `:812` | `design_conditional` (unticketed) |
| K38 under relabel | with `unconditional` left at 1 the span is replaced; conditional keeps it. This is at apply level, so the first stays a documenting cell; the red that the product turns green has to slice the pack | `publish.c:495` | `order_unconditional_span`, `design_conditional` |
| set with one cut record | the whole set goes back, as today | `raft_host.c:33977`, `host_pub_unit_stage` | |
| own-group records of a relabelled set | packed after I, so after it in the same log: the row check accepts them; a later shrink judges them by history; conditional like the others | `publish.c:319`-`331` | `design_conditional` (own lane) |
| standing set stage and the shrink's pin (unit `design_standing_stage`) | the stage keeps other writers off the chunk key only, so the pin goes in beside it; while it stands the set's commit is BUSY, after R the commit skips the stamp and takes no size | `pub_stage.c:604`; `publish.c:410`, `:504` | `design_standing_stage` |
| client wait | unchanged; renewed while the epoch rises | `write.c:4177`, `report_waits_on_epoch` | |
| rename over an open file (own line) | a leased last link keeps an `nlink = 0` row, so a late publication stays readable through the descriptor; from reading | `raft_host.c` rename prepare, `efs_lease_any` | none |

Every use of the record's epoch in the apply: `publish.c:225` uncut test (skipped at the row's epoch); `:285`, `:318`
durable results only; `:320` row check; `:402` first row of an own-group lane; `:410`, `:412` stamp; `:495` K38 (above);
`:504` size; `:532`, `:543`, `:550` the stored epoch, which later shrinks and the sweep mask by (`tsweep.c:166`-`193`);
`pub_stage.c:43`, `:89` encoding; `:125` the set's pin; `:248` the sweep's wait; `:560`-`572` the pin's test. `late_image`
uses none; the ticket stores 0.

With the code, the storm cells print per record the number of refusals and the time from the first, stamp refusals and
conditional refusals apart, base against repair. A record past 30 s is a question to the lead, not a bound to add.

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
Also owed with the code: K208's three tests, the storm cells, K106/K109, and `truncate()`'s counts measured.
Point 3 (both groups equal after sweep and fresh open), point 4 (host retry bound, count, K208's storm cells) and the
member side of point 5 have no units. For point 3: the inode group judges a late record by its size claim only, the
member's repack by claim **and** whole chunk, so a record with an uncut claim in a cut chunk is accepted there and STALE
(then replayed) on the other group. Not read: whether the member ever sends one transaction id twice with another epoch
(the stage record compare includes the epoch).
