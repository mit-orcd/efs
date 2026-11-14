# K136: An apply of one Raft group reads rows of the other group

Verdict: **FAIL (reproduced on unmodified devel `13d2c6714` and on the K133 branch).** Replicas of one group hold different
KV content at the same applied index. Clients read equal, correct bytes in every run (see "What clients read").
Raw dumps stay on amd, outside Git (SHA256SUMS next to each run).
Linked: K133 ([page](k133-store-growth-20261113.md)), K43 (on-contact stage reap), K122.

## Summary

- **Symptom.** After a freeze, a 25 s settle and a three-way dump of the KV, two of three members differ at equal applied
  index (group 0 and group 2 `applied == commit` on all three): some members hold PUT_TICKET rows (kind 29), stream-index
  (250) and count (54) rows that others retired, others hold PUT_ORPHAN rows (53) that the first lack, and a few
  PUT_FLOOR (30), CHUNK (4) and LANE (5) values differ.
- **Cause.** The same committed SETTLE entry gets different outcomes on different members, because the apply reads a row that
  is written by an apply of the other Raft group, which no log orders against this group's log.
  `efs_put_ticket_settle` (`src/meta/put_ticket.c:516`) returns BUSY while a publication-stage row exists for the ticket's
  chunk (`stage_pending`, `put_ticket.c:509`; call at `:533`). The stage row is deleted "on contact" by a later PREPARE
  when its owner transaction has a recorded ABORT (`pub_stage_reap_if_aborted`, `src/meta/meta_apply/pub_stage.c:278`, called
  at `:389`). The ABORT decision row lives in the transaction coordinator's shard, which can belong to the other group.
  A member that has applied the other group's DECIDE reaps the stage and then retires the ticket; a member that has not
  keeps the stage, answers BUSY (a verdict, swallowed: `apply_put_ticket_batch_cmd`, `raft_host.c:3441`, only IO and NOMEM
  propagate) and every later ticket of that stream stays behind the stuck head ("settle stays in order").
- **Reach.** Devel reaches it: unmodified `13d2c6714` diverged under remount rotation (run `audit1`). Which member diverges
  varies by run. Devel `96c608276` at the same load did not diverge, so it depends on timing.
- **Class.** The detector found three more apply-time reads of the other group and one member-local input (table below).
- **Not fixed here.** Designs and the audit are below; the K133 branch stays parked until K136 has a fix.

## Method

One KV engine holds both groups of a member; keys start with the shard, `efs_raft_shard_group(shard)` is the parity
(odd = group 0, even = group 2). Debug builds (read-side only, no behaviour change) add:

- `DIVDBG`: on `<dir>/freeze` the GC loop stops; on `<dir>/dump` each member writes `dump-n<id>.txt` (hex key, value
  length, fnv, value hex for kinds 4, 5, 30), one file per member, from its own KV and header lines with applied/commit.
- `XGROUP` (devel run `audit1` and the workload runs): `efs_dbg_ag` (thread-local, set by a wrapper of
  `host_apply_dispatch`) names the group being applied; every `efs_kv_get/put/del/scan*/batch` of a key of the other group
  logs `XGROUP op cmd ag kg kind at <offsets> key=<hex>` once per call site. Offsets resolve with `addr2line` on
  `tests/faults/efsd`.
- `scripts/evidence/task-gb/k136_instrument.patch` is that diff, `scripts/evidence/task-gb/k136_diff.py` compares dumps against `13d2c6714`.

Drivers (committed): `scripts/evidence/task-gb/k133_divergence.py` (four writers on two mounts rewrite the 8 chunks of one file, optional remount
rotation every `K133_ROTATE` s so the revocation-gated collector runs, then freeze, dump, and cold-mount reads on each
member, then n2 made leader of both groups and the reads repeated), `scripts/evidence/task-gb/k136_run.sh` (wrapper), `scripts/evidence/task-gb/k136_xgroup_workload.py` (a
broad POSIX metadata mix on three mounts: create, rename, link, unlink, rmdir, mkdir, truncate, append, xattr, utimens,
flock, symlink, a directory of 400 entries, 6 MiB files unlinked while open).

## Environment

