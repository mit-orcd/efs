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
