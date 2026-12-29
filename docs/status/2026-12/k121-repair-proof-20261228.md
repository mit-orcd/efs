# K121 (1.0.2): proposal A, what source and units show (no product code)

Ruled: stamp the other group's lanes in the shrink's pins; the host packs an uncut other-group record at the row's
current epoch and judges and packs again itself when the stamp refuses it. Lines are of `f6cfa91a19`
(`claude/102-decided` has since moved to `ddd13a71f3`).

**Read the amendment first.** Verdict: **point 1 does not hold as ruled**: the apply reads the epoch in one compare, and a set needs a rule of its own.
**Point 2 holds by source for pinned lanes**; the units cover part of the table (gaps listed under it).

## Amendment: replayed truncate, newer-epoch images, the invariant (`5280541f88`)

Where this differs from the sections below, this holds. **No product code; a fresh go is needed.**

Base for the code and the units: `claude/102-decided` `72a451bd8f` (has `512c946f8be4`), merged into the unit branch.
Source line numbers on this page are of `f6cfa91a19`.

What is red. Replayed truncate: only the last case of `test_truncate_read_reuse.py`. Newer-epoch rule: **no red unit**;
today's code refuses every such record, so its cases pass today and can only fail once a pack relabels. `stat()`:
`stat_lagging_row`. Member's pack: three cases. `design_replay_probe_early` and `design_newer_image` pass by showing the
bad outcome.

A fault in earlier units, found now: the shrink helpers gave every shrink request number 1, so a cell's second shrink was
answered from the first one's receipt and shrank nothing. `design_orders` (second shrink moves both on) and
`order_two_shrinks` had not tested what they named. Each shrink now has its own number and must raise the row's epoch;
rerun: same results, with the second shrink real.