amd (Linux x86_64), three loopback `efsd` members (fault build `tests/faults/efsd`, `EFS_TRANSPORT=tcp`), 1 GiB quota per
member, buffered I/O, two FUSE mounts (one on n1, one on n2), group 0 and group 2 with three voters each. Workload as
above, 600 or 900 s. Raw logs and dumps: amd `~/efs-artifacts/taskGB-20261113-divergence/<run>/` (SHA256SUMS).

## Runs

Identical means every key and value hash equal on all three members at equal applied index. The column "differs" names
the members whose KV differs from n3.

| run | source | load | result |
|---|---|---|---|
| devel1 | devel `94e680bf4`, collector gated | 300 s | identical |
| noorphan | K133 branch `0cebc2942`, orphan collection off (debug switch) | 300 s | identical (33068/29014 applied) |
| devel2 | devel `96c608276`, remount rotation 60 s | 600 s | identical (81084/71172); cold reads equal |
| branch1 | branch `0cebc2942` | 300 s | n2 differs |
| branch2 | branch | 900 s | n2 differs: 7596 tickets unretired on three streams of one session, floors 0x73bd/73b8/73ba against 0xbf9f/bf9e/bf99 |
| branch3 | branch | 900 s | n1 and n2 differ; applied 100795/87967; cold reads equal and uniform (below) |
| branch4 | branch, logging build (binary not used by the harness: no BUSY lines) | 600 s | n1 and n2 differ |
| branch5 | branch, settle-BUSY log capped at 4000 lines | 600 s | n1 differs |
| branch6 | branch, settle-BUSY log 400000 | 600 s | n1 differs |
| audit1 | **devel `13d2c6714`** + XGROUP + DIVDBG, rotation 60 s | 600 s | **n1 and n2 differ**; applied 76204/66294; reaped-on-contact 333/325/303 |
| devel900 | devel `13d2c6714` + same, rotation 60 s | 900 s | **n2 differs** (32 orphan rows only on n3; 78 tickets, 1 stream-index, 1 count row only on n2; 1 floor); applied 102150/89665; reaped-on-contact 504/503/473; cold reads on all members equal before and after n2 became leader |

Settle BUSY sets (branch6, `settle-admitted rc=BUSY ino=4097 ci=<ci> seq=<seq>` per member): n2 and n3 identical (5218
lines); n1 has 139 fewer, all `ci=7`, first at `seq=10144`: at those entries n1 found no stage row and retired the
ticket (writing orphan records: 4867 rows only on n1 at the end), n2 and n3 found it and answered BUSY.
"reaped a publication stage on contact" counts differ per member in every run (branch6 260/444/419).

## What clients read

