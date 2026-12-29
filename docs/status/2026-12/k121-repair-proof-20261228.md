# K121 (1.0.2): proposal A, what source and units show

Ruled: stamp the other group's lanes in the shrink's pins; the host packs an uncut other-group record at the row's
current epoch and judges and packs again itself when the stamp refuses it. Lines are of `f6cfa91a19`
(`claude/102-decided` has since moved to `ddd13a71f3`).

**Read the amendment first.** Verdict: **point 1 does not hold as ruled**: the apply reads the epoch in one compare, and a set needs a rule of its own.
**Point 2 holds by source for pinned lanes**; the units cover part of the table (gaps listed under it).

## Amendment: replayed truncate, newer-epoch images, the invariant (`5280541f88`)

Where this differs from the sections below, this holds. The product code came after (see the section "The head" below).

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
  the same store again. Unit with `covered` set: in `test_truncate_read_reuse.py`, over `host_stat_lane_above`.
- Directories are left out: a removed directory's lanes are `UINT64_MAX` (`rows.c:279`) and `fstat()` on an open removed
  directory must not end in BUSY. `attr.c` already tests the epoch only under `!is_dir`. Unit: the removed-directory
  block of the split/hashed directory test in `test_meta_apply`.
- Storm cells count detections, extra ReadIndex calls per shrink and BUSY answers reaching the mount.
- The tsan entry of this read path is green before the head goes to fable.
- **No apply path decides anything from the other group's rows** (grep of `meta_apply`), so members do not differ.
- Mounted cell: `EFS_FAULT_GROUP_APPLY_FILE` alone cannot hold the state (the call's own ReadIndex waits for the held
  group), so the code adds `EFS_FAULT_STAT_LANES_HOLD_FILE`, a pause between the row's read and the lanes'. Results
  under "The head".

### Conditions for the code (fable's f to j, then the lead's)
- **f** For one record and shrink the other group never accepts what the inode group refuses (the two cut cases above);
  the own group's uncut claim in a cut chunk is `design_own_cut_chunk`, nothing past the cut readable.
