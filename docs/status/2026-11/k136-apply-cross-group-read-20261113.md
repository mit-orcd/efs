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

## Wave 97: sites 1 to 3, site 4 found, detector gaps (task HD, branch `claude/serene-mccarthy-edba31`)

K136 stays OPEN (site 4 below, truncate and close-drain not fixed). Rule used: an apply reads only rows of the group it is
applied in; a fact of the other group reaches it through the entry, written by the leader after the leader read it. Sources
under test: `v1` = this branch's head, `v0` = devel `416254f86` plus this branch's `tests/` plus the test-only hook patch of
`src/server/raft_host.c` (`EFS_FAULT_GROUP_APPLY_FILE`, below) and nothing else. The determinism arguments were first reasoned
while reading the code and are written here after the code; the tests, not the arguments, are the evidence.

### Test hook

`EFS_FAULT_GROUP_APPLY_FILE` (fault builds only, `raft_host.c` `host_fault_group_held`): while the file exists and holds a
group number (0 or 2) the member answers `EFS_ERR_IO` to every apply of that group, which the host retries at the same index
(same mechanism as `EFS_FAULT_TXN_APPLY_FILE`). The two groups then sit at different log positions on that member, which is
the condition every cross-group read needs to show. Registered in `docs/how-it-works/settings.md` (fault hooks 70 to 71).

### Site 1: UTIMENS and `fence_lane_bits`

**Reads before.** `efs_meta_apply_utimens` (`attr.c`) (a) tested `efs_meta_apply_get_inode` to choose between the full path and
the "lane entry" path (whether that row is in the member's KV depends on how far the other group has applied and on whether the
member hosts both), and (b) fenced `row.active_lanes` / `used_shards` of both groups through `fence_lane_bits` (an `efs_kv_get`
and a PUT of each lane row). The leader proposes the other group's lanes first (entry with `lane_bits`), the inode's group
second, so on one member the second entry rewrote lane rows of the first group at a point the first group's log does not
order against that group's own writers of the same rows. The cross path exists only for directories (a regular file's mtime
is a transaction, `host_regular_mtime`).

**Determinism argument.**
- *Entry bytes.* The entry holds `ino`, `now`, `expect_gen`, `mask`, `mtime`, `atime`, `mtime_gen`, `lane_bits`; the apply
  also knows the group it runs in (the dispatch `group`, a property of the log).
