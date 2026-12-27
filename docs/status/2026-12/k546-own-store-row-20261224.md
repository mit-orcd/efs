# K546: a row missing from a member's own store is not proof of deletion (design and red unit, Dec 24 2026)

For 1.0.2. Nothing here lands before the 1.0.1 cut. Source: devel `abc35f46b7`. Row: [K546](../k/K546.md).

## Source

`server_raft_host_inode_reaped` (`src/server/raft_host.c`) sets `dead = 1` when, after a ReadIndex, **this member's** store has no inode row, no pending intent, and a version above 0 for the row's key. The version key is raised when a transaction writes the row (`res_cb` and `txn_resolve_acc`, `src/meta/txn.c`) and when a row is deleted (`meta_ver_mark_item`). A create whose inode is on another shard than the directory puts the inode row through a transaction (`host_create_txn_prepare`, an exclusive `EFS_TXN_PUT`), and `res_cb` writes its version key at commit. So such a live file has one; if its inode row alone is hidden on this member, the answer is `dead`. A file whose row no transaction wrote has version 0 and is kept. ReadIndex proves the replica is up to date, not that its store can show what it applied.

Callers:

- `recover_walk` (`src/server/reclaim.c`), after a lost reclaim journal: a `dead` inode's local fragment files are fenced and deleted. This is the harmful one.
- `src/server/recovery.c`: a `dead` inode's missing fragment is taken as superseded, so it is neither marked nor rebuilt, and the barrier history is kept for it.

Segments take the same rule by another road. `recover_segment` calls `segment_acceptable` (`src/server/reclaim.c`), which turns `EFS_ERR_NOT_FOUND` from `server_raft_host_pack_object` into `EFS_OK`, and the segment file is journaled and unlinked (the request path calls `segment_acceptable` again, with the same answer). A member that hosts the group answers from its own store; a member that does not takes the **first** voter's `NOT_FOUND` (`host_pack_object_remote`, `break`). `recovery.c` reads the same answer as "nothing left to protect" (`rv_seg_state`) and does not rebuild the fragment.

How a row gets hidden without an error: [K543](../k/K543.md) and [K507](../k/K507.md) (a store compacted under the defect holds overlapping level-1 segments, and a lookup takes one of them). The K543 repair stops new damage, not old.

## Red units

Run both with `/usr/bin/python3` (3.9). Red on devel; each control passes. By source and stubs only: no store was damaged to produce the state.

- `tests/test_k546_hidden_row.py`: the real `server_raft_host_inode_reaped` over one member's store (row absent, version 1, no intent) and two other voters. Red: a file present on a voter is `dead`; `dead` with no other voter answering; the member does not halt. Controls: absent everywhere, and absent on the one voter that answers.
- `tests/test_k546_segment_absent.py`: the real `segment_acceptable` with `server_raft_host_pack_state` under it. Red: the object is absent here and present on a voter, and the file is deletable. Control: absent everywhere.

## What it should answer

No rule that reads only this store can tell the two cases apart. So every voter of the group is asked, after its own ReadIndex:

- Any voter answers "present": not dead.
- Dead needs every answer that arrives to say "absent", and a majority of the group (this member counted) to have answered. Otherwise `EFS_ERR_BUSY`: the callers treat an error as doubt and the file stays.
- A group with one voter keeps today's rule.

The same rule goes where this member's own `NOT_FOUND` is produced for a pack object, and in place of the first-voter `break` in `host_pack_object_remote`. Not covered: a majority of damaged stores that agree.

## A member that finds it lost a row

A voter has a row that this member proved it does not have: the store is damaged. It prints one line (inode or segment, both members) and takes the halted state of K507 and K549 (`host_store_damaged`, which is on `claude/k507-devel`, so this half lands after it): group not served, status says why.

A halted member runs no reclaim deletion and no recovery verdict. **Today's source does not do that.** `reclaim.c` and `recovery.c` never look at a halted, damaged or incompatible state. What exists is per group: `read_proof_host_gate` (`raft_host.c`) refuses the reads of an incompatible, damaged or import-dirty group, and `recovery_prove` refuses an incompatible one. So:

