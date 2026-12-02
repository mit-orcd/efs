# K211: `pwrite()` beside another mount's `O_APPEND` `write()`

**Verdict: PASS with one limit on `claude/k211-2b` at `513e82b3d` ([on the merged head](#on-the-merged-head-513e82b3d)), not merged when this was written: `below` and `past` 5 of 5 and `beside` with no failed call, but on `20095c86e`, in ten further `past` runs, one `fsync()` returned 0 only after 16.1 s (those ten ran with the metadata groups led apart; an earlier head took 18.1 s in a limit run with one member leading both). FAIL on devel, where `below` and `past` fail until [piece 2](#piece-2-built) lands. The row stays open and blocks alpha (coordinator's call) until a third piece bounds how long the writer is refused ([what refuses it](#what-refused-each-send-513e82b3d)).** On devel `442c86344`: two mounts, every server up: a 1 MiB `pwrite()` at the end of a file beside another mount's `O_APPEND` `write()` ends in `EIO` on both and leaves the file refused ([stuck state](#the-stuck-state)). An overwrite below the size, and a write past the end, also fail the writer's `fsync()` with `EIO`, by [two other paths](#the-two-failures-without-the-stuck-state). All three are traced; see [what is and is not](#traced-and-not-traced). Row [K211](../k/K211.md). A resend could also fail the writer's `fsync()` with `EIO` [while its own publication was applying](#a-resend-that-met-its-own-apply-fsync-eio); changed on `claude/k211-eio`, not merged. [Piece 1](#fix-two-pieces) (the stuck state) is on devel ([checks](#checks-of-piece-1), [seven shapes](#seven-shapes-with-piece-1), [limit (a)](#limit-a-measured)); so is [piece 1b](#piece-1b-two-review-findings) (a release under a claim; `9a5b886d7`, [its checks](#checks-of-piece-1b)). Its [narrowing](#checks-of-the-narrowing) and a [release fix](#checks-of-the-release-fix) are on `claude/k211-1c`, piece 2 on `claude/k211-2b` above it; none is merged. On `50e48ec1a` (piece 1 alone) the stuck shape passes 5 of 5 and `below` and `past` fail 5 of 5. The edge table and traces are from `442c86344`; earlier runs on `21e63d19a` and `df972acf4` are not repeated.

NOTRUN: RDMA, more than one host, a killed or stopped member during a failure, file content afterwards in the edge and shape runs; for piece 1: one clean `make test`, `make test-long` as a whole, the contended rows of [limit (a)](#limit-a-measured) on the final head, and the [late-pin](#late-pins) case with real mounts; for piece 1b: `make test` and `make test-long` as wholes, a mounted run that forces either order, file content in the shape runs; for piece 2: sanitizers, fairness, `make test` and `test-long` as wholes, the [shrink case's](#beside-another-mounts-shrinks-k208) `EIO`, and devel after `448c7ee80`.

## Edges

Mount A calls `pwrite()` with 1 MiB, then `fsync()`, eight times per new file. Mount B calls `write()` with 4 KiB on an `O_APPEND` descriptor of the same file, then `fsync()`. All are legal calls that POSIX expects to succeed; only the order of overlapping bytes is open. Unpatched tree on intel2, [`append_beside.py`](../../../scripts/evidence/k190/append_beside.py)` 60 SHAPE`, 5 runs a shape, shape order turning. A run stops at the first file with a failed call or one of 15 s or more.

| Shape | Condition | Call that failed | `errno` | After | Runs with it |
|---|---|---|---|---|---|
| `beside` | A writes at the size `fstat()` returns; B appends in a loop | A `fsync()` | `EIO` | 30.0 s | 5 of 5 |
| | | B `fsync()` | `EIO` | 30.0 s | 5 of 5 |
| | | A `close()` | `EIO` | 30.0 s | 5 of 5 |
| | | B `close()` | `EIO` | 30.0 s | 5 of 5 |
| | then mount C reads the file, a new `open()` each second | C `read()` | `EBUSY` | 38.8 and 96.9 s | 2 of 5 (data after 0.0 to 2.4 s in 3) |
| `below` | A overwrites inside 8 MiB it has synced; B appends in a loop | A `fsync()` | `EIO` | 0.9 to 8.7 s | 5 of 5 |
| `past` | A writes 4 MiB past the size `fstat()` returns; B appends in a loop | A `fsync()` | `EIO` | 0.3 to 7.2 s | 5 of 5 |
| `one` | each of A's writes ends at the end of the chunk the size lies in; B appends in a loop | none | | | 0 of 5 (18 to 20 files, 144 to 160 `pwrite()`s, 1427 to 1550 appends each) |
| `idle` | B appends once, `fsync()`s, keeps the descriptor; then A writes as in `beside` | none | | | 0 of 5 (126 to 132 files) |
| `closed` | B appends once, `fsync()`s, `close()`s; then A writes alone | none | | | 0 of 5 (117 to 131 files) |
| `below-idle` | the `below` overwrite beside the `idle` B | none | | | 0 of 5 (93 to 96 files) |

In `below` and `past` no call of B failed, A's `close()` after the failed `fsync()` returned 0, and whether A's bytes were stored was not checked.

## Traced and not traced

Traced means the refusing check is logged in the run: fcstor008, the same tree plus log lines, 19 runs ([Method](#method)).

| Subject | Traced | Not traced, or by reading only |
|---|---|---|
| Stuck state: why each side fails | 9 of 9 stuck files: A's committed write refused at apply by B's reservation bound; B's chunk lookup refused; B's flush fails on that lookup | the order in which the two sides' `PREPARE`s were accepted |
| Stuck state: what ends it | 9 of 9: B's reservation retired within 1 s of the last holder of the file finishing | a descriptor held for hours; a mount killed during the state; that the chunk 0 lookups refused in beside-1 and -2 are mount C's `open()` (the line names no mount) |
| `below` | 5 of 5: A's chunk `PREPARE` refused `EBUSY` by a transaction intent on the chunk's lane row; A's inode-row `PREPARE` refused `EBUSY` too; no bound refusal in the failing flush | the check behind the inode-row refusal (by reading, an intent: `pub_pin_prepare`); which of B's append transactions holds the intents |
| `past` | 5 of 5: A's `PREPARE` refused by B's reservation bound, every refused claim past it; some intent refusals too | which of the refusals decides the failure |
| `below`, `past`: how the refusal becomes `EIO` | 10 of 10: a finisher aborts, resends are answered stale, the client gives up after two rounds with no progress | that each abort is of the refused transaction itself (followed line by line in one run) |
| `one`, `idle`, `closed`, `below-idle` | nothing: they did not fail | why (`one`: by reading, one chunk is one command of one group, so no decided write is left unapplied) |
| The intel2 runs of the table above | outcomes only (unpatched) | |

## The stuck state

In POSIX terms: both `fsync()`s and both `close()`s return -1 `EIO`, each after 30 s, with every server up. While any descriptor of the file stays open on any mount, a `read()` that reaches the stuck range fails (`EBUSY`), and an `open()` waits if the range covers the first chunk. Once none is open, A's bytes are applied although A was told `EIO` (content not compared) and B's reserved range becomes a hole (B was told `EIO`).

### Why

1. A's flush sends a `REPORT` for several chunks. The groups store its stages and the transaction is decided COMMIT.
2. Before the stages are applied, B's `O_APPEND` `write()` gets a reservation `[off, off+4096)` with `off` below A's size claim. It raises the file's append watermark (inode group) and the lanes' append bar to `off+4096`.
3. Applying A's decided stages is now refused `EBUSY`: the claim is past the watermark (`publish.c:313`) or the bar (`publish.c:384`). It is retried, more than 22,000 times in each traced file.
4. B's flush stores part of a chunk, so it first looks that chunk up. The chunk carries A's decided, unapplied stage, so the member answers `EBUSY` (`efs_meta_pub_stage_visible`).
5. B cannot store its 4 KiB, so its reservation is never completed; A cannot apply while it is open. Both wait out their 30 s.

| Run | Mount C | A's claim | B's reservation | B's chunk | Chunks refused at apply | Lookups from B's chunk refused |
|---|---|---|---|---|---|---|
| beside-1 | reads | 1,048,576 | `[196608, 200704)` | 1 | 1, 3, 5, 7 | 82 |
| beside-2 | reads | 1,048,576 | `[118784, 122880)` | 0 | 0 to 7 | 87, chunk 0 being looked up by others too |
| beside-3 | reads | 5,242,880 | `[4431872, 4435968)` | 33 | 32 to 39 | 82 |
| beside-4 | reads | 7,340,032 | `[6459392, 6463488)` | 49 | 48 to 55 | 82 |
| beside-5 | reads | 5,242,880 | `[4448256, 4452352)` | 33 | 32 to 39 | 82 |
| hold15-1 | holds | 7,360,512 | `[6311936, 6316032)` | 48 | 48 to 56 | 82 |
| hold40-1 | holds | 7,340,032 | `[6299648, 6303744)` | 48 | 48, 50, 52, 54 | 82 |
| hold15-2 | holds | 5,242,880 | `[4308992, 4313088)` | 32 | 32 to 39 | 82 |
| hold40-2 | holds | 2,097,152 | `[1048576, 1052672)` | 8 | 8 to 15 | 82 |

In all nine, mount B logs `base-fail step=lookup rc=-13` for its chunk, and no resolve of that reservation is logged before the end. The members drop log lines under this load, so counts are lower bounds.

**How it is reached (by reading).** A stage is refused once a reservation's intent or bound is in place, so A's stage was accepted first. The reverse is not refused: a reservation's `PREPARE` on a lane row does not look at stages already stored there, and its offset comes from published lane ends, which an unapplied stage has not raised.

### What ends it

The leader's cleanup of open `O_APPEND` reservations retires B's reservation as a hole; that clears the bound and A's stages apply. It runs only while no mount holds a lease on the file: both phases of the step answer `EBUSY` while `efs_lease_any` finds one (`efs_close_step_apply`, `src/meta/session.c`). By reading, no timer leads to it. A mount takes its lease after the chunk 0 lookup that `open()` makes first (`src/client/efs_fuse/open.c`, `efs_client_rpc_getchunks_fileid`, then `efs_client_lease_begin`).

"Holder done" is B's failed flush at `close()` where no third mount held the file, mount C's `close()` where it held a descriptor, and the last refused lookup of C's `read()` where that was in flight.

| Run | What held the file after A and B | Holder done | Reservation retired | A's stages applied | Stuck for |
|---|---|---|---|---|---|
| beside-1 | no lease of C's: chunk 0 lookups, taken for C's `open()`, were being refused | 07:58:54.485 | +0.77 s | +1.01 s | 61.0 s |
| beside-2 | same | 08:03:11.120 | +0.23 s | +1.57 s | 61.6 s |
| beside-3 | C's `read()` in flight | 08:08:23.888 | +0.33 s | +2.64 s | 120.6 s |
| beside-4 | same | 08:13:20.493 | +0.68 s | +2.01 s | 158.6 s |
| beside-5 | same | 08:17:34.056 | +0.04 s | +3.33 s | 121.3 s |
| hold15-1 | C's descriptor, 15 s, no `read()` | 08:21:48.454 | +0.66 s | +1.78 s | 76.8 s |
| hold40-1 | same, 40 s | 08:24:06.728 | +0.93 s | +4.18 s | 104.2 s |
| hold15-2 | same, 15 s | 08:25:57.250 | +0.88 s | +2.09 s | 77.1 s |
| hold40-2 | same, 40 s | 08:29:15.965 | +0.43 s | +0.55 s | 100.6 s |

So a third mount decides how long it lasts:

- **The stuck write covers chunk 0** (beside-1, beside-2; C got data after 1.6 s): by the code and the lookups' time and chunk, C's `open()` waits on its chunk 0 lookup and has no lease, and the state ends when A and B are done, at about 61 s.
- **C's `read()` reaches an unapplied chunk** (beside-3 to -5; `EBUSY` after 58 to 97 s): C's descriptor holds the state until that `read()` returns.
- **Neither:** by reading, C's `read()` returns at once and the state ends as in the first case. One unpatched run looks like this (C got 1 MiB in 0.0 s, the stuck write being the file's second); not traced.

## The two failures without the stuck state

In both, the failing flush is refused at `PREPARE`, so nothing is left decided and unapplied. A finisher aborts the undecided transaction (`finisher abort`), the resend under the same publication id is answered stale (-14), the mount marks the chunks stale and sends them again, and after two rounds with no progress (`report-no-progress rounds=2`) `fsync()` returns -1 `EIO`. In the traced runs the failing flush took 0.1 to 0.5 s (`below`) and 0.2 to 4.0 s (`past`).

- **`below`:** A's claim passes no bound. Its chunk `PREPARE` meets an intent on the lane row (`meta_write_check_as`); its inode-row `PREPARE` is refused too, by reading for an intent there (`pub_pin_prepare`). B's appends are the only other writer, and beside an idle B the same overwrite never failed.
- **`past`:** A's claim, 5,242,880 bytes or more, is past the bound of B's open reservation: `publish.c:313` and `:384`, today's checks, refusing at `PREPARE`.

Some `below` and `past` runs also logged a committed stage refused at apply; each logged apply followed within 29 ms (one apply was not logged).

## Relation to K129 and K194

| Item | Appender | What fails | Same as here? |
|---|---|---|---|
| [K129](../k/K129.md), published limit | killed, reservation open | another mount's `pwrite()` at the reserved end: `fsync()` `EIO` after 30 s; `O_APPEND` `write()` `EIO` after 25.5 s; `ftruncate()` `EBUSY`, until an operator fences | The stuck state is not covered by it: both clients live and no fence is needed. A shared mechanism is not excluded: the bound checks are the same two lines, and its 30 s is the stuck state's figure; the `PREPARE`-refused flushes here fail sooner. Its [cell](facts-four-findings-20261129.md#4-a-dead-appender) is [unchanged by piece 1](#the-k129-cell). |
| [K194](../k/K194.md) limit 2 | alive, does not publish | another appender's `O_APPEND` `write()` `EIO` after about 26 s | No. Here B tries to publish and is blocked by A's stage; A is not an appender. |
| [K194](../k/K194.md) limit 3 | alive, completion keeps failing | the appender's `fsync()` `EIO`, data stored | No. Here B's record is never stored. |
| [K194 page](k194-append-completion-20261128.md), "unchanged on every build" | alive | a `pwrite()` past the end of an open append's range, then `fsync()`: `EIO` | `past` is this, now traced. `below` and the stuck state are not. |

### The K129 cell

**Piece 1 changes neither outcome.** 3 runs a cell, the same on devel `514ec4cf3` and `50e48ec1a`: mount A is killed
with 8 reservations open; B's `pwrite()` of 128 KiB at the reserved end (`just`) gets -1 `EIO` from `fsync()` after
30.0 s and again from `close()`; B's `O_APPEND` `write()` (`append`) gets -1 `EIO` after 25.85 to 25.90 s. A's 8 synced
records read back. In `just` each build logs 738 `open-append` refusals (the watermark check in `publish.c`) and no
refused transaction `PREPARE`, so piece 1's pin check is not on that path; `append` logs none of the traced lines.

intel2, on copies of both trees patched by `trace_hooks.py` and [`k211/hooks.py`](../../../scripts/evidence/k211/hooks.py),
`make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd`; head `tests/faults/efsd` `91b519d64d67a689`, `efs-fuse`
`6f97bb18c7971927`; devel `150738ae4252d393`, `36c2253fe51d7218`;
[`dead_appender.py`](../../../scripts/evidence/facts/dead_appender.py)` --runs 3 --cells CELL` with
`EFS_EVIDENCE_PORTS=19500-19599`. Logs with the [shape runs](#seven-shapes-with-piece-1).

## Fix, two pieces

**Piece 1** (the stuck state): a publication's pin carries the highest size
claim of its stages (pin format 3, fresh cluster). A new `O_APPEND` reservation is refused `EBUSY` while a pin of the
file at the current content epoch claims past its start and its transaction is undecided, or committed and not retired;
a pin claiming past an open reservation's bound is refused while its transaction is undecided, or aborted and not
retired ([late pins](#late-pins)), and so is a pin while another transaction holds an intent
on the inode row. Both refusals are for a first copy only: a resent copy of a standing pin has answered before them (a
pin takes no intent, so one can arrive beside it, and the resend to a new leader of K205 relies on this answer). It
holds while the first copy stands; after the retire a resend is a first copy. An earlier design with a new field in the
lane `PREPARE` was dropped: a one-shard append has no `PREPARE`, and a lane without a row has no lane image.

The content-epoch and generation checks stay in front of that answer. By reading, no path raises a file's content epoch
while a pin stands: the server's shrink (`truncate_lazy_inner`, `append.c`) refuses on one in the apply that cuts, and so
do the other raises (`efs_meta_apply_epoch_fence`, called by the simulator and tests only; the content fence in
`lanes.c`, which no server code sends). The row can go under a standing pin only through the reaper (`efs_meta_apply_reap_done`: no link, no lease;
it does not look at pins), so a resend for an unlinked file whose session lost its lease would be answered `STALE`
where the first copy got OK. Not run.

**Piece 2** (`below`, `past`): [built](#piece-2-built) on `claude/k211-2b`, from the [design note](#piece-2-design-note).

### Late pins

A retired `COMMIT` transaction can come back with a record that was never published; its stage is written again, and
only its pin keeps an `ftruncate()` from stranding it ([K209](../k/K209.md), `read()` `EBUSY`). Its claim can exceed the
file size and so an open reservation's bound. Piece 1 as first built refused that pin. Unit probe on the earlier head
(`8e5882a80` plus K209's `pub_stage.c` change, memory store, not mounted): stage, reservation, pin `EBUSY`, the
reservation ends, shrink applies, inode-shard `RESOLVE` `STALE`, stage left. The pin is now stored when its transaction
is decided `COMMIT`, or its verdict is retired or reclaimed, as [K209](../k/K209.md) writes it on purpose; the shrink is
then refused until the transaction is finished. A first pin of a live transaction past the bound is refused as before,
and its abort leaves no stage and no pin.

What is left, by the same probe or by reading:

- A reservation can open below such a claim (a retired pin refuses nothing). The late stage's `RESOLVE` is `EBUSY`
  while the reservation is open; after it ends, a `RESOLVE` sent again applies and the shrink works (probe).
- **The server sends that `RESOLVE` again by itself (by reading `raft_host.c`; not run).** The applied `PREPARE` marks
  its shard, and the member leading that shard looks at it 5 s later and every 5 s while a record stands (pass every 1 s,
  64 shards a pass). `host_txn_recover_one` proposes `DECIDE ABORT`, which a retired `COMMIT` answers `PROTO`; it then
  sends `RESOLVE COMMIT` to every participant, stops at the first refusal, and retires once all answer OK. So the stage
  applies about one period after the reservation ends. Exceptions: once the verdict is reclaimed (not before 60 s after
  the retire, and only when a later retire on the inode's shard reaches it) `DECIDE` answers `STALE` and the member
  **drops the record unapplied**; and a retired pin standing alone on the inode's shard, its verdict still readable, is
  skipped by the pass, so only the next `ftruncate()` ends it ([K209](../k/K209.md)).
- **When the late stage lies in the chunk the appender writes, this is the [stuck state](#the-stuck-state) again,
  reached through a late record. Unit only; not run mounted.** [`late_chunk_probe.c`](../../../scripts/evidence/k211/late_chunk_probe.c)
  (memory store; pin before and after the reservation; appender's record published directly or staged): while the
  reservation is open, the appender's publication of that chunk is `EBUSY`, the late `RESOLVE` is `EBUSY` and the shrink
  is `EBUSY`. When the probe ends the reservation by hand as a hole, the late `RESOLVE` and the retire return 0, no stage
  is left, the chunk holds the late bytes, the appended bytes are not stored and the shrink works. By reading
  `src/client/efs_fuse/append.c`, a mount gives up no granted reservation (every abandon is sent from the reservation
  step, none after a usable grant): it ends with the appender's publication, a session fence, or the leader's cleanup,
  which waits until [no mount holds the file](#what-ends-it) (so in the nine traced stuck files). The appender's chunk
  lookup is refused too (`efs_meta_pub_stage_visible`: a committed, unapplied stage). So the appender's calls would end
  as in the stuck state, lasting while any descriptor is open, or until the late verdict is reclaimed and the pass
  drops the late records (above). By reading the same on devel; not run there. It needs a retired `COMMIT` coming back
  with a never-published record while a reservation opens below its claim.
- Refusing the reservation instead would hold appends under a late pin left with no stage, until a shrink (reading).
- A late pin is still refused while another transaction holds an intent on the inode row, on devel too (K209 residual,
  not changed here).

### Piece 1b: two review findings

The review of piece 1 (`1a4763ea9`) named two ways left to the [stuck state](#the-stuck-state).

**1. A reservation in flight, not seen by the pin: does not occur, nothing changed.** The concern: a first pin applies
between the reservation's `PREPARE`s and its `RESOLVE`, when the new bound is not yet readable. The server makes a shared
guard only of the session row (`host_owner_row_unchanged`: key kind `SESS_LOCAL`). The inode row of every transaction
that moves the watermark (reservation, release; completion by reading) goes out as an exact-value **intent**, even with
unchanged bytes, before the cursor, and one `RESOLVE` of the inode shard ends both. A first pin meets that intent
(`efs_txn_key_exclusive` in `pub_pin_prepare`) and is `EBUSY` until then, the late pin of a decided `COMMIT` too; it is
stored on a later send. In the other order (the pin first, before the inode row is prepared) the reservation's own check
refuses it. Unit cases `test_pin_beside_a_reservation_in_flight`, `test_pin_before_the_reservation_prepares` and the
under-the-transaction half of `test_pin_during_a_release` pass on the unchanged code; without the intent check they fail.

With real mounts: [`pin_window.py`](../../../scripts/evidence/k211/pin_window.py) logs every first pin that meets an
intent on the append cursor, and whether the inode row held one too. In the nine contended
[fairness runs](#fairness-measured) it logged 2505 such pin applies (every member's apply counts), **all with the row
intent**. No run forced the order; there is no hold between a reservation's `PREPARE`s and its `RESOLVE`.

**2. A release under a claim: real, fixed.** With two reservations open, taking the tail one back
([K191](../k/K191.md): the abandon of a reservation whose reply was lost, or the cleanup of a revoked session) lowers the
watermark and the lane bars. A pin admitted earlier with a claim between the new and the old watermark then lay past the
bound: its decided commit was `EBUSY` at every apply. While a lower reservation stays OPEN, the release now asks
`efs_meta_pub_claimed_past` too, where the plan is made and again after its `PREPARE`s, and leaves a **hole** instead (the watermark stays; the range reads as
zeros, as a hole completion does). A pin that claims up to the reservation's start, or of a transaction decided `ABORT`,
keeps nothing.

**The only open reservation is released** (narrowed on `claude/k211-1c`, a coordinator ruling). With no lower reservation
OPEN a release deletes the cursor and the bars, so nothing bounds the publication and nothing would be left stuck. 1b as
landed asked about claims there too and left a hole: a failed `O_APPEND` `write()` grew `st_size`, which
[K191](../k/K191.md) did not. Where nothing else already reaches into the range (see below), `st_size`
does not grow; once the other publication applies, it is that publication's claim. Until then a new `O_APPEND` reservation is `EBUSY`, as under any claim past its start (the mount asks again; how
long a mounted writer waits there was not measured). Where an earlier reservation ended while the tail was open, the tail
is still the only open one and is released the same way.

**What the narrowing does not reach (review, by reading, not run; [K191](../k/K191.md)'s ground, no new row).** Only the
claim check was narrowed. `append_release` in `append.c` still keeps the range, for any number of open reservations, when
a lane already reaches past its start (`lanes_reach_past`) or a stage past it stands (`efs_meta_pub_staged_past`). So
when mount B's `O_APPEND` `write()` fails while mount A's `pwrite()` into B's range is staged or published, the release
is refused and the range completes as a hole: `stat()` shows the range's end (offset plus length) and `read()` returns
zeros above A's end. This was so before the narrowing too.

Not covered, by reading: `efs_meta_pub_claimed_past` skips a retired transaction, so a release under a
[late pin](#late-pins) whose stage has not applied still lowers the watermark.

**A release does not trust a store that may lack its own `PREPARE`.** The re-check reads this member's store after the
`PREPARE`s, and sees every earlier pin only if this member has applied the inode `PREPARE`. By reading on `c87f9eeff`:
the release's `ops->prepare` (`finish_execute` in `append_plan.c`; the abandon goes through `append_owner_prepare`)
reaches `host_append_prepare`, `host_prep_raw`, `host_propose_wait` and `host_propose_wait_idx_impl` in `raft_host.c`;
on a hosting member, a follower included, `host_wait_applied_mode` answers OK only at `applied >= idx` of this command,
and `host_apply` commits the store before the applied index moves. Two returns answered OK without that: a member that
does not serve the replica forwards the command and takes the leader's verdict (`host_hosts` false: retired,
incompatible or no voter), and the waiter finds no local replica in the published view. Both now count, per thread, and
`host_append_prepare` answers `EBUSY` for such a `PREPARE`: the transaction aborts and the cleanup or abandon runs
again. That covers every synchronous append transaction, the close step's lease check after its first `PREPARE`
included. Not reproduced with mounts; **a snapshot install on this member during the wait is not traced.** Unit cases:
`test_prepare_wait_progress.py`, one per early return, each red without its line.

### Fairness, measured

POSIX terms: **no `write()` or `fsync()` of the appender failed** beside writers publishing past the end; its longest
`write()` was 0.71 s. **The writer beside an appender that never pauses fails `fsync()` with `EIO` in all 9 runs** (the
`past` shape, [piece 2](#piece-2-design-note)); alone it fails none.

[`limit_a.py`](../../../scripts/evidence/k211/limit_a.py)` 60 MODE PAUSE` ([modes](#limit-a-measured)), 3 runs a row,
values run by run. PAUSE `0`: the appender writes 64 bytes + `fsync()` back to back; `off`: no appender.

| MODE PAUSE | B appends | B longest `write()`, ms | B longest span without a durable append, s | Writers' `fsync()` returning 0 | returning `EIO` | longest, s |
|---|---|---|---|---|---|---|
| `none 0` (B alone) | 1254, 1277, 1278 | 143, 132, 129 | 0.2, 0.2, 0.2 | no writer | | |
| `sync 0` | 870, 985, 1019 | 210, 305, 224 | 0.3, 0.3, 0.3 | 15, 19, 17 | 12, 14, 6 | 7.5, 11.1, 12.8 |
| `two 0` | 863, 764, 779 | 711, 335, 331 | 0.9, 0.5, 0.4 | 76, 83, 73 | 31, 28, 33 | 6.0, 7.0, 7.7 |
| `four 0` | 917, 786, 839 | 373, 519, 267 | 0.4, 0.8, 0.3 | 103, 93, 52 | 15, 11, 7 | 15.1, 19.7, 23.1 |
| `sync off` | none | | | 2214, 2044, 2245 | 0, 0, 0 | 0.14, 0.15, 0.26 |
| `two off` | none | | | 2893, 2878, 3362 | 0, 0, 0 | 0.30, 0.32, 0.13 |

Every record and block whose `fsync()` returned 0 read back once and exact. Not separated: how much of the writer's
slowdown is the pin's refusal and how much the reservation's bound and intents, which devel has too (no control tree in
these runs; `four` has no `off` row).

Run: intel2, 6.12.0-211.67.1.el10_2, 8 CPUs, 3 servers and the mounts on one host, TCP loopback, ports 19500 to 19599.
Normal build of `286937bf1` plus `pin_window.py`: `efsd` `25b4b5e9c152957c`, `efs-fuse` `cc799c622691fdab`. In a copy
of the tree: `python3 scripts/evidence/k211/pin_window.py`, `make -j8 efsd efs-fuse efs-mgmt`, then
`K211_PINLOG=FILE EFS_EVIDENCE_PORTS=19500-19599 EFS_EVIDENCE_REUSE=1 python3 scripts/evidence/k211/limit_a.py 60 sync 0`.

### How a refusal becomes `EIO` (code, and the traced runs)

1. Mount A sends a `REPORT`. A `PREPARE` meets B's intent (`below`) or bound (`past`). The server aborts A's
   transaction and answers `EBUSY`.
2. A's RPC layer sends the same publication id again after 50, 100, 200 ms and so on (`EFS_BUSY_PACE_MS`;
   `report-receipt` `attempts=`). The report loop does not see these.
3. A resend whose `PREPARE`s are all accepted goes on to commit, finds the transaction already decided `ABORT`
   (`txn-commit ... decide rc=-7 (finisher abort)`, a line only reached with every `PREPARE` accepted) and is answered
   `STALE`.
4. The report loop sees only `STALE`. Two such rounds with the same records and the same chunk view:
   `report-no-progress`, and `fsync()` returns -1 `EIO`.

In the two last rounds of each of the 10 traced `below` and `past` runs (20 rounds) the answers were one or more -13,
then -14, with a `finisher abort` line within 20 ms before the -14 (matched by time; the line names no transaction).
**So what refused each of those rounds had cleared by a later resend, in `past` too, and A lost to its own earlier
abort.** Once an attempt is refused, no resend of that id can succeed.

### Piece 2: design note

**The note as written before the build, by reading except where a run is cited. [What was built](#piece-2-built) differs in the pause; the runs are under [checks of piece 2](#checks-of-piece-2).** Goal, in POSIX terms: in `below` and `past`,
A's `fsync()` returns 0 where it now returns -1 `EIO` after a few seconds or less. The change: a refused flush is asked
again under a **new publication id**, inside the call's existing budget, at the existing `EBUSY` pause. No new timer,
no raised bound. The mount is told of no event; it asks again.

**Why a new id.** A resend runs the same refusal checks again (a stage `PREPARE` reads no decision:
`apply_txn_cmd`, `efs_meta_apply_publication_stage`) and can pass them, but the id's transaction is decided `ABORT`, so
it only loses at `DECIDE` ([above](#how-a-refusal-becomes-eio-code-and-the-traced-runs)). One difference: once the
`ABORT` is retired, a resent pin skips piece 1's bound check, which a new id's pin has to pass.

**Server** (`raft_host.c`, `host_pub_unit_commit` and the `REPORT` reply). A new reply status, "this id is aborted,
nothing of it applied or will: send again under a new id", answered only when all hold:

1. The refused set is the **first** of the `REPORT`, every record lies in a unit of two or more, and packing skipped
   none as already committed (`n_skip` 0). A set is one transaction: units of one file, at most 512 stages and 64 a
   lane, no chunk twice (`host_pub_set_len`), so a 1 MiB flush of 8 chunks sent alone is one. A refusal other than
   `STALE` stops the later sets, and one-chunk records, which publish **before** the sets, are excluded by the rule. A
   `REPORT` that fails it keeps today's answers.
2. The set's `ABORT` is known recorded: `DECIDE ABORT` after a refused `PREPARE` returned 0, or `DECIDE COMMIT` was
   answered `PROTO` with `ABORT` recorded, the test K189's `host_aborted_busy` makes (a resend meeting an earlier
   abort, the finisher's or the recovery pass's). `DECIDE` answered `STALE` (verdict reclaimed) says nothing about the
   outcome and stays `STALE`.
3. Nothing of the `REPORT` answered `STALE`, at packing or at a `PREPARE`: a lost compare keeps today's answer and
   replay.

**An earlier send of the same id, and why asking again is safe.** Every record has its PUT ticket, named by the write
and not by the publication id. At packing a record whose ticket is `PUBLISHED` is skipped, overwritten since or not
(`host_pub_pack`; rule 1, `n_skip`); a retired one answers `STALE` (rule 3); a stage `PREPARE` of a published record
answers OK and writes no stage under any transaction id; a record never published and overwritten is refused by the
[K122](../k/K122.md) guard. So a record sent again under a new id cannot apply twice or over newer bytes, a full image
sent without a compare (`EFS_CHUNK_BASE_UNCOND`) included: unit cases `k211_published_uncond_resent` (published,
overwritten, same and new id), `test_k122_late_prepare` and `k209_retired`, in `test_pub_stage.c`. Left, by reading: a
later set of an earlier send that is decided `COMMIT` and not yet resolved when the resend packs. The new status then
says that nothing applied shortly before that set does; its records, sent again, meet the standing stage (`EBUSY`) and
then their `PUBLISHED` tickets.

**No split under the old id.** Today a set found decided `ABORT` at `DECIDE` answers `STALE`, and
`host_pub_units_publish` then commits a set of several units unit by unit under their own transaction ids. The new
status is its own code, so it stops the loop instead: the same records go again under the new id.

Before the sets the handler also proposes lane activations and lane bootstraps; they publish none of the records. Size
claims travel in the records' publications, and `host_report_resolve` runs only after OK or `STALE`.

An abort not yet recorded stays `EBUSY`; the next resend finds it recorded and gets the new status. A refused one-chunk
`REPORT` is no transaction (one command): unchanged.

**Receipt (W155), by reading `request_receipt.c`.** The status needs its own mapping in `host_report_status_rc` (an
unknown one becomes `EIO`). `efs_receipt_run` runs a duplicate again unless the stored outcome is applied, which is safe:
the id stays aborted. `efs_receipt_outcome` would class the new code `unknown`, and outcomes merge by maximum over the
attempts of an id, so whoever reads a receipt must take this code as "nothing applied" from the status, not the
outcome.

**Mount** (`inode_rpc.c`, `write.c`; **both reserved, K171 session: the lead's permission needed**).

- The RPC layer returns the status to the report loop instead of resending the body as it does for `EBUSY`.
- The loop mints a new id (`report_pubid_mint`), sets `report_sent` to 0 and sends the same records after
  `EFS_BUSY_PACE_MS(n)`, `n` counting these rounds. No replay; `prev_sig` is cleared, so it is not a no-progress round.
- **What ends it.** A `fsync()`: the 8 s budget, or in a wait scope its end, and the RPC deadline, as now. These rounds
  have their own counter and do **not** count towards the loop's `attempt >= 7` cut for other errors: counted there,
  the call would end after eight sends and about 2 s of pauses, sooner than today's resends. A background pass stops
  after the third such round, as for `STALE`; the records stay marked.
- At the end the loop reports `EBUSY` as today (`fsync()` -1 `EIO`). After the new status `report_sent` is 0, so the
  loop's tail skips `report resolve` for it (that id's receipt would read `unknown`); after `EBUSY`, a lost reply, or a
  budget that ends with a send outstanding, the resolve runs as today.
- To list at the build: every other user of the `REPORT` reply.
- From the K171 session (its piece C, by reading `0ab43251a`, nothing built): the new branch goes back through the
  loop top, where the wait scope's end is checked, with no inner loop, and the aborted reply does not count as applied
  progress; once piece C drops the call totals a mounted call has no RPC deadline, so `report_retry_pause` always
  returns OK. These rounds must not raise `attempt` either, or the next `EBUSY` or network error after seven of them
  ends the call at once.

**What this does and does not give.** `fsync()` returns 0 on the first new id whose `PREPARE`s all pass: no intent of
another transaction on its rows, and for `past` no open reservation below its claim, on the inode row and on every lane
it touches. The blocker having finished is not enough if the next one is already there.

| Beside | Expected `fsync()` | Basis |
|---|---|---|
| the row's shapes (B `fsync()`s after each record) | 0 | in 20 of 20 traced rounds a resend had every `PREPARE` accepted (matched by time); traced without piece 1's pin check. **Not shown until `below` and `past` run 5 of 5** |
| B idle, or ending inside the budget | 0 | reading |
| B never pausing ([limit (a)](#limit-a-measured)) | not known; `EIO` is possible | in `stream` one `REPORT` of 280 records was answered `EBUSY` 38 times in 29.7 s and never `STALE`: no resend passed, so no new id would have (`88cd22f98`; members not traced) |
| B dead with a reservation open | `EIO` at the budget | K129's published limit, unchanged |
| A killed while retrying | nothing held | each refused id is aborted |

**If the runs show starvation, B has to give way.** Not designed; for the lead's ruling when there is a number. Piece 1's pin
cannot serve as it is: a refused stage aborts the whole transaction and its pin, a first pin past an open bound is
refused, and in `below` the claim lies under B's next offset, so it refuses B nothing. Keeping a transaction open with
only some stages stored would hold chunks against B and needs its own deadlock argument.

**Rejected: no client change, the server running a series of transaction ids under one publication id** (next one after
a recorded `ABORT`). The recorded `ABORT` is what stops a late copy of a request from applying after the mount has
moved on (a record published without a compare, `unconditional` in `publish.c`, would overwrite newer bytes); a series would run the late copy.

**Cost, not measured:** each refused id leaves a decision row and its log entries, as many ids as there are rounds.

**Checks for the build.** Server unit: one case per outcome (recorded, not recorded, twin committed, reclaimed,
`STALE`, a skipped record, a one-chunk record beside the set, the refused set not first, a resend after a split), and
a new id sent before its predecessor's `RESOLVE ABORT` has applied (`host_pub_unit_abort` can leave that to the
finisher; the old stages still stand on the same chunks). Client unit: new id, same records, no replay, ends at the
budget, background cut. Mounted: `below` and `past` 5 of 5 with `fsync()` and `close()` 0 on both mounts **and the file
content compared**, `beside` still 0 of 5, the K129 cell unchanged, limit (a) again with ids per `REPORT` counted. New
`tests/budgets.tsv` rows only.

### Limits of piece 1

- **(a)** A mount that keeps flushing multi-chunk `pwrite()`s past the end delays an appender's reservation:
  [measured](#limit-a-measured), no appender error, longest `write()` 1.3 s. Nothing in the rule queues the appender, so
  these are observed waits, not a bound.
- **(b), by reading, not measured:** the coordinating server drives a publication, so a dead mount alone leaves none
  undecided. A pin stays undecided only if that server (or its lead) stops between `PREPARE` and decision and no resend
  arrives. The inode group's recovery pass then looks at the shard 5 s after its first `PREPARE` and every 5 s after
  (pass every 1 s, 64 shards a pass) and aborts a record 5 s old: about 5 to 11 s with the clocks together, inside the
  appender's 25.5 s. **The age counts from the publication id's mint time, which is the mount's clock** (taken as it is
  while within 30 s of the server's): a mount clock ahead by d delays the abort to about d + 5 to d + 11 s, up to 35 to
  41 s, **past 25.5 s from d of about 15 to 20 s**. Thousands of due shards would queue at 64 a second. A decided, unresolved
  publication is finished by the decision sweep on the same pace. The refusal ends at the decision (aborted pins do not
  count). A finished transaction's pin refuses nothing: a late copy of an aborted, retired or reclaimed transaction's pin is
  skipped (unit cases `test_finished_transactions`). A late pin can claim past the size
([late pins](#late-pins)).

## Seven shapes with piece 1

**`beside` ran 5 of 5 with no failed or slow call; devel `514ec4cf3` in the same session failed it 5 of 5, both mounts'
`fsync()` and `close()` returning -1 `EIO` after 30 s. `below` and `past` still fail the writer's `fsync()` with `EIO`,
5 of 5 on both (piece 2), so the row does not close.** Head `50e48ec1a`.

| Shape | Runs with a failed or slow call: devel | with piece 1 | Files per run, piece 1 | Appends per run, piece 1 |
|---|---|---|---|---|
| `beside` | 5 of 5: [stuck state](#the-stuck-state), 30.0 s | 0 of 5 | 5 to 9 | 702 to 850 |
| `below` | 5 of 5: A `fsync()` `EIO` after 0.4 to 0.8 s | 5 of 5: A `fsync()` `EIO` after 0.4 to 2.1 s | 1 to 2 | 12 to 28 |
| `past` | 5 of 5: A `fsync()` `EIO` after 0.4 to 8.2 s | 5 of 5: A `fsync()` `EIO` after 1.2 to 8.2 s | 1 | 22 to 149 |
| `one` | 0 of 5 | 0 of 5 | 18 to 25 | 1418 to 1606 |
| `idle` | not run | 0 of 5 | 127 to 132 | 127 to 132 |
| `closed` | not run | 0 of 5 | 126 to 132 | 126 to 132 |
| `below-idle` | not run | 0 of 5 | 94 to 96 | 94 to 96 |

- With piece 1, in the 10 failed runs no call of B failed, mount C's first two and last `read()` of the file succeeded
  within 0.2 s (40 to 45 reads in 45 s), and the members logged no refused `RESOLVE` of a commit. The driver counts
  these only in a failed run; the logs of the clean runs were not searched.
- Devel `beside`: members logged 81 to 201 refused `RESOLVE`s (`EBUSY`) a run; mount C's `read()` was -1 `EBUSY` after
  38.8 and 58.1 s in 2 runs, and its first data came after 0.8 to 67.9 s in the others.
- Appends beside a writer that stays in one chunk (`one`, 60 s a run), round by round: piece 1 1486, 1439, 1418, 1606,
  1458; devel 1400, 1604, 1543, 1465, 1435. The ranges overlap. Piece 1 ran first in every pair (1-minute load at its
  start 1.2 to 6.9, at devel's 3.3 to 6.8). File content was not compared in the shape runs.

Run: intel2, 6.12.0-211.67.1.el10_2, 8 CPUs, gcc 14.3.1, Python 3.12.15, 3 servers and the mounts on one host, TCP
loopback, xfs, one fresh cluster per run, `--quota 8G`, ports 19500 to 19599. Normal build,
`make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd`: head `efsd` `1ae9a3afdeb6c841`, `efs-fuse` `015f516e87546e12`;
devel `514ec4cf3` with the head's driver, `389b5f541d9a1213`, `10be700140914a62`; the driver prints the binaries that
ran. `EFS_EVIDENCE_PORTS=19500-19599 EFS_EVIDENCE_REUSE=1 timeout -k 5 285 python3
scripts/evidence/k190/append_beside.py 60 SHAPE`; 5 rounds, head then devel for each of the four shapes both ran,
shape order turning: 55 runs, each exit 0, no kernel error. An earlier read on `0595201d9`, before the pin change and
K209, gave the same outcomes (`~/efs-artifacts/k211-edge-20261130/`, `SHA256SUMS` sha256
`d8627868bbba1555a221ecf80f7498f62728f58301b2d8429f6993328b0e2207`).

**An appender alone shows no clear cost.** Mount B appends 64 bytes + `fsync()` back to back for 60 s, no other writer
(`limit_a.py 60 none 0`), normal builds as above (`efs-mgmt` `aaf101efc50c3275`, devel `cd821a3b616001c6`), run order
head, devel, devel, head, head, devel. Appends: piece 1 1235, 1256, 1271; devel 1360, 1257, 1255. Medians 1256 and
1257; the one devel run of 1360 stands 7 to 10 % above the other five. Median `write()` 14 ms in every run but that one
(12 ms). Three runs a side do not exclude a small cost. By reading, every reservation now reads the file's pin rows;
what a long history of deleted pins adds to that was not measured.

Logs, run scripts and outputs of the shape runs, these runs and the K129 cell:
`~/efs-artifacts/k211-acc-20261130/intel2/`, `SHA256SUMS` sha256
`5c65afdb59c830ecceddf8ac70c6b6dc36fefcf892642151e0f5a66ed29dddfb`.

## Limit (a), measured

POSIX terms: with piece 1, **no `write()` or `fsync()` of the appender failed** in 9 runs of 60 s beside mounts that
kept writing past the end; its longest `write()` was 1.34 s and its longest span without a durable append 1.4 s (the
appender's own limit is 25.5 s). **The writer's `fsync()` still returns -1 `EIO` in 5 of those 9 runs** (the `past`
shape, piece 2). That is not a regression of piece 1: `past` fails 5 of 5 on the unpatched tree of the
[edge table](#edges), and on devel `fdea83805` none of the 3 shapes tried finished, with the stuck state's mount lines.

Driver [`limit_a.py`](../../../scripts/evidence/k211/limit_a.py)` 60 MODE PAUSE`: mount B appends 64 bytes +
`fsync()`, waits PAUSE seconds, again. `sync`: mount A `pwrite()`s 512 KiB past the end + `fsync()` back to back; `big`:
2 MiB; `stream`: no `fsync()` until the end; `two`: mounts A and C each as `sync`; `four`: two such threads on each.
Every record and block whose `fsync()` returned 0 read back once and exact from a fourth mount.

| Mode | PAUSE | B appends | B `write()` median, max | B longest span | Writers' `fsync()`: `EIO` of all |
|---|---|---|---|---|---|
| `none` (B alone) | 0.2 | 228 | 15, 125 ms | 0.2 s | no writer |
| `sync` | 0.2 | 175 | 93, 262 ms | 0.3 s | 0 of 1196 |
| `big` | 0.2 | 182 | 47, 303 ms | 0.5 s | 0 of 657 |
| `stream` | 0.2 | 131 | 136, 671 ms | 0.8 s | 0 of 1 |
| `two` | 0.2 | 148 | 145, 970 ms | 1.0 s | 13 of 1728 |
| `four` | 0.2 | 139 | 151, 1337 ms | 1.4 s | 3 of 1840 |
| `sync` | 0 | 852 | 23, 211 ms | 0.3 s | 14 of 29 |
| `two` | 0 | 748 | 24, 332 ms | 0.5 s | 39 of 128 |
| `four` | 0 | 801 | 23, 258 ms | 0.4 s | 11 of 120 |
| `stream` | 0 | 1051 | 18, 160 ms | 0.2 s | 0 of 1 |
| `two` (no appender) | off | none | | | 0 of 2963 |
| `four` (no appender) | off | none | | | 0 of 4103 |

- Beside an appender that never pauses the writers are slowed hard: `sync` made 29 `fsync()` calls (15 returned 0)
  against 1196, and one `four` `fsync()` took 17.4 s.
- In the 5 runs with `EIO` the failed writer flushes log `report-no-progress rounds=2` and `rc=-14`, as in the traced
  `past` runs; members were not traced. `two` and `four` without the appender had no failure (`sync` has no such
  control).
- `stream`: mount A logged 1 (PAUSE 0.2) and 3 (PAUSE 0) failure lines for background flushes. With PAUSE 0 one
  `REPORT` was answered `EBUSY` for 29.8 s (38 attempts) and logged `report-sync-fail rc=-1`, outcome unknown. No
  `pwrite()` and not the final `fsync()` returned an error, and every block read back exact.
- Devel `fdea83805`, `sync` 0.2, `two` 0.2, `sync` 0: no run finished within 160 s. In each, mount B's flush failed
  (`dcache-flush-fail stage=put rc=-13`) and mount A logged a `report-sync-fail` after 30 s; the driver was killed, so
  there are no counts (log directories ending `-334141`).
- Limits: one run a cell; the waits include plain load (the run does not separate them from refused reservations); one
  host.

Run (before the pin change and the K209 merge; of this table only the appender alone was
[repeated on the final head](#seven-shapes-with-piece-1), back to back): intel2, 6.12.0-211.67.1.el10_2, 8 CPUs,
gcc 14.3.1, Python 3.12.15, 3 servers and the mounts on one host, TCP loopback, xfs, `--quota 20G`, ports 19500 to
19599. Normal build (no fault hooks) of `88cd22f98`: `efsd`
`44bc8b4c8008bea0`, `efs-fuse` `8607de5ef1863eb3`, `efs-mgmt` `ede5b66eb5ab1cb9`; devel: `1cd4f86f7f7c709a`,
`fe8302449cf15362`, `d5c1c2f6bb201a55`. The first six rows ran the driver before the `off` choice was added. In a built
tree: `make -j8 efsd efs-fuse efs-mgmt`, then `python3 scripts/evidence/k211/limit_a.py 60 sync 0.2` with `PYTHONPATH`
holding the port-confining `sitecustomize.py`; it removes its mounts and servers, its directory under `TMPDIR` stays.
Logs (with the unit logs below): `~/efs-artifacts/k211-lima-20261130/`, `SHA256SUMS` sha256
`83fce093ae2642f8de6dee38e31ba387c005c1c9594849ceb8a4e581eaaee2dd`.

## Checks of piece 1

- Forced mounted case `tests/test_k211_append_beside.py` (publication held after `PREPARE`, then after commit): fcstor008,
  `35821450b`, 8 copies at once, 3 rounds, 24 of 24 pass, 3.5 to 6.0 s; `tests/faults/efsd` `2d5c8320dae3da5d`,
  `efs-fuse` `4fb556bdf6073b43`. Logs `~/efs-artifacts/k211-rows-20261130/`, `SHA256SUMS` sha256
  `8b7693a9205ad89171748d816410d587754948244f22422e278bcc506491a5c5`.
- intel2, `d0c309345` plus the change committed as `35821450b`: `test_k211_pin_claim`, `test_pub_stage`,
  `test_append_cleanup`, `test_append_transaction`, `test_txn`, `test_txn_retire`, `test_meta_apply`, `test_sim` exit 0.
- Mutations: without the retired-transaction rule the late-pin case fails; with the bound check moved before the own-pin
  lookup the resent-pin cases fail.
- Resent pin beside another transaction's intent on the inode row (`test_pin_resend`), fcstor008: with the intent check
  in front of the lookup (as on devel) the case fails (`EBUSY` for the same pin); after the move the eight unit binaries
  above exit 0. Without the intent check a first pin is accepted and the case fails. This move came after the mounted
  runs above. fcstor008, `0595201d9` plus the change committed as `ea9260818`; `make -j8 tests/NAME`, then
  `./tests/NAME`. Logs `~/efs-artifacts/k211-pinmove-20261130/`, `SHA256SUMS` sha256
  `29e8b3eb961e158dfc8d216132e3674fe7c43fc0ef7877aeb5ac4d5ea73cf061`.

- Forced case after the pin change `ea9260818`: fcstor008, `0d645e7d1` plus the test's own clean-up (it removes its
  work directory after a pass), 3 runs one at a time, each with an empty `TMPDIR`: 3 pass in 4.5 to 4.9 s, nothing left
  in `TMPDIR`. `tests/faults/efsd` `873bd163debed763`, `efs-fuse` `36350e01c2f6c2e8`. Logs
  `~/efs-artifacts/k211-forced-20261130/`, `SHA256SUMS` sha256
  `143877d1b103fe2b7269fa586e541e9e46fcd406edac70ea89f121183460337d`.

- Late pins (`test_late_pin_of_a_commit_past_a_reservation`: retired and unretired `COMMIT`, retired `ABORT`,
  reclaimed are stored, undecided and unretired `ABORT` are refused; `test_stage_then_reservation_then_pin`: the refused
  live transaction aborts with no stage and no pin left), fcstor008, devel `514ec4cf3` merged (`0385bd8a9`) plus the
  change committed with this text: `test_k211_pin_claim`, `test_pub_stage`, `test_txn`, `test_txn_retire`,
  `test_meta_apply`, `test_sim`, `test_append_cleanup`, `test_append_transaction` and `tests/test_txn_batch_apply.py`
  exit 0. Mutants: no exemption, `COMMIT` only, every decided verdict, no refusal at all; each fails the unit test.
  Logs and scripts `~/efs-artifacts/k211-late-20261130/rule/`, `SHA256SUMS` sha256
  `850d79ff5552806d1459900b1b960843951d36f3976b3e571d012341ad7c2623`; the probe of the earlier head is one level up, its `SHA256SUMS` sha256
  `478962193cc093879b64a7b924725e2203e663804cecc0ca501ba54dc567ed3c`.

### Final head

**Code of `50e48ec1a` (devel `514ec4cf3` merged in `0385bd8a9`): every K211 unit case and the 18 mounted append and
publication tests pass; the unit list fails 19 commands, the same 19 as devel under the same wrapper.** This is not one
clean `make test`. fcstor008, 5.14.0-687.39.1.el9_8, gcc 11.5.0, Python 3.9.25, normal build `efsd`
`17b5df5410b2da20`, `efs-fuse` `9af48fd2d469fb6b`, `efs-mgmt` `e19e8bab6d1dc5da`, `tests/faults/efsd`
`fee76389d5cc5e3a`.

| Check | Command | Result |
|---|---|---|
| Unit list (the `make test` target), no IP socket allowed | `cc -O2 -o nonet scripts/evidence/k171/nonet.c`; `EFS_TEST_TARGET=test EFS_TEST_JOBS=8 ./nonet bash scripts/make_test_summary.sh` | 750 commands, 19 FAIL, 4 NOTRUN; devel `514ec4cf3`: 749, 19 FAIL, 4 NOTRUN, same failed list |
| Those 19 where they can run | `unshare -rn sh -c 'ip link set lo up && exec CMD'`; the mounting ones with the port variables below | 13 pass in a private network namespace; 5 mounted pass (`b6_room_claimant`, `k102_removed_inode_flush`, `k190_swept_base_live`, `k38_swept_hint_live`, `k90_unmount_enospc`); `test_declaration_gate` fails the same on both, 3 of 3, line 365: NOTRUN |
| The 4 NOTRUN | | `direct_io_required` (mount refused under `nonet`; passes with ports), cluster stop scripts absent, valgrind, RDMA hardware |
| Mounted, one at a time | `make -j8 all`; `EFS_EVIDENCE_PORTS=19500-19599 EFS_EVIDENCE_REUSE=1 python3 tests/test_NAME.py` | 18 of 18 pass: `k211_append_beside`, `k209_late_prepare`, `k129_idle_appender`, `k129_dead_appender`, `k137_shared_append`, `k137_foreign_hold`, `k142_ordered_wait`, `k114_false_cut append`, `k188_held_append` (`rewrite`, `cut`, the other five modes), `k191_failed_append`, `k191_late_reserve`, `k171_halted_leader_abandon`, `k187_held_read_grow`, `k42_peer_stop_open`, `report_stepdown`, `append_sequence` |
| ASan+UBSan | `EFS_SAN_ONLY="meta_apply append_transaction txn" ./nonet bash tests/sanitizer_check.sh asan`, then `EFS_SAN_LIST` with the two pin binaries in the sanitized tree | `meta_apply`, `append_transaction`, `txn`, `pub_stage`, `k211_pin_claim` pass |
| TSan | same with `tsan` | `meta_apply`, `append_transaction`, `pub_stage`, `k211_pin_claim` pass (no `txn` entry ran) |

`make test-long` as a whole was not run. Logs, run scripts, trees as diffs and the late-chunk probe:
`~/efs-artifacts/k211-acc-20261130/fcstor008/`, `SHA256SUMS` sha256
`853eb339e811e5fc8314b064ebe3480edc7259730536d64ee58469f576961003`.

### After the merge of devel `d6f4aee8e`

**Merged head `384bfba92`: the unit, mounted and sanitizer checks below pass.** The merge (waves 173 and 174) changes
one source file, `plock_init.c` ([K207](../k/K207.md)), and adds three unit cases to `tests/test_pub_stage.c`
([K204](../k/K204.md)). The shape runs, the append counts, the K129 cell, the 18 mounted tests and the unit list were
not repeated on it. fcstor008, `make -j16 all tests/faults/efsd` and the unit binaries: `efsd` `032e018576fce485`,
`efs-fuse` `9f7c2efcb6d2efc8`, `efs-mgmt` `983baec197f4e395`, `tests/faults/efsd` `d97350daa7969eb7`; 10 compiler
warnings, none in a file changed here. Under `nonet`: `test_pub_stage`, `test_k211_pin_claim`, `test_txn`,
`test_txn_retire`, `test_meta_apply`, `test_sim`, `test_append_cleanup`, `test_append_transaction`,
`test_txn_batch_apply.py`; ASan+UBSan and TSan of `meta_apply`, `pub_stage`, `k211_pin_claim` (commands as above).
Mounted, ports 19500 to 19599: `k211_append_beside`, `k209_late_prepare`, `k207_otrunc_writer`. On the Mac:
`test_make_test_recipe.py` (budgeted gate 1689 of 1750 s), `test_code_graph.py`, `make docs-check`. Logs, run script and
the tree as a diff: `~/efs-artifacts/k211-acc-20261130/merge/`, `SHA256SUMS` sha256
`0521d815f1003ffa520ef90e32f9c529254137ec15718bd77a43ef5a087eede5`.

### Checks of piece 1b

**Merged head `b916651ed` (devel `e0d74a62a`): units, the mounted append and publication tests and both sanitizers pass;
`beside`, `one`, `idle`, `closed` and `below-idle` have no failed call in 5 of 5 runs; `below` and `past` still fail the
writer's `fsync()` with `EIO` in 5 of 5 (piece 2).** intel2, 6.12.0-211.67.1.el10_2, 8 CPUs, gcc 14.3.1, Python 3.12.15,
TCP, 3 members and the mounts on one host, ports 19500 to 19599; normal `efsd` `b8f93a738fb32a4a`, `efs-fuse`
`72c78a44981ccbb1`, `efs-mgmt` `784ca8ed2f820c54`, `tests/faults/efsd` `89465313d479ef6c`. 8 compiler warnings (not
compared file by file with devel).

| Check | Command | Result |
|---|---|---|
| Unit, C | under `nonet`: `test_meta_apply`, `test_pub_stage`, `test_k211_pin_claim`, `test_append_transaction`, `test_append_cleanup`, `test_append_interleave`, `test_txn`, `test_txn_retire`, `test_sim` | 9 of 9 |
| Unit, Python | under `nonet`: `test_append_images_one_shard`, `test_append_cohort`, `test_append_reserve_budget`, `k191_one_file`, `k191_close_step`, `k191_owed_abandon`, `k171_append_identity`, `k171_append_handoff`, `u4_utimens_receipt`, `k170_open_flush`, `k32_entry_count`, `pub_unit_setup`, `pub_units`, `txn_batch_apply`, `txn_stack_frames`, `k161_retained_create_parent`, `k165_report_wait`, `k189_still_local`, `k194_report_resolve`, `fin_abort_handoff`, `txn_recovery_priority`, `recovery_pin_owner`, `txn_decision_sweep`, `faults/test_append_cleanup_retry` | 24 of 24 |
| Mounted, one at a time | `k211_append_beside`, `k205_prepare_stopped`, `k205_forward_cut`, `k191_failed_append`, `k191_late_reserve`, `k129_idle_appender`, `k129_dead_appender`, `k137_shared_append`, `k137_foreign_hold`, `k142_ordered_wait`, `k187_held_read_grow`, `k42_peer_stop_open`, `report_stepdown`, `append_sequence`, `k171_halted_leader_abandon`, `k209_late_prepare`, `k207_otrunc_writer`, `pub_unit_forward_abort`, `k43_coordinator_kill`, `k190_swept_base_live`, `k114_false_cut append`, `k188_held_append` (`rewrite`, `cut`, the other five) | 24 of 24. `report_stepdown` 78 s here, over its 65 s budget, which is from other hosts ([71.2 s on intel2](gate-budget-20261129.md) before this change) |
| ASan+UBSan, TSan | the first six C unit programs built with the flags of `tests/sanitizer_check.sh`, run by it with `EFS_SAN_LIST` | 6 of 6 each |

Seven shapes, [`append_beside.py`](../../../scripts/evidence/k190/append_beside.py)` 60 SHAPE`, 5 runs a shape, no
control tree in this session (devel's counts are [above](#seven-shapes-with-piece-1)):

| Shape | Runs with a failed or slow call | Per run |
|---|---|---|
| `beside` | 0 of 5 | appends 747 to 831, writer `fsync()` 48 to 72 |
| `one` | 0 of 5 | appends 1399 to 1462, writer `fsync()` 136 to 152 |
| `idle` | 0 of 5 | 120 to 133 files |
| `closed` | 0 of 5 | 127 to 133 files |
| `below-idle` | 0 of 5 | 93 to 97 files |
| `below` | 5 of 5, writer `fsync()` `EIO` | after 0.6, 2.1, 2.8, 0.7, 0.8 s |
| `past` | 5 of 5, writer `fsync()` `EIO` | after 2.0, 1.0, 0.4, 0.6, 0.3 s |

Unit cases first: on piece 1's code the release cases fail (8 checks) and the in-flight cases pass. Mutants, each turning
`test_k211_pin_claim` red: no intent check in `pub_pin_prepare`; no claim check in the release; no re-check after its
`PREPARE`s; the content epoch not carried by the abandon, and by the session cleanup.

Added after these runs: `test_release_of_the_only_reservation_under_a_pin`, on the sources of `2c9cf549e` (same host):
`test_k211_pin_claim` PASS in 1.9 s; with both claim checks removed it fails 13 checks, that case's size check among
them. Not run under the sanitizers. Command: `make -j8 libefs.a tests/test_k211_pin_claim`, then the binary under
`nonet`.

Evidence `~/efs-artifacts/k211-1b-20261130/` (`intel2.tar.gz`: every log of both runs; `mutants.out`, `before-fix.txt`,
run scripts); the hash of its `SHA256SUMS` is at the end of the next paragraph. The stores,
trees and builds on intel2 were deleted; they come from the commits and the scripts. The scripts: `run.sh` (head
`286937bf1`, units, mounted, then the fairness runs on the probe copy), `m.sh` (the merged head), `mut.sh`.

**Wave 176 merged: head `a262159e5` (devel `0ab43251a`, which changes only the client's `write.c` files in source):
107 of 107 steps exit 0 and the seven shapes read as above.** Same host and ports; normal `efsd` `bfb57535d859a087`,
`efs-fuse` `4c0f995f811b98c7`, `efs-mgmt` `b6dbbec4bf552b77`, `tests/faults/efsd` `ad61c03091e83800`. Units 9 C and 38
Python under `nonet` (the 24 above; the added case is in `test_k211_pin_claim`; plus `client_memory`,
`k122_report_loop`, `k170_drain_scratch`, `k171_reclaim_count`, `k171_report_wait`, `k176_flush_park`,
`k38_stale_span_replay`, `pressure_admission`, `pressure_contention`, `pressure_wait_budget`, `put_pool_budget`,
`report_pressure`, `report_snapshot_locks`, `stale_recovery`), the same 24 mounted tests (`report_stepdown` 74 s).
Shapes, 5 runs each: `beside`, `one`, `idle`, `closed`, `below-idle` no failed call (writer `fsync()` per run 56 to 80,
120 to 200, and 126 to 132, 127 to 131, 93 to 97 files); `below` writer `fsync()` `EIO` 5 of 5 after 0.4 to 2.1 s, `past`
5 of 5 after 0.3 to 4.1 s. Not repeated on this head: sanitizers, fairness. Script `m2.sh`, logs `intel2-w176.tar.gz`
in the evidence directory above; `SHA256SUMS` there has sha256
`41b8e48a3892d0711738cb95ba4b67a2883dfac9835e8638bf8ea9598f3a3344`.

### Checks of the narrowing

**`d0acafa00` (on devel `9a5b886d7`): units and mounted tests pass, and the seven shapes, one run each, read as before:
`below` and `past` fail the writer's `fsync()` with `EIO` (after 0.5 and 8.2 s), the other five have no failed or slow
call.** intel2, same configuration as above; `efsd` `f6bf8e9a0718d4de`, `efs-fuse` `57715de849d7e2af`, `efs-mgmt`
`aeb2972da7b400e0`, `tests/faults/efsd` `2f480b01e2a4c3aa`. Units: the 9 C and 38 Python of the paragraph above, under
`nonet`, 47 of 47. Mounted: the same 24 of 24 (`report_stepdown` 77 s, over its 65 s budget as before).
`test_k211_pin_claim` 3 s (budget 5 s). Not run: sanitizers, fairness, `make test` and `test-long` as wholes, a mounted
run that forces either order, a member restart.

Ten one-line mutants each turn `test_k211_pin_claim` red (4 to 9 checks; clean before and after): no intent check in
`pub_pin_prepare`; no claim check in the plan; no re-check after the `PREPARE`s; the content epoch not carried, by the
abandon and by the session cleanup; the plan, and the re-check, asking without another open reservation; the plan
reporting every release as the only one; the "ask again" flag dropped, by each of the two callers.
`test_release_after_a_store_reopen` closes and reopens an LSM store between the pin and the release; it is not a member
restart, which has no case.

Evidence `~/efs-artifacts/k211-2-20261130/` (`narrow-intel2.tar.gz`: every log; `mutants-intel2.tar.gz`: the mutant
logs and `mut.sh`; `m.sh`, the run script), `SHA256SUMS` sha256 as
[below](#checks-of-the-release-fix). Reproduce: `bash m.sh TREE` from the directory
holding a tree of the commit (without `graphify-out/`), then `bash mut.sh TREE`.

### Checks of the release fix

**`9699ac41c` (the narrowing and the release fix, devel `c87f9eeff` merged): units and mounted tests pass; `beside` has
no failed or slow call in 5 of 5 runs; `below` and `past` still fail the writer's `fsync()` with `EIO` (after 3.5 and
0.8 s, one run each).** intel2, same configuration as above; `efsd` `a055431a4f6e1eb7`, `efs-fuse` `94959461869fc0c3`,
`efs-mgmt` `6aa1df7381524c48`, `tests/faults/efsd` `2ae7d07327d52e29`. Unit list: 253 steps (build, the 9 C units, and
Python units under `nonet`), 233 exit 0; the other 20 are mounted tests that the list holds too, which `nonet` refuses at
`socket()` (`PermissionError`), and all 20 exit 0 in the mounted run. Mounted: 25 of 25 (`report_stepdown` 75 s, over its
65 s budget as before). Shapes: `beside` writer `fsync()` 56 to 80 per run, the appender 761 to 919; `one`, `idle`,
`closed`, `below-idle` one run each, no failed or slow call. Build warnings: seven kinds, one of them in a test on
devel (`test_k211_pin_claim.c:604`, unused `parts`). Not run: sanitizers, fairness, a mounted run that forces either
early return.

**With devel `b471fcad3` merged (waves 183 to 185), head `ae5a682eb`: 245 unit steps exit 0, the other 20 are the mounted
ones again, and mounted 27 of 27** (the 25, `test_k204_pin_finish.py`, `test_k204_own_marks.py`; `report_stepdown`
70 s). `efsd` `26b99f0d07a4f249`, `efs-fuse` `5c203bfe471c2065`, `efs-mgmt` `4dd787f4c4192777`, `tests/faults/efsd`
`656fec1d6e90c9c6`. The unit list adds 12 devel harnesses. Shapes not repeated on this head by itself.

Evidence: the same directory (`c1-logs.tar.gz`, `merged-logs.tar.gz`; `m4.sh` and `m7.sh`, the run scripts),
`SHA256SUMS` sha256
`77f420bd00dedb668715a86e77ff40b08af18a069c05ca7ce2d6058c790c38cf`.
Reproduce: `bash m4.sh TREE units`, then `bash m4.sh TREE mounted control`; for the merged head `bash m7.sh TREE units`,
then `bash m7.sh TREE mounted tests`. `m7.sh` is committed with piece 2 as
[`piece2_tests.sh`](../../../scripts/evidence/k211/piece2_tests.sh).

## Piece 2: built

In POSIX terms: in `below` and `past` the writer's `fsync()` returned -1 `EIO` within seconds; with piece 2 it returns 0
and the file holds the bytes (5 of 5 runs each). A refused flush is asked again under a new publication id.

- **Server** (`raft_host.c`): `REPORT` status "aborted" (`EFS_INODE_RPC_REPORT_ABORTED`) in place of `EBUSY` for a
  refused `PREPARE`, and of `STALE` for a `DECIDE` that finds `ABORT`, only when the `ABORT` is recorded, every record
  of the `REPORT` is in a publication set, and the set is the first. Anything else keeps the earlier answers.
- **Mount** (`write.c`, `inode_rpc.c`): the same records go under a new id after `EFS_BUSY_PACE_MS(n)` (50 ms doubling
  to 800 ms), with no replay, inside the flush's existing budget; a background pass stops at its third such answer and
  the loop yields to a caller waiting for the file. A flush that ends this way ends as `EBUSY` (`fsync()` -1 `EIO`). The
  lookup of a lost reply that is answered "aborted" is handled as `STALE`. No timer or bound was added or raised.
- **The pause count restarts after a replay** (a waiting caller only; not in the design note). Built to the note
  (`7cb6947a4`), the count lasted the whole call. In `beside` run 2 one `fsync()` took 19.6 s and returned 0: 25
  "aborted" answers in that window, each from the fifth on followed by 800 ms, after which the resent records were
  mostly stale and replayed (19 replay lines in the window); about one send in 0.87 s reached the pin. `beside` was 4 of
  5.
  Fixed in `42b00a54a`; unit case in `test_k122_report_loop.py`, red before.

A new publication id cannot apply a record twice or over newer bytes: the reasons are in the
[design note](#piece-2-design-note), cases in `test_pub_stage.c`.

## Checks of piece 2

**`below` and `past` 5 of 5 with `fsync()` and `close()` 0 on both mounts and the file content compared, `beside` 0 of 5
with a failed or slow call, the K129 cell unchanged, no errno in limit (a): on `42b00a54a` (devel `c87f9eeff`) and again
on `eb64b6fb9` (devel `b471fcad3`, waves 183 to 185, merged). Later heads:
[the other group's leader](#a-refusal-from-the-other-groups-leader) and [the merged head](#on-the-merged-head-20095c86e).** intel2, 6.12.0-211.67.1.el10_2, 8 CPUs, gcc 14.3.1,
Python 3.12.15, 3 servers and the mounts on one host, TCP loopback, xfs, normal builds.

| Tree | `efsd` | `efs-fuse` | `efs-mgmt` | `tests/faults/efsd` |
|---|---|---|---|---|
| `42b00a54a` | `dc6e06e2ecf7c60d` | `2749ab8bdaf07306` | `d35110c711a500a1` | `da544c9db3723ebf` |
| `eb64b6fb9` | `116c6de2e7c47253` | `67de9a44be00b469` | `88aca6bd36cba1f7` | `7e66435f82ea73e8` |

Without piece 2: `9699ac41c` ([its binaries](#checks-of-the-release-fix)) beside `42b00a54a`, `ae5a682eb` beside
`eb64b6fb9`.

Units: the list of [the release fix](#checks-of-the-release-fix), 233 exit 0 on `42b00a54a` and 245 on `eb64b6fb9` (12
more harnesses), the other 20 the mounted ones that `nonet` refuses, which exit 0 in the mounted run. Mounted: 25 of 25
and 27 of 27 (`report_stepdown` 71 and 78 s, over its 65 s budget). Build of `42b00a54a`: the same warnings without the
one in `test_k211_pin_claim.c`. Mutants, on `7cb6947a4` (these server lines are unchanged since): 9 of 10 one-line mutants of
the status and its conditions turn `test_k32_entry_count.py` or `test_k137_status_map.py` red; the tenth (the
`DECIDE` branch without its `PROTO` test) is equivalent, `host_aborted_busy` answers `BUSY` only for `PROTO`.

Shapes, [`append_beside.py`](../../../scripts/evidence/k190/append_beside.py)` 60 SHAPE`, per run:

| Shape | Failed or slow call | Writer `fsync()` | Appender `fsync()` | "aborted" answers (most on one file) |
|---|---|---|---|---|
| `below`, 5 runs | none | 192, 272, 232, 264, 312 | 442, 400, 402, 413, 379 | 79 (10), 162 (10), 86 (9), 143 (14), 145 (8) |
| `past`, 5 runs | none | 96, 104, 40, 32, 48 | 857, 817, 750, 851, 1061 | 130 (19), 147 (21), 62 (17), 59 (25), 91 (29) |
| `beside`, 5 runs | none | 56, 48, 48, 56, 88 | 777, 777, 791, 728, 846 | 16 (7), 34 (7), 24 (7), 21 (6), 264 (37) |
| `beside` without piece 2, 5 runs | none | 80, 56, 72, 56, 72 | 898, 761, 919, 771, 842 | status absent |
| `one`, `idle`, `closed`, `below-idle`, 1 run each | none | 160, 1032, 1040, 648 | 1503, 129, 130, 81 | 0 |

Without piece 2, `below` and `past` (one run each) failed the writer's `fsync()` with `EIO`. In `beside` piece 2's
writer made 296 `fsync()` calls in five runs against 336 (not a tested difference). A call under 15 s is not timed by
this driver.

On `eb64b6fb9`:

| Shape | Failed or slow call | Writer `fsync()` | Appender `fsync()` | "aborted" answers (most on one file) |
|---|---|---|---|---|
| `below`, 5 runs | none | 296, 296, 216, 280, 216 | 397, 392, 367, 364, 407 | 156 (9), 151 (9), 54 (7), 135 (11), 70 (8) |
| `past`, 5 runs | none | 40, 56, 64, 48, 40 | 926, 668, 663, 841, 1178 | 61 (19), 78 (17), 74 (17), 66 (15), 91 (27) |
| `beside`, 5 runs | none | 56, 48, 56, 64, 48 | 753, 779, 817, 727, 776 | 31 (8), 31 (9), 23 (7), 22 (5), 31 (9) |
| `one`, `idle`, `closed`, `below-idle`, 1 run each | none | 152, 1064, 1024, 728 | 1461, 133, 128, 91 | 0 |

**Limit (a)**, [`limit_a.py`](../../../scripts/evidence/k211/limit_a.py)` 60 MODE PAUSE`, 11 runs a tree. All 33 runs: no
`write()` or `fsync()` errno on any mount, no appended record missing or doubled, no wrong block, no flush-failure line.
`7cb6947a4` is without the pause restart. One run a cell, the trees hours apart. Triples are runs 1, 2, 3.

| Mode, PAUSE | Tree | Writers' `fsync()` | Longest writer `fsync()` ms | "aborted" ids a run | Appender's longest `write()` ms |
|---|---|---|---|---|---|
| `sync`, 0 | `7cb6947a4` | 192, 32, 50 | 9829, 14314, 15624 | 214, 49, 55 | 369, 235, 197 |
| | `42b00a54a` | 205, 113, 45 | 5758, 8329, 10865 | 214, 172, 48 | 282, 429, 252 |
| | `eb64b6fb9` | 135, 48, 51 | 11479, 9210, 11906 | 187, 45, 47 | 289, 305, 234 |
| `two`, 0 | `7cb6947a4` | 500, 186, 215 | 4220, 11384, 12424 | 496, 166, 153 | 1928, 558, 522 |
| | `42b00a54a` | 172, 228, 574 | 6752, 4773, 4956 | 153, 193, 499 | 314, 772, 4834 |
| | `eb64b6fb9` | 259, 109, 251 | 10026, 10776, 8092 | 178, 117, 185 | 707, 450, 536 |
| `four`, 0 | `7cb6947a4` | 220, 793, 300 | 7292, 5899, 6020 | 137, 436, 179 | 368, 1358, 752 |
| | `42b00a54a` | 846, 305, 349 | 5844, 8621, 5595 | 432, 166, 149 | 3081, 1417, 1395 |
| | `eb64b6fb9` | 244, 675, 758 | 8939, 4190, 5815 | 124, 420, 417 | 641, 1280, 862 |
| `sync`, 0.2 | `7cb6947a4` | 1129 | 417 | 179 | 254 |
| | `42b00a54a` | 1151 | 361 | 172 | 327 |
| | `eb64b6fb9` | 1025 | 348 | 171 | 281 |
| `two`, 0.2 | `7cb6947a4` | 2022 | 466 | 427 | 1063 |
| | `42b00a54a` | 1437 | 580 | 311 | 962 |
| | `eb64b6fb9` | 1958 | 808 | 379 | 881 |

- The ids are counted per run, over all the writer's `REPORT`s; the most for one `REPORT` was not counted.
- Beside an appender that never pauses a writer's `fsync()` can take seconds (longest 11.9 s on `eb64b6fb9`) and returns
  0; with piece 1 alone it returned -1 `EIO` in 5 of its 9 runs beside an appender ([measured](#limit-a-measured)).
- **The appender waits longer in the tail than without piece 2:** in the nine PAUSE 0 runs its longest `write()` was
  1.9 s on `7cb6947a4`, 4.8 s on `42b00a54a` and 1.3 s on `eb64b6fb9`, against 0.33 s in the PAUSE 0 runs of piece 1
  alone (1.3 s over all of those). No failure (its own limit is 25.5 s); it made 6678, 6663 and 6714 appends in them.
  Nothing queues either side, so these are observed waits, not a bound. Making the appender give way is not designed.

**K129 cell**, unchanged on both trees: `just` 3 of 3, B's `fsync()` and `close()` -1 `EIO` after 30.0 s; `append` 3 of
3, `write()` -1 `EIO` after 25.84 to 25.87 s, `fsync()` and `close()` 0; A's synced records present, final size 1048576.

### A refusal from the other group's leader

**Piece 2 as first built answered a refusal that came from the other metadata group's leader with plain `EBUSY`, so the
mount sent the dead id again and again; one `past` run's `fsync()` returned 0 only after 17.1 s, and with the leaders
placed apart another's after 28.4 s, 1.6 s short of the 30 s at which such a call fails. Fixed in `72c649287`; in the
before and after runs below, no resend on it met its own abort and no call took 15 s. A later call on the
[merged head](#on-the-merged-head-20095c86e) took 16.1 s.** In POSIX terms: mount A's `fsync()` of a
`pwrite()` past the end, beside mount B's `O_APPEND` `write()`s, every member up, members 1 and 3 each leading one
metadata group.

How it showed, on `5bc774a06` (`eb64b6fb9` with the evidence line of `limit_a.py` and devel `d60ecf587`; `efsd`
`3060026ebeedd0b4`, `efs-fuse` `b4dcca0aadae4434`): units 245 and the 20 mounted ones, mounted 27 of 27
(`report_stepdown` 71 s), `below` and `beside` 5 of 5 with no failed or slow call, `past` 4 of 5, limit (a)'s 11 runs
with no errno and the K129 cell unchanged. In the fifth `past` run, file
`f1`'s `fsync()` took 17.1 s (the run stops there, so that file's content was not compared). The leader answered four
ids `EBUSY` 2, 7, 11 and 8 times each before answering "aborted": the later sends were refused again, or their
`PREPARE`s passed and the `COMMIT` met the id's own recorded `ABORT`.

Cause: a `PREPARE` forwarded to the other group's leader and refused comes back as the submit's result, not as an apply
verdict. `host_pub_unit_commit` recorded the `ABORT` and answered "aborted" only for the apply verdict. In the limit
runs of that head, `(finisher abort)` lines occurred in all 8 runs where two members led the groups (an id answered
`EBUSY` up to 8 to 13 times, once in the run with a pause) and in none of the 3 where one member led both (at most
twice). The condition predates the devel merge. The 19.6 s
trace of `7cb6947a4` had one leader for both groups and none of this: that was [the pause](#piece-2-built), fixed
separately. The shrink series above had one leader for both groups too.

Unit: `test_k32_entry_count.py`, a refusal that comes back as the submit's result: "aborted" with the `ABORT` recorded;
plain `EBUSY` beside a record outside the sets or with the `ABORT` unrecorded; a lost compare unchanged. Red on
`2ddbc0fab` (the cases without the fix), green on `72c649287`; both one-line mutants of the condition fail it.

Before and after, `2ddbc0fab` and `72c649287`, leaders placed (member 1 group 0, member 3 group 2), both with the log
lines of [`unit_answer_hooks.py`](../../../scripts/evidence/k211/unit_answer_hooks.py) and
[`report_ids_hooks.py`](../../../scripts/evidence/k211/report_ids_hooks.py), runs alternating, intel2 as above; `efsd`
`f9f068770b46b511` and `e1e1f4b200c34111`, `efs-fuse` `9f86e40008c1df2f` and `142ff41515b00603`. Per run:

| | Before | After |
|---|---|---|
| `past`, 5 runs: calls of 15 s or more; failed calls | 1 (`fsync()` 28.4 s); 0 | 0; 0 |
| `past`: writer `fsync()` | 48, 32, 56, 40, 40 | 112, 104, 104, 72, 80 |
| `past`: appender `write()` | 817, 776, 963, 1056, 790 | 678, 677, 674, 755, 663 |
| `past`: most sends of one id answered `EBUSY`; `(finisher abort)` lines | 11 to 13; 37 to 57 | 1; 0 |
| `two`, 3 runs: writers' `fsync()` | 249, 202, 204 | 274, 402, 443 |
| `two`: longest writer `fsync()` ms | 6103, 9897, 6797 | 11736, 5049, 4242 |
| `two`: appender `write()`; its longest ms | 672, 718, 716; 611, 941, 1517 | 714, 642, 621; 328, 737, 681 |
| `four`, 3 runs: writers' `fsync()` | 420, 293, 170 | 662, 736, 567 |
| `four`: longest writer `fsync()` ms | 3878, 7153, 12623 | 4748, 4303, 5236 |
| `four`: appender `write()`; its longest ms | 600, 678, 747; 711, 632, 236 | 578, 542, 613; 1621, 1500, 1098 |
| shrinks, 4 runs of 120 s together: `fsync()` 0; `ftruncate()` 0 | 13,291; 882 | 13,328; 859 |
| shrinks: sends refused at the unit `EBUSY`; answered "aborted" | 178; 85 | 106; 98 |
| shrinks: `(finisher abort)` lines | 85 | 0 |
| shrinks: `fsync()` p99 ms, per run range; longest | 1061 to 1256; 1795 | 1020 to 1183; 1743 |

- No run on either tree had a `write()`, `fsync()` or `ftruncate()` errno, a lost or doubled record, a wrong block or a
  `report-no-progress` line.
- **The writer gains and the appender gives up some:** `past` appends fell about a fifth and limit (a)'s about 10 %, and
  `four`'s longest `write()` rose to 1.1 to 1.6 s. Nothing queues either side.
- A writer's `fsync()` beside an appender that never pauses still takes seconds (11.7 s here): every send must find the
  row free. That is contention, not this defect, and no bound is claimed.
- **Aborted answers in one `REPORT`** (limit (a), writers' mounts): at most 25, on `5bc774a06` in a `sync` run whose one
  leader led both groups, in an `fsync()` of 18.1 s; at most 17 on `72c649287` and 11 on `20095c86e`; the split `past` call of 16.1 s on that head had 22 in a row. The pause tops at
  800 ms, so the 30 s end is reached near 40 refusals in a row.

### On the merged head `20095c86e`

**The head for hand-over: `72c649287` with devel `eadae2e3b` (waves 186 and 188) merged. No call returned an errno;
`below`, `past` and `beside` with leaders as elected had no call of 15 s; with member 1 leading group 0 and member 3
group 2, one `past` `fsync()` in five runs returned 0 after 16.1 s.** intel2 as above; `efsd` `ab771f58c3476b0a`,
`efs-fuse` `ab225acee6eb50ae`, `efs-mgmt` `8fa74d36c1ac66cb`, `tests/faults/efsd` `68c2c7e5c48031ec`; the four control shapes, limit (a) and the
K129 cell ran on a copy with the log line of `report_ids_hooks.py` (`efsd` `e52649f6d164d20b`, `efs-fuse` `93f3ccfeb3217909`).

Units: 265 steps, 245 exit 0, the other 20 the mounted ones that `nonet` refuses; seven more harnesses that devel changed
and the list lacks, all exit 0. Mounted 27 of 27 (`report_stepdown` 65 s, its budget). Build warnings: the six lines of
`5bc774a06`. No kernel error in any run.

| Shape | Failed or slow call | Writer `fsync()` | Appender `fsync()` | "aborted" answers (most on one file) |
|---|---|---|---|---|
| `below`, 5 runs | none | 256, 264, 288, 280, 264 | 392, 354, 357, 300, 399 | 123 (10), 106 (8), 94 (6), 59 (7), 129 (13) |
| `past`, 5 runs | none | 104, 72, 88, 136, 104 | 625, 670, 741, 634, 809 | 157 (22), 152 (26), 167 (35), 182 (21), 132 (14) |
| `beside`, 5 runs | none | 56, 56, 64, 56, 56 | 877, 798, 884, 755, 752 | 231 (54), 250 (56), 225 (40), 235 (48), 230 (39) |
| `past`, leaders 1 and 3, 5 runs | run 3: writer `fsync()` 0 after 16.1 s | 96, 80, 48, 96, 104 | 691, 661, 422, 793, 716 | 159 (23), 148 (25), 93 (26), 168 (28), 155 (32) |
| `one`, `idle`, `closed`, `below-idle`, 1 run each | none | 160, 1016, 1024, 744 | 1438, 127, 128, 93 | 0 |

`below` and `past` compared the content of every finished file; run 3 of the split `past` set stops at the slow call, 5
of its 6 files compared. `beside`'s "aborted" answers rose from 0 to 23 a run on `5bc774a06` to 225 to 250, while the writer's
`fsync()` count stayed alike (56 to 72 there, 56 to 64 here); the forwarded refusal's new answer and the merged waves
were not separated.

Limit (a), 11 runs: no `write()` or `fsync()` errno, no appended record missing or doubled, no wrong block, no
flush-failure line. Triples are runs 1, 2, 3.

| Mode, PAUSE | Writers' `fsync()` | Longest writer `fsync()` ms | "aborted" ids a run | Appender's `write()`; longest ms | Most "aborted" in one `REPORT` |
|---|---|---|---|---|---|
| `sync`, 0 | 149, 115, 103 | 5762, 5845, 5859 | 188, 173, 166 | 898, 837, 831; 229, 315, 241 | 10, 10, 10 |
| `two`, 0 | 333, 393, 308 | 4201, 4231, 4258 | 404, 475, 422 | 680, 715, 656; 990, 556, 666 | 8, 8, 8 |
| `four`, 0 | 405, 609, 515 | 5047, 6938, 4289 | 346, 401, 395 | 639, 587, 620; 819, 2027, 933 | 9, 11, 8 |
| `sync`, 0.2 | 1348 | 220 | 171 | 173; 317 | 1 |
| `two`, 0.2 | 2076 | 459 | 426 | 146; 2421 | 3 |

The appender made 6463 appends in the nine PAUSE 0 runs (6714 on `eb64b6fb9`); the writers 2930 `fsync()`s (2530).

**K129 cell**, unchanged: `just` 3 of 3, B's `fsync()` and `close()` -1 `EIO` after 30.0 s; `append` 3 of 3, `write()`
-1 `EIO` after 26.03 to 26.05 s, `fsync()` and `close()` 0; A's synced records present, final size 1048576.

**The 16.1 s call.** The `fsync()` of `f5` sent 22 publication ids with consecutive counters that were each answered
"aborted" at the unit, over 15.2 s, the last 17 about 840 ms apart (an 800 ms pause and the send); no `finisher abort`
line. Two further sends left no log line (neither refused nor retried), and the call returned 0. About 40 refusals in a
row reach the 30 s at which such a call fails (`fsync()` -1 `EIO`). That run logs a `REPORT` only when it is refused, retried or takes a second, so it does not show the appender
during the call; the run's 422 appends came at 10.6 a second against 10.9 to 11.7 in the other four, which does not
suggest a stall of that length.

Five more split `past` runs with every `REPORT` logged (`EFS_RECEIPT_TRACE=1`): no failed or slow call; writer
`fsync()` 88, 104, 96, 88, 88; appender 694, 722, 688, 754, 756; "aborted" (most on one file) 168 (26), 184 (23),
174 (27), 176 (31), 185 (28); no `finisher abort` line. In the three longest "aborted" streaks of each run (7 to 14 in a
row, 2.5 to 8.6 s; [`report_streaks.py`](../../../scripts/evidence/k211/report_streaks.py)) **the appender's `REPORT`s on the same file kept applying**, 28 to 99 of them in a streak, 10.8 to
18.2 a second, never more than 0.25 s apart, none refused (the runs average 11.2 to 11.7 a second). So the writer is
refused while the appender proceeds: nothing queues the two, and a new id gets through only when it finds the file's
rows free. Which record refused each send was not logged on this head (see
[what refused each send](#what-refused-each-send-513e82b3d)), and a streak as long as the 16.1 s call's (15.2 s) did not
recur.

### On the merged head `513e82b3d`

**Devel `448c7ee80` (waves 191 to 193, with K217's change in `write.c` and K219's rerun in `raft_host.c`) merged: no
call in the mounted set returned an errno and no shape had a failed or slow call.** intel2 as above; `efsd`
`cd3947d8b054b105`, `efs-fuse` `1a62cbc1c02ce2ac`, `efs-mgmt` `a1ec07018df2dda1`, `tests/faults/efsd`
`a0ed2d92c41fbd20`. Units: 265 steps, 245 exit 0, the other 20 the mounted ones that `nonet` refuses. Mounted 27 of 27
(`report_stepdown` 66 s). Devel harnesses that the list lacks exit 0 (the two that `nonet` refuses,
`k217_dropped_read` and `k212_append_read`, run mounted), as do the 22 cases of `test_node_waiter_cut.py`. Build
warnings: the same six lines. No kernel error. Counts on the merged tree: `EFS_SETTINGS_FAULT_HOOKS` 126, sanitizer list
asan 113, tsan 100. Sanitizers not run on this head by this session.

| Shape, 5 runs each | Failed or slow call | Writer `fsync()` | Appender `fsync()` | "aborted" answers (most on one file) |
|---|---|---|---|---|
| `below` | none | 272, 264, 288, 256, 264 | 384, 390, 363, 367, 334 | 123 (9), 139 (14), 147 (9), 118 (9), 77 (7) |
| `past` | none | 72, 72, 80, 88, 80 | 900, 745, 656, 827, 695 | 142 (27), 168 (27), 143 (26), 143 (28), 142 (24) |
| `beside` | none | 56, 56, 72, 88, 56 | 793, 729, 847, 873, 735 | 256 (49), 221 (43), 293 (42), 340 (39), 248 (44) |

`below` and `past` compared the content of every finished file. **K129 cell**, unchanged: `just` 3 of 3, B's `fsync()`
and `close()` -1 `EIO` after 30.0 s; `append` 3 of 3, `write()` -1 `EIO` after 25.86 to 25.87 s, `fsync()` and `close()`
0; A's synced records present, size 1048576. The only split-leader runs on this head are the
[logged ones](#what-refused-each-send-513e82b3d); limit (a) and the shrink series were not repeated.

### What refused each send (`513e82b3d`)

**Every refused publication id met a size bound that the appends set, a row held by one of the appender's own
transactions, or both. None met another publication.** In POSIX terms: the writer's `fsync()` waits while (1) an
`O_APPEND` reservation below the end of its `pwrite()` is open, and after the last one ends while its bar is still on
the chunk's lane row, or (2) the appender's short transaction holds the file's inode row or the chunk's lane row. Nothing queues the writer, so an appender that never pauses can keep one or
the other true for many sends in a row.

Shape `past`, members 1 and 3 each leading a group, 10 runs of 60 s on the merged tree plus the log lines of
[`unit_refusal_hooks.py`](../../../scripts/evidence/k211/unit_refusal_hooks.py): no failed or slow call; writer
`fsync()` 104, 64, 80, 80, 96, 88, 64, 88, 80, 88; appender 660, 760, 720, 710, 752, 702, 691, 678, 741, 655;
"aborted" answers (most on one file) 175 (18), 160 (30), 161 (29), 160 (21), 180 (27), 168 (28), 139 (43), 164 (25),
158 (27), 153 (22). All 1,618 "aborted" answers were joined to their refused `PREPARE`s
([`report_refusals.py`](../../../scripts/evidence/k211/report_refusals.py)); none is left without a named check.

| What the refused `PREPARE`s of one id met | Ids | Share |
|---|---|---|
| The reservations' bound only | 687 | 42% |
| The bound on one record, another transaction's intent on another | 422 | 26% |
| Intents only | 509 | 31% |

The bound is held in two places. The **cursor** on the inode's shard refuses while a reservation is open: the
watermark test for a chunk (`publish.c:314`, in 563 ids; by reading, a chunk whose lane is in the inode's group) and at
the publication's pin on the inode row (`pub_stage.c:524`, 563). The **append bar** stamped on a lane row refuses by
itself (`publish.c:385`, 1,016). In 546 ids the bar refused a chunk while the pin was not refused by the cursor: in 420
of them the pin met an intent instead (`pub_stage.c` tests the cursor first), in 419 of those the intent of the
retirement that removes the bars, and in 126 the pin passed. By reading, these are sends where no open reservation
bounded the write any more and a bar not yet retired still did; so an open count of 0 is not yet enough for the writer.

An intent (`efs_txn_key_exclusive`, `txn.c:268`) was met by 931 ids. Its holder, by the rows it had prepared: a new
reservation (397), the retirement of the append bars (512; cursor, inode, lane and session rows), and a step with the
cursor, a reservation row and the inode row (22; by its rows a completion, not traced further). The longest run of consecutive refused ids on one file
was 7 to 15 a run (8, 13, 13, 11, 7, 9, 15, 10, 11, 10, runs 1 to 10), shorter than the 22 of the
[16.1 s call](#on-the-merged-head-20095c86e), and each held ids that met the bound.

Not shown: `below` here (its writes are under the size, so by the rule the bound cannot refuse them; earlier traces
show [intents](#the-two-failures-without-the-stuck-state)), and which refusal came first within one id.

By reading, for the next piece (nothing built):
- **A refused writer leaves no claim behind.** A pin the cursor refuses is not written, and `efs_meta_pub_claimed_past`
  ignores the pins of an aborted transaction. So the rule "a new reservation waits for that publication" has nothing to
  see after a refusal; holding reservations for the writer needs a record that outlives the refused id, and an end for
  it when the writer gives up or its mount dies.
- Holding new reservations lets the open ones end, which clears the cursor's test; the writer still has to get past the
  bars until their retirement commits, and past that retirement's intents.
- A reservation refused by the pin rule prepares the inode, cursor and receipt rows before the reservation row refuses
  it, so it would still leave short intents for the writer to meet.


### Beside another mount's shrinks (K208)

**Without piece 2, 153 resends of a refused publication lost to its own earlier abort and were answered `STALE`; with
it, none. The `fsync()` `EIO` that K204's session traced to two such rounds occurred on neither tree, so the errno
result is not measured.** Measured with one member leading both metadata groups; with the groups led apart, see
[above](#a-refusal-from-the-other-groups-leader): resends still met their own abort, answered "aborted" and not `STALE`,
until `72c649287`. In POSIX terms: mount A `pwrite()`s 1 MiB and `fsync()`s on 16 files while mount B
`ftruncate()`s them from the far end every 0.3 s: the [K204 workload](k204-shrink-ebusy-ab-20261130.md) with member 1
leading both metadata groups ([its batched-retire runs](k204-retire-batch-20261130.md#fsync-eio-beside-the-shrinks)). 6
runs of 120 s a tree, one of each side by side, port ranges swapped each pair; counts and latency rule fixed before the
first run. Both trees hold devel `b471fcad3` with K204's batched retire.

| Six runs together | Without (`ae5a682eb`) | With (`eb64b6fb9`) |
|---|---|---|
| publication ids refused at the unit | 399 | 493 |
| of these: the resend lost to its own abort, answered `STALE` | 153 (153 `finisher abort` lines) | 0 (0 lines) |
| of these: answered "aborted", sent under a new id | status absent | 192 |
| of these: the resend of the same id applied | 246 | 301 |
| `report-no-progress` lines; `fsync()` `EIO` | 0; 0 | 0; 0 |
| `fsync()` returned 0 | 20,152 | 20,191 |
| `fsync()` p99 ms, per run range; longest | 1059 to 1525; 2039 | 1058 to 1457; 2140 |
| `ftruncate()` returned 0; -1 `EBUSY` | 531; 1 | 545; 4 |

- The same series before the batched retire landed (`9699ac41c` and `42b00a54a`, 28 and 23 shrinks): 13 of 28 refused
  ids lost to their own abort without piece 2, 0 of 21 with it; no `EIO`.
- K204's session saw 23 `EIO` beside 2,815 shrinks; at that rate the 531 here would have shown about 4. They did not,
  without piece 2 either. Its trees carried trace hooks and lacked devel's later waves; which difference matters was not
  determined.
- By reading, `report-no-progress` takes two `STALE` rounds in a row against an unchanged view; an "aborted" answer is
  not one and clears the comparison. So that chain cannot complete while the conditions of the new status hold.
- Not covered, by reading: a flush with a record outside the publication sets (a one-chunk record beside a unit, or one
  already published), a refusal of a later set of a large flush, and a refused resend answered `STALE` for another
  reason. A single-record publication is one of these. All of them keep the earlier path, the resend's loss to its own
  abort included. K208's other failure (`EIO` at 30 s under shrinks back to back) was not run. **K208 stays as it is.**

### What an aborted id leaves behind

Each "aborted" answer is one transaction decided `ABORT`, and one refused call can leave many (22 in the 16.1 s call).
By reading: before it answers, `host_pub_unit_abort` (`raft_host.c`) has the `ABORT` recorded on the inode's shard,
proposes a `RESOLVE` to every participant, which drops that transaction's intents and stages, and hands it to the
finisher. Once every `RESOLVE` has applied the finisher retires it (`TXN_RETIRE`): the decision becomes a retired record
and the transaction's pins are deleted with it (`efs_meta_apply_txn_retire`, `pub_stage.c`). A step that fails is driven
again by the finisher; recovery covers a leader that is gone. A retired record is kept 60 s
(`EFS_TXN_DECISION_RETAIN_NS`) and deleted by a later retirement on the same shard, so on an idle shard it stays until
the next one. A copy of a `PREPARE` that arrives after all this is the ground of [K209](../k/K209.md) (fixed: a
repeated `PREPARE` of a published record writes no stage) and [K215](../k/K215.md) (parked: late copies of committed
transactions). A late copy under an aborted and retired transaction was not traced or run; each aborted id is one more
transaction that could have one.

### Evidence and reproduction

`~/efs-artifacts/k211-2-20261130/` on the coordinating Mac: `p3-logs.tar.gz` (`42b00a54a`) and `merged-logs.tar.gz`,
`p4m6-logs.tar.gz` (`eb64b6fb9`, and `ae5a682eb`'s units and mounted), `shrink2-logs.tar.gz` (the table above),
`shrink-logs.tar.gz` (the earlier series), `p2-intel2.tar.gz` (`7cb6947a4`, with the mutant logs and the 19.6 s run's
traces), `c1-logs.tar.gz`, and the run scripts; `SHA256SUMS` sha256
`77f420bd00dedb668715a86e77ff40b08af18a069c05ca7ce2d6058c790c38cf`.
`7cb6947a4` is on no branch since piece 2 was replayed on the narrowing; it is in `k211-2-c6f8c80a6.bundle` beside the
logs, sha256
`40ee8648907e5469b3792f6e8b1993d05b3cc4882ff96901183ddcde34625d39`.
Member stores and build trees are not kept. The run scripts as committed
([`piece2_tests.sh`](../../../scripts/evidence/k211/piece2_tests.sh),
[`piece2_limits.sh`](../../../scripts/evidence/k211/piece2_limits.sh),
[`piece2_shrink.sh`](../../../scripts/evidence/k211/piece2_shrink.sh); they differ from the ones that ran, kept with the
logs as `m7.sh`, `m6.sh` and `m8.sh`, in their comments and in how scratch trees are deleted) go into a directory holding
the two merged trees as `c2` (`ae5a682eb`) and `p4` (`eb64b6fb9`), each without `graphify-out/`:

```
bash piece2_tests.sh p4 units
bash piece2_tests.sh p4 mounted
bash piece2_limits.sh p4
bash piece2_tests.sh c2 units
bash piece2_tests.sh c2 mounted tests
bash piece2_shrink.sh 6 c2 p4
```

One shrink run, in a built tree:

```
K204_LEADERS=1,1 K208_GAP_S=0.3 K209_KEEP=1 EFS_EVIDENCE_PORTS=19500-19549 timeout -k 20 280 \
  python3 scripts/evidence/k185/gate_ports.py "$PWD/scripts/evidence/k209/stress.py" 120 16
```

`~/efs-artifacts/k211-3-20261130/` holds the two later sections' logs: `p5-logs.tar.gz` (`5bc774a06`), `f-logs.tar.gz`
(before and after `72c649287`), `g-logs.tar.gz` (`20095c86e`, with the traces of its split `past` runs),
`h-logs.tar.gz` (the five runs with every `REPORT` logged), the run scripts; `SHA256SUMS` sha256 `68e61d9bd8f1ca2738d92210696d5ef44cd4fb97be42019cc9d880739b26fc49`. To reproduce
`20095c86e`, in a directory holding that tree as `p7` and a second copy as `p7h`:

```
bash piece2_tests.sh p7 units
bash piece2_tests.sh p7 mounted
(cd p7 && K204_LEADERS=1,3 EFS_EVIDENCE_PORTS=19500-19599 python3 scripts/evidence/k190/append_beside.py 60 past)
(cd p7h && python3 scripts/evidence/k211/report_ids_hooks.py .)
bash piece2_tests.sh p7h units
bash piece2_limits.sh p7h
```

The split `past` runs were built from `p7`; add `EFS_RECEIPT_TRACE=1 K190_KEEP=1 K190_TRACE=DIR` for the logged ones.
Before and after: `K204_LEADERS=1,3 bash piece2_shrink.sh 4 BEFORE AFTER`, and `limit_a.py` or `append_beside.py` with
`K204_LEADERS=1,3`, both trees patched with the two hook scripts.

`~/efs-artifacts/k211-4-20261201/` holds `513e82b3d`: `p8-logs.tar.gz` (units, mounted set, shapes, K129 cell),
`p8h-logs.tar.gz` (the ten logged runs with their member logs), `refusals.out`, the run scripts `chain8.sh` and
`chain9.sh`; `SHA256SUMS` sha256 `45d4e4b8d7ef9e206d94603d7f848eb1bcedf07becc06ee254663d1ede62034b`. The run directory
on intel2 (source trees, builds, member stores) is deleted (`PRUNED.txt`). To reproduce, in
a directory holding that tree as `p8` and a second copy as `p8h`, with the two refusal scripts and `nonet` beside them:

```
export EFS_EVIDENCE_PORTS=19500-19599 EFS_EVIDENCE_REUSE=1
bash piece2_tests.sh p8 units
bash piece2_tests.sh p8 mounted
(cd p8 && python3 scripts/evidence/facts/dead_appender.py --runs 3 --cells just)
(cd p8 && python3 scripts/evidence/facts/dead_appender.py --runs 3 --cells append)
python3 unit_refusal_hooks.py p8h && make -C p8h -j8 efsd efs-fuse efs-mgmt
for i in 1 2 3 4 5 6 7 8 9 10; do (cd p8h && EFS_RECEIPT_TRACE=1 K204_LEADERS=1,3 K190_KEEP=1 \
  K190_TRACE="$PWD/../trace-refuse-past-$i" \
  timeout -k 5 290 python3 scripts/evidence/k190/append_beside.py 60 past); done
python3 report_refusals.py p8 trace-refuse-past-*
```

## A resend under one transaction id (pin claim)

The fix keeps the publication's highest size claim in its pin. Question: can a resend of one transaction carry another
claim, and what does the application get then? **No attempt without the injected change carried one, and when one was
injected the application's `fsync()` returned 0** (5 of 5), with the bytes exact and no new `errno`.

Code `d74b54f6e` (since rebased to `a5b68857c`, now on devel) with the log lines of
`scripts/evidence/k211/resend_hooks.py`; driver `resend_claim.py`; intel2, 6.12.0-211.67.1.el10_2, TCP, loopback.
`tests/faults/efsd` `ee92620d5265ebe8`, `efs-fuse` `785f971a63e0369b`, `tests/faults/fullwait-client`
`e8053307c2089099`.

| Run | Runs | Result |
|---|---|---|
| `same`: 6 servers; a 512 KiB `pwrite()` + `fsync()` held after its `PREPARE`s, the coordinating server killed, the client resends | 5 | the two surviving members of the inode's group met the standing pin: same epoch and claim, accepted; `fsync()` 0 after 1.1 s; another mount reads the bytes |
| `skew`: the same, the resend's pin claiming 4096 more | 5 | pin answered `EFS_ERR_STALE`; `fsync()` 0 after 1.1 s; bytes exact; no `report-no-progress`, no `report-loop` line |
| `census`, 60 s: two mounts `pwrite()` + `fsync()` one file, a third `ftruncate()`s it, publications aborted after `PREPARE` in windows, 8 of the runs giving one chunk up | 10 | 597 transaction ids, 51 attempted twice or more; 0 of those with two claims, 1 with two content epochs; no pin apply met a standing pin (each such resend followed an abort) |

By reading: the claim is `host_size_claim(size record, publish epoch)`, one value for every stage of a file; the client
sends the same records under one id and mints a new id when it rebuilds after `STALE`. So one id can get another claim
only with another content epoch, which each record of the attempt refused before this change. The claim is also the
`new_size` of every stage record, so a resend with another one is `STALE` there as well (unit case `test_pin_resend`).

Limits: the differing claim was injected, into the pin only. **The census exercised no K201 cut:** after its given-up
chunk the faulted mount answered `EIO` for the rest of the run despite a `truncate()` (its log says `lost=-1`, no lost
byte recorded by the fault hook; not analysed), so it sent no later `REPORT` with a cut claim. **No writer used
`O_APPEND`**, so the owed-end branch of `host_size_claim` never ran: an append record resent across a content-epoch
change is covered by the reading only. Run: in a copy of a built tree,
`python3 scripts/evidence/k211/resend_hooks.py .`, `make -j8 efsd efs-fuse efs-mgmt tests/faults/efsd
tests/faults/fullwait-client`, then `python3 scripts/evidence/k211/resend_claim.py same|skew|census 60` with
`PYTHONPATH` holding the port-confining `sitecustomize.py`. Logs:
`~/efs-artifacts/k211-pin-20261130/`, `SHA256SUMS` sha256
`42d4b95ae5f148e6daed000099e6b3107389a1d3636bdf390a10fba93e2233bb`.

## A resend that met its own apply: `fsync()` `EIO`

**Verdict: PASS for the forced case on `claude/k211-eio` at `b825dc7bb` (2026-12-01), not merged.**

A writer called `fsync()` on a file another mount appends to, metadata leaders split. It returned -1 `EIO` after 0.6 s. POSIX expects 0: the data was published by the same exchange (the mount's next publication was answered applied with the same record count; the bytes were not read back, the run ended at the error). Seen once, in 1 of 10 `past` runs on `3b80fe4ba`'s source with two trace hooks: publication 307's ten PREPAREs answered OK, the receipt answered BUSY in the unit phase, and the resend logged `pub-reject reason=admitted-held`, answered `EFS_ERR_PROTO`.

Cause: `host_pub_pack` reads the PUT ticket, then the chunk mapping, with ReadIndex waits between. The apply that publishes writes the mapping and the ticket (ADMITTED to PUBLISHED) in one batch. Landing between the two reads, it shows ADMITTED beside a mapping that names the object, which the code took for impossible. On devel `a502ddd8b` this was still reachable by reading: the refused-commit change of K189 and piece 1 of K190 do not touch these two reads.

Change: on that path the ticket is read again. PUBLISHED: the record is held, `EFS_OK`. Another settled state: `EFS_ERR_STALE`, as at the first read. A read error: that error. Still ADMITTED, or gone: `EFS_ERR_PROTO` as before. A resend of the mount's own publication cannot reach that last answer through this race: a reader that sees the batch's mapping sees its ticket write too.

| Check | Result |
|---|---|
| unit, in [`test_k194_report_resolve.py`](../../../tests/test_k194_report_resolve.py): scripted second read | failed on devel's code, passes; four mutants killed |
| forced, mounted: [`test_k211_pack_apply_race.py`](../../../tests/test_k211_pack_apply_race.py) `20` | 20 of 20: `fsync()` 0, a second mount reads the bytes, each round met the apply, no `admitted-held` line |
| the same, second ticket read removed, `5` | 5 of 5 `fsync()` `EIO` after 0.08 to 0.11 s, five `admitted-held` lines |
| the resend after the apply was met | applied on the second send in 8 rounds; in 12 the second send answered BUSY in the unit phase and the third applied |
| unit, no IP sockets: `k194_report_resolve`, `k32_entry_count`, `dir_migrate_visibility`, `report_units_fast`, `report_resolved_retry`, `report_partial_verdict`, `publication_host`, `publication_rpc`, `publication_session_rpc`, `mkdir_alloc_claim_gate` | all exit 0, no NOTRUN or SKIP line |
| mounted: `pub_unit_forward_abort`, `k209_late_prepare`, `k189_commit_aborted`, `k211_append_beside`, `settings_listing` | all exit 0, no NOTRUN line |

intel2: Linux 6.12.0-211.67.1.el10_2, 8 CPUs, gcc 14.3.1, Python 3.12.15; 3 members and 2 mounts on one host over TCP loopback, ports 19500 to 19599, the store's default direct I/O. First 16 hex digits of sha256, `efsd` / `tests/faults/efsd` / `efs-fuse`: with the change `517644dc4e03e4ac` / `1b49f7ed78a010b1` / `30b3811a7cc2d855`; read removed `f388bfbcb42c7794` / `bc8f9262fb60c9fa` / `a3a0489b493f9cba`.

NOTRUN: `make test` and `make test-long` as wholes, sanitizers, RDMA, more than one host, how often the unforced race happens.

Reproduce: [`eio.sh`](../../../scripts/evidence/k211/eio.sh) `build`, then `race` and `related` (its header names the trees it expects). Logs, outside Git: `~/efs-artifacts/k211-eio-20261201/` on the coordinating Mac, `SHA256SUMS` sha256 `19b6b3d52686ce26e6c6d7bf9f78f0ac097e5be05bcf117f9cff390e7e6a86a4`.

### Review follow-ups (December 1)

**Verdict: PASS on `cbb089a48` (devel `f6776ed5b` + one commit), not merged.** Tests and one test-only hook; a build without `EFS_FAULTS` is not changed (the lines in `raft_host.c`, one of them in `host_pub_unit_commit`, are inside `#if EFS_FAULTS`).

- **A rejected ticket.** At the resend's first read it answers STALE, nothing packed. By reading: the mount's STALE round asks for the ticket (`stale_retry_owned`), finds it not ADMITTED, replays the bytes as a new PUT under a new publication, and `fsync()` returns 0 once that publishes. [`test_k122_same_chunk.py`](../../../tests/test_k122_same_chunk.py) requires 0 from every `fsync()` under the contention that rejects late images (exit 0 here); it does not show that a rejection happened in a run. The errno when every replacement is refused to the end of the REPORT's bounds was not traced.
- **A rejected ticket at the second read** (the mapping already names the object) answered STALE in the unit case; since `claude/k211-rejected-read` it answers `EFS_ERR_PROTO`, as for ADMITTED (the lead's ruling, December 1). By reading, nothing reaches it: the mapping and the PUBLISHED ticket are one batch and `efs_put_ticket_reject` refuses a PUBLISHED ticket. Had it answered STALE, the mount's round compares the chunk row only and would count the record committed (`fsync()` 0) while a rejected ticket's body is left to the orphan collection.
- **Same operation id, other content.** `test_put_ticket.c` refused it before (`integrity_probe`, `metadata`, the forged publication in `report_path`: `EFS_ERR_PROTO`); with the stored-body compares removed from `efs_put_ticket_get` it fails at the first of these, and with that probe skipped at the next. Added: the same refusal from `efs_put_ticket_state`, the pack's own call, ADMITTED and PUBLISHED; these two asserts were not reached by either broken copy.
- **The race hook** held its mutex while polling up to 10 s, and every non-activating pack took it. Now: with nothing held a pack takes no lock; only a pack of the held unit's file releases; the poll holds no mutex. The unit case drives the sliced hook and fails on the old text (mutex held during the poll). Limit: a pack of that file whose ticket is not in the held unit would poll 10 s and fail the race test; not seen.

| Check on `cbb089a48` | Result |
|---|---|
| `make test`, 4 at a time in a private network namespace, then its 14 failures and 4 NOTRUN again alone on the host network | 768 commands: 765 PASS, 3 NOTRUN (no cluster scripts, no `valgrind/memcheck.h`, no RDMA hardware) |
| [`test_k211_pack_apply_race.py`](../../../tests/test_k211_pack_apply_race.py) `20`, three times | 20 of 20 each, 5.6, 6.1, 6.5 s |
| the same, `10`, daemons and mounts built with ThreadSanitizer | 10 of 10, no report |
| `test_k194_report_resolve.py` (20 source mutants fail), also compiled with ASan/UBSan and with TSan | exit 0, no report |
| `EFS_SAN_ONLY=put_ticket tests/sanitizer_check.sh asan` | PASS |
| `test_k122_same_chunk.py whole`, `test_k209_late_prepare.py`, `test_k211_append_beside.py` | exit 0 |
| Mac: the other tests that slice the touched functions, `gen_settings --check`, `make docs-check`, `test_make_test_recipe`, `test_sanitizer_run`, `test_code_graph` | exit 0 (`k32_entry_count` needs `libefs.a`: host only) |

fcstor005: Linux 5.14.0-687.39.1.el9_8, 24 CPUs, gcc 11.5.0, Python 3.9.25; 3 members on one host over TCP loopback, ports 19500 to 19599. First 16 hex digits of sha256, `tests/faults/efsd` / `efsd` / `efs-fuse`: `61f1dbd243d02b6b` / `834d1842d2cf85da` / `21a8d763d6c6dad2`.

NOTRUN: the rest of `test-long`, full sanitizer lists, RDMA, more than one host.

Reproduce, in a tree of that commit on a host with FUSE: `make -j16 test-bins tests/faults/efsd efsd efs-fuse efs-mgmt libefs.a`, then the commands above; for ThreadSanitizer, `make clean` and `make -j16 EXTRA_DEFS=-fsanitize=thread LDFLAGS="-lpthread -lm -ldl -libverbs -fsanitize=thread" tests/faults/efsd efsd efs-fuse efs-mgmt` with `TSAN_OPTIONS="log_path=... detect_deadlocks=0"`. Tests remove their own clusters. Logs and the host scripts, outside Git: `~/efs-artifacts/k211-eiof-20261201/` on the coordinating Mac, `SHA256SUMS` sha256 `96dafdce22bff42f9093b7349595fc977b26e7bf7ea62ea36c815c5c64f6a3fc`.

## Several `write()` calls per `fsync()`, and which member admits

**Verdict: FAIL on devel `a502ddd8b`: with split leaders, a writer past the size of a file another mount appends to waits longer than 5 s in `fsync()` in 8 of 9 runs, up to 23.0 s; no errno.** Measured for the design of piece 3; nothing of it is built. Source: `a502ddd8b` with `unit_refusal_hooks.py` and `bar_window.py patch` ([`bar_window.py`](../../../scripts/evidence/k211/bar_window.py)), [`append_beside.py`](../../../scripts/evidence/k190/append_beside.py) with `K211_B_WRITES=N` (the appender's `write()` calls per `fsync()`; it never pauses), leaders `K204_LEADERS=1,3`, 3 runs of 60 s per cell on intel2 (a run ends at the first call of 15 s or more); `efsd` `1321169970957557`. Tabulated by [`writes_table.py`](../../../scripts/evidence/k211/writes_table.py) and [`refusal_split.py`](../../../scripts/evidence/k211/refusal_split.py).

| Shape, N | Writer's longest `fsync()` per run, s | Writer REPORTs answered aborted, per `fsync()` | Of those, with a reservation open | Appender's reservations granted while one of its own was open | File with a reservation open or a bar standing, ms: median / max |
|---|---|---|---|---|---|
| past, 1 | 4.5, 5.3, 7.7 | 1.79 | 183 of 458 | 0 of 2,218 | 51 / 260 |
| past, 4 | 6.1, 9.5, 23.0 | 2.55 | 312 of 428 | 3,052 of 4,188 | 135 / 285 |
| past, 16 | 9.6, 13.5, 15.1 | 4.01 | 260 of 289 | 4,492 of 4,832 | 374 / 694 |
| below, 1 | 1.9, 1.0, 1.1 | 0.42 | 0 of 359 | 0 of 1,093 | 75 / 204 |
| below, 4 | 2.0, 1.2, 1.1 | 0.50 | 0 of 358 | 1,423 of 1,972 | 213 / 472 |
| below, 16 | 1.1, 1.0, 1.9 | 0.54 | 0 of 334 | 2,405 of 2,624 | 695 / 1,179 |

The appender's longest `write()` was 0.46 s; none of its REPORTs was answered aborted; no call returned an error in the 18 runs.

Which member admits (the same tree with one more log line, `eio.sh admit`, `efsd` `23653846e9ff7368`, one `past` run of 30 s each, no failed call): with leaders 1,3 member 1 admitted all 455 reservations and answered all 160 writer REPORTs; with leaders 3,1 member 3 admitted all 344 and member 1 answered all 132 writer REPORTs.

Reproduce: [`eio.sh`](../../../scripts/evidence/k211/eio.sh) `writes`, then `writes_table.py logs/dev`; `admit`. Logs: the same capture as the section above.

NOTRUN: more than one host, RDMA, 4 or more members.

## Method

Source: devel `442c86344`. Both hosts: 3 members and 3 mounts on one host over TCP loopback, one fresh cluster per run, `--quota 8G`, the store's default direct I/O on, the script's own file calls without `O_DIRECT`, daemons confined to ports 19500 to 19599 by a `sitecustomize.py`.

| Host | Kernel, CPUs, gcc, Python | Build (first 16 of sha256: `efsd`, `efs-fuse`) | Runs |
|---|---|---|---|
| intel2 | 6.12.0-211.67.1.el10_2, 8, 14.3.1, 3.12.15 | unpatched: `8c37a0fea88c04f6`, `f47c35283ef0eb28` | the edge table: 7 shapes, 5 each |
| fcstor008 | 5.14.0-687.39.1.el9_8, 24, 11.5.0, 3.9.25 | + [`trace_hooks.py`](../../../scripts/evidence/k190/trace_hooks.py), [`hooks.py`](../../../scripts/evidence/k211/hooks.py): `215575882a0ea668`, `9aced378fd52ed72` | beside, below, past (5 each, 100, 60, 60 s); hold15, hold40 (2 each) |

Reproduce, from the root of a tree of that commit with `scripts/evidence/k190/{append_beside,trace_hooks}.py` and `scripts/evidence/k211/` added:

```sh
make efsd efs-fuse efs-mgmt tests/faults/efsd
python3 scripts/evidence/k190/append_beside.py 60 SHAPE      # SHAPE: beside one below past idle closed below-idle
# traced, on a copy of the tree
python3 scripts/evidence/k190/trace_hooks.py . && python3 scripts/evidence/k211/hooks.py .
make efsd efs-fuse efs-mgmt tests/faults/efsd
K190_TRACE=/tmp/t K211_HOLD=15 python3 scripts/evidence/k190/append_beside.py 100   # unset K211_HOLD: mount C reads
python3 scripts/evidence/k211/join.py /tmp/t                 # a stuck run
python3 scripts/evidence/k211/refusals.py /tmp/t             # a below or past run
```

A run lasts at most 285 s and removes its own cluster and mounts. Needs FUSE; `trace_hooks.py` and `hooks.py` stop on a tree whose anchor lines moved.

Captures (outside Git): `~/efs-artifacts/k211-442-20261130/` on the coordinating Mac: both hosts' logs, the host run scripts and the script bundle as run. `SHA256SUMS` sha256 `47b995ec2c91e38bd25db4bfffb2eb42fa2d86f6f8853d538f70d9089e354434`.

## Option A, piece 1: wire only (December 1)

**PASS for the wire change; it changes no behaviour and does not address the fairness defect.** Tested commit `91c0e31fd`
(`claude/k211-wire`: devel `14e68cbd0` plus `9b8e225d6` and `91c0e31fd`).

- The reservation request grows from 24 to 32 bytes: `remaining_ms` and `flags`. The client's RPC loop writes both on its
  own copy before every send, after the connection is acquired: the time left of the call's deadline (0 = none stated or
  none left, never to be parked), and `EFS_APPEND_F_HINTED` once the call has followed a `NOT_PRIMARY` hint. A new call,
  a replay after `BUSY` too, starts clear. So does the second pass after an `UNREGISTERED` answer
  (`rpc_send_recv_admitted` runs the loop again on the caller's request).
- A daemon declares itself with `EFS_HELLO_F_SERVER` (`efs_conn_declare_server`, `peer_pool.c` only); the gate records it.
- Protocol version 9 to 10, 33 declaration sites. A fresh cluster is required.

**Why nothing behaves differently** (by reading): of the request struct the handler passes `server_raft_host_append` the
inode and the length only, nothing in `src/server` reads the two new fields, and nothing reads the gate's record. Every builder zeroes them:
`efs_client_rpc_append_reserve`, `append_flagged`, `host_fwd_append` and `efs-mgmt raft-append` zero the whole request;
`tests/live/close_step.c` and `append_replay_race.c` use initializers that zero the unnamed members. The added cost is
8 bytes and one `clock_gettime` per send.

Host `fcstor005`: 24 CPUs, kernel 5.14.0-687.39.1.el9_8, gcc 11.5.0, Python 3.9, private libfuse, `mlx5` devices; mounted
tests ran with their own fixtures and the default transport (which one carried the traffic was not recorded). First 16 of
sha256: `efsd` `43be08696a40e80e`, `efs-fuse` `9b668ee1f7b9e68e`, `efs-mgmt` `981588a53f8dda89` (a later relink of
`efs-fuse` from the byte-identical source has another hash; not examined).

| Check | Result |
|---|---|
| `make test` | 768 commands: **765 PASS, 3 NOTRUN** (no cluster scripts, no valgrind headers, no RDMA hardware run in `test_qualify_rdma_live`). 750 passed in a private network namespace; 14 that failed there (no FUSE mount, no RDMA) and one NOTRUN there (direct I/O) passed alone on the host network |
| Wire round trip, declaration gate, stamping | `test_wire`, `test_declaration_gate` (the daemon bit over TCP; a refused declaration records nothing), `test_create_retry_identity` (send loss, reply loss, a hint, a hint then a lost reply, a refusal without a hint, no deadline, a passed one; the caller's request unwritten): PASS |
| Broken copies of the client loop, unit case | 6 of 6 fail: stamp before the connection; first send only; flag never set; set on every send; dropped on the second send after the hint; set after a refusal without a hint. Clearing the loop's local mark after setting the bit passes and is equivalent: the copy keeps the bit |
| Mounted, 16 commands | PASS: `k212_append_read`, `k188_held_append` (3), `k191_late_reserve`, `k191_failed_append`, `k129_idle_appender`, `k129_dead_appender`, `k137_shared_append`, `k137_foreign_hold`, `k142_ordered_wait`, `k114_false_cut append`, `k205_forward_cut`, `k205_prepare_stopped`, `k211_append_beside`, `k211_pack_apply_race 20` (20 of 20) |
| TSan | 24 of 24 entries PASS (every list entry whose harness reads `inode_rpc.c`, and `storage_fence_members`); `test_wire` and `test_declaration_gate` from the same build, no report |
| ASan/UBSan | 9 of 9 entries PASS (the same rule on the ASan list, `wire`); `test_wire`, `test_declaration_gate`, and ad hoc `test_create_retry_identity` and `test_peer_pool_deadline` (no list entry), no report |

Not run: the rest of `test-long`, the full sanitizer lists, a broken copy of the gate. Not observed: the value a mounted
`write()` sends; by reading it is non-zero, from the 30 s deadline `ll_write_run` sets.

Reproduce from a tree of that commit on a Linux host with FUSE (`EFS_FUSE_PREFIX` for a private libfuse). Tests remove
their own clusters and mounts; delete the tree afterwards.

```sh
make -j16 test-bins tests/faults/efsd efs-fuse efs-mgmt
EFS_TEST_TARGET=test EFS_TEST_JOBS=4 unshare -rn sh -c 'ip link set lo up && exec bash scripts/make_test_summary.sh'
export EFS_EVIDENCE_PORTS=19500-19599 EFS_EVIDENCE_REUSE=1
awk -F'\t' '$1 ~ /^[0-9]+$/ || $1=="NOTRUN" {print $3}' summary.txt | while read -r c; do bash -c "$c" < /dev/null || echo "FAIL $c"; done
for t in k212_append_read "k188_held_append rewrite" "k188_held_append cut" "k188_held_append open closed stale-cut lost relen held" \
  k191_late_reserve k191_failed_append k129_idle_appender k129_dead_appender k137_shared_append k137_foreign_hold \
  k142_ordered_wait "k114_false_cut append" k205_forward_cut k205_prepare_stopped k211_append_beside "k211_pack_apply_race 20"; do
  set -- $t; n=$1; shift; python3 tests/test_$n.py "$@" || echo "FAIL $t"; done
C="k122_report_loop k170_open_flush k171_append_identity k191_owed_abandon k191_one_file storage_fence_members"
W=$(for n in halted slow two noreply deadline race gating ticket_halted ticket_slow ticket_src rdma; do printf 'waiter_cut_%s ' $n; done)
R=$(for n in getchunks query pinned report mkdir bounded; do printf 'read_sites_%s ' $n; done)
EFS_SAN_ONLY="session_latch $C $W $R" bash tests/sanitizer_check.sh tsan
EFS_SAN_ONLY="$C identified_resolve report_resolve wire" bash tests/sanitizer_check.sh asan
```

Captures (outside Git): `~/efs-artifacts/k211-wire-20261201/` on the coordinating Mac (host logs, summaries, the scripts as
run); `SHA256SUMS` sha256 `a68aecb81dad065af9b4d69ebddecb356ee534b27d1085e6041883465cb2d248`.

## Option A, piece 2: the writer's turn and the park (December 1)

**Verdict: the target defect is gone in the measured shapes (PASS for `past` and `below`, N = 1, 4, 16); the rate rule of the
brief is NOT met for the appender (FAIL as written), see Rates.** Tested commit `f7fe56b1e` (branch `claude/k211-piece2`: devel
`fde2d658a` plus the turn, the park, the redirect and the bar retirer). Not merged. Binaries (first 16 of sha256, fcstor005,
head before the two test-only commits): `efsd` `7108cabcfdb7309c`, `efs-fuse` `1b97d788a083c47a`, `efs-mgmt` `a791a94c21d6974c`.

What it does, by the POSIX call:
- **`fsync()` of a writer (A) on a file another mount appends to (B).** The server that takes A's REPORT (T: the leader of both
  metadata groups, else the lowest member voting in both) takes a *turn* on the inode for the length of A's publication unit.
  It first waits, at most `HOST_APPLY_WAIT_CAP_US` (2 s, existing), for the file's open reservations to close; then retires
  the append bar the last REPORT of B left behind (retirer (c); the bar was what refused A's PREPARE with BUSY, `publish.c:385`,
  278 of 278 refusals in the traced run), then runs the unit as before. Nothing is replicated; no errno is new.
- **`write()` on an `O_APPEND` descriptor (B).** A reservation or probe that arrives at T while a turn stands on its file parks
  on the turn's release (a timed condition wait, never a poll), at most `min(2 s, remaining_ms - 1000 ms)`, then is admitted as
  before. Fairness yields: no errno. Exempt (admitted at once): an abandon, a server connection, `remaining_ms <= 1000` (a
  forwarded reservation stamps 0 on purpose: `host_fwd_append` is never parked), a session that holds its own OPEN rows (its
  REPORT is what the turn waits for), a full table (64 turns) or a full park room (256).
- **Routing.** A member that hosts the inode group but is not T redirects the first send (NOT_PRIMARY, hint T). A request that
  followed a hint (`EFS_APPEND_F_HINTED`), a daemon connection, an abandon, or a T believed down is admitted where it is.
- `remaining_ms` only *shortens* a park. After K171 step 3 it means "until the no-progress end", not a write deadline: values
  30000, 600000 and `UINT32_MAX` all cap at 2 s (unit case). The server bit switches parking and redirect off for its
  connection and grants nothing.

**Parked server threads, in numbers.** One handler thread per parked request. A mount holds at most one reservation per file
at a time, so 16 mounts appending to one file park at most 16 threads on that file; the global room is 256 of
`EFS_SERVER_MAX_CONNS` 4096. The 17th request on the same file also parks (bounded by 2 s and by the turn's end). A request
that finds 256 parked, or 64 turns standing, is admitted at once, never refused.

**What the first build got wrong (found by measurement).** With the turn and park alone, 0 of 420 turn-begins ever parked a
request (the appender's reservation was exempt: its own session held open rows), and the writer's `fsync()` was still 8 to 17 s:
every unit was refused by the append bar. The park is a fairness device for the window after the bar is clear; the bar
retirement is what ends the stuck state.

**Rates (fcstor005, split leaders `K204_LEADERS=1,3`, 3 runs a cell, 60 s, dev = devel `8b6744d0a`, fix = pre-merge head
`284b8452e`; means of `B write()` and `A pwrite()` counts, longest A `fsync()`):**

| shape, N | devel B / A / A fsync | fix B / A / A fsync | B ratio |
|---|---|---|---|
| past 1 | 4178 / 197 / 8.0 s | 2226 / 827 / 1.6 s | 0.53 |
| past 4 | 5356 / 323 / 13.0 s | 3945 / 909 / 0.8 s | 0.74 |
| past 16 | 6971 / 523 / 5.7 s | 5979 / 997 / 0.2 s | 0.86 |
| below 1 | 1846 / 797 / 2.4 s | 1372 / 1144 / 0.8 s | 0.74 |
| below 4 | 3407 / 760 / 0.8 s | 2820 / 1021 / 0.9 s | 0.83 |
| below 16 | 4736 / 728 / 0.9 s | 4603 / 752 / 1.0 s | 0.97 |

Every cell: 0 bad files, exit 0. On the merged head `f7fe56b1e`'s build, one run each: past 4 B 4036 / A 984, A fsync 0.43 s;
past 16 B 6000 / A 968, 1.57 s; below 4 B 3004 / A 960, 0.27 s; below 16 B 4784 / A 784, 0.60 s. **Reading:** the writer
completes 1.2 to 4.2 times as many `pwrite()`+`fsync()` units; the appender completes fewer 4 KiB `write()`s in the same 60 s
(0.53 to 0.97 of devel) because the writer no longer loses its turns. Appender N=4 and N=16 against devel's own N=1: past
3945 and 5979 against 4178 (0.94 at N=4, above at N=16), below 2820 and 4603 against 1846 (above). The rule "no writer below
0.97 of devel" is therefore **not met** for the appender in the competing shapes; whether that trade is acceptable is the
lead's call. Not measured: the appender with no competing writer (the harness has no such shape), 20 runs a cell, the longest
appender `write()` beyond the 0.11 to 0.19 s the table runs show (all cells under 0.2 s).

**Checks.** Unit `test_k211_turn.py` (about 6 s; 19 source mutants killed; also under TSan and ASan/UBSan flags, the harness is
single-threaded so TSan adds little); `test_k168_hint_writers` (sink count 235), `test_append_prepare_batch` and
`test_k32_entry_count` updated for the new call site. `make test` (netns route, `5bab1a69f`): 776 commands, 16 FAIL of which
2 were my breakages (fixed in `f7fe56b1e`, re-run PASS), 6 passed on rerun on the host network, 8 RDMA tests need hardware
(NOTRUN-class here); the `f7fe56b1e` tree was not run as a whole again. `k211_append_beside` PASS. **Not run:** the full
`make test` of the final head, the sanitizer lists, a mounted test of the park itself (no case in which a request is observed
parked: the traces show 0 parks with `own=0`; the park is unit-tested only), RDMA, the old-wording 20-run acceptance, the
"member 3 leads the inode group and not both" split, piece 3.

### Review round (December 1): sums, no competing writer, content, sanitizers

**Both sides' completed work** (MiB: A 1 MiB per `pwrite()` plus B 4 KiB per `write()`; means of 3 runs, 60 s, devel against the
pre-merge fix build; split leaders): past 1: 214 against 835 (3.91x); past 4: 344 against 925 (2.69x); past 16: 550 against
1021 (1.86x); below 1: 805 against 1149 (1.43x); below 4: 773 against 1032 (1.33x); below 16: 746 against 770 (1.03x). Not
below devel in any cell.

**No competing writer** (`append_beside.py 60 alone`, new shape: B appends alone for 3 s a file; fcstor005, split leaders,
devel `285f39b39` against the head, alternating, 3 runs; B `write()` count): 1 write per `fsync()`: devel 5415, 5372, 5346 (mean
5378), fix 5372, 5373, 5371 (5372), ratio 0.999; 16 writes per `fsync()`: devel 10832, 10800, 10736 (10789), fix 10784, 10976,
10784 (10848), ratio 1.005. Longest `write()` 0.11 s, longest `fsync()` 0.13 s, 0 bad files. Every session append now goes to the
member T first (one redirect per call, then T): the measured cost of that round trip is not visible at these counts. What the
client does with the hint: `rpc_forget_leader` (`inode_rpc.c:1485`) resets the read routes and clears the noted leader of
the inode group when it differs from T; it does not record T. Not measured: `stat()` and `open()` latency next to an appender.

**Content after turns** (`tests/test_k211_turn_content.py`, not wired into the gate: its row waits for room; 15 s each of
`past` and `below`, 4 writes per `fsync()`, `EFS_RAFT_DBG=1`): 62 and 146 writer turns taken (counted from the new
`k211 turn` member log line), mount C read every file: A's ranges exact, 4096 `b` bytes for every `write()` B returned, zeros
elsewhere, 0 bad files. This is what no lost byte, no hole and no doubled record mean here.

**Unit coverage of the code that fixes the writer.** `test_k211_turn.py` now slices `host_turn_begin` and `host_turn_retire`
(29 source mutants, all killed; about 16 s): begin does nothing at watermark 0 or on an unreadable state, takes no turn when
the session itself holds open rows, waits for the others' rows to close and goes on, gives up at the 2 s apply wait, and
lets the old turn go; retire acts only with a turn held, no reservation open and a watermark, once with the writer's
session, finds nothing owed on a second copy, and stops after one try on a changed image (STALE) and after one recovery
and retry on BUSY. A mutant that survived under the sanitizers (a request held by another file's turn) showed the first
version of the park cases to be timing-dependent; a deterministic case replaced it. `test_k211_turn` is on both sanitizer
lists (ASan 119, TSan 104 entries).

**Full checks on `134530197` (devel `285f39b39` merged), fcstor005.** `make test`: 776 commands, 15 FAIL in the private
network namespace (no FUSE mount, RDMA), 4 NOTRUN; the 14 non-RDMA failures passed on rerun on the host network (the one
that did not, `test_u4_wait_queue`, passes alone: exit 0). TSan list (24 entries) and ASan list (9) PASS, 0 failed; the
new `k211_turn` entry PASS under both. `scripts/evidence/k211/rate.sh` and `append_beside.py` are the reproduction.

**Limits stated, not fixed in this piece:**
- *Alternation (b):* a steady stream of writers can park every append attempt of an appender up to the 2 s cap (a request
  parks at most once per call, then is admitted). Measured: past with one continuous writer, the appender's rate is 0.53 to
  0.86 of devel's, longest `write()` 0.19 s; not measured with 4 or 16 writers.
- *Many threads (c):* a mount with 64 or more threads appending to one file can hold all its connections to T parked, so its
  other calls to T wait up to 2 s; one mount holds at most 16 parked requests on one file today (one reservation per mount per
  file), but the connection pool is shared with the mount's other calls.
- *Begin wait (a):* `host_turn_begin` waits up to 2 s per unit whatever the REPORT's own time left, so an `fsync()` over K
  appended files can spend K times 2 s, and a dead appender's open rows make every REPORT attempt of a writer pay the 2 s once
  before it meets the bar as before. To do: bound it by the request's remaining time and skip it when the open rows belong to
  a session that is not making progress.
- *(d)* `host_park_us` uses the literal 1000 (`EFS_RPC_ANSWER_MS`, a client header): to do.

Reproduce: tree of `f7fe56b1e` (and devel `8b6744d0a` for the baseline) on a Linux host with FUSE, `make -j16 test-bins
tests/faults/efsd efsd efs-fuse efs-mgmt libefs.a`, then [`scripts/evidence/k211/rate.sh`](../../../scripts/evidence/k211/rate.sh) (the tree of the commit as `src`, devel as `dev`,
both built, in one run directory) runs `K204_LEADERS=1,3 K211_B_WRITES=N python3 scripts/evidence/k190/append_beside.py 60 SHAPE` for SHAPE past and below, N 1, 4, 16, the two trees alternating. Captures (outside Git): `~/efs-artifacts/k211-piece2-20261201/` on the coordinating Mac, `SHA256SUMS`
sha256 `b87ad8e46df72ab586481eecffa4ee9b98c41db8f83e156dc30eac88d3e158a2` (94 files, review round included). The host tree was removed; no process, mount or
listener of mine is left.