branch3 (900 s, no rotation): fresh cold mounts on n1, n2 and n3 each read the whole 1 MiB file: all 8 chunks one uniform
pattern (writer 3's last acknowledged image), identical per-chunk sha1, with n3 leader and again after n2 became leader of
both groups. devel2 equal as well. So in these runs the diverging rows are bookkeeping rows plus 1 to 3 chunk/lane/floor
values; no wrong bytes were served. Not shown: that no other workload can serve different bytes (see audit, S3).

## Audit: apply-time inputs that are not this group's replicated state at this index (item 1)

Method: dynamic (XGROUP over `audit1`, `xg1`..`xg3`: the 14-op metadata mix and the K133 workload with aborts) plus static
reading of the apply dispatch (`host_apply_dispatch_real`, `raft_host.c`) and its handlers. A handler without a group
check on every key it touches counts as a candidate even when the run did not reach it.

| site | reads | written by | can the verdict differ by it | verdict |
|---|---|---|---|---|
| S1 `pub_stage.c:278` (`pub_stage_reap_if_aborted`, from PREPARE of a publication stage `:389`, via `apply_txn_batch_cmd` `raft_host.c:3398`) | ABORT decision row of the coordinator shard (`txn.c` `dec_lookup` 1257-1263, `dec_state` 1228) | DECIDE apply of the coordinator's group | yes: reap or BUSY, then the SETTLE of the same chunk retires or answers BUSY (`put_ticket.c:533`) | **member-dependent** (reproduced) |
| S2 `txn.c:265-281` `efs_txn_key_busy` (`:276` intent get, `:281` `reduces_pending` scan), from `unlink_batch` (`namespace.c:229`) and `efs_meta_apply_rmdir_op` (`readdir.c:641`) | intent and reduce rows of a dentry key (`k_hash`) whose shard is in the other group (HASHED/SPLITTING directory: key hex `0072 08 03 <parent ino> <name>`) | PREPARE apply of a cross-shard rename in the other group | yes: BUSY (client retries) or the name is dropped | **member-dependent**, namespace rows; reached by the workload (apply group 0 reading shard 0x72, group 2 reading group 0), divergent outcome not observed |
| S3 `init.c:352` `efs_meta_apply_export_salt` (from `mkdir_batch`, `create.c:526`) | export salt row at the ROOT shard (group 0) first, then the same record at anchor 2 | MKFS/SALT apply (written once on each anchor, must match) | the value is the same from either row; differs only if absent in both (a member that applies group 2 before its MKFS) | deterministic in value; absent-window only at bootstrap/catch-up |
| S4 `raft_host.c:2886` `EFS_MD_SESS_FENCE_LOC` apply | `server_put_session_fence(h->s, ...)`: the member's own storage floor/rejection certificate on local disk; its result gates `efs_session_fence_local` (KV) | the member's local storage | yes: a blocked or failed local fence leaves the KV fence row unwritten on that member only | **member-dependent** (local disk), not observed |
| S5 `put_ticket.c:733` drain, `put_orphan.c:64` | `efs_session_local_revoked`: session floor rows, same group (`ticket_shard`) | same group | no | deterministic |
| leader-stamped clock | `now` travels in the entry (`cmd+9` in unlink/rmdir, publication stamps) | leader | no | deterministic; `metadata.c` `clock_gettime` is the in-memory export, not on the apply path |
| `h->expiry_enabled`, `h->mb_kick`, `h->apply_extra`, `server_recovery_kick`, lock waiters | local atomics and waiter queues | local | no KV effect | deterministic for KV state |

Not reached by any run (static only, no cross-group read seen): `ORPHAN_REAP`, `GC_ACK`, `CLOSE_CLEANUP` /
`host_lease_close_effects` (`raft_host.c:2743`, deletes inode rows and, through `efs_meta_apply_reclaim`, lane rows across
lanes), `LANE_SWEEP_MULTI`, `REAP_MULTI`, `PACK_*`, `APPEND_RSV`, `DIR`, `LOCK`, `XATTR`, `SETATTR`, `UTIMENS`. Handlers
that check the group of every key (`TRUNC_SWEEP`, `SWEEP_DONE`, `RETIRE`, `BOOTSTRAP_LANE`, `ACTIVATE_LANE`, `CREATE`,
`APPEND_ATOMIC`) are the model; `UNLINK`, `RMDIR`, `SETATTR`, `XATTR`, `UTIMENS`, `CLOSE_CLEANUP`, `ORPHAN_REAP` and
`GC_ACK` carry no group argument. Next step for them is the same detector under a workload that reaches each, or a
per-handler read of every key it touches.

## Reachability on devel (item 2)

- S1: reached on devel today by any workload that produces an ABORT decision (a rewrite that loses the whole-file race, or
  a killed coordinator, K43) while the collector or settle runs on the same chunk: `audit1` diverged on devel with
  rotation (the collector runs) and four whole-file writers. What diverges: bookkeeping (tickets, orphan rows, stream
  index, counts) and, through the floors, values of CHUNK/LANE rows by 1 to 3 per run; reads stayed equal.
- S2: reachable on devel with a directory in the hashed layout and a cross-shard rename of one of its names in flight
  racing with an unlink/rmdir of that name, with the other group applied at different speed on two members. A divergence
  here changes dentry and inode rows, so it is data-visible (a name present on one member only). Not reproduced.
- S3: only at bootstrap or when a joiner's groups apply out of step; the value is the same.
- S4: when a member's local fence blocks or fails during a session fence (a stuck late PUT, disk error); the KV fence row
  is then missing on that member.

## Fix design for the settle and reap site (item 3)

Principle: an apply may read only rows its own group wrote. Knowledge of the other group enters through this group's log.

**(a) The leader carries the decision in the entry.** The PREPARE of a publication stage (and any entry that today reaps)
gets a field `aborted_owner = txid` (zero when none). The leader fills it: before proposing, it reads the stage row of
that chunk in its own KV and, when the owner's ABORT is recorded in the coordinator's group (read under that group's
ReadIndex, as for any cross-group fact), writes the owner's txid into the entry. The apply reaps a stage row only when
its owner equals `aborted_owner` and does no decision lookup. A decision is immutable (a reclaimed verdict is STALE and
never re-minted: `txn.c` `efs_txn_decide_parts`), so an asserted ABORT cannot become wrong. If the leader's view of the
stage was stale the txid does not match, the PREPARE answers BUSY on every member and the client retries. Costs: a field
in the PREPARE wire (formatted cluster only, no compat), one extra read by the leader per PREPARE that meets a stage
(already done for the BUSY check), no extra log entry, and the K43 behaviour is kept: the unit that meets the aborted
stage resolves it in the same apply, so the 8 s window of K43 does not return. Alternative (a2): a separate
`STAGE_REAP [chunk key][txid]` entry in this group's log proposed by the leader when its PREPARE or settle sees BUSY with a
decided ABORT; one more round trip per reap, a simpler apply (delete when the owner matches), and a retry after it.
K43 stays correct but a lost coordinator's unit waits one more round trip.

**(b) Settle does not depend on a stage row of another ticket.** `stage_pending` today refuses for any stage on the
ino/ci. Only a stage that references this ticket's own object (`put_id` in the stage value, `pub_stage.c` decode)
protects the body from the collector; a stage owned by another ticket, or by a transaction whose owner is aborted, does
not. This removes S1's effect for tickets that are not under the stage, but not for the ticket whose own stage was
aborted (reap vs no reap still decides retire vs BUSY), and the on-contact reap in PREPARE still diverges (the stage row
itself is then present on one member only, so the next PREPARE has different outcomes and the CHUNK/LANE rows differ).
So (b) alone is not enough; it only narrows the exposure, and it changes K14's rule ("never abandon a ticket under a
staged publication") unless the stage is checked by owner. Cost: stage value decode in settle, a K14 test for a ticket
under its own stage.

Recommendation: (a), with the PREPARE carrying `aborted_owner`. Tests that must keep passing: `tests/test_pub_stage.c`
`test_reap_aborted_on_contact` (524-566, rewritten to pass the field), `test_abort_and_refusals`,
`tests/test_k43_coordinator_kill.py` (the coordinator SIGKILLed mid-unit: no EBUSY/EIO for the writer, budget 15 s), the
`tests/test_k122_*` REPORT loop tests, `tests/test_put_ticket*` settle tests, and a new test that two KVs fed the same
log with the DECIDE applied at different positions end byte-identical (item 4).

## Detector for the gates (item 4, proposal, not built)

No verb compares or hashes replica state today (`graphify query` finds none; the nearest mechanism is
`kv_incomplete`, `raft_host.c:307`, set when an apply notices a missing committed row, which cannot see a different value or
an extra row). Proposal: a per-group state digest.

- **Verb.** `efs-mgmt kvdigest <endpoint>` returns, per group, `applied`, `commit`, and an FNV-1a over the sorted
  `key | value-hash` of the group's key space (keys whose shard parity maps to that group), split by key kind so a
  difference names its class. The scan runs on the member's apply thread between two applies (a consistent cut at `applied`),
  the same code `DIVDBG` uses (`dump-n<id>.txt`), minus the file.
- **Where it runs.** A helper in `tests/k33_daemons.py` (`assert_replicas_identical(cluster)`): wait until `applied == commit`
  and equal on all members of the group (no writers), call the verb on each member, compare digests; on a mismatch print
  the differing kinds. Call it at the end of the live tests that already drive all of the K122/K133/K43/publication
  paths: `test_k43_coordinator_kill.py`, `test_k122_same_chunk.py`, `test_k133_orphan_bodies.py` (K133 branch), the
  put-ticket live tests and the remount/revocation tests; and in the sanitizer lanes' live subset.
- **Cost.** A full scan of the group's keys on each member: about 17k keys in the runs above (milliseconds); a scan of
  millions of keys takes seconds, so it is a test and maintenance verb, never a periodic production call. One RPC per
  member per group at the end of a test.
- **Stronger variant (later).** The leader proposes a digest checkpoint entry every N applied entries carrying a running
  hash of every applied write set; a follower whose running hash differs at that index halts with a clear error (the same
  fail-closed rule as an unsupported entry). Cost: one hash over each applied batch and one entry per N, and it catches the
  divergence at the first checkpoint, not at the end of a run. Needs the apply to be hash-stable: write sets only.

## Devel run, 900 s (item 5)

Unmodified devel `13d2c6714` (log-only instrumentation) with remount rotation every 60 s, 900 s, 4 writers on 8 chunks: **not identical**: n2 differs from n3 and n1 (small: 32 orphan rows, 78 tickets, 1 stream index, 1 count, 1 floor), n1 equals n3, group 0 and group 2 `applied == commit` on all three. Together with `audit1` (600 s) devel diverged in two of two runs at this load, while `96c608276` (600 s) did not: the divergence is timing dependent and common here. Coordinator aborts came from the whole-file race itself (503 reaps on contact per member); a killed coordinator was not driven.

## Detector (built, branch `claude/task-gb-k136`)

`efs-mgmt kvdigest NODE:PORT GROUP [KIND [AFTER_KEY_HEX]]` (`EFS_MSG_KV_DIGEST`, `server_raft_host_kv_digest`): under `h->mu`
(a cut between applies) the member's applied and commit index for the group and, per key kind, the count and a
commutative digest of its rows (the group is the key's shard parity; the apply cursors `ff ff raft <group>` are each
member's own bookkeeping and are skipped). `tests/k33_daemons.py` `assert_replicas_identical(c)` reads all members until
they report one applied index (the same log prefix, so the digests compare), then requires equal digests; a difference
raises with the kinds and the first differing keys (`first_differing_keys`). Wired into the end of
`test_k43_coordinator_kill.py`, `test_k122_late_report.py`, `test_k38_shared_chunk_pressure.py` (two clients),
`test_k38_protection_now.py` and the same-chunk driver (`scripts/evidence/task-gb/same_chunk_writers.py`, run by
`test_k122_same_chunk.py`). `tests/test_k136_digest_verdict.py` (fast suite) checks the verdict on synthetic digests and kills
two mutants (a kind ignored; comparison with indexes one apart). Put-ticket and remount live tests build no cluster of
their own, so nothing is wired there.

New `test-long` case `tests/test_k136_replica_digest.py [SECS [ROTATE]]` (default 240 s, rotation 30 s; 241 s per run): four
writers on two mounts rewrite one 8-chunk file with whole images, every 30 s all writers pause and both mounts are
remounted. Result on amd, same detector, devel behaviour (`kd` tree: devel `13d2c6714` stage reap plus the detector):

| load on amd | devel (`kd`) | fix (`ka`) |
|---|---|---|
| 4 runs at once (load average about 24), 240 s | **4 of 4 differ** (kinds 29, 53, 54, 250 and 30) | 4 of 4 PASS |
| alone, 240 s, alternating with fix (3 pairs) | **0 of 3 differ** | 3 of 3 PASS |
| alone, 900 s | diverged once (`devel900`, earlier method) | **5 of 5 PASS** (5 at once, 901 s each, 30 remounts) |

So the cut-down test fails on devel in at least 4 of 5 runs only under host load: a 240 s run alone does not reach the
window (the earlier methods needed 600 to 900 s; `96c608276` did not diverge at 600 s). The `test-long` pool runs cases
concurrently, which is the loaded condition, but the test is load-sensitive and its devel failure is not unconditional.
Existing gate tests with the detector (wired as above), on devel behaviour and on the fix, one run each: K43, K122
late-REPORT (`default two delta two-delta control`), K122 same-chunk (`default 4k-same 4k-disjoint multi8 multi2`), K38
shared-chunk pressure, K38 protection now: **all PASS on both**. None of them fails on unmodified devel with the detector;
their windows are too short to reach the S1 divergence. (An earlier run reported K43 as differing on both trees: the digest
counted the group-2 apply cursor in group 0; fixed.)

## Fix, S1 (built)

The apply no longer reads the decision row. `efs_meta_apply_publication_stage` takes a stage PREPARE of
`EFS_PUB_STAGE_PREPARE_LEN` (238 + 16) bytes: the record and the txid of an owner the group's leader read as ABORT-decided
(zeros: none). It deletes the stage it meets only when that stage's owner is that txid (`pub_stage_reap_if_hinted`);
anything else answers BUSY identically on every member. The leader fills the trailer in `host_propose_impl` (copy of the
entry, before `h->mu`, `host_stage_hint_one` -> `efs_meta_pub_stage_abort_hint`: stage owner read in its own group, decision
through `host_txn_coord`, which waits for the coordinator group's ReadIndex; a lookup that is not OK gives no hint). The
coordinator packs a zero trailer. A decision never changes, so a leader's assertion stays true; a stale view only costs a
BUSY the client retries. Wire change, fresh clusters only; no test outside the ones changed used the old length (grep of
`tests/` and `tests/live/`: `test_pub_stage.c`, `test_put_drain.py`, `test_k32_entry_count.py`).

Tests: `test_pub_stage.c` `test_reap_aborted_on_contact` now needs the hint, and `test_two_kvs_decide_positions` (two KVs fed
the same log, the other group's DECIDE applied before the contested PREPARE on one and after it on the other, with and without
the hint: same verdict, identical key spaces). Mutants, all killed: the apply reads the decision again (3 checks fail,
including "same verdict on both replicas" and "key spaces identical"), the owner comparison dropped (1), always reap (8).
Before the fix the old apply gave A reap and B BUSY for the same entry; the mutant that restores it is exactly that.

Measurements on amd (`ka` = fix, `kd` = devel behaviour, same detector build): acknowledged whole-file rewrites in 240 s, four
writers, alternating alone: pair 1 devel 7716 / fix 7731, pair 2 7776 / 7684, pair 3 7642 / 7799 (means 7711 / 7738; pair 2
fix is 1.2 % lower, the others higher: not below devel beyond run noise). The K133 workload is not part.

## S2 and S4: design notes and one attempt each (item 4, nothing built)

**S2** (`efs_txn_key_busy` of a hashed dentry from `unlink_batch` / `efs_meta_apply_rmdir_op`). Sequence: a directory in the
HASHED layout, a cross-shard rename of name N whose PREPARE (EXCL intent on the dentry key `k_hash`) lives in the other group;
an UNLINK of N in the parent's group applies on member A before A's apply of that PREPARE and on member B after it. A finds no
intent, deletes the dentry and inode; B answers BUSY and keeps them; the rename's RESOLVE then differs too. What differs:
dentry, inode, dseq and lane rows (data-visible: a name present on one member only). Attempt:
`scripts/evidence/task-gb/k136_s2_s4_attempt.py s2` (`EFS_FAULT_DIR_SPREAD_MIN=4`, 16 names, member n3 holding every txn apply
through the existing `EFS_FAULT_TXN_APPLY_FILE`, 60 rename-vs-unlink races): 13 renames and 47 unlinks won, replicas identical.
Not shown: the run did not verify that the directory had reached HASHED, nor that the held PREPARE and the UNLINK were in
different groups on n3; an inconclusive attempt, not a clearance. Fix in the same spirit: the leader of the UNLINK/RMDIR
group probes the intents of the foreign shard and the entry carries the answer (or the entry is proposed only after the
foreign shard is read BUSY-free and carries its intent state); the apply uses that and reads its own group only.

**S4** (`EFS_MD_SESS_FENCE_LOC` apply calls `server_put_session_fence`, local disk). Reading the code settles most of it: the
local fence returns only OK, INVAL (deterministic) or IO (`put_fence.c` `storage_fence_seal`), and the apply turns IO into a
retry of the same index (`raft_host.c` end of `host_apply`: "Infrastructure failures are never replicated business verdicts"),
so a failing local fence stalls that member's group instead of leaving the fence row out. It is a liveness issue, not a
silent divergence. Attempt (`... s4`: six mount/unmount cycles with the put-session directory of n3 read-only from the second
cycle): replicas identical; again not verified that the directory existed and blocked n3. No fix proposed.

## Static-only handlers (item 5, read by a subagent, spot-checked, not re-derived line by line)

Every handler's keys are in the group of the shard it derives from (anchor shards keep parity), no clock, file or random read,
`now` comes from the entry. None of UNLINK, RMDIR, SETATTR, XATTR, UTIMENS, ORPHAN_REAP, GC_ACK takes `group`, so their
single-group property rests on the leader's routing gate (`pg == dg == ig` for UNLINK at `raft_host.c:21985`, "same" for RMDIR at
`:21380`).
- UNLINK: session, parent inode, dentries, child inode, intents/reduces of `k_loc` and `k_hash`, lease, xattr, dir lane
  record, dseq: all one group by the proposer's gate; S2 is its one conditional cross-group read.
- RMDIR: as UNLINK plus the child directory's dentry scans over every used lane shard; conditional on the same gate.
- SETATTR, XATTR: session, inode row (and xattr blob) at the inode's shard; same group, no cross-group read.
- UTIMENS: **cross-group, member-dependent candidate** (`attr.c:394` `fence_lane_bits` reads and writes lane rows of both
  groups; `attr.c:352-364` takes a different branch depending on whether the inode row is in the member's KV). New, not
  analysed further: needs the same detector under a workload with lanes and utimens.
- CLOSE_CLEANUP: inode, lease, lock rows at the inode shard; **cross-group** only in `append_drain_file` when an open
  reservation exists (`append.c:1086` `fence_lane_bits`).
- ORPHAN_REAP, GC_ACK: the group of the inode / lane shard; GC_ACK reads the GC row at the lane-shard anchor and relies on the
  proposer batching one group's records.
- `host_apply_coord` (`raft_host.c:2099`, used by append reserve): **cross-group by construction** (decision row at an
  arbitrary participant shard, local KV read without ReadIndex): same class as S1, not fixed here.
New candidates for a follow-up (not fixed, not reproduced): `fence_lane_bits` readers (UTIMENS, close drain, truncate) and
`host_apply_coord`; `lookup_at` falls back to "parent row on another group" when the parent row is missing.

## Not shown

- Whether S2 or S4 diverge on a real cluster (reached or reasoned only).
- A longer devel run than `devel900`; a run with real coordinator kills.
- The heal after a restart or a leader change (item 5 of the first round).
- Handlers listed as not reached.

## Reproduction

```bash
# amd: build the tree with the debug patch
git archive 13d2c6714 | tar x -C ~/efs-taskGB/v3 && cd ~/efs-taskGB/v3
patch -p1 < scripts/evidence/task-gb/k136_instrument.patch   # from this repository, paths a/ b/
make -j8 tests/faults/efsd efs-fuse efs-mgmt
# divergence run: TREE SECS RUN ROTATE; dumps and the READ lines land in the run directory
export TMPDIR=$HOME/efs-taskGB/tmp; scripts/evidence/task-gb/k136_run.sh v3 900 devel900 60
python3 scripts/evidence/task-gb/k136_diff.py <dir with dump-n*.txt>   # classes of differing keys
# cross-group detector under the metadata mix
python3 scripts/evidence/task-gb/k136_xgroup_workload.py 240           # then: grep XGROUP <run dir>/c/n*.log
```

Prerequisites: FUSE, Python 3, three free loopback ports. Cleanup: `edelete --force --delete` of the
run directories under `$TMPDIR` and of `~/efs-taskGB/v3`. Source commits: devel `13d2c6714` (audit1, devel900,
xg1-xg3), K133 branch `0cebc2942` (branch1-6), devel `96c608276` (devel2), `94e680bf4` (devel1).

## Merge-time review, wave 96

Independent review (Nov 13, intel2, raw: `~/efs-artifacts/taskGB-review-k136fix-20261113/`): merge, no blocking finding. Corrections to this page:

- The leader fill is in `host_propose_hinted`, not in `host_propose_impl`.
- The Summary line "Not fixed here" and the heading "Detector for the gates (item 4, proposal, not built)" are superseded: site S1 is fixed and the detector is built.
- The row "alone, 900 s" ran 5 at once. UNLINK's gate is at `raft_host.c:21989`.
- "The K43 behaviour is kept" is not shown by a test: K43 never reaches the on-contact reap, on devel or on the fix. The reap does run live (20 per member in a 90 s K136 run).
- The unit test kills "apply reads the decision again" with 5 checks, not 3.
- `fence_lane_bits` in UTIMENS and `host_apply_coord` in append reserve are real cross-group reads (review, by reading).

Gaps the review found, owed in row K136: no unit test of `efs_meta_pub_stage_abort_hint`; `assert_replicas_identical` passes when one member does not answer; no test pins the per-kind coverage of the server digest; `kvdigest` scans the whole KV under the host lock.