- The other group, on the same store, is still judged.
- Deletions already journaled are still carried out.
- `recover_walk` gives an inode up after 600 tries (60 s), goes on, and at the end removes the recovering mark and reports the recovery complete.

Design: one member-wide predicate, `host_store_failed` (added by K545, extended to count halted and damaged groups), checked in `inode_reaped`, in the pack object's local answer, in `recovery_prove` and before the reclaim worker unlinks. `recover_walk` stops and leaves the recovering mark in place (writes stay refused) instead of skipping. Units for this gate are owed with the change.

## Cost: the walk asks in batches

Only an inode that this member finds absent, with a version above 0, needs the voters. `recover_walk` collects those and asks 1024 per request, the size of its reclaim batch. Worst case for 1,000,000 such inodes, split evenly over the two groups, three voters each: ceil(500,000 / 1024) = 489 requests per other voter per group, **1,956 requests** in all. A new message (inode numbers in, present or absent per inode out); no compatibility needed. Segments are far fewer and can use the same message form; not sized.

## Undecided is not complete (the K380 cause, repaired with this change)

On a sound cluster: `recover_main` waits only for the Raft host to run, not for a quorum. `recover_walk` gave an inode up after 600 tries (60 s), with no line, and the rebuild was then reported complete with it unfenced. `recover_segment` was worse: `segment_acceptable` answered `EFS_ERR_BUSY` both for "the segment is active" and for "no proof yet", so an undecided segment was given up at the **first** try. The files stay on the drives (space, not data: the allocator only moves forward, `alloc_next_free` and `alloc_hint_or_next` in `src/meta/meta_apply/init.c`).

Fix: both loops wait until decided or stopped, and print one line after 600 tries; an active segment is now `EFS_ERR_EXIST`, so "active" and "no answer" differ. Writes stay refused while the rebuild waits, including on an error that never clears. Red unit `tests/test_k546_undecided_waits.py` (`385d24c0dc`), green with the fix. Not compiled or run on Linux. It meets `recover_walk` in K545's member-wide gate: both edit the walk's loop.

## Ruled (fable, Dec 24): no endless wait; undecided entries are journaled

This replaces the endless wait of `4a02be91ff` (not built yet). (1) After 600 tries an inode or segment is written durably to the reclaim journal as undecided, with one line. (2) When every entry is decided or recorded, the bar on writes lifts. (3) The log never says "recovery complete" alone: it gives the count kept undecided, and the status shows it while above 0. (4) The deleter asks again at a slow fixed pace and decides by the rule above; nothing undecided is deleted.

### Is it safe to lift the bar with undecided entries? By source: yes

| case | why |
|---|---|
| undecided inode that is live | later writes are stored with its files and stay |
| undecided inode that is dead | no legitimate write arrives, and the number is never given out again (`alloc_next_free`, `alloc_hint_or_next` only move forward) |
| undecided segment | the bar never covered segment PUTs: `segment_store.c` admits one only after a linearizable read of an ACTIVE object that names this node, so an absent object is refused. A file exists only after its admission committed (`packer.c`: propose `PACK_ADMIT`, then PUT) |
| segment number reused | `pk_segment_id` is `CLOCK_REALTIME` ns shifted left 8, with the node id in the low byte; generation is 1. Nothing persists the last number and apply refuses a reused one only while the old row exists, so reuse takes a clock that returns the exact nanosecond (or 2^56 ns, about 2.3 years, later). Even then the later question finds the object present and keeps the file |

### Two things the build has to get right

- **An undecided record must be its own kind.** It must install no fence, and `accept_internal`'s duplicate check must not match it, or a later real reclaim of that inode would be acknowledged without being fenced or deleted.
- **A long-lived record must not pin the journal.** The delete cursor and retirement pass only deleted records, so one undecided entry at the head would hold every segment after it. It needs its own small file, or re-appending at the tail. Choice for review.

Units: undecided survives a restart; a later majority decides it both ways; the bar lifts with undecided entries and a write to another inode succeeds; the count in the status.