- *Home entry (`lane_bits == 0`).* Reads the inode row (own group by the leader's routing) and fences only the lanes whose
  lane shard is in that group (`utimens_own_bits`).
- *Lane entry (`lane_bits != 0`).* Never reads the inode row; fences `lane_bits` restricted to its own group, stamping
  `expect_gen` from the entry. `expect_gen == 0` or no MTIME is INVAL on every member.
- *Followers, replay, snapshot.* Both are functions of the entry and of rows of the entry's own group, so a follower, a
  replay and a member that interleaves the groups differently write the same bytes; a group snapshot carries that group's
  rows only. `utimens_lane_upd` is idempotent on `mtime_gen`.
- *Absent or stale facts.* No hint exists to be absent; the leader's `bits` came from its own row under ReadIndex, and a stale
  value fences too few or too many lanes of the entry's own group alike on every member. No BUSY is introduced. The leader
  still proposes the cross lanes first, so the order the code comment describes is unchanged.

**Fix.** `struct efs_meta_utimens` gets `group_set`/`group` (the apply passes the dispatch group; the single-KV unit tests
leave it unset).

**Evidence.** `tests/test_k136_utimens_lanes.py` (test-long, new): hashed directory (16 seed names, `EFS_FAULT_DIR_SPREAD_MIN=4`,
waits until per-lane rows exist in both groups), member 3 stalls group 0 then group 2 in turn (8 s on, 3 s off), two threads
create and unlink names, two threads `utime` the directory, then `assert_replicas_identical`. Four runs at once, 90 s each, amd:

| tree | result |
|---|---|
| devel + hook (`v0` equivalent) | **4 of 4 differ**, kind 5 (LANE) rows of the directory |
| this branch | **4 of 4 differ**, kind 5 (LANE): site 4 below |
| devel + hook + experiment stub for site 4 (`dir_lane_stamp` keeps the lane's own `mtime_gen`) | **4 of 4 differ** |
| this branch + the same stub | **4 of 4 PASS** |
| this branch, churn only / utimens only (2 runs each) | PASS / PASS |

The stub (the reviewer reproduced it independently: devel+stub 4 of 4 differ, branch+stub 4 of 4 pass; its one-line diff is `scripts/evidence/hd/stub-site4.patch`) is an experiment on scratch trees, not committed (it would stop a directory's mtime from moving after a utimens:
`attr.c` counts a lane only when its `mtime_gen` is at least the row's). Without it the branch still differs because a create in
a hashed directory stamps a lane with the parent row's `mtime_gen`, read from the other group (site 4). Unit test:
`tests/test_pub_stage.c` `test_utimens_own_group` (the lane entry leaves the inode row alone although the KV holds it, each entry fences its own
group's lane only, both orders give identical key spaces); its API (`group_set`) does not exist on devel, so there is no devel run of it.
Mutants: `utimens-no-group-filter` (lanes of both groups fenced) and `utimens-reads-inode` (the apply reads the inode row again); both killed by `test_utimens_own_group` in `tests/test_pub_stage.c`.

**Not fixed, same read.** `efs_meta_apply_epoch_fence` (`attr.c`, truncate: Task GA) fences `row.active_lanes` of both groups the
same way; `meta_append_resolve` (`append.c`, called by close-drain `efs_meta_apply_append_drain_file` and the append resolve)
clears the append barrier on `row.active_lanes` of both groups with the same `fence_lane_bits`. Both need the same restriction to
the entry's own group plus the other group's lanes cleared by an entry of that group; for append that means the resolve of
the lane shard's participant clears its own lanes, which changes the append transaction and is not built here.

### Site 2: `host_apply_coord` and the append reserve

`host_apply_coord` was used only by `apply_append_rsv_cmd`; `efs_meta_apply_append_reserve*` walks every active lane of both
groups (`collect_phys_eof`) and reads decision rows with no ReadIndex, so members could pick different offsets. **No member
proposes `EFS_MD_CMD_APPEND_RSV`:** its only proposer is the simulator (`sim_raft.c:1347`); `src/server` has no `[0] = EFS_MD_CMD_APPEND_RSV`
(the tag stays in the proposal-forward guard, the X-macro list and the apply-ring test tables). The O_APPEND write path is
`APPEND_ATOMIC` and the append transaction, whose leader captures complete views under ReadIndex (`efs_meta_capture_append`).
A live reproducer is therefore not possible. **Change (review round, fc80625c7 said DO NOT MERGE):** the first attempt kept the tag in
`EFS_MD_CMD_APPLIED` and answered `EFS_ERR_UNSUPPORTED` at apply, which wedges the group: the tag was admitted to the log and the
apply never turned UNSUPPORTED into a verdict, so every member retried that index forever (a raw submit reached `host_propose`;
this broke the W140 rule "refuse before the log"). Now the tag is **retired properly**: 16 is in `EFS_MD_CMD_IS_RETIRED` (and so
reserved), out of `EFS_MD_CMD_APPLIED`, the `EFS_MD_CMD_APPEND_RSV` name and `HOST_APPEND_RSV_LEN` are gone, `apply_append_rsv_cmd`,
`host_apply_coord`, the dispatch arm, the hollow-leader mark (`host_mark_incomplete`, set only by that apply) and the simulator's proposer
(`efs_sim_append_reserve*`, `efs_sim_append_resolve`, `sim_raft_append_reserve`, its apply arms and its test) are deleted.
A submitted tag 16 now answers `EFS_ERR_PROTO` before the log (`tests/test_submit_unknown_tag.py`: log and applied index unchanged, the
next CREATE commits at the next index); `test_meta_cmd_namespace.py` pins 16 as retired and unnamed. Determinism: nothing of the
tag reaches an apply. Mutants: tag 16 admitted by the predicate (killed), 16 dropped from the retired list (killed), dispatch arm
restored (killed by `test_apply_unsupported.py`). Not verified live, by construction.

### Site 3 (S2): `efs_txn_key_busy` of the hashed dentry key

`unlink_batch` (`namespace.c`) and `efs_meta_apply_rmdir_op` (`readdir.c`) probed intent and reduce rows of `k_loc` and of the
hashed key `k_hash`. The proposer's gate (`pg == dg == ig`) puts the entry in the parent's group, but `k_hash`'s shard is in the
other group whenever the directory is LOCAL (or turns SPLITTING between gate and apply). **Change:** the `k_hash` probe runs only
when its shard is in the parent's group (`efs_raft_shard_group(hsh) == efs_raft_shard_group(psh)`); `k_loc` is always probed.
Determinism: the condition is a function of the key, not of any row; the probed rows are in the entry's own group. What is lost:
an intent at a foreign `k_hash`. By reading, no writer puts one there for a name this entry can reach: a rename/link of the
name holds `k_loc` or `k_hash` of the layout it captured (own group when the entry exists), and the migration transaction
(`host_dir_migrate_txn`) prepares both `k_loc` (parent group) and `k_hash`, so `k_loc` already holds the unlink. Enumeration
of preparers was done by reading, not exhaustively proven.
**Reproducer: not obtained.** A divergence needs a foreign `k_hash` intent in a LOCAL directory and nothing writes one; the unit test
`test_k136_unlink_probes_own_group_only` shows the read changes the verdict (foreign intent: devel BUSY, branch OK; own-group intent
still BUSY), which is the replica difference at unit level; no live run differs. Devel run of that unit test: FAIL (2 checks, unlink and rmdir),
branch: PASS. Mutant (restore the probe): killed by the same test.

**Residue found by the review of fc80625c7, fixed in the review round.** The UNLINK/RMDIR entry carries no layout. If the
directory leaves LOCAL between the proposer's gate and the apply, the name's dentry lives at a hashed key of the other group; the
apply still resolved and wrote that key, and the probe that used to answer BUSY was gone (reviewer's unit demo: devel BUSY, branch
OK over an EXCL intent). **Change:** `efs_meta_apply_name_in_group(kv, parent, name, group)` (`namespace.c`, reads only the
parent row, which is in the entry's group): 1 when the parent's inode shard and, by the parent's layout now, the name's dentry
shard are in `group`. `apply_unlink_cmd` and `apply_rmdir_cmd` take the entry's group and answer `EFS_ERR_BUSY` before any
meta apply when it returns 0, so the apply neither reads nor writes a key outside its group on this path. Determinism: a function
of the entry's group and the parent row, which this group's log orders. The reviewer's trial patch did the same inside raft_host.c;
this form is testable without a host (`test_k136_name_left_group` in `tests/test_meta_apply.c`, all four combinations of
same/other group and file/directory, fails to compile on fc80625c7 for want of the function; the apply shape is pinned in
`tests/test_apply_unsupported.py`). What the caller sees: BUSY is `EFS_INODE_RPC_BUSY`; `efs_client_rpc_unlink` (unlink and rmdir) sends through `rpc_send_recv_owner` and the generic
client RPC loop (`inode_rpc.c`, read, not run) pauses and re-issues the request on that status (15 attempts, or the caller's deadline); if the attempts
are used up the application gets `EBUSY` (`fuse_unlink_errno`), the leader runs its gate again on the
new layout and takes the transaction path (`ig != dg || pg != dg`) or, when the name still hashes to the parent's group,
proposes the entry again and the check passes. The layout writers found by grep are `dir_layout.c` (`efs_meta_dir_begin_split` needs LOCAL and writes SPLITTING, the finish writes HASHED) and `create.c` (a new
parent row); none sets LOCAL on an existing row (grep, not proof), so one BUSY per operation should be the bound; not run live (a live run needs a split between gate and apply). **More residue, by reading, not fixed:**
the child inode's group (the victim row and its nlink/reap rows are read by `efs_meta_apply_resolve`), and for RMDIR `dir_empty_now` and
`dir_txn_busy`, are checked only at the leader's gate, not at the apply.

### Site 4 (new, found by the site-1 reproducer; not fixed, design)

`create_file_batch` (`create.c`), `mkdir_batch`, `efs_meta_apply_link` and `efs_meta_apply_rename` (via `dir_lane_stamp` and
`stamp_dir_items`) read the **parent's inode row from the local KV** and, in a HASHED/SPLITTING directory, use its `mtime_gen`
(`rows.c` `dir_lane_stamp`: `ln.mtime_gen = dir->mtime_gen`), its layout and its `used_shards` (a create that sets a new
`used_shards` bit also **writes the parent row** from the dentry's group, `touch_parent`). The dentry's group is not the parent's
group for a hashed name (§7.4, "a create does not bounce back to the home leader"), so the stamp depends on how far the
parent's group has applied (a concurrent utimens bumps `mtime_gen`), and the create can overwrite the parent row with a
stale copy. UNLINK and RMDIR are gated to the parent's group and are not affected. Contradicts the audit table's "`CREATE`
checks the group of every key" (it checks the keys it writes, not the row it reads). **Design (not built; overlaps Task GA's
unlink/truncate work in `raft_host.c`):** the leader reads the parent's `{generation, layout, mtime_gen, used_shards}` under
ReadIndex of the parent's group and packs them in the CREATE/MKDIR/LINK/RENAME entry; the apply stamps from the entry; the first-use
`used_shards` bit becomes the commutative OR delta that the migration transaction already uses (`pd.or_used_shards`) in the
parent's group instead of a PUT of the parent row. A stale `mtime_gen` in the entry (utimens landed between read and apply)
must not hide the new utimens: the lane keeps `max(entry value, own value)`, and a later fence still wins.
Evidence of the read: the two rows of the table above.

### Detector gaps (review of wave 96)

- `host_stage_hint_one` / `efs_meta_pub_stage_abort_hint`: unit cases in `tests/test_pub_stage.c` `test_stage_abort_hint` (no stage,
  UNDECIDED, COMMIT, ABORT, coordinator error, the proposer's own stage, bad arguments). Mutants killed: hint without the
  `dec == EFS_TXN_ABORT` check (COMMIT case fails), hint for the proposer's own stage (self case fails).
- `assert_replicas_identical`: `kv_digest` / `kv_position` raise when a member does not answer; only the server's `NOT_FOUND`
  ("not hosted") leaves a member out; a group fewer than two members host fails; it compares positions first with the new
  `kvdigest ... position` (no scan), then scans once at one `applied == commit`. The comparison includes the `keys` total.
  `tests/test_k136_digest_verdict.py` (fast) covers the silent-loss case and three mutants.
- Per-kind coverage: `tests/test_k136_digest_kinds.py` (fast) compiles the server callback and, for each of the 55 defined kinds,
  differs two replicas in exactly that kind (value, then an extra row), checks the `keys` total, the other group and the apply
  cursor are not counted, and refuses a 65th kind or a row longer than the digest key (`EFS_ERR_PROTO`, never a silent skip);
  five mutants killed. The group filter is `efs_kv_key_in_group` (the one definition, now in `include/efs/kv_snap.h`; `kv_order.h`'s
  `kv_key_in_group` calls it, because `src/server` may not include `src/kv`).
- `kvdigest` is marked a test/diagnostic command in `docs/using/alpha-1.0-surface.md` (it scans the whole KV under the host lock).
- `efs_mgmt.c`: the `EFS_IO_TIMEOUT_MS * 6` receive timeout is gone; a scan that outlasts the normal timeout now fails loudly (not
  observed on the test sizes). The position verb is the cheap poll.
- Sleeps: the polls are removed (`assert_replicas_identical` has no sleep; the writer loop's error sleep is gone; the quiescence
  wait is a condition variable). Two timed waits remain by design and are schedules, not polls: the rotation schedule of
  `test_k136_replica_digest.py` and the stall schedule of `test_k136_utimens_lanes.py` (`Event.wait(t)` on an event never set).
- `shard_n` is gone; the hint fill moved after `host_tag_refused` and the incompatible-group gate and now runs only on the group's
  leader (a follower forwards the entry unfilled; the leader's `host_propose_hinted` fills it: the forwarded path
  enters through `host_propose_hinted`, `raft_host.c` handler at the former line 9263). Cost: one `h->mu` lock per stage PREPARE to read the role.

- Review round: (N1) `tests/test_k136_stage_hint_fill.py` (fast) compiles `host_propose_hinted` and `host_stage_hint_one` with stubs and
  checks the bytes that reach `host_propose_impl`: a leader fills the hint in every stage PREPARE and every TXN_BATCH item, the caller's
  buffer is untouched; a follower, a refused tag, an incompatible group and other entries go unchanged and the leader's read is not made.
  Mutants killed: the filled copy dropped (the survivor of the review), only the first batch item filled, role check removed, tag gate
  removed. The "unit test for `host_stage_hint_one`" reported in the first round did not exist; only `efs_meta_pub_stage_abort_hint`
  was tested. (N2) `assert_replicas_identical` backs off 50 ms doubling to 1 s on a timed wait of one `Event` nobody sets (not a
  sleep, not a raised bound; the 60 s deadline is unchanged); `test_k136_digest_verdict.py` counts the position calls of a
  silent member in one deadline (fc80625c7: 2,403,687 in the saved run; the test now allows at most 36). (N3) `test_k43_coordinator_kill.py` names the one
  member it killed (`kill_i`) and no longer drops other dead members before the detector. (N4) `host_tag_bad` is the pure predicate;
  `host_propose_hinted` asks it, so a refused PREPARE/TXN_BATCH is counted once, in `host_propose_impl`; mutant killed in
  `test_submit_unknown_tag.py`. The TXN_BATCH frame check itself still runs twice per accepted batch (once in the hinted path, once in
  `host_propose_impl`). (N5) the UTIMENS home entry (no lane bits) is refused with `EFS_ERR_INVAL` when its inode shard is not the
  applying group's (shape test; mutant killed).
- Review round B1: `tests/test_k136_utimens_lanes.py` fails by design while site 4 is open, so it left `make test-long` and its budget
  row and is listed in `NOT_WIRED` of `tests/test_make_test_recipe.py` with the reason; run it by hand.

### Verification

Review round (the first round's numbers follow below). The gates, digest, utimens, sanitizer and mutant runs used `f00369b20` (`v3`), the
splice and behavioural runs `v4`/`v5` (later commits); `git diff f00369b20 HEAD -- src include Makefile` is one cast in `efs_mgmt.c`
(a sign-compare warning of the first round) and the deletion of a stale comment in `raft_host.c`; `make test` was re-run on that final tree.
Raw logs: `~/efs-artifacts/taskHD-20261114/r2*`, `r3*`, `r4*` on intel2 (`r2san*` on amd), SHA256SUMS next to them, not in Git.
Base for "fails on fc80625c7": the tree of `fc80625c7` with this round's `tests/` copied over it (`b0`, logs `r3-b0-*`).

| check | result |
|---|---|
| `make all`, `make test` (intel2, final tree) | rc=0 / rc=0; `make all` prints 8 warnings in files this round did not change (`write.c`, `packer.c`, `put_upload.c`, `reclaim.c`, a test) and none in `efs_mgmt.c` any more |
| `python3 tests/test_make_test_recipe.py` (Mac), `gen_settings.py --check`, `make docs-check`, `tests/test_code_graph.py` | PASS |
| new tests on `fc80625c7` (b0) | `test_meta_apply` does not compile (`efs_meta_apply_name_in_group`); `test_apply_unsupported.py`, `test_submit_unknown_tag.py` (rc=1: "reserved tag in table" APPEND_RSV 16), `test_meta_cmd_namespace.py` rc=1; `test_k136_digest_verdict.py` (with fc80625c7's `k33_daemons.py`) rc=1, 2,403,687 position calls in one deadline; `test_k136_stage_hint_fill.py` does not compile there (it calls `host_tag_bad`, which fc80625c7 lacks) so it guards by mutants only |
| B3 behaviour (`test_apply_unsupported.py`, real apply functions and meta apply on a memory KV, file and directory, own and other group, right after `efs_meta_dir_begin_split` and after the migration, EXCL intent on the hashed key) | PASS on the branch; mutants "name check dead" for unlink and rmdir (the check present but never taken) killed by the behaviour run, not by the shape test |
| mutants (`scripts/evidence/hd/hd_mut2.py`, a copy of the tree) | 15 of 15 killed: leader fill dropped, first batch item only, role check removed, tag gate removed, refusal counted twice, tag 16 admitted, tag 16 not retired, unlink probes the foreign hashed key, name always in group, unlink and rmdir apply without the name check (shape), the same two with the check dead (behaviour), UTIMENS home entry unchecked, APPEND_RSV dispatch restored |
| every Python test that splices or names `host_propose_hinted`, `host_tag_refused`, `host_apply`, `efs_raft_role` or the unlink/rmdir/utimens apply (33, `hd_splice.sh`), plus `test_dir_ops_busy`, `test_w130_dir_fault`, `test_ao_readdir_live`, `test_unlink_verdict` | 33 of 33 rc=0 (`test_dir_ops_busy` and `test_w130_dir_fault` first failed for want of the fault build `tests/faults/efsd`, then passed after `make tests/faults/efsd`: logs `r3splice-*` and `r3b-*`) |
| detector-wired gates, 5 each, 4 at once (K43, K122 late, K122 same-chunk, K38 pressure, K38 protection) | 25 of 25 rc=0; the detector raises on a difference and prints only in K43 and K122 same-chunk ("replicas identical") |
| `test_k136_replica_digest.py`, 3 at once, 240 s | 3 of 3 PASS (acknowledged 837 to 917 per writer, 8 mount generations) |
| `test_k136_utimens_lanes.py 90 churn` and `90 touch`, 4 at once each, with the B3 and N5 changes | 4 of 4 PASS and 4 of 4 PASS (`r2churnb-*`, `r3touchb-*`; the first `r2churn-*` and `r3touch-*` logs are rc=1 argument and missing-build errors, not results) |
| ASan / TSan (`tests/sanitizer_check.sh`, amd) | PASS (79 run, 0 failed, 484 s) / PASS (64 run, 0 failed, 737 s) |

Throughput (the independent review of `fc80625c7`, intel2, 7 rounds of three trees in rotating order, `replica_digest`-style load, log
`~/efs-artifacts/taskHD-review-k136-20261114/tp-*`, report `scripts/tp_report.py` there): `d0` (devel plus the fault hook) n=7 mean 6894 acknowledged
(cv 5.2%); `v1` (fc80625c7) mean 6975 (cv 4.1%); `v1` vs `d0` per-round difference mean +1.2%, se 0.8, lower in 2 of 7 rounds. So not lower than devel;
this replaces the "not established" of the first round (amd, loaded host, order drift). This review round changed the apply of
UNLINK/RMDIR (one parent-row read) and UTIMENS (one shard test) only and was not re-measured.
Race left in `host_propose_hinted`: a member that becomes leader between the role check and the proposal logs an unfilled entry
(deterministic: the apply reaps by the entry's bytes; liveness only).

First round (head `4a2ea7b07`):

Tested tree: head `4a2ea7b07` (v1) against devel `416254f86` plus this branch's tests and the fault hook only (v0). Hosts amd and intel2, raw logs in `~/efs-artifacts/taskHD-20261114/` on both (with SHA256SUMS), not in Git.

- `make test` on v1 (amd): rc=0. `python3 tests/test_make_test_recipe.py`: PASS (Mac).
- Detector-wired gates on v1 (intel2), K43, K122 late, K122 same-chunk, K38 pressure, K38 protection, 5 runs each, 4 at once: 25 of 25 rc=0, PASS, "replicas identical" (default arguments).
- `tests/test_k136_replica_digest.py`, 3 at once on v1: PASS 3/3.
- Reproducers: site 1 fails 4/4 on devel+hook; on the branch it still fails 4/4 because of site 4, and passes 4/4 with the lane stamp neutralised on a scratch tree (devel plus the same stub fails 4/4). Site 3 unit test fails on devel (2 FAILs) and passes on v1. Site 2 has no live reproducer (only the simulator proposes the tag).
- Mutants: 8 of 8 killed (the two utimens ones above, unlink/rmdir probing the foreign group, hint reap ignoring the owner, hint without the abort check, hint reap always busy, APPEND_RSV apply restored).
- Throughput, `replica_digest 240 30` alone, acknowledged writes summed over the 4 writers (v0 / v1): order v0 then v1: 20031/16991, 16525/13987, 10855/13517; order v1 then v0: 24418 vs 18524, 10188 vs 8809 (v1 first in each). amd was loaded (load average 11 to 15, another session's mounts running). The count falls with position in the script for both trees, so the position predicts the number better than the tree does; sums v0 74744, v1 79101. First-round verdict was "not established" (v1 lower in 2 of the 3 prescribed pairs); superseded by the review's measurement above; whether the role check under `h->mu` in `host_propose_hinted` costs anything was not isolated.
- ASan: VERDICT PASS (79 run, 0 failed). TSan: VERDICT PASS (64 run, 0 failed).
- Mac: graph rebuild, `tests/test_code_graph.py`, `make docs-check` rc=0.

### Not verified

- Site 4 is not fixed (K136 stays open); the site-1 devel/fix live comparison needs the scratch stub (`scripts/evidence/hd/stub-site4.patch`).
  Truncate (`efs_meta_apply_epoch_fence`) and append resolve/close-drain (`fence_lane_bits` over both groups' lanes) still fence both groups; Task GA owns truncate.
- Sites 2 and 3 have no live devel reproducer. The B3 BUSY-and-retry path (a split between the leader's gate and the apply) was read, not run live.
- The child inode's group and RMDIR's `dir_empty_now` / `dir_txn_busy` are checked only at the leader's gate (by reading).
- The leader fill and the hint-forwarding path are covered by the spliced unit test, not by a live run.
- The gates ran with default arguments, not the Makefile argument variants; the detector is silent on success in three of the five.
- The `kvdigest` timeout fix is unobserved on a large KV; the S2 preparer enumeration was by reading.
- Throughput was not re-measured after the review round; the review's measurement is of `fc80625c7`.
- The `kv_incomplete` field and `host_clear_incomplete` remain although nothing sets the flag any more (left for a clean-up).

Reproduction (scripts in `scripts/evidence/hd/`): v1 = `git archive 4a2ea7b07` into `~/efs-taskHD/v1`; v0 = `git archive 416254f86` plus this branch's `tests/` and `python3 scripts/evidence/hd/hd_hook.py <src/server/raft_host.c>` (adds only the `EFS_FAULT_GROUP_APPLY_FILE` hook). `scripts/evidence/hd/hd_run.sh TREE NAME N SCRIPT ARGS` runs one test N at once and logs under `~/efs-artifacts/`; `scripts/evidence/hd/hd_gate.sh` runs the five gate tests 5 times 4 at once; `scripts/evidence/hd/hd_round2.sh TREE` (the review round: gates, digest, utimens churn; `scripts/evidence/hd/hd_mut2.py TREE` runs its 13 mutants; `hd_san.sh TREE LABEL`; `scripts/evidence/hd/hd_splice.sh TREE LABEL` runs the splice and dir-op tests), `scripts/evidence/hd/hd_pairs.sh` and `scripts/evidence/hd/hd_pairs2.sh` are the throughput orders; `scripts/evidence/hd/hd_san.sh` runs `tests/sanitizer_check.sh` ASan then TSan. The site-4 stub (scratch tree only) replaces `ln.mtime_gen = dir->mtime_gen;` in `src/meta/meta_apply/rows.c` by the lane's own stamp; its patch is `scripts/evidence/hd/stub-site4.patch`. Mutants were run on a copy of v1 (`v2`), edited one line each; the source diff between `4a2ea7b07` and the final head is empty (docs, ledger and graph only). Raw run trees of the sanitizer builds were pruned from the evidence directory (`PRUNED.txt`); logs and SHA256SUMS kept on amd and intel2 in `~/efs-artifacts/taskHD-20261114/`.


## T3 site-4 invariants and design review (2026-11-14, before implementation)

Source inspected: pinned devel `ac1862cc5e4200c0e8a055d03f650a559495d179`.
Verdict: investigation; no passing implementation or live evidence yet.

1. Apply determinism: the same entry and preceding own-group state must produce
   the same verdict and byte-identical writes, regardless of foreign parent-row
   presence or value. A proposer capture is authoritative only after its bytes
   enter the log; apply must not refresh that capture from local foreign state.
2. Replay: an op-id receipt prevents namespace, lease and lane changes on a
   repeated request. WAL replay uses the original capture. Snapshot install
   preserves own-group lane generations and receipts; subsequent entries must
   use those plus their logged capture, never a foreign row from the snapshot.
3. Mtime: a completed directory utimens invalidates preceding lane mtimes;
   a subsequent namespace mutation must advance mtime again. A delayed capture
   must never downgrade a lane generation already advanced by its own group's
   utimens entry. Conversely, adopting a newer captured generation must clear
   the old generation's max_mtime before adding the new mutation's stamp:
   `max(entry generation, own generation)` alone does not establish that.
4. Ownership: parent-row updates belong to the parent group. Existing
   `host_create_ex` already routes cross-group first-use to
   `host_hashed_create_txn`, which prepares `pd.or_used_shards` (not a parent
   full-image PUT). Preserve that path; do not assume the proposed OR delta
   is missing. An established-lane cross-group CREATE must write only its
   dentry, child inode, allocator, receipt, lease, DSEQ and lane keys.
5. Layout: selecting the destination from logged layout is insufficient if
   lookup still reads the foreign parent. SPLITTING hashed-then-local lookup
   also has a foreign local fallback; it needs a transaction or another proven
   own-group design rather than silently omitting the existence check.
6. Scope: the shared helper serves CREATE, MKDIR, LINK, RENAME and removals.
   Changing its generation rule needs semantic regression coverage, not just
   replica digests. `stub-site4.patch` is not an acceptable fix: retaining the
   existing stamp loses first writes after utimens when the lane is absent or
   behind. No stub has been applied here.

Proposed narrow implementation: log the captured parent generation/mtime
   generation for established HASHED cross-group CREATE, use direct own-shard
   lookup on that path, and leave first use and cross-group SPLITTING on the
   transaction path. Validate exact encoding and group ownership fail-closed.
   This remains a proposal pending executable checks. Integration overlap with
   T4 is expected only in `raft_host.c` (CREATE handling, not unlink/rmdir).


### T3 execution blocker and gate record

Verdict: **BLOCKED / NOT COMPLETE**. Branch
`codex/t3-k136-site4-20261114` in the isolated clone
`/Users/mike/Documents/Codex/2026-11-14/t3`, base
`ac1862cc5e4200c0e8a055d03f650a559495d179`. No product code has changed,
no stub was used, and no claim of regression coverage or performance is made.
The saved six-task brief and shared checkout were not modified.

The execution approval reviewer rejected the required command
`COPYFILE_DISABLE=1 git archive <base> | ssh maik@intel2 'tar -x -C ~/efs-t3/base'`
twice, classifying the source transfer as potentially sensitive source-code
egress to an unverified destination. The second request explicitly cited the
assignment's authorization; it was still rejected. Explicit user approval of
that repository transfer was requested. No alternate transfer was attempted.
This blocks Linux compilation, fault builds and the required live tests; it is
not a test failure or evidence that a proposed fix works.

Commands run locally on the unchanged product source (Darwin, Apple clang
invoked by `gcc`; build ID `ac1862cc5e42-dirty` reflects this evidence edit):

| command | exit | result |
|---|---|---|
| `graphify explain meta_apply` | 0 | navigated before source reads |
| `make -j8 all` | 2 | setup/platform failure: GNU `cookie_io_functions_t` / `fopencookie` unavailable |
| `make -j8 efsd` | 2 | setup/platform failure; Linux-only server headers/APIs unavailable |
| `make test` | 2 | build prerequisite fails at `log_ts.c`; no passing full suite |
| `python3 tests/test_make_test_recipe.py` | 0 | PASS |
| `python3 scripts/gen_settings.py --check` | 0 | PASS |
| `make docs-check` | 0 | PASS |
| `sh scripts/rebuild-code-graph.sh` | 0 | canonical graph rebuilt; final check recorded in chat |

Local raw setup logs remain outside Git in `t3/work/`; their manifest is
`work/SHA256SUMS`. No failing baseline/mutant live evidence exists: these were
NOTRUN, rather than discarded. Killed mutants: 0; surviving mutants: NOTRUN.
Required `90 churn` / `90 touch` four-at-once runs, replica digest 3/3,
old-read mutant, four alternating quiet performance pairs, TSan and ASan are
all NOTRUN. The test remains NOT_WIRED; re-enabling a failing gate without a
verified fix would misstate completion.

Intel2 was reached as user `maik`, and all-user process, mount, listening-port
and memory activity was captured (not inferred from load alone). The atomic
`/tmp/efs-six-tasks-20261114-intel2.lock` was acquired with the T3 branch/chat
owner record. It was released after rechecking that exact owner, so it does
not block T4 while source transfer is pending. SSH had transient timeouts and
resets; the final release command exited 0. No EFS test process or mount was
started, no signal or edelete was issued, and no foreign workload was changed.
Raw host evidence: intel2 `/home/maik/efs-artifacts/t3-20261114/`:

- `initial-host.txt` SHA256 `2f9b25a0c526cfe6740f415dec512677140e9cbe08fb4b9fbb206dc73ed686c2`.
- `release-host.txt` SHA256 `a77d7ae60cd4f8e6ac368eec66d24eeaeb08ea13fdf1ae07dc934d3947fe1f29`.
- `SHA256SUMS` lists those files; no raw captures are committed.

Resume by obtaining explicit transfer approval, reacquiring the same host gate
with a fresh identity, rechecking activity, and implementing/testing the design
above. The expected narrow overlap symbols for lead integration are
`apply_create_cmd` and `host_create_ex`; neither has been edited yet. Required
independent tech-lead review and every unrun gate remain outstanding.


### T3 resumed implementation (supersedes the transfer blocker above)

Explicit human approval for the precise baseline/branch transfer to intel2 was
received through the parent chat. The approved baseline archive transfer
completed; subsequent connection resets are preserved as setup failures. The
shared test lock was reacquired and all-user process/mount/port/memory activity
recorded before starting workloads. Shared `/run/screen` has wrong permissions;
`SCREENDIR=$HOME/efs-t3/screen` (owned, mode 700) fixes screen without touching
that shared directory.

Draft implementation `ae366e1b6c980a8f46be56df76380484b82c58f2`:
`host_create_ex` logs parent generation and mtime generation in the CREATE
body, before its receipt trailer, only for an established cross-group HASHED
lane. `apply_create_cmd` validates/decodes that body and calls the captured
batch. The batch synthesizes routing/stamping input from those bytes and
looks up the hashed dentry directly; it never reads or writes the foreign
parent. Cross-group first-use retains the existing OR-delta transaction;
cross-group SPLITTING also takes that transaction because existence lookup
must include the source shard. Same-group parent reads remain ordered in the
entry's group. No proposal-time parent capture is re-read during apply.

The lane stamp adopts a newer captured generation by clearing the preceding
mtime maximum; a delayed capture cannot downgrade an already-fenced own lane.
The operation then stamps its logged `now`. Consequently a completed utimens
invalidates earlier stamps and a later create advances mtime. Receipt replay
returns before stamping; WAL replay retains capture bytes. Own-group snapshot
state retains lane generations and receipt windows, so replay/continuation
uses only the entry plus that state, independent of whether the snapshot has
any foreign parent. This is a state-machine argument, not a live snapshot
transport result.

Portable checks on the draft: stamp unit PASS; same unit with pinned devel's
production rows function FAIL (assertion on old max_mtime); captured-batch unit
PASS; old parent read restored as a mutant FAIL (foreign-parent-read assertion);
old stamp restored as a mutant FAIL. Neither is a timeout/setup kill.
The captured-batch portable harness controls allocator/session/receipt/expiry
collaborators and does not claim their implementation coverage. The real
`test_meta_apply` adds contradictory/absent foreign-parent replicas, receipt
replay and continuation after copying only own-group state. Its Linux run is
pending. `test_pending_create_command.py`, `test_retained_create_authority.py`
and `test_report_forward.py` pass locally; the command unit checks generation
bytes and truncated/zero-generation refusal.

Reproduction runner: `scripts/evidence/k136-site4/run.py` (build, gates, live,
four alternating performance pairs). Invoke it in screen under the exact T3
lock on intel2. It does not override bounds/timeouts. Performance monitor
samples all-user process, mount, port and memory state throughout each pair;
counts require an independently reviewed quiet window to qualify. Raw logs,
mutant sources and setup failures remain outside Git. No completion or
performance verdict is claimed yet. T4 integration overlap is limited to
`raft_host.c` definitions `apply_create_cmd`, `host_create_ex`, and the CREATE
flag constants; no unlink/rmdir/namespace function is changed here.


Final review refinements before final-tree validation: captured frames now
require a declared receipt trailer and reject truncated bodies for ordinary
as well as pending CREATE. The direct hashed lookup treats remaining migration
tombstones as absence (matching `lookup_row_tx`); both the portable batch unit
and real metadata unit seed that fixture. A mutant that treats the tombstone
as EXIST is killed by the portable batch assertion. The regression caught the
missing-receipt decoder gap before the final build. Failed intermediate unit
output remains in local `work/pending-command-v3.log`.

The established-lane condition is captured by the flag's selection at the
proposer; its `used_shards` bit is already set and the bitmap only ORs bits
while that generation lives. The captured batch synthesizes that one bit so
it cannot manufacture a parent PUT. The parent generation identifies the lane
key; no apply decision depends on the other group's layout/bitmap/row presence.


Committed reproduction companions: `scripts/evidence/k136-site4/final.sh`
serializes the final sequence under screen; `scripts/evidence/k136-site4/mutant.py`
rebuilds the old-read mutant in an owned library copy and demands real unit
assertion failures (setup errors are not kills); and
`scripts/evidence/k136-site4/pairs_report.py` prints every alternating pair,
paired noise and candidate external overlap for review. The runner's `live`
phase includes four combined-mode runs in addition to four churn, four touch
and three digest runs.

Final-attempt setup failure on `1491bdcb5`: `make test` rc=2 at the new
portable captured-batch harness, GCC `-Werror=array-parameter` (stand-in
session/lease definitions used pointers where the public declarations use
fixed-size arrays). Corrected by matching those declarations, with no warning
suppression or budget change (`72faec47d`). All failed attempt logs/rc files
were preserved under `attempt1-final-*` before rerun. Local docs-check also
caught orphan reproduction scripts; this paragraph links their methods.


Final source `72faec47d` passed Linux build, fast gates and the full live
matrix (churn/touch/both 4/4 each; digest 3/3). The first real-unit mutant
attempt was SETUP FAIL, not killed: its reproduction compiler command omitted
Makefile's `_GNU_SOURCE` for `nftw`. Its source/library/logs are retained under
`~/efs-t3/mutant-oldread` and `attempt2-mutant-real-unit.*`. The corrected
reproduction uses the Makefile feature definition and a fresh owned
`~/efs-t3/mutant-oldread-r2`; this changes no product or regression-test source.
Sanitizers and performance did not run before that setup stop.

`T3_RESUME=mutant` resumes `final.sh` after already-passing build/fast/live gates on identical product/test bytes; only the reproduction helper changed. No gate is treated as passing without its recorded successful run.


The corrected real mutant compiled/linked and exited 1 with four semantic
failures: three `captured lane generation` assertions plus `wrong applying
group refused`. The first classifier expected a different assertion label and
therefore refused to classify it as killed; raw output is retained under
`attempt3-*` and `~/efs-t3/mutant-oldread-r2`. The reproduction now requires the
actual lane-generation killing assertion (and rc=1) in a fresh r3 copy; it
still rejects compiler/linker failures and does not classify hangs as kills.


### T3 final verification — 2026-11-15

**Verdict: PASS for the assigned CREATE/site-4 work; ready for independent
tech-lead review.** This supersedes this section's earlier BLOCKED/NOTRUN
execution notes. It does not close the other K136 sites or change a K row.
Branch: `codex/t3-k136-site4-20261114`, isolated clone
`/Users/mike/Documents/Codex/2026-11-14/t3`; pinned base
`ac1862cc5e4200c0e8a055d03f650a559495d179`. Final Linux product/test source:
`72faec47d8e7a9273e705165b842aedced3257c1`. Subsequent commits change only
reproduction helpers, this evidence page and canonical graph outputs;
`git diff 72faec47d HEAD -- src include tests Makefile` is empty.
No merge, push, shared-checkout edit, stub patch, timeout/budget increase or
new workload sleep was used. Independent review remains required before merge.

Environment: intel2, Intel Core Ultra 7 256V, eight cores/one socket, 15 GiB
RAM, Linux x86_64, gcc 14, native optimized normal builds. Three private
loopback daemons, two Raft groups (0/2), three voters each, TCP, buffered I/O,
8 GiB quota per daemon, fault daemon, one FUSE mount for utimens/churn; the
digest workload uses its two mounts/four writers and 240 s default duration.
The live utimens workload is 90 s, two churn and/or two touch workers,
spread-min=4, n3 alternately stalls one group's apply using the existing hook.
No ports 17432–17435, foreign tree or foreign cluster was used.

| gate / control | exit / result |
|---|---|
| pinned baseline build `make -j8 all efsd tests/faults/efsd` | 0; archive baseline binary build-id `unknown`, exact source and binary hashes retained |
| baseline `test_k136_utimens_lanes.py 90 both`, four at once | 1 each, all four diverge in kind 5 at equal applied indices |
| final `make -j8 all`, `make -j8 efsd`, fault daemon build | 0 each; build-id `72faec47d` |
| final `make test` | 0 (includes real metadata/snapshot-state cases and the two new portable units) |
| recipe check, generated settings check | 0 each, Linux and local |
| local canonical graph rebuild, `tests/test_code_graph.py`, `make docs-check` | 0 each; graph test 13/13 |
| final `test_k136_utimens_lanes.py 90 churn`, four at once | 0 each, 4/4 PASS |
| final `... 90 touch`, four at once | 0 each, 4/4 PASS |
| final `... 90 both`, four at once | 0 each, 4/4 PASS; baseline comparison above |
| final `test_k136_replica_digest.py`, three at once | 0 each, 3/3 PASS |
| old foreign-parent-read mutant, real metadata unit | test rc=1, killed by three `captured lane generation` assertions and wrong-group refusal; runner rc=0 only after confirming those failures |
| portable mutants: old parent read, old generation assignment, tombstone treated as EXIST | rc=1 each, killed by semantic assertions; zero survivors among these three unique mutants |
| `bash tests/sanitizer_check.sh asan` | 0, PASS: 80 run, 0 failed, 533 s |
| `bash tests/sanitizer_check.sh tsan` | 0, PASS: 66 run, 0 failed, 717 s |
| four alternating performance pairs and serialized sequence | 0; counts and qualification below |

The new tests fail meaningfully on the old behavior: the portable stamp unit
with pinned devel's actual production function aborts on the retained old
mtime maximum, and the real old-read mutant exits with explicit lane-generation
failures. Setup failures and the initially wrong mutant assertion-label
classifier were preserved and were never counted as kills. The draft had
already passed churn/touch 4/4 and digest 3/3; all final results above were
rerun on the corrected final product/test bytes.

Performance: one `90 churn` workload at a time, no other build/test/sanitizer;
order alternates base/final, final/base, base/final, final/base. Successful
acknowledged create/unlink pairs:

| pair | baseline | final | paired change |
|---|---:|---:|---:|
| 1 | 4107 | 4681 | +13.976% |
| 2 | 4172 | 4675 | +12.057% |
| 3 | 3931 | 4663 | +18.621% |
| 4 | 4687 | 4690 | +0.064% |

No observed loss in any pair; meets the requested non-regression check.
Mean paired change +11.179%, sample SD 7.906 percentage points, SE 3.953;
95% paired t interval [-1.401%, +23.760%]. The interval includes zero: this
is not a statistically established speedup or a general performance bound.
`uptime` and all-user process/mount/listening-port/memory samples were captured
throughout, 736 samples from 2026-11-15 00:23:48 to 00:36:31 America/New_York.
Full review of non-owned commands and PID ancestry found only ordinary host
services and SSH observation; no other application workload, compiler, EFS
cluster/mount, T4 workload or foreign resource contention was observed. Root
SSH CPU bursts were the monitoring/status connections. Lifetime `%CPU` and
roughly one-second samples are an observation limit, not proof about unseen
subsecond activity. The gate serializes these six chats, not external agents.

Reproduction: archive pinned baseline into `~/efs-t3/base`, archive
`72faec47d` into `~/efs-t3/final` using the brief's git-archive/SSH command;
use current committed reproduction helpers for the corrected real mutant.
Acquire the atomic intel2 lock with an identity record, inspect all-user
activity, set owned TMPDIR and SCREENDIR, and run `final.sh` under screen with
`EFS_GIT_ID=72faec47d`. Default execution covers build/fast/live, real mutant,
ASan, TSan, then pairs. `T3_RESUME=mutant` was used only after already-passing
build/fast/live gates on unchanged product/test bytes. No budget was bypassed.
Run `pairs_report.py` against the resulting artifact directory and review the
full monitor with PID ancestry; a relative Python child of the owned runner
is not an external workload. Rebuild/validate the canonical graph and run the
docs gate locally with the pinned graphify environment.

Raw host evidence: intel2 `/home/maik/efs-artifacts/t3-20261114/`, 354 files,
including failed attempts, baseline daemon logs, sanitizer text reports,
per-command exit files, source/binary identities and continuous timing samples.
`SHA256SUMS` SHA256:
`17337f0e793cd74877ea407bf44c457d294feb107abfc963eea7bb8c6b6e25cf`.
Critical identities:

- Baseline fault daemon SHA256 `704f98a832fc51b885adfed4794a2a31b6f7a98c78a1b2ff0189dd40c4b457d1`.
- Final fault daemon SHA256 `9536d4af02f88255c36bcf5e27d5d1c484a5b431db0972fc694d983c86cc3986`.
- Timing monitor SHA256 `afa19c9917f81f9b3f9c2a7b8aec4149972fdd277ad4cd8b83c9e6a924f7dad1`.
- `cleanup.json` SHA256 `aa0994b09a60d7a09af72301381a0f0739aeb35fb8484b5b5568f216203288fc`.

Cleanup: exact owned executable/cwd/argument identities and all mounts were
checked after every workload ended: no owned process or mount remained. Both
passed sanitizer build trees were deleted with `~/bin/edelete --force --delete`
(rc=0 each; absence verified), after preserving text logs. No signal or foreign
cleanup was needed. The gate's exact T3 owner was rechecked before removal;
final gate absence verified. Evidence directories were never cleanup targets.
Owned base/fix/final source/build trees, three mutant copies and failed baseline
runtime stores remain kept for the open K136 investigation and independent
review; their paths are recorded in the evidence, including
`preserved-failing-workdirs.txt`. They may be pruned after that review with the
same process/mount checks, without touching retained evidence. No raw artifact
is committed. Local setup/baseline/mutant/analysis files remain under `work/`
with a separate SHA256SUMS; the original authoritative brief is unchanged.

Limits: the whole unrelated `make test-long` suite and a live snapshot transport
run specifically containing these CREATE entries were NOTRUN. Snapshot/WAL
reasoning is backed by the real metadata unit's own-group-state copy and receipt
replay, not a new live snapshot-transport claim. No claim closes the remaining
K136 truncate/close-drain/rmdir/missing-parent reads, or exhaustively audits
LINK/RENAME/MKDIR. Canonical graph navigation passed with its reported partial
protocol-header parse and 2306 unresolved calls; those are coverage gaps, not
runtime proof. T4 integration is a shared `raft_host.c` file only: this branch
changes CREATE flags, `apply_create_cmd`, and `host_create_ex`; it does not
change T4's unlink/rmdir symbols or `namespace.c`. Review is still outstanding.


Local evidence manifest (82 files) SHA256:
`4dd7bd0f40f6466e867d369b415b532b31558b4efb60beff295242f6cc8c0e43`.
Authoritative six-task brief SHA256 (unchanged):
`755dc177e08d3fd3d30bb87dc471ffdf4727d217a051e14f1ba814db911ec8de`.
The dated evidence page is outside the canonical graph manifest; final prose
updates therefore do not invalidate the verified graph source hashes.