### The counterexample and the rule
Order: copy B captures at e; a receipt read placed there finds nothing; copy A (same request) applies as an EXTEND,
other-group lanes unchanged; a write takes the size past T; B reads SHRINK; `efs_meta_apply_truncate_precond` passes on
A's receipt; B's stamped pins match; the entry replays OK and decides COMMIT: lane e+1, row e. Unit
`design_replay_probe_early`. Rule: the precondition says through an out parameter whether it passed **by receipt** or by
the tuple. By receipt (`rep.ino` 0 included): answer from the receipt (ino 0: STALE), nothing pinned or proposed. Unit
`design_replay_ruled`; on the real handler, the K121 case of `tests/test_truncate_read_reuse.py` (red today; it takes the
parameter's name to be `int *by_receipt`).

With K510's early receipt answer: the early read stays and answers a copy that finds the receipt at the start of an
attempt; `by_receipt` covers a receipt that appears between that read and the precondition, and only decides the pins:
the handler then pins and proposes nothing and takes **another attempt**, whose early read answers (session gate
included). No second answering path.

### The invariant
**After any RESOLVE no lane's fence is above its inode row's `content_epoch`** (a retired lane, `UINT64_MAX`, excepted;
the pinned value goes through `lane_adopt`, so it is never lowered). COMMIT of a stamped pin must therefore mean the row
reached captured + 1. Returns of `efs_meta_apply_truncate_guarded` that are COMMIT:

| return | row = captured + 1? |
|---|---|
| fresh effect | yes: SHRINK raises `expect_epoch` by one in the batch that records COMMIT |
| receipt replay (OK, not fresh) | **not by itself**; unreachable for a stamped pin only through the rule above (below) |
| decision already COMMIT | that decision was written by one of the two above (only writers of a truncate's COMMIT: `append.c:557`, `:571`; the proposer, recovery and `host_trunc_own_marks` propose ABORT or follow a recorded one) |
| no pins (`has_txn` 0) | nothing is stamped |

Why the replay branch is then unreachable with stamped pins, by source: B pins only if it passed by tuple, so A's entry
had not applied on the state B read; same tuple and size give both copies the same kind, so A is a SHRINK too. On a lane
both pin, B's exact PREPARE is BUSY while A's pin stands and refused once A's stamp is resolved (absent lane: unit
`design_two_copies_absent`, -13 then -14); if B's PREPARE came first, A cannot prepare until B's entry decided. A lane
that only B pins would have been activated before A applied, and A's row compare refuses that. The request-identity guard
(`host_trunc_req_prepare`) does not itself exclude two copies; `host_trunc_own_marks` only decides the other copy's
transaction, ABORT unless already COMMIT. This rests on the one line: **pins go out only on a tuple match**.

- Receipt and row: `truncate_lazy_inner` writes both in one batch, and the precondition reads the receipt after the
  capture, from the same member's store: by tuple means no receipt and an unmoved revision.
- Reclaimed receipt (`design_reclaimed_receipt`): the precondition still says by receipt, the apply answers STALE; with
  nothing left of a receipt the old tuple is STALE. Never OK without effect.
- Product diagnostic (code): at the host's repack, a lane that refuses while a row read **after a ReadIndex** of the
  inode group shows no newer epoch prints one rate-limited line with inode, lane and both epochs. Without the ReadIndex a
  member that only lags would raise a false alarm.

### Newer-epoch rule (full images)
A relabelled image carries `expected_gen` of the host's reading, so without a rule it replaces write 2 (published after
the shrink): the apply answers OK (`design_newer_image`, image arm). Rule: relabel only if neither the standing image nor
any live span has a `content_epoch` newer than the record's captured one; else STALE to the client. Both are stored
(`publish.c:543`-`:550`; the sweep keeps the image's, `tsweep.c:178`-`:181`): no new field. The spans must be read: a
write 2 that is a span leaves the image at e. **Rule:** of a relabelled record only `expected_gen` comes from the host's reading; the span list stays
the **writer's own** `delta_base_n`/`seq` (the existing substitution when no live span remains is unchanged): with it a
span write 2 is refused by the apply too.

### A lane above the row: an existing defect, widened by the repair
**Today's sweep already makes the state.** `efs_meta_apply_trunc_sweep` raises the lane to e+1 and zeroes `max_end` from
a history carried in the command; nothing waits for the member's inode replica. A publication at the new epoch does the
same. A call ReadIndexes the inode group, then the lanes' group (`host_read_inode_lanes_reuse`): if the shrink commits and
the sweep (proposed by the GC pass `host_gc_trunc_pass`, so some time after the shrink) applies between the two and the replica still lags at the second row read, the lane is dropped and the size is
**smaller than both old and new**. It takes a call overlapping the `truncate()` or its sweep. POSIX: `stat()` sees old or
new; `read()` is not short on bytes present under both. Unit `sweep_lagging_row` (real sweep apply), red: 25296896
against 58982400: shown in the apply layer, in one store built by hand, **not on a mount**; how wide the window is on a
cluster was not measured, and the new-epoch publication route has no unit. Own row (number from the lead). The repair adds every shrink's RESOLVE (`stat_lagging_row`, red).

The row is **K628**, repaired by the same lines as K121, which widens it to every shrink. `attr.c` and `tsweep.c` are
identical in 1.0.1 (`156e831bb7bd`); its own units on that code (branch `claude/k628-stale-size-unit`, `c9c371980f`, no K121
line), `test_k628_lane_above_row` (sweep) and `test_k628_new_epoch_write_above_row` (a `write()` at the new epoch), ask that `stat()` answer the size before, the size after or
nothing. A `read()` on a mount ends at that `st_size` (`read.c` 2741, 2771).

**Cure (ruled).**
- The one shared place: the library (`efs_meta_apply_getattr_rev`, which cannot ReadIndex) answers `EFS_ERR_BUSY` for a
  **file's** lane above the row; the host's shared stat read then does one fresh ReadIndex of the inode group, **taken
  after the lane's stamp was seen**, and reads row and lanes again. Again only if a lane's epoch rose again, within the
  request's end; else BUSY inside (the mount asks again, no new errno) and one rate-limited line with inode, lane and both
  epochs. Never a size.
- The retry must take the inode group **out of `covered`**, or the operation's own mask skips the ReadIndex and it reads
  the same store again. Unit with `covered` set: **not written**, the helper it slices does not exist yet; it goes with
  the code, red first.
- Directories are left out: a removed directory's lanes are `UINT64_MAX` (`rows.c:279`) and `fstat()` on an open removed
  directory must not end in BUSY. `attr.c` already tests the epoch only under `!is_dir`. Unit for it: **with the code**.
- Storm cells count detections, extra ReadIndex calls per shrink and BUSY answers reaching the mount.
- The tsan entry of this read path is green before the head goes to fable.
- **No apply path decides anything from the other group's rows** (grep of `meta_apply`), so members do not differ.
- Mounted cell: **NOTRUN**. `EFS_FAULT_GROUP_APPLY_FILE` holds a member's apply of one group, but then the call's own
  ReadIndex of that group waits for it instead of reading stale. The state needs a pause between the inode row read and
  the lane ReadIndex; no hook has one (by source). Adding that hook is part of the code.

### Writers of a file lane's `fenced_epoch` (with the second reader's list, `512c946f8be4`)
The premise: each takes an epoch the inode entry has already committed. `rh` = `src/server/raft_host.c`.

| writer | epoch from | why committed first |
|---|---|---|
| publication adoption `publish.c:402/412` | row epoch, or an older uncut one | rh 31511 after ReadIndex, rh 31734, rh 31461-31473 |
| bootstrap-lane `chunk.c:407/413` | that row's epoch, maybe older | only proposer rh 31585 |
| lane activation `lanes.c:648` | captured authority epoch | the inode PREPARE refuses unless equal, `lanes.c:614` |
| sweep `tsweep.c:95/109` | history entry written by the truncate's decision entry | GC pass reads the applied row and history, rh 14285 |
| append capture/execute `append.c:838-843`, `1012-1017` | row epoch | ReadIndex of both groups, rh 25130-25167 |
| utimens `mtime.c:50-53`, `111-112` | row epoch | ReadIndex of both, rh 25408-25410 |
| new RESOLVE stamp, **COMMIT only** | captured + 1 | the inode entry writes the row and COMMIT in one batch; RESOLVE follows it |
| RESOLVE ABORT | raises nothing | |

Without a proposer, left as they are in 1.0.2 (removal is a later piece): `efs_meta_apply_content_fence` (`lanes.c:162`),
the fence PREPARE (`lanes.c:316`, reachable from apply at `txn.c:1204`), `efs_meta_apply_epoch_fence` (`attr.c:430`).
My own list had only sweep, publication, RESOLVE and the `lanes.c` calls; bootstrap, activation, append and utimens are
theirs and change nothing in the premise.

| consumer | with the lane at e+1, row e | wrong result? |
|---|---|---|
| `stat()`; sizes in LOOKUP, path lookup, SETATTR/`truncate`, `utimens`, `link`, `rename`, `unlink` replies: **through `host_read_inode_lanes_reuse`**; `hold` has its own ReadIndex (rh 21157), so it is its own path | lane dropped | **yes**: the mount caches it |
| `read()` end of file, `lseek(SEEK_END)` | the mount's cached size (`read.c` 2741, 2771); GETCHUNKS carries no size and ignores the lane stamp (`chunk.c:329`) | **yes** while the mount holds the low size (below); only a sweep landing inside one request could omit records |
| `O_APPEND` offset (`efs_meta_capture_append`) | BUSY | no (unit `sweep_lagging_row`: -13) |
| second `truncate()`, EXTEND or SHRINK (`resize_file`) | the client's cached size | no: it cannot commit on it, epoch e never passes `append.c:354` once e+1 is there, so it looks again |
| `fallocate()` | extends to an end the small size does not cover: the `truncate` is STALE as above; `KEEP_SIZE` with an end inside both sizes but past the small one answers EOPNOTSUPP | **yes**, the errno (by reading, `ll_fallocate_run`) |
| `efs_meta_apply_size_floor` via `host_pub_cut_from` (own path) | a lower floor | no: the cut runs only when a record is already lost, so the answer is STALE or an error (rh 34291, 34378), dropped units are never proposed, the receipt says APPLIED only for OK, and the mount keeps them dirty (`write.c:4045`). The one discard is D86's final refusal, which returns EIO (`write.c:4385`). No `fsync()`/`close()` 0 over unstored bytes |
| `efs_meta_apply_row_floor` via `host_pub_narrow` (own path) | a lower floor | no: too low leaves a claim as it was, and a lowered claim still covers its record (rh 33590). A REPORT without a publication id is refused a set (rh 33667); no 1.0.2 client sends one: the only NULL sender, `efs_client_rpc_report_dirty_raft` (`inode_rpc.c:5345`), has no caller |
| `efs_meta_pack_candidate` | cannot reach the state | no: it reads lane 0 only, on the row's shard, same log as the row; the packer takes files with no other lane |

So the pack candidate and the floor need no rule of their own. No apply path reads a computed size (grep of `meta_apply`). The member's stat cache cannot serve the low size after catch-up (`attr.c:100`, `kv_lsm.c` 1350-1370).
`size_floor`, `read()`, the stat cache and `resize_file` are the second reader's traces, source only. **Not checked:** a
snapshot installed into an open store against that stat cache; K280's `truncate_same_size_own` with a cached low size.

**How long the mount keeps a low size (K628).** The kernel keeps no attributes (`attr_timeout` 0, `ll_run.c` 117, 148),
so each `stat()` asks a member (`getattr.c`, `efs_client_rpc_getattr`). The mount's row takes the reply's size, and any
later reply with a larger size replaces it: `grow`, no epoch or revision guard (`ops.c` `adopt_rpc_inode`, 1425-1475). No
timer expires it. It is replaced by the next GETATTR or LOOKUP reply for the file; a `read()` that comes up short asks
once (K187). So a program sees it for as long as the member it asks is behind, plus `read()`s of an already held low row
up to that one extra ask. The mount adds no bound of its own; the lag was not measured. No unit (the harness would be
most of `ops.c`).

**The moved revision** (RESOLVE moves it once more at every shrink), the second reader's table, source only at
`512c946f8be4`: no program call is left with nobody looking again.

| operation | compared | who looks again | bound | at the end |
|---|---|---|---|---|
| `truncate`, `ftruncate`, `O_TRUNC` | `efs_meta_apply_truncate_precond` (`append.c:354`: revision, epoch, size) | the mount's `resize_file` loop, new identity | K510 request end, renewed while the tuple moves | EIO |
| growing `fallocate` | same | same loop | 8 s | EIO |
| `unlink`, one-link file | `host_victim_check` (rh 26934: revision, size) | mount's unlink loop, fresh LOOKUP | caller deadline, else `EFS_IO_TIMEOUT_MS` | EBUSY |
| `rename` over a one-link file | same | `efs_client_rename_at` | 8 s | EBUSY |
| `rmdir`, rename over a directory, `link` | no revision | | | |
| `chmod`, `chown`, `utimens` | none; lane ahead is BUSY, resent | setattr loop | while the file moves | EIO |
| append capture, set commit | no revision compare | | | |

**Other callers of `getattr_rev`/`getattr` once it answers BUSY for a lane above the row:**

| caller | verdict |
|---|---|
| `query_catalog.c:472`, `query_disk.c:902`, `query_disk_incremental.h:345` | BUSY is right: they hold no ReadIndex and already give up with BUSY on an unsettled cross-group record (`refuse_coord`); the next snapshot builds. Today they would publish the wrong size |
| `sim_raft_getattr` (`sim_raft.c:1295`) | **changed with the code**: it mirrors the host read, so it takes the same one ReadIndex and reads again |
| `src/bench/*` (`getattr_cached`) | one store with no lag; BUSY unreachable |

Cache only, never an error: `read.c` 2593/2640/2690, `delegation.c`, `release.c:248`. `efs-mgmt raft-unlink` and
`raft-rename` send once. Storm cells: beside a `truncate()` loop on another mount, count the extra looks and the longest
`unlink()` and `rename()` over a one-link file, base against repair. **An EBUSY the base does not have is a stop.**

### One transaction id, another epoch
Never. A set's id is its mint time plus a hash of session, publication id, inode and every packed record except the
host-time bytes (`host_pub_unit_txn`); `content_epoch` and `expected_gen` are in the hashed bytes. So a relabelled set is
a **new** transaction and the stage compare never sees two epochs under one id. PUT tickets still allow one publication.

**A dead coordinator's parked PREPAREs**, when the resend crosses a shrink, are no longer aborted by the repeated id
(K43). The K148 early path does not apply (a publication id names no issuing node). The recovery thread does:
`host_txn_recover_pass`, every 1 s on each group's leader, takes a shard whose PREPARE mark is 5 s old
(`HOST_REC_AGE_NS`) and records whose id time is 5 s old, decides ABORT and resolves every part. By those constants about **6 s** (a new leader starts its marks
at its election, so 5 s after it); the resend is BUSY meanwhile and the client's budget is 30 s (`write.c:1581`). By source:
no new EIO unless recovery takes over 30 s. K106 once
measured 29 to 30 s when recovery sat behind the reclaim step; it has had its own thread since, and no measurement after
that was looked up. The case may be narrower: `truncate_lazy` finishes standing publication pins before its capture
(which set shapes take an inode pin was not checked). If the group has no leader for longer, no pass runs, but no publication can apply either: the client's write ends
as it would without the repair (rh 12808: the pass runs on the group's leader). **Not measured**; the mounted cell with a coordinator killed after
PREPARE, across a shrink, times `fsync()`.

**The second attempt ends** (last cases of `test_truncate_read_reuse.py`; they pass with `by_receipt` patched in for the
run, and fail on today's handler): a receipt that stands is answered by the early read (`ino` 0 answers STALE), one
precondition call; a receipt reclaimed between the two attempts meets the moved tuple and ends STALE, two calls.

**What protects a relabelled record** (`test_k121_repack.py`, ticketed). Write 1's late record admitted after write 2:
with the epoch rule it is refused; with the rule left out, a late **image** and a late fold **replace** write 2
(`rc=0`), a late **span** is still refused by the pack's `span-base` compare (rh 31627), with write 2 an image or a span.
Write 2 landing between pack and apply: K122 `late_image` (`publish.c:383`) refuses an image and a span alike, since
write 1's ticket is older than write 2's publication. A span gets no `expected_gen` compare. `design_newer_image` is
unticketed; its ticketed twin is the image arm here.

### The member's pack (`tests/test_k121_repack.py`, Mac and fcstor004, real pack and apply)
Red today: relabel of an uncut record; the relabelled image being conditional with another writer's span in place; repack
after the stamp's STALE with a cached row (the code drops the cached row and reads again, else it relabels to the old
epoch each time). The third hands the stale cached row back in itself: it goes green only if the pack refreshes it; a
repack loop in the REPORT handler needs that handler sliced. `host_publish_authority` already judges by claim **and** whole
chunk. Passing today, to be kept: a cut record; an uncut claim in a cut chunk (the relabel takes the stricter
test, claim and whole chunk); write 1, truncate, write 2, write 1's late record, as image and as fold. **Not written:** a
set over both groups with one cut record (set relabel is new code; the pack judges one record).

The own group as today (`design_own_cut_chunk`): an old record claiming below the cut in the cut chunk applies, and its
epoch keeps every byte past the cut masked. No row from it.

### Conditions for the code (fable's f to j, then the lead's)
- **f** For one record and shrink the other group never accepts what the inode group refuses (the two cut cases above);
  the own group's uncut claim in a cut chunk is `design_own_cut_chunk`, nothing past the cut readable.
- **g** The repack reads the row fresh and repeats only when its epoch rose since the last try, within the request's
  deadline; anything else goes back to the client. Fault-build counter or line. Unit: a shrink between every pack and apply
  ends STALE or BUSY and does not spin under the host mutex (**to write with the code**).
- **h** Mounted: append with `fsync()` on an other-group lane beside shrinks, bytes and size on a second and a fresh mount,
  write 2's bytes read on the fresh mount, no EIO; `stat()` in a loop sees only old or new sizes. May be a storm arm.
- **i** Storm cells: replays and re-uploaded bytes per shrink, base against repair, beside the refusal counts.
- **Head condition, parked PREPAREs:** in the mounted cell with the coordinator killed across a shrink, `fsync()`
  returns 0 within 30 s. Until then the 6 s rests on constants.
- `test_k121_repack.py` goes into the make list with its budget in the code commit (it is red now).
- **Mutation (newer-epoch rule):** one build with the relabel and without the rule, where the pack unit **and** the mounted
  cell (write 1, truncate, write 2, write 1's late record) are red, output kept on this page, then green with the rule; the
  same for the set over both groups with one cut record.
- **j** Head: the reds green by product code, not by design cells; pack units red first; raft and server sanitizer
  entries; K106/K109; K208's three tests; `tests_for` meta, raft, server by name; cells 1, 3, 4 at their red counts or
  more.
- One transaction prepared by 1.0.1 and resolved after the upgrade keeps the old window.

Units at `5280541f88` on the new base, fcstor004: `test_meta_apply` red are the four named below, `stat_lagging_row` and
`sweep_lagging_row`; the K121 case of `test_truncate_read_reuse.py` is red and K510's cases pass; the pack has its three
reds. The invariant holds at the end of every shrink order cell (`order_unconditional_span` has no shrink and writes a
later epoch by hand, so it is excepted).

## Mounted cells on the base (`scripts/evidence/k121/cells.py`)
`b064b9f6db` (base `72a451bd8f` plus units), fcstor004, three members on loopback, TCP, `make EFS_FAULTS=1 efs-fuse efs-mgmt
tests/faults/efsd`, private libfuse 3.18.3, stores on `/data1/07`. Run: `python3 scripts/evidence/k121/cells.py ARM` with
`EFS_STORE_ROOT`, `EFS_MOUNT_ROOT`, `TMPDIR`, `EFS_EVIDENCE_PORTS` set; `K121_KILL=leader` for the second `coord` arm.

| cell | result on the base |
|---|---|
| storm, 20 rounds each | BASE: `unlink()` no error, longest 0.07 s; `rename()` no error, longest 0.08 s; 719 shrinks applied; 0 truncate looks and 9 unlink/rename looks refused (0.13 s / 0.39 s and 18 in an earlier run) |
| late record | **NOTRUN**: the `truncate()` recalls the writer and write 1 is published before it returns |
| coordinator killed, follower and leader | **NOTRUN**: `fsync()` 0 after 1.6 s, as the `truncate()` applied: the resend did not cross the shrink |
| k628 | **NOTRUN**: 415 shrinks, 62551 `stat()`, no wrong size; no hook holds the state |

Two things this changes. **Condition D's mounted red** (rule left out) may have no mounted order: in the plain form the
recall publishes write 1 first, and a record held after its pack is refused by `late_image` with or without the rule. A
client-side hold before the PUT ticket's admission, with the recall answered, would be needed; whether that is reachable
in a release build is not established. The **coordinator head condition** needs a hold that keeps the resend until the
shrink has applied. Detections and extra ReadIndex calls have no counter yet: the code adds one.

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
- Every `EFS_TXN_EXCL_VALUE` PREPARE compares the row that stands with the expected image byte for byte, absent
  included (`txn.c:539`-`:544`): the orders above rest on this. What only the `_ONCE` kinds also check
  (`prepare_once_check`) is that the **new** value is a legal step from the expected one; the truncate's pins are not
  `_ONCE` (`raft_host.c:28743`), so the stamped value is accepted and the change is the proposer's.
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