## Owed before a landing form

A daemon or mounted cell with a really hidden row (a level-1 overlap as in K507 and K543), and the units for the halted member.

The alternative, a committed record of every deletion that outlives its reaping, answers without a peer but grows with every unlink; not proposed.

## The undecided list, as built (fable's ruling)

`.efs-reclaim-undecided` in the storage root: header, 24-byte records (kind, export, inode or segment id, generation), a sum; written by temporary file, `fsync`, rename, directory `fsync`. At most **65,536** entries (1.5 MiB); past that the rebuild walk waits and asks the listed ones again, with one line. Nothing listed is journaled or fenced.

- **A fresh root** gets the empty file just before its first state record, the way the journal treats its own missing state: a crash between the two starts over. Any other root with no rebuild marker and a missing, short or wrong-sum file is walked again.
- Before walking, one linearizable read must answer (the first 64 ordinary inode numbers are tried); until then one line, and nothing is listed.
- Each entry is asked once in the walk. What fails is listed and asked again for up to 600 rounds of 100 ms; then the file is written, the marker removed and the bar lifted. If **nothing at all** was ever decided, the bar stays.
- Afterwards the recovery thread asks the listed entries again every 5 s; the dead are journaled before they leave the list.
- Status: `reclaim_undecided=N` (a new field of `struct efs_reclaim_status`; the protocol number is the tech lead's to place).
- `recovery.c` (`rv_journal`) reads only `fail_closed` and `recovering`: with the bar lifted and entries listed it reports the journal verified. The listed files are still on disk, unfenced.

**The voter query.** Before a file or segment object is called dead, the group's other voters are asked (`EFS_MSG_INODE_ROW_READ` 251/252, and the existing `PACK_OBJECT_READ`). Each answers from its own store after its own `ReadIndex`, never forwarding.

- Any voter that has it wins: an inode is kept (one log line, `this member's store lacks an inode row`), a segment object is judged by that voter's copy.
- Dead or absent needs a majority of the voters, this member counted, to say so. Without it the answer is `BUSY`, and reclaim lists the entry as undecided.
- Changed behaviour: a node that does not host the group now needs two absent answers of three, not the first one.
- Not done: the member whose store lacks a row does not halt for it (needs K507's `host_store_damaged`, on a join); one request per inode and voter, not batched; no mounted cell.

Voter query checked: red `tests/test_k546_hidden_row.py`, `test_k546_segment_absent.py` and new cases of `test_pack_object_remote.py` before the fix. On `fcstor004` at `84808c2f31`: build, those three, `test_reclaim` plain, ASan+UBSan and TSan (no report) pass; `test_reclaim` stubs both host calls, so it covers none of the new query code. Of the other tests that slice `raft_host.c`, four were red for reasons of the change (message type, hint sink, resendable list, recipe and budget lists), fixed in the tests and lists after that run and re-run on the Mac only; `test_code_graph` (an archive tree without its graph) and `test_k389_held_slice` (needs an `EFS_FAULTS=1` library) are NOTRUN.

Later, at `3cd922110f` (adds `test_k546_row_serve.py`, the two ends of the row query, which found that a failed read could be answered as absent): `make -i test` on `fcstor004` has one red line, `test_gc_status_expiry`, the same on `c658094ed3`; `tests/test_k36_recovery.py` (three daemons, crashes, mounted) passes on both. `tests/live/reclaim_crash.py` is NOTRUN on both: it passes environment variables `efsd` no longer accepts. No mounted run shows the `kept` line or a query answered by a real peer.

**Cost, by source, not measured.** One request per other voter for each entry this member finds absent: in the rebuild walk and recovery (dead files are the normal answer there), in reclaim requests for segments already retired, and in segment `PUT` admission only if the object is absent. A voter that stops answering costs the first call until the heartbeat cuts it; later calls are refused fast while the peer pool's connect cooldown lasts (`peer_pool.c`, K420). Not batched: needs a measured rebuild before a go.

**For a join with K545:** `tests/test_k545_halted_member.py` slices `server_raft_host_inode_reaped` and needs stubs for the query.

**The bound, and a list that stays full.** 65,536 entries (inodes and segments together). If none of them can be decided when one more has to be listed (`und_add`):

- The walk stops at that entry and visits nothing after it, inodes or segments. It asks the listed entries and the waiting one again every 100 ms; each round is one query per entry.
- The rebuild marker stays: new data PUTs and new reclaim requests are refused (`BUSY`), for as long as this lasts.
- The list file is not written while the walk waits. A restart walks again from the start.
- The log prints `reclaim: recovery cannot judge 65536 entries, the list is full: waiting` once. The status shows recovering and `reclaim_undecided=65536`.
- The deleter goes on with records already journaled; up to 1023 dead inodes already collected by the walk but not yet journaled wait with it.

So the bound is on what a walk can pass over, not on time: a member with more than 65,536 undecidable entries stays closed for writes until a majority answers. `und_listed` is linear, about 2 thousand million comparisons to fill the list (`shortcut:` in the code).

Tests: `tests/test_reclaim.c` cases `K546 ...` (missing, short, wrong sum, survives restart, decided dead, decided live, bar lifts and another inode writes, a later real reclaim is fenced, count, full list), red `1ae2896602`. On fcstor006, head `13b5682782`: `test_reclaim` 44 of 44 cases pass (base `abc35f46b7` 37 of 37). On fcstor004, head `c658094ed3`: `test_reclaim` passes plain, under ASan+UBSan and under TSan with no report (`make CC="gcc -fsanitize=..." tests/test_reclaim && ./tests/test_reclaim`, `EFS_STORE_ROOT` set). The full-list case found a defect (an entry waiting for room was never asked again), fixed in `08486157d3`. Slice tests against the base: the only reds left are `test_k546_hidden_row` and `test_k546_segment_absent` (the voter query is not written) and `test_make_test_recipe`, because those two are not in `make test` yet.

## Joined onto K545, batched, protocol 28 (Dec 24, later)

Branch `claude/k546-on-k545`: the 27 commits above rebased onto K545 `248e4fce7f`; `7d7359d2e0` keeps the unrebased
form. Where this section differs from the text above, this section holds.

- K545 and the list: a failed store gives no verdict. The walk and the settle rounds stop and start over, the list's
  entries stay listed, and the marker is not removed.
- The voter query is `EFS_MSG_INODE_ROWS_READ` **252/253** (251 is D173's `EFS_MSG_MODE_REFUSED`), up to 1,024 files
  of one group per request. **Protocol 28.** On the D166 and D173 branches 28 and 29 are used too; the join that
  brings them together has to give one number.
- The walk collects the files this member finds dead, per group. For 1,000,000 such files split evenly over the two
  groups, three voters each: 489 requests per other voter per group, **1,956** in all, plus a short last one. None for
  files this member finds present. Listed entries are asked again 1,024 at a time, both groups mixed. `recovery.c`
  and the segment question are still one at a time.
- Cost of a wrong "alive" in `recovery.c` (by source): the barrier history is voided, once a boot, and a rebuild
  mark is proposed. The apply refuses it if the chunk row is gone; if the row is not yet swept the mark is written and
  the rebuild pass retires it once the object is gone. Neither step loops.
- `test_gc_status_expiry` was red from this change, not before it: the status reply gained `undecided` and the test
  sent the old layout. The sentence above that calls it the same on `c658094ed3` compared two commits that both had
  the change. It passes now.
- Segments on the normal path, by source: the retire pass has every fragment node accept while the object is still
  there, and proposes `PACK_RETIRE` only afterwards, so a member that hosts the group asks nobody. The voters are asked
  when the object is not found: a request resent after the retire, the rebuild walk, the listed entries.
- The segment rule shares the inode commit `raft-host: K546: ask the other voters...`; its red is its own test file,
  `tests/test_k546_segment_absent.py`.
- Still waiting despite "never a waiting member": no first linearizable read, nothing ever decided, a full list of
  65,536, a failed store. A member shown to have lost a row does not halt. The batched log line counts rows and does
  not name the inodes.
- Known limit: two stores of three hide the row and the third does not answer (or all three hide it).

### Run record of the joined branch

Source `claude/k546-on-k545`; fcstor008 (RHEL 9.8, x86_64, `make -j16`), store and tmp under
`/data1/07/k485-k546-san/`; no daemon, no mount.

- At `e2b5fa7d8d` (same source tree as the batching commit): build, `make test-bins`; 17 Python units, 16 pass,
  `test_gc_status_expiry` red (fixed by the next commit but one). C: `test_reclaim`, `test_store_gc`,
  `test_k340_first_write`, `test_ba_upload_retire put|rebuild|local-rebuild` pass.
- Sanitizers: `EFS_SAN_ONLY='reclaim_inode_proof reclaim_segment_proof k171_reclaim_count' bash
  tests/sanitizer_check.sh asan`, and the same with `reclaim` for `tsan`: pass. The ASan list has no `reclaim` entry:
  `make CC='gcc -fsanitize=address,undefined' tests/test_reclaim && ./tests/test_reclaim` at `6684263f63`: pass, no
  report. `raft_host.c`'s batch code has no sanitizer run.
- At `23d0a61a8f`: `test_k546_hidden_store` passes; with the voter's answer ignored (a line mutated) it fails on the
  live file. The non-daemon units that read `reclaim.c` pass, head and `248e4fce7f`.
- Mac: the recipe's `python3 tests/...` lines, head at the batching commit against `248e4fce7f`: 254
  red against 255; the one new red, `test_live_protocol_version`, is fixed. A red-on-both unit says nothing here.
- **NOTRUN:** `make test` (the Mac has no libfuse; on fcstor008 auto mode refused the run); any daemon or mounted
  cell, so the 8 KB query has crossed no socket, and `test_k36_recovery`'s earlier pass was for the one-file query.
- `test_k168_hint_writers` is red on K545 `248e4fce7f` alone: 250 hint sinks against 248 expected.
- Later the same day: the five `test_k546_*` units with a batch path and `test_k545_halted_member` compile with
  `sanitize_env.cflags()` and are on both sanitizer lists (189 ASan, 182 TSan). On fcstor008, those six and the three
  reclaim entries pass under ASan and under TSan, `EFS_SAN_ONLY=...`, the tree of `acb5d1e3eb` with `62ff33d7e2`'s
  one-line count change, run from a copy under `/data1/07/k485-k546-san/` (ORCD scratch was over quota). This replaces
  "`raft_host.c`'s batch code has no sanitizer run" above.

## A RESOLVE between the two reads (Dec 24, found while writing the lost-row page)

Both ends read the row, then asked for an intent. A RESOLVE applying in between showed neither: a live file read as
"absent", which is what lets its fragments go. Now a missing row is read again **after** the intent
(`host_inode_row_state`); a row found by the first read costs nothing extra. No gap the other way, by source: a number
collected before the ReadIndex has its create prepared, a removal between the reads is a true absence, a rename rewrites
the row in one apply and numbers are not reused. A pinned view would not serve: it holds no memtable.

Red on `5bd01db70e`, both ends: `tests/test_k546_resolve_between.py`. On fcstor009 (`/data1/07/k485-k546-fix/`, no
daemon, no mount) the seven K545/K546 sliced units pass under ASan and under TSan; 24 other slice tests that were red on
the Mac on both trees pass on head and base, except `test_k389_held_slice` (rc 2 on both, needs a fault build).
Not run: `make test`, any mounted cell.


## A silent voter, and the cut of a delete's ask (Dec 26)

**The rule, unchanged.** Who may delete on absence asks every voter, and one that holds the object wins. With a member
stopped, two "absent" of three (this member counted) decide and the delete goes ahead without it. A delete is not
refused for silence: that would stop space being freed for as long as one member is down.

**The cut.** On a pooled connection to a stopped member that ask sat out the 30 s receive timeout
(`GC_SEGMENT_BATCH` accept; who waits on it: below). `PACK_OBJECT_READ` is now in
`host_inode_resendable` (the served side only reads), so the ask ends when the member fails its heartbeat probe.

**Outcome change, accepted by the tech lead (Dec 26).** A voter silent past one probe counts as a stopped one, so
two "absent" decide, as they do today when it is stopped. For a wrong delete two stores would have to hide a
majority-committed row at the same time, which is beyond what three members carry. This holds for every asker of
`host_pack_object_remote`: the reclaim delete, recovery's `rv_seg_state`, the segment PUT and the hosting follower's
fallback. A member that answers its probes and is slow keeps the full 30 s, and its "I hold it" counts. One whose
process or link stalls past a probe and would have answered before 30 s is no longer heard.

**Remaining limit.** The cut ends an ask already in flight when the probe fails. One that starts afterwards waits: 7.2 s
after a missed probe, 30 s once the member is marked down (measured, delete `X` and `Z`). **A holder restarted
within 1 s of member 1's last use of the pooled connection is not heard by that ask:** `peer_conn_get` checks only a
connection idle over 1 s for a closed peer, the ask fails with `ECONNRESET`, is not sent again, and two "absent"
decide. The same check is in 1.0.1 (`24adeffd6e5c`). The slow-holder case therefore restarts member 1 too; without that
it was NOTRUN in 4 of 6 runs by the joint-3 session and 3 of 6 and 1 of 8 here (Dec 26), and with it 16 of 16 passed
(the 4 s mutant still red 3 of 3).

**Who waits for that batch.** No `unlink` does: the only chain to the batch is `host_gc_thread` →
`host_pack_retire_pass` → `host_gc_segment_nodes_batch` (`raft_host.c`), and on the leader its own share
(`server_reclaim_accept`, no receive bound) runs on that thread. **A write to a full store can.** The same thread runs
the reap and fragment passes, so while it sits in the batch no new delete is accepted. A writer refused as full waits
for reclaimed room (`server_full_answer`, `reclaim.c`) and gives up `EFS_WAIT_B_MS`, 30 s, after the last rise
(`put_full_final`, `put_full.h`): a 30 to 38 s stall with nothing else freeing room can end that `write()` with the full
error. Read in the source, not measured. The expiry, close-step, orphan and truncate passes of the same thread are
postponed once too; whether a call waits on any of them was not traced.

**Tried and left out (`90eeec1b4a`, reverted).** An ask that starts while a standing verdict names the member dials
anew. Its own cases passed (7 to 30 s became the 2 s hello). But the fresh dial does not use the pool's dial cooldown:
with member 3 marked down, a batch of 16 deletes took 32 s every time, past the sender's 10 s
(`HOST_GC_BATCH_IO_MS`). Without it the first batch took 38 s and the next two, and 16 single deletes, 0.0 s. One run
each, fstor007. So the first batch after the mark is still past the sender's bound.

**Run**, fstor007 (x86_64, RHEL 9.7), three loopback members, TCP, one run at a time, not under load. Tree: the
`0f1a71bc1f` tree with this change patched into a run-directory copy, not an archive of the commit.

```
EFS_STORE_ROOT=<run> EFS_TRANSPORT=tcp make tests/faults/efsd efs-mgmt
EFS_STORE_ROOT=<run> EFS_TRANSPORT=tcp python3 tests/test_k102_join_segment_guard.py
```

Unfixed source: delete `X` and `Z` 30.0 s, red. Fixed: passes, about 13.5 s wall, the held delete refused. Mutants,
one line each: in `host_inode_rpc_peer`, `host_reply_wait(..., req_type == EFS_MSG_PACK_OBJECT_READ ? 4000 : 0)`
(the ask also gives up by itself): the held delete is accepted, red 3 of 3. In `segment_store.c`,
`server_pack_absent_by_majority = 0` (a `PUT` asks every voter): red on the count of cuts, 5 of 5 (first arm).
The 7.2 s and 30 s figures: the same case without the `PUT`s, with the deletes sent only after member 1 had logged
`voter node 3 is silent` (7.2 s) or `unresponsive` (30 s), one run each.