- **g** The repack reads the row fresh and repeats only when its epoch rose since the last try, within the request's
  deadline; anything else goes back to the client. Fault-build counter or line. Unit: a shrink between every pack and apply
  ends STALE or BUSY and does not spin under the host mutex: the K121 block of `test_k165_report_wait.py` (the loop is
  outside the mutex; once per rise of the epoch, within the request's end).
- **h** Mounted: append with `fsync()` on an other-group lane beside shrinks, bytes and size on a second and a fresh mount,
  write 2's bytes read on the fresh mount, no EIO; `stat()` in a loop sees only old or new sizes. May be a storm arm.
- **i** Storm cells: replays and re-uploaded bytes per shrink, base against repair, beside the refusal counts.
- **Head condition, parked PREPAREs:** in the mounted cell with the coordinator killed across a shrink, `fsync()`
  returns 0 within 30 s. Until then the 6 s rests on constants.
- `test_k121_repack.py` is in `test-slow` with its budget (no new line in `test` or `test-long`).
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
(The original loss's mounted red and green came later: "The original loss on a mount" below.)

## The head (`claude/102d-k121`, base `claude/102-decided` `ced9470a7e20`)
Commits in order: K628's cure `c71f9f1cda` (`5f21271b64`, `583d50a597`), the RESOLVE stamp and by-receipt rule
`dfbdf3013c` (`c1cdcecbdd`), relabel and repack `dbaea22673`, then tests only (`4cd1e3d074` to `4dda7b3617`). The product
source is that of `dbaea22673`. fcstor004, stores `/data1/07`, ports 24700-24799.

**Units** at `dbaea22673`: `test_meta_apply` 0 failures, `test_sim` OK, `k547_lane`, `k335_decided_lock`, `k121_repack`,
`truncate_read_reuse`, `k165_report_wait`, `k165_pin_source`, `k161`, `k497_second_copy` PASS.

**Mutations of the pack** (`test_k121_repack.py`), red output kept:

```
newer-epoch rule left out:   RED  write 2 stands: late image
                             RED  write 2 stands: late fold
                             red=2
mixed set not relabelled:    RED  a mixed set's own-group record is relabelled
                             red=1
```

**Static check** (`test_truncate_read_reuse.py`): a planted caller of `efs_meta_apply_epoch_fence` in `raft_host.c` turns
it red with "a lane fence has a new caller: a lane's epoch rises only after the inode entry committed", and so does a
planted `EFS_TXN_CONTENT_FENCE` constant (a PREPARE builder). It reads `src/**/*.[ch]` with comments stripped.

**Mounted K628** (`cells.py k628`): group 0's apply held on a follower while `fstat()` is paused between the row's read and
the lanes'; `truncate()` from another mount; then `pwrite()` at the size returned and a read on a fresh mount.

| build | `fstat()` answered (before 8650752, after 8520680) | bytes below the new size changed |
|---|---|---|
| repair | 8520680, `stat-lane-above ... lane_epoch=1 row_epoch=0 ... detections=1 readindex=1` | 0 |
| detection switched off (`if (above && 0)`) | **100** | **10** |

`fstat()` goes to the member that answered the last one, so the cell moves both leaders off it between the two calls.
Second arm, an `fstat()` begun after `truncate()` returned, the follower's apply of one group held: on both builds it
answered the new size. With group 2 held it paused on the follower, so the follower served it, and waited for its
ReadIndex; with group 0 held it was not served there, which shows nothing about the follower. `cells.py sizes`, a loop of
63677 looks beside 340 shrinks, saw no size that was neither (repair only).

**Other mounted cells.**

| cell | result |
|---|---|
| storm, head | `unlink()`, `rename()`, `chmod()`, `utimens` beside a `truncate()` loop: no errno; longest 0.13 / 0.13 / 1.72 / 1.11 s; 2727 shrinks; 0 truncate looks and 20 unlink/rename looks refused inside; no detection, no repack |
| storm, base, same host | no errno; longest 0.07 / 0.39 / 1.13 / 1.06 s; 2755 shrinks; 0 and 10 (one run each: the longest call is one sample) |
| append, base and head | 1144 `append()` with `fsync()` on each, 220 / 240 shrinks, no errno, both mounts read the same bytes, **0 chunks replayed on either**: `truncate()` recalls the writer first, so no record crossed a shrink |
| late record (base); coordinator killed (follower and leader on the head) | **NOTRUN** as before: the order was not met |

**Replays turn into repacks** (`test_k208_shrink_beside_fsync.py`, run by hand, one base run, two head runs; writer's
stale rounds / chunks replayed):

| sub-cell (shrinks in the sub-cell, head 2) | base | head |
|---|---|---|
| storm first (228) | 1 / 8 | 0 / 0 |
| storm mixed (230) | 6 / 48 | 0 / 0 |
| burst (30) | 2 / 16 | 0 / 0 |
| `report-repack` lines in the member logs | 0 | 5 in each run |

So relabelled and repacked records do occur on a mount, and the client replays nothing there. The test's own guard asks
for stale rounds, so on the head it says "the cell tested nothing" for every sub-cell (on base for `single`, `large`,
`storm over`, `chunk`, and `burst` under its floor); it raised nothing else. It is in no make list. What bytes a relabelled
record left is checked only by that test's own reads; no cell aims a relabel at another writer's later bytes (units do).

**Sanitizers**, product source of `dbaea22673`: ASan 14 entries PASS (`meta_apply`, `sim`, the report-wait, report-loop,
K190 and W155 report entries); TSan 9 entries PASS (those that have a TSan form).

**Existing truncate tests** on the same build (`make EFS_FAULTS=1 all tests/faults/efsd`):

| test | head | base `72a451bd8f`, same host and build |
|---|---|---|
| `k121_recapture`, `pin_recovery`, `dup_entry`, `decision_rows`, `fwd`, `log_counts`, `late_entry`, `k208_epoch_wait`, `k208_old_epoch_set` | PASS | not run |
| `k121_late_truncate` slow, overwrite / fenced | **R** / **B** with the taught `judge()` (first read E: [why](#why-late_truncate-ended-e-and-what-it-can-prove)) | the same |
| `k121_late_truncate` session | B (late copy refused) | B with the taught `judge()` |
| `k208_shrink_beside_fsync`, new expectation (now in `test-slow`) | **PASS** twice: 0 stale rounds, 5 and 8 `report-repack` lines, bytes right | **FAIL** twice: 4 and 9 stale rounds, no `report-repack` line |

No TSan
entry reaches `host_stat_lane_above` (the state needs the pause hook); its counters and rate stamp are atomics, by reading.
K106, K109 and the
`tests_for` lists were not run: the whole lists run on the joined head.

**Carried by source only** (to the K row by name): how long
a mount keeps a low size; K628's new-epoch `write()` route on a mount (unit only); the by-receipt rule on a mount (ruled: units only,
below); per-record refusal counts and times.

The test did not get its own commit: it went in with the `judge()` change (`43a29798ca`), and no rebase. Its zero-stale
expectation rests on two runs and one more under a time-bounded repack loop. The `k208` pair is the mounted red and green for the repack: the same shrinks, refused and replayed by the client on the
base, packed again by the server on the head (fcstor004, `cells` tree = base, three members and two mounts, TCP).

Linux (`fcstor004`): `test_k121_repack.py` PASS, the five set arms as on the Mac; `k208` PASS in 23.9 s.

## Why `late_truncate` ended E, and what it can prove

K510's receipt probe (`raft_host.c`, before any pin or entry) answers the released copy: it logs `truncate answered from
receipt` when the session holds, and refuses a revoked session with rc=-27 and no refusal line. `judge()` knew neither, so
a run with the data intact read E. The B results on fcstor005 are from before that probe: the call then failed at 8 s and
the released copy reached the state check. Since K510 the client's second copy commits at 8 s, so this arm cannot reach
the state check. With `judge()` taught the two lines (self-test, 11 cases), head: `slow` R, `fenced` B, `overwrite` R.

**This arm cannot reach the by-receipt rule on any tree.** That rule needs a receipt to appear between the probe and the
capture of one call; the arm releases its copy long after the commit. A mounted red and green for it needs a test hold
between the two (a new fault hook, product code under `EFS_FAULTS`). **Ruled: no hook.** The by-receipt rule rests on its
units: `design_replay_ruled`, and the K121 case of `test_truncate_read_reuse.py` on the real handler, which goes red
(assertion `!k121_pins&&!proposals&&...`) with the `if (by_receipt)` block taken out of `raft_host.c`. **No mounted run; it
protects against an order that only the stamp makes harmful** (the base has no stamp, so the same order cuts nothing there).

## The original loss on a mount: red on the base, green on the head

`scripts/evidence/k121/arms.py` with `hooks.py` (cell 1 of `k121-late-shrink-hides-publish-20261228.md`, branch
`claude/k121-mounted-arms` `ee58f75126`; the script here also prints `report-repack` lines). fcstor004, three loopback
members, two mounts, TCP, `EFS_FAULTS=1`, private libfuse 3.18.3, ten runs within six minutes, head and base mixed.

| build | source plus `hooks.py` | efsd / efs-fuse (md5, first 12) |
|---|---|---|
| head | `fe45801e27` | `36ce0b4dc113` / `93042c0ec622` |
| base | `ced9470a7e20` | `df0a5f170a94` / `6eae1eb25bcf` |

The arms: `B` (held before the capture) and `B-propose` (after it), `K121_J` 1 and 3 (the other group's lanes, chunk 65 and
67), `K121_GAP` 0.3 and 1 (REPORT released that long after the shrink applied). In all ten runs `truncate()` failed EIO at
30 s, the REPORT was packed before the shrink applied (45 to 62 ms before) and applied after it.

| build | runs | the held record | client | fresh mount (`st_size`; the bytes) |
|---|---|---|---|---|
| head | 8 of 8 (both arms, both lanes, both gaps) | STALE (`report-split ... rc=-14`) 0.3 or 1.0 s after the apply | `replayed=1`, `fsync()` 0 | 8539680 (lane 1) or 8801824 (lane 3); there |
| base | 2 of 2 (`B` lane 1 gap 0.3; `B-propose` lane 3 gap 1) | applied (`rc=0`) | no replay, `fsync()` 0 | 786532; **gone** |

No sweep made that STALE: in no head run is a `history-retire` line earlier than it; where the run has one it is 1.2
to 2.0 s later (one head run ended before any). After the replay each head run's client prints one `report rec ... rejected
unowned staging observation ... (putid miss)` line, the base runs none; traced under "The putid miss line after the
replay".

By reading, the written chunk lies past the cut, so the head's answer is STALE and a client replay, not the server's repack
(`report-repack` in none of the logs). Not in these runs: a chunk below the cut (next sections), RDMA.

```
# from a tree of the commit: python3 scripts/evidence/k121/hooks.py .  then
make -j4 EFS_FAULTS=1 FUSE_ROOTS=$HOME/efs/libfuse tests/faults/efsd efs-mgmt efs-fuse
# EFS_STORE_ROOT, EFS_MOUNT_ROOT, TMPDIR, EFS_EVIDENCE_PORTS set
K121_J=1 K121_GAP=0.3 python3 scripts/evidence/k121/arms.py B          # also J=3, GAP=1, B-propose
```
Logs and stores kept: fcstor004 `/data1/07/k121arms-20261228/tmp-orig`, run lines
`/tmp/efs/runs/k121arms2/orig.txt`.

## The `putid miss` line after the replay (tree of `eafb1a0118`, fcstor006)

Traced with the prints of `scripts/evidence/k121/miss_print.py` over the hooked tree: `arms.py B` (`K121_J=1
K121_GAP=0.3`) and `B-propose` (`J=3`, gap 1), both PASS. In each client log, in order, on one thread:

```
K121 send ino=5532 ci=65 gen=f7eea513f47ae938 rc=-14 sync=1      the held record, refused STALE
K121 send ino=5532 ci=65 gen=b7598ee0e94b0027 rc=0 sync=1        the replay's new object, committed
efs: report rec ino=5532 ci=65 rejected unowned staging observation ... (putid miss, n=1)
K121 miss ino=5532 ci=65 dirty=0 stalled=0 snapshots=0 owned=0 keep=0 object=b7598ee0e94b0027/6 committed=b7598ee0e94b0027/6 snap_seq=6 wend=0
```

- **Which record:** the written chunk (65, and 67 in the other run), named a second time by a later builder pass of the
  same client.
- **Why no put identity:** the OK of the REPORT just above dropped it (`putid_drop_snapshot`), and the cache entry's
  object is that committed one, so `dcache_object_of` does not name it either. By source, the mark is the one the
  replay's own PUT set (`write.c` 7633, in `dcache_put_now_budgeted`) after this round's snapshot was taken.
- **What becomes of it:** `report_retry_without_identity` sets the mark again only if `dcache_pending_of` holds (dirty,
  stalled, snapshots, writer-owned or an unpublished object); none holds, so nothing more is sent for it.
- **Why `fsync()` 0 is right:** the object holding the written bytes (`seq` 6, the newest snapshot) was answered `rc=0`
  before it returned, and a fresh mount reads them. A chunk with unsent bytes meets the `dcache_pending_of` test and
  keeps its mark, so this path does not drop them. The claim for other states of the entry rests on that test, not on a
  run.

The eight head logs of "The original loss on a mount" agree (kept on fcstor004,
`/data1/07/k121arms-20261228/tmp-orig/k121-B-*/c/w.log`): each has one line, `n=1`, non-zero `nodes=`, `ci=` the replayed
chunk (65 on lane 1, 67 on lane 3). They do **not** by themselves show that the REPORT answered OK first: the member's
`report pub ... rc=0` is the pack's result, and the refused first REPORT printed it too. The OK before the line is shown
by the two traced runs above (`K121 send ... rc=0`). No K208 log of the base was kept.

**Can OK cover a record that was left out** (source, lines at `eafb1a0118`). A REPORT reply is one status, not one per
record (`report_send_records`; part of the set sent and answered OK is turned into STALE there); on OK the mount retires
every record it sent (`write.c` 4301). On the paths read, a record reaches OK without a publish command of its own only:

- when its ticket is already `PUBLISHED` (`raft_host.c` 32030, 32048; a mapping that names the object under an
  unpublished ticket is `PROTO`, 32056);
- when its inode is gone: pack turns it into a command that rejects the ticket (32061, `HOST_PUB_F_REJECT_GONE`), and
  the row cache passes over it if it captured no FileID (34102-34107; with one it is STALE).

A record refused at pack or in the activation pass (34172, 34270, 34338), at apply (32309-32332) or lost with a unit
(34453) makes the answer STALE (34471); resolve returns that verdict or BUSY. A REPORT with no chunk records answers OK.
A third case of the same deleted file: at apply, `NOT_FOUND` counts as OK (`apply_report_publish_cmd`, "the same
historical no-op"). Otherwise that apply keeps the first non-OK verdict over all records of the entry.

The three paths first marked not read:

- **Replay of a stored receipt.** A receipt is keyed by session, epoch and report id, not by the records, and one whose
  outcome is `APPLIED` (an earlier run of that id answered OK) answers OK without reading them (`receipt.c`,
  `efs_receipt_run`). The mount mints an id for each set (`write.c` 3798, after an aborted one 4028, after every rebuild
  4166) and sends the whole set in one RPC (`report_send_records`), so a resend under one id carries the same set.
- **The leader's verdict for a forwarded batch.** A refusal comes back as the submit's `rc` and ends the batch
  (`host_propose_impl`, `host_pub_batch_propose`). On OK the reply's index and term are kept and this member reads its own
  apply ring as for a local batch; a REPORT only publishes to a group this member hosts (`host_pub_pack` answers
  `NOT_PRIMARY` otherwise), and a missed or overwritten slot is STALE.
- **Kept units.** A unit marked `keep` stays out of the batch (`host_pub_place`) and is published as a set: a STALE set
  counts in `lost`, as do the later records of a split set whose earlier one was lost and the file's later kept sets; any
  other failure is the REPORT's `rc`. In a wave, each set that finds an ABORT counts in `lost`; a failed RESOLVE answers
  its error, not OK. Inside `host_pub_set_settled` (read since): it never turns a failure into OK. Anything but PROTO or STALE comes back
unchanged, with no ABORT proposed; on PROTO or STALE it proposes the ABORT (result ignored) and answers STALE, or
`REPORT_ABORTED` only after reading a recorded ABORT behind a ReadIndex. A set reaches COMMIT only when every PREPARE
verdict was OK (`host_pub_unit_commit`). The body of `host_txn_commit_ex` was not read for this.

## A chunk below the cut on the other group's lane

`arms.py` with `K121_BELOW=1` (write at chunk `J`, below the cut; lanes 1 and 3 are odd, so their shard is in the group
that does not hold the inode). fcstor006, same hooked tree, both PASS: `fsync()` 0, the bytes on a fresh mount.

- `B`, `J=1`, gap 0.3 (the server's repack did the work): `raft-host: report-repack ino=4596 nrec=1 epoch=1`, after
  `report-phases nrec=1 total_us=365144 ... rc=-14`; the client's one send answered `rc=0`, no `report-stale` line. The
  repack line names no chunk; the lines either side of it do: `report pub ino=4596 ci=1 sz=151072 rc=0` at 03:34:57.081
  before and at .082 after, and the client's `send ino=4596 ci=1 ... rc=0`.
- `B-propose`, `J=3`, gap 1: **no repack.** The first pass spent 1,067 ms in the hold, past the repack's limit of
  `HOST_READ_TRIES x HOST_TICK_US` = 400 ms from the request's arrival, so the record went to the client: `report-stale
  ... replayed=1`, then `rc=0`. The limit is as designed; a REPORT older than 400 ms costs one replay.

K208's mounted green does not show this: its `report-repack` line names no chunk or lane, and its logs were not kept.

## Source answers for the second reading (lines at `eafb1a0118`)

- **The content-fence writers in `lanes.c` cannot lower a fence.** Both demand `epoch == expected_epoch + 1` (102, 226)
  and that the stored fence equals `expected_epoch` (142; 266, with the lane's `seq`), so each only raises it by one; the
  prepare also compares the exact old bytes. No server code calls either today: the apply of a fence prepare
  (`txn.c` 1204) is the only product reference, and only tests encode one. The third write of a lane fence, lane
  bootstrap (648, which the server does send), demands a present lane's epoch equal the authority's (534) and the
  stored one (628), so it writes the same value, or raises an absent lane's.
- **One member goes out as a plain PREPARE** (`host_txn_batch_close`, `raft_host.c` 23789; a batch of one is refused,
  4145), so the resend rule applies to it.
- **A parked intent's BUSY time, from the constants.** Recovery takes a record at `HOST_REC_AGE_NS` = 5 s, on a pass that
  follows the last one by `GC_LOOP_MS` = 1 s. A shard looked at while the record was still young is armed again for 5 s,
  so the bound is about 11 s plus the decide and resolve commits, with no more than 64 due shards and 32 records a shard
  in a pass. The sweeper skip (`pin_only`, `txn.c` 2613) is for a publication stage pin, not this lane intent. A
  `write()` or `fsync()` has 30 s (`EFS_IO_TIMEOUT_MS`). The coordinator arm measured 7.2 to 8.8 s.
- **A stamp over a lane row of 24 to 48 bytes is not resent** (`efs_meta_pin_stamped` and `host_prepare_resendable` want
  equal lengths, `LANE_VAL`). If its reply is lost the call waits for recovery: the unresent run below answered
  `ftruncate()` 0 after 8.0 s. `pack_lane` writes `LANE_VAL` only, so a freshly formatted cluster has no such row.

## Runs on this product (source of `eafb1a0118`; `src` and `include` unchanged since)

fcstor006 (mounted, three-member loopback clusters, TCP, `EFS_FAULTS=1`, private libfuse 3.18.3, stores under
`/data1/07/k121s-20261228`) and fcstor012 (no-mount work). Trees from `send-src.sh`; runs in
`/tmp/efs/runs/k121s-20261228` on each, kept.

| what | result |
|---|---|
| `tests_for` of `meta/meta_apply`, `server/raft_host`, `sim/sim_raft`: 277 commands without a mount by the selection | 274 exit 0 on fcstor012; K168's count (fixed) and `test_k122_same_chunk.py` twice (below) |
| the same subsystems' 97 mounted commands, one at a time | 96 exit 0; `test_k211_turn_content.py` red, known ([K388](../k/K388.md)) |
| `test_k122_same_chunk.py`, plain and `multi2`, on fcstor006 | PASS, longest call 0.88 s (bound 1.00) and 2.01 s (bound 8.00) |
| `test_k168_hint_writers.py`, fixed, on fcstor006 | PASS (253 sinks) |
| `tsan-check`, entries that use the touched files | PASS 35 of 35 (fcstor012), 20 of 20 binaries and 20 of 20 mounted (fcstor006) |
| `asan-check`, the same | PASS 44 of 44 (fcstor012), 27 of 27 binaries and 16 of 16 mounted (fcstor006) |
| `cells.py coord`, `K121_SHARED=1`, follower and leader | PASS 4 of 4 |

The sanitizer entries were chosen by what each one compiles or runs; no whole list was run. `test_k122_same_chunk.py`
mounts and was first run on fcstor012, a server-only host, by a fault in the selection; those results are not counted.

## The query catalogue when its `stat()` answers BUSY (K628; by source, not run)

The disk catalogue is the only served one. It calls `efs_meta_apply_getattr` over a pinned snapshot, in `nodes_build`
(full build) and `incremental_nodes`. A lane above its row asks one read index, reads the same snapshot again and answers
BUSY.

- **The build fails as a whole; no file is skipped.** Either loop stops at the first error and returns it; the
  incremental build does not fall back to a full one.
- **Retried with a new capture** after one refresh interval (60 s by default, `HOST_QUERY_T_MS`, counted from the end of
  the failed build). BUSY does not lengthen the delay, and neither faster retry applies: one needs a failed capture, the
  other a pending row found by the preflight. The member logs `query-refresh: rc=-13 ... stage=build`.
- **What the operator sees.** With a published catalogue, the previous listing, exit 0, and on stderr `refresh error -13;
  showing the last available snapshot`. With none yet (first build), "not indexed yet: this directory was created,
  renamed or moved after the published catalog snapshot", exit 75: the text names the wrong reason.
- **Whether a captured snapshot can hold such a lane is not established.** The capture reads both groups' read index after
  the pin and refuses if a transaction row changed; the apply wait of that pair read was not followed to its end.

## Named limits

| limit | unit that covers it |
|---|---|
| a REPORT answered BUSY on the server's path while a lane is above its row (lagging replica) | a shrink between pack and apply ending STALE or BUSY: `test_k165_report_wait.py`; the lagging-lane REPORT path itself: **none** |
| condition D (newer-epoch rule left out) has no mounted red | `test_truncate_read_reuse.py`, "write 2 stands: late image", red with the rule left out |

## The resend of a stamped PREPARE (ruled; lines at `ff64515413`)

A stamped pin over an **existing** lane is sent again: `efs_meta_pin_stamped` (`pins.c` 120) takes exactly the expected row
adopted to a higher epoch, never `UINT64_MAX`; only the lane branch of `host_prepare_resendable` (`raft_host.c` 6487) uses
it. Same bytes on the wire, no new tag.

**No other proposed write has that form** (read, not run): every other `EXCL_VALUE` lane writer also moves a second field.
An append's reservation puts its bar on every lane image (`append_bar_put`, which counts `bar_gen` up; the plan check at
`append.c` 1020 requires it) and sends `_ONCE` kinds; its close and fence paths change a lane only through the same bar
step; an mtime barrier counts `mtime_gen` and `seq` again (`mtime.c` 40-56); a directory's retired lane takes
`UINT64_MAX`, refused by name. The content-fence and writer-resize writers in `lanes.c` run inside apply, not as this
`EXCL_VALUE` PREPARE.

| held-copy `ftruncate()` (`forced_prepare.py <tree> stopped-truncate`, fcstor004, three runs each) | seconds |
|---|---|
| 1.0.1 (`156e831bb7bd` plus two inert fault hooks) | 0.94, 0.72, 0.66 |
| head before this (`dcf0ec758c`'s product) | 8.01, 8.01, 8.01 (the run FAILs: no resend) |
| with the resend | 0.57, 0.80, 0.55 |

`after-abort-truncate` (the second copy held until recovery recorded ABORT): PASS three times; first call 6.5, 7.7, 7.8 s,
the second `ftruncate()` 6 to 7 ms; in one of the three its `open()` waited 5.0 s first. 1.0.1 (three runs): first call 6.4, 7.2,
7.2 s, second `ftruncate()` 7 ms, its `open()` 5.0 s in all three, so that wait is not new.

**Why a late first copy changes no row.** An exact-value PREPARE parks only while the row's bytes equal the expected ones
(`txn.c` 499, `efs_txn_prepare_excl_value`). After COMMIT the lane's fence is above them and no lane write lowers it
(`rows.c` `lane_adopt` only raises; both content-fence writers require `epoch == expected + 1`, `lanes.c` 102 and 226): STALE.
After ABORT the bytes can match and the copy parks an intent, which must end as ABORT:

| who resolves it | what makes a missing decision an ABORT |
|---|---|
| recovery pass, on the member that leads the shard, also after a coordinator leader change | `host_txn_recover_one` (`raft_host.c` 12656) proposes DECIDE ABORT to the coordinator group and resolves with its answer. A retired decision answers from its tombstone (`dec_lookup`, `txn.c` 1500); one reclaimed below the floor is STALE and the intent is dropped, never applied |
| a reader meeting the intent | `host_txn_coord` (`raft_host.c` 9035) reads the coordinator group after a read index. No decision is "undecided", ask again; the bound is the recovery pass, `HOST_REC_AGE_NS` 5 s (measured above: `age=7.6s`) |
| a member installed from a snapshot | decisions, tombstones, floor and intents are KV rows of their shard, and both paths above read the applied coordinator group after a read index. A group image keeps every key whose shard is in the group (`efs_kv_lsm_view_export_from`, `kv_key_in_group`); read, not run |

A retired transaction **can** be answered COMMIT there (DECIDE ABORT returns PROTO), only for a transaction that committed;
a stray stamp intent cannot park after a COMMIT (bytes above), so it is not reachable for one. Unit
(`test_txn_batch_apply.py`, `test_k121_stamp_resend`): late copy after COMMIT, after ABORT, after ABORT and RETIRE, with
the row's bytes checked each time (made-up lane rows with no inode row, so no size invariant) and another row written between
the two sends, which are one buffer, as `host_remote_cmd` resends it (`raft_host.c` 6667-6685); a second transaction on the lane is BUSY behind the
stray intent and goes in after recovery; seven planted other values are refused.

**Limits.** An **absent** lane keeps the long wait (on 1.0.1 its pin was resent): this is an active lane of the other group
with no row yet, one activated that nothing has published to. It waits because the row can be absent again after the file is removed, and a late copy
resolved by a COMMIT would write a lane of a removed file. A `TXN_BATCH` is resent only if every member qualifies
(shown in the unit), so one pin over an absent lane keeps that group's whole PREPARE batch on the long wait. A batch of one
goes out as a plain PREPARE (`host_txn_batch_close`, `raft_host.c` 23789). Truncate pins go through this batch builder, not
`host_cohort_group_prepare`.

**From the second reading of `8a5d334244`.** The pack's read-index branch for a row behind its lane had no production
caller and is gone: it answers STALE, and `host_report_repack_epoch` takes the read index. The **first** repack needs no
rise of the epoch (`tried` starts at 0), only a STALE and a non-zero row epoch. The BUSY wait loop runs after the repack
loop, so a STALE that follows a BUSY reaches the client unrepacked and is replayed as before. By the second reader's reading a set's txid hashes its
command bytes, which hold the content epoch, so a repack at a higher epoch is a new transaction (`raft_host.c` 32495-32515).
An image landing between the pack and the apply is in `test_k121_repack.py` ("write 2 stands between pack and apply").

## Coordinator killed across a shrink (the parked-PREPARE condition)

**The order it needs:** the set PREPAREd and not decided, its member killed, and the writer's resend **not run** until the
`truncate()` has applied. The arm holds the survivors' next `REPORT_CHUNKS` (`EFS_FAULT_HOLD_REQUEST_FILE`) until
`truncate()` returns. `cells.py coord`, fcstor004, head and base, coordinator follower and leader:

| mount B | result |
|---|---|
| does not have the file open (A owns it alone) | the order **cannot be made**: `truncate()` does not return while A's report is held (both calls EIO or done at about 30.7 s); the set itself is aborted by `txn-recover` at 7.6 s. The lead's reading is that a sole owner is recalled before the cut; not checked here |
| has it open for writing (`K121_SHARED=1`, `write()` publishes) | **PASS** 4 of 4: `truncate()` 0 at 7.0 to 9.0 s with the report held; `write()`+`fsync()` 0 at 7.1 to 9.2 s; size 1,048,576 on B, the write ordered after the cut (allowed: `write()` had not returned) |

The base passes too: this is the parked-PREPARE condition (recovery, then the resend), not a red for the repair. Measured
7 to 9 s, against the "6 s" this replaces (which was read from constants). The held report is A's (B only holds the file
open); it was dispatched at release, and no `report-stale` or `report-repack` line is in the members' logs. What the client
heard and whether it replayed was not recorded.

## After the lead's reading of the cure and the third reading

**Two writers, one own-group chunk** (`test_k121_repack.py`, real pack and apply, one record at a time, Mac). A holds
whole images of chunk 0 (the inode's group) and chunk 1 (the other), B of chunk 0, one epoch; a third client cuts only past
them; B's REPORT, then A's set. 1.0.1 is the same file over `156e831bb7bd` with `K121_ORDER=1 K121_NO_STAMP=1`.

| arm | B `fsync()` | chunk 0, this tree and 1.0.1 |
|---|---|---|
| cut, A admitted after B published | 0 | A accepted, A's bytes |
| no cut, the same | 0 | A accepted, A's bytes |
| cut, A admitted before B published | 0 | A STALE (`late_image`), B's bytes |
| no cut, the same | 0 | A STALE, B's bytes |

Output, this tree (`4931c625d1`, product source `4931c625d1`), `K121_ORDER=1 python3 tests/test_k121_repack.py`:

```
ARM cut, A admitted after B published: B rc=0; A chunk0 rc=0 chunk1 rc=0; chunk0 holds A; chunk1 holds A
ARM no cut, A admitted after B published: B rc=0; A chunk0 rc=0 chunk1 rc=0; chunk0 holds A; chunk1 holds A
ARM cut, A admitted before B published: B rc=0; A chunk0 rc=-14 chunk1 rc=-1; chunk0 holds B; chunk1 holds not A
ARM no cut, A admitted before B published: B rc=0; A chunk0 rc=-14 chunk1 rc=-1; chunk0 holds B; chunk1 holds not A
```

1.0.1 (`156e831bb7bd`), the same test file, `K121_ORDER=1 K121_NO_STAMP=1`:

```
ARM cut, A admitted after B published: B rc=0; A chunk0 rc=0 chunk1 rc=-14; chunk0 holds A; chunk1 holds not A
ARM no cut, A admitted after B published: B rc=0; A chunk0 rc=0 chunk1 rc=0; chunk0 holds A; chunk1 holds A
ARM cut, A admitted before B published: B rc=0; A chunk0 rc=-14 chunk1 rc=-1; chunk0 holds B; chunk1 holds not A
ARM no cut, A admitted before B published: B rc=0; A chunk0 rc=-14 chunk1 rc=-1; chunk0 holds B; chunk1 holds not A
```

One difference, in the first of the four arms, chunk 1: 1.0.1 refuses A's record, so its set is lost and replayed; here it is accepted at
the row's epoch. The set and the replay are below.

**The same as a real set over two groups** (`ff9e64e15f`): A's two records through the real pack, chunk stages,
inode pin, decision and resolve; a refused set is aborted and sent again at the row's epoch over what stands. A's chunk 0
record as a whole image, a 16-byte span and a fold, and span and fold again built over B's image.

```
this tree
SET whole: B rc=0; A first rc=0 second rc=-1; chunk0 A's image + 0 span(s); chunk1 A's; size 4 chunks
SET span: B rc=0; A first rc=-14 second rc=0; chunk0 B's image + 1 span(s); chunk1 A's; size 4 chunks
SET fold: B rc=0; A first rc=-14 second rc=0; chunk0 A's image + 0 span(s); chunk1 A's; size 4 chunks
SET span over B: B rc=0; A first rc=0 second rc=-1; chunk0 B's image + 1 span(s); chunk1 A's; size 4 chunks
SET fold over B: B rc=0; A first rc=0 second rc=-1; chunk0 A's image + 0 span(s); chunk1 A's; size 4 chunks
1.0.1
SET whole: B rc=0; A first rc=-14 second rc=0; chunk0 A's image + 0 span(s); chunk1 A's; size 4 chunks
SET span: B rc=0; A first rc=-14 second rc=0; chunk0 B's image + 1 span(s); chunk1 A's; size 4 chunks
SET fold: B rc=0; A first rc=-14 second rc=0; chunk0 A's image + 0 span(s); chunk1 A's; size 4 chunks
SET span over B: B rc=0; A first rc=-14 second rc=0; chunk0 B's image + 1 span(s); chunk1 A's; size 4 chunks
SET fold over B: B rc=0; A first rc=-14 second rc=0; chunk0 A's image + 0 span(s); chunk1 A's; size 4 chunks
```

Chunk 0, chunk 1 and the size end the same on both trees in all five. A span or fold built over the seed image B then
replaced is refused first on **both** trees and sent again over B's. The arms that reach the difference are **over B**: the
record is built over B's published image and only its epoch is old. This tree accepts it at once; 1.0.1 refuses the set
and accepts the second send; same bytes' records either way, so B's image stays under A's span. The whole-image replay is a
new unconditional whole image at the row's epoch, as the client re-sends a full UNCOND body (`write.c` 2438-2443).
Record generations, not file bytes: this unit holds no data. The first runs of these arms showed 66 chunks of size: the
harness's stand-in for the stamp claimed a size, fixed to claim none past the cut.

So the claim is: **a relabelled record replaces nothing that an unrelabelled record of the same writer would not replace on
1.0.1.** A relabelled record's `expected_gen` is the generation the member read at the pack, where an unconditional image
takes whatever stands at apply (`publish.c` 371): no wider. Reachability: in shared mode `write()` publishes before it
returns (`efs_fuse/write.c` 734, read); that only a single exclusive owner is recalled before the cut is the lead's
reading, not checked here.

**Conditions the code rests on.**
- The stamp never raises a lane of the inode's own group: `efs_meta_capture_lane_pins` routes those to `own_mask`, not to
  pins (`pins.c` 56), and the stamp walks pins. The packer takes a row and lane 0 from one log. Checked in `gfix_capture`
  (`test_meta_apply`).
- A same-group publication with an epoch **above** the row is not refused by the apply (`publish.c`, only below is). A
  correct client cannot hold one; a refusal would give an entry of 1.0.1 another result, so there is none.

**The stamp changes PREPARE bytes.** See "The resend of a stamped PREPARE".

**What a program gets for the new BUSY.**
- `stat()`, `fstat()`, `open()`, `lseek(SEEK_END)` (GETATTR) and LOOKUP have a time budget, not a count of answers
  (`inode_rpc.c`, `rpc_send_recv_shard_once`, `own_end`). `test_k465_read_cap.py`, real loop: BUSY for 20 s then answered
  gives 0 at 20.75 s; BUSY for ever ends at 30 s, `getattr` EIO, `lookup` EIO at the FUSE op (`k204_lookup_eio`).
- After a committed `truncate()` the reply's reading can now answer BUSY. A resend under the same operation id is answered
  from the receipt before any pin or entry (`raft_host.c`, "answered from receipt"), so no second cut. The client's side
  (`test_k510_truncate_caller.py`, real loop): `truncate()` and `ftruncate()` refused BUSY for 10 s, then accepted, give 0 with
  the same packet each time; BUSY for ever ends at 30 s. The same as before this change: only this reading's reason to
  be BUSY is new. The client's end is
  EIO, never EBUSY (`ll_run.c`, K510). `test_k510_truncate_caller.py` PASS; `test_k510_handler_receipt.py` NOTRUN (needs
  FUSE); no unit drives this server path with a lagging lane.
- When the callback's read index answers NOT_PRIMARY with a hint the reply is BUSY without the hint. The read loop moves
  off a member after 3 hintless BUSY answers (K395, `RPC_BUSY_MOVE_N`), so it does not stay on the lagging one. By source.
- How often the four tries ran out: **not measured**. `efs_meta_stat_exhausted()` counts it and the read telemetry line
  prints `stat_exhausted`, but no kept log of these runs holds that line. The storm run had no detection.

**Callers of `efs_meta_apply_getattr`, `_rev`, `_cached`** (by source). `attr.c`'s two wrappers call `_rev` and add no caller. Server
request paths, which already wait for proposals and read indexes through `host_txn_coord`: `raft_host.c`
`server_raft_host_getattr`, `_hold`, `host_lookup_once`, `host_victim_check`, `host_unlink_txn` (also reached by the expiry
delete through `server_raft_host_submit`), `host_utimens`, `host_truncate_lazy`, `server_raft_host_setattr`, `_link`,
`_rename_at`, `_lookup_path`. The callback is process-wide, so the **query thread** reaches it too
(`host_query_thread` → the catalogue and disk builders): over a frozen snapshot it waits for one read index, the row
cannot rise, and the build gets BUSY. By source, not run. Without a host there is no callback: the bench tools and the
simulator (which reads and retries itself). No lock or hold is taken before the call in these bodies or in the frames that call them (`_submit`'s one mutex is
released first): a scan by source for lock and hold calls, not a proof over every outer frame or thread.

**Readers that judge a lane's epoch against its inode row** (lines at `ff64515413`; by source; a lane above the row is what a member behind on
the inode group sees). The stamp also zeroes the lane's `max_end`.

| place | a lane above the row | note |
|---|---|---|
| `attr.c` 207-215, `stat()` | BUSY | the K628 cure |
| `attr.c` 338-362, `efs_meta_apply_row_floor` | ignored, so the floor is lower | only caller: `host_pub_narrow` (`raft_host.c` 33731), which may then publish units as one set; a grouping choice, no size is reported from it |
| `append.c` 845, the append capture | BUSY | |
| `append.c` 1018, the reservation plan check | refused (INVAL) | |
| `append.c` 125-168, `collect_phys_eof` | ignored | reached only through `efs_meta_apply_append_reserve` (`append.c` 766), which no server code calls |
| `append.c` 1297-1347, `lanes_reach_past` in `append_release` | counted if `max_end` passes the offset | a stamped lane claims nothing |
| `mtime.c` 49 and 108 | BUSY, refused | |
| `pack.c` 403, `efs_meta_pack_candidate` | ignored: the size is the row's `base_size` | the packer's candidate; **not judged** on a lagging member |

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
| standing set stage and the shrink's pin (unit `design_standing_stage`) | the stage keeps other writers off the chunk key, so the **lane** pin goes in beside it. A product set also holds a pin on the **inode**, and the shrink's entry is BUSY while one stands (`append.c` 418 at `ff64515413`, `efs_meta_pub_pinned`): the shrink is aborted and the set commits. The unit's first case (no inode pin: set BUSY until RESOLVE, then applies and takes no size) is the apply layer alone | `pub_stage.c:207`, `:604`; `publish.c:410`, `:504` | `design_standing_stage`, both cases |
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

The list first written here (`6d97c7a5e7`, before any mounted run of this product) read: K208's three tests, the storm
cells, K106/K109, and `truncate()`'s counts. By name, on the source of `eafb1a0118` (runs on other source do not count):

| owed | on this product |
|---|---|
| `test_k208_shrink_beside_fsync.py` | PASS, fcstor006: 0 stale rounds, 8 `report-repack` lines |
| `test_k208_old_epoch_set` | exit 0, fcstor012 |
| `test_k208_epoch_wait.py` | **not run** |
| `cells.py storm` | **not run** (last on `dbaea22673`); it goes into the release run |
| `test_k106_accept_starved.py handover` | PASS, fcstor006; PASS under TSan and ASan |
| `test_k106_commit_cut.py`, `_poke_wait.py`, `_flock_guards.py`, `_halt_fsync_live.py` | **not run** |
| `test_k106_inflight_live.py` `commit`, `report`, `reportrewrite` | **not run** |
| `test_k109_stalled_member_unmount.py` | exit 0, fcstor012 (starts daemons, mounts nothing) |
| `truncate()`'s counts (`scripts/evidence/k121/truncate_cost.py`: latency, Raft entries per call) | **not measured** |

Also last run on `dbaea22673` and not on this product: `cells.py` `k628`, `sizes`, `append`, `late`, and
`test_k121_log_counts.py`. So K628's cure has no mounted run on this product.

Points 3 to 5 now. Point 3: no unit (`design_stat_sweep` is an apply-level design cell). Point 4: the repack loop's bound
(once per rise of the epoch) has the K121 block of `test_k165_report_wait.py`, exit 0 on fcstor012; per-record refusal
counts and times are not measured. Point 5, member side: `test_k121_repack.py`, exit 0 on fcstor012; the server path
with a lagging lane still has no unit. The text below is the first one, kept for its note on point 3.

Point 3 (both groups equal after sweep and fresh open), point 4 (host retry bound, count, K208's storm cells) and the
member side of point 5 have no units. For point 3: the inode group judges a late record by its size claim only, the
member's repack by claim **and** whole chunk, so a record with an uncut claim in a cut chunk is accepted there and STALE
(then replayed) on the other group. Not read: whether the member ever sends one transaction id twice with another epoch
(the stage record compare includes the epoch).
