# K133: where the bytes go while clients stay mounted, and what would bound them (Task GB, Nov 13)

**Current state (Nov 14): the fix is built and verified on branch `claude/task-he-k133` (section "Fix (Task HE)" below), not merged; the investigation sections 1 to 5 are the Nov 13 note on devel `eeadf00d3`. K133 stays OPEN (blocks alpha) until the coordinator merges.** On devel `eeadf00d3` and on pre-guard devel `6290ca516` the store growth is the abandoned-upload (orphan) class: 98.8 percent of the data bytes at 150 s and about 99.6 percent at 300 s are bodies of REJECTED tickets that wait for the session-revocation gate; replaced objects are collected promptly (17 to 37 files behind). After both clients unmount the store returns to the live size (150 s run: 157 MB to 1.2 MB in 210 s). The 20 to 6 ops/s fall is **not** the garbage: it appears unchanged with one writer per file (no contention, no orphans) and with the collector switched off; its cause is not found. The note recommended a per-stream PUT sequence floor on the storage member in place of the session gate (option i); that is what the fix builds.

## Purpose and verdict

Task GB's K133 investigation for the coordinator (steps 1 to 5): reproduce on devel, account for the bytes of one member, name the gate per class, explain the throughput fall, design options. Verdict: INVESTIGATION COMPLETE with two open items (the cause of the throughput fall; one orphan record that never collects).

## Tested source, environment, method

- Trees: devel `eeadf00d3` (`git archive`, build id `unknown`) and pre-guard devel `6290ca516`; the driver `scripts/evidence/task-gb/k133_growth.py` (committed here).
- Host nuc (Core i5-1135G7, 8 CPUs, 30 GB, xfs on `/dev/mapper/rl-home`, kernel 6.12), shared with a reviewer's sanitizer lane, Task GG and another agent's cluster; byte and file counts are meaningful, timings are not.
- Fixture: 3 members, 1 GiB quota each, TCP, 2 FUSE mounts, 4 writer threads (2 per mount) doing `pwrite` of 8 chunks (1 MiB, 128 KiB chunks, 2+1 coding: 64 KiB fragment per chunk per member) at offset 0 of one shared file plus `fsync`, in a loop. Every 30 s the driver prints `du`, bytes and file counts per store directory (`data`, `mdraft`, `meta`), and `efs-mgmt gc-status` (all members) and `efs-mgmt status` ("Abandoned uploads" line). After the writers stop, both mounts unmount and the same sample continues.
- Commands (tree root, `TMPDIR` on the host's data disk):
  - `K133_TAIL=300 python3 scripts/evidence/task-gb/k133_growth.py 300 8` (devel, 300 s) and `K133_TAIL=600 python3 ... 150 8` (devel, 150 s, 600 s tail);
  - pre-guard tree: `K133_TAIL=300 python3 ... 150 8`;
  - controls on devel: `K133_OWN=1 K133_TAIL=60 python3 ... 150 8` (each writer its own file) and `K133_GC_OFF=1 K133_OWN=1 K133_TAIL=0 python3 ... 150 8` (the collector off by the fault-build hook `EFS_FAULT_GC_DISABLE`).
- Raw output outside Git: nuc `~/efs-artifacts/taskGB-20261113-k133/` (`run300.log`, `run150.log`, `runp150.log`, `runown150.log`, `runown-nogc.log`, `smoke.log`, build logs; `SHA256SUMS` in the directory). Cleanup: `~/efs-taskGB` removed at the end.

## 1. Reproduction and return to the live size

| Run (n1, writers then both unmounted) | at writers done | after unmount | Drained? |
| --- | --- | --- | --- |
| devel, 300 s, 1,869 acked writes | 788 MB (data 11,388 files, 793 MB; mdraft 31.5 MB) | +30 s 719, +60 651, +90 581, +120 530, +150 481, +180 439, +210 414, +240 395, +270 373, +300 351 MB | no: 4,782 files left after 300 s |
| devel, 150 s, 323 acked writes (nuc busy) | 157 MB (2,194 files) | +30 s 128, +60 106, +90 82, +120 62, +150 45, +180 22, +210 13 MB (9 files) | yes in 210 s |
| pre-guard `6290ca516`, 150 s, 1,579 acked | 412 MB (5,918 files) | +30 s 342 ... +180 s 50, +211 s 1 MB (8 files) | yes in 211 s |

Growth while writing, devel 300 s (MB per member at 31, 61, 90, 121, 150, 184, 210, 241, 270, 300 s): 220, 334, 382, 445, 491, 557, 607, 670, 730, 788. The store returns to the live size once the sessions are gone. The orphan collector then ran at 34 records/s in the first 30 s of the 300 s run and at about 10 records/s at the end (1,024, 960, 1,024, 832, 768, 640, 352, 288, 352, 320 per 30 s); drained 6,560 of about 11,300 in 300 s. By extrapolation at the late rate the rest takes about 7 more minutes (not measured).

## 2. Accounting of one member's bytes (n1, at the end of the writers, mounted)

Counters used: `Abandoned uploads` collected (orphan path), `reclaim_accepted` (replaced-object path, the reclaim journal), `removed_fragments` (both paths delete local files: after the unmount `removed - accepted` equals the orphan deletes, 2,168 = 2,168 in the 150 s run), and the file counts.

150 s run, fully drained, so every class is measured (bytes at 69.6 KB per fragment file: 64 KiB fragment plus header):

| Class | Files | Bytes | Share of `du` (157 MB) | Evidence |
| --- | --- | --- | --- | --- |
| (a) live objects | 8 | 0.56 MB | 0.4 % | 8 chunks of the file |
| (b) REJECTED tickets' bodies in the orphan ledger | 2,168 | 150.9 MB | 96 % | collected after the unmount: `removed 3,760 - accepted 1,592 = 2,168`, ledger `collected=2,168` |
| (c) replaced objects waiting for the collector | 17 | 1.2 MB | 0.8 % | `reclaim_accepted` 1,575 at the end of the writers, 1,592 after; `journal_records` 0 after |
| (d) anything else in `data` | 1 | 0.07 MB | 0.04 % | the one orphan that never collects (below) |
| raft log and KV (`mdraft`) | 30 files | 10.7 MB | 6.8 % | does not shrink after the unmount (12.8 MB at the end) |
| `meta` | 3 | 0.015 MB | 0 | |
| packed segments | 0 | 0 | 0 | none: the objects are full chunks |

300 s run, same classes by elimination (not drained): 11,388 files; (a) 8; (c) 37 (`accepted` 8,059 to 8,096 after the unmount); (b) the rest, 11,343 files, 99.6 percent of the data bytes (790 of 793 MB); mdraft 31.5 MB (4 percent of `du`). Ledger counters: `Abandoned uploads pending=8,293` is the record count of the last completed scan cycle, a stale lower bound while the ledger grows (6,560 collected plus about 4,780 still waiting is about 11,340). `gc-status pending_estimate` (10,014 at the end of the writers, 0 thirty seconds after the unmount while only 37 records were accepted) is a watermark that overshoots, not the backlog (`raft_host.c:10677`: "derives only ever overshoot"): do not read it as the number of replaced objects waiting.

Pre-guard `6290ca516` shows the same shape at 150 s: 5,918 files, `accepted` 6,667 (replaced objects, prompt), 5,897 orphan files collected after the unmount: devel's own growth is not replaced objects, it is orphans too (the late copy that "published and was collected as a replaced object" is not what fills the store; the bodies that fill it are the ones a client abandons when a STALE round replays a chunk as a new PUT).

## 3. Per class: what collects it, the gate, the rate

| Class | Collector | Gate while a client is mounted (file:line) | Rate when open |
| --- | --- | --- | --- |
| (b) orphan bodies | `host_put_orphan_pass` (`raft_host.c:12020`), every maintenance pass of the GC loop (`GC_LOOP_MS` 1000, `raft_host.c:8999`), `PUT_ORPHAN_PER_PASS` 32 records per group (`raft_host.c:11949`) | 1. `put_orphan_revoked` (`raft_host.c:11978`): the session must be ACTIVE at an epoch above the ticket's, one ReadIndex on the session group per record; 2. `efs_put_orphan_collect` (`put_orphan.c:16`) `efs_session_local_revoked`; 3. `server_put_orphan_delete` (`server/put_orphan.c:33-47`): the member's durable storage session floor must be above the ticket's epoch, sealed by the revoke after every guarded PUT of the old epoch left (`put_fence.c` `storage_fence_seal`, PUT side `put_upload.c:143`). A live mount keeps the epoch, so none of the three opens | measured 34 records/s falling to about 10 per member; production while writing 38 records/s (300 s run), so even with the gate open the collector is at or below the production rate |
| (c) replaced objects | `host_gc_frag_pass` (`raft_host.c:10597`) through the reclaim journal (`server_reclaim_accept`, `reclaim.c:607`) | none that depends on a client: 1 s loop, 200 ms of fragment work per group (`GC_FRAG_BUDGET_US`, `raft_host.c:9000`), 256 records a scan (`GC_SCAN_MAX`, `raft_host.c:8995`) | keeps pace: backlog 17 to 37 files at 300 s |
| (d) raft log and KV | raft snapshot and compaction | not examined | 3.3 MB at the start to 31.5 MB at 300 s, about 0.09 MB/s; not freed by the unmount |

Why orphans appear on devel without the K122 guard: a STALE REPORT round replays a chunk as a new PUT; the previous body is never published, its ticket is settled REJECTED and retires into the orphan ledger (`put_ticket.c` `retire_head`, line 433). The guard adds more (a REJECTED ticket per refused late image, round 5 measured +27 percent growth on 8 chunks) but did not create the class.

## 4. The throughput fall

Throughput per 30 s interval (ops/s, all with the same driver, 8 chunks):

| Run | 30 s | 60 s | 90 s | 120 s | later |
| --- | --- | --- | --- | --- | --- |
| devel, 4 writers on one file, 300 s | 15.8 | 10.9 | 3.8 | 4.6 | 4.4, 4.8, 3.8, 4.5, 4.5 |
| pre-guard `6290ca516`, same | 19.3 | 14.7 | 6.2 | 6.3 | |
| devel, **one file per writer** (no contention, no orphans, store 6 to 21 MB) | 19.9 | 11.3 | 6.8 | 7.3 | |
| devel, one file per writer, **collector off** (store grows to 797 MB) | 20.4 | 12.4 | 7.7 | 6.9 | |

The fall (20 to 6 to 7 ops/s in 90 s) is the same in all four, including the run with no orphans and a flat 6 to 21 MB store and the run with the collector off. After 90 s the contended run is flat at about 4.5 ops/s while its store grows from 382 to 788 MB and its orphan records from about 2,600 to about 11,000: no cost that scales with the garbage. `efsd` CPU is small (150 s run: 5, 5 and 12 CPU seconds on the three members), so it is not CPU bound at the daemons. **So the garbage, the contention, the guard and the collector are all excluded as the cause; the cause is not found.** What does grow in every run is the raft log and KV (`mdraft`), and nuc was loaded by other agents throughout (no isolation), so neither a growing KV or log nor the host load is excluded.

## 5. Options to bound the space while clients stay mounted

Common fact: deleting an abandoned body is unsafe only if a PUT of that ticket's body can still land on the member afterwards (it would re-create the file with no record left to collect it). The REJECTED ticket itself can never publish. The metadata side already keeps a per-stream retirement floor: `retire_head` (`put_ticket.c:433-460`) retires tickets strictly in sequence order and writes the stream's `PUT_FLOOR` (the highest retired sequence); an orphan record exists only after its ticket retired, so every sequence at or below the record's is retired.

**(i) A per-stream sequence floor on the storage member in place of the session gate.** The delete request (`EFS_MSG_PUT_ORPHAN_DELETE`, already carrying the whole ticket) makes the member seal "(uuid, epoch): refuse PUTs with sequence at or below s" in the same durable certificate it keeps for the session floor (`put_fence.c`: file `EPF1` with an epoch; add one 8-byte sequence), then delete, then ack. The PUT path takes the guard it already takes (`put_upload.c:143`, `server_put_session_begin`) and refuses a ticket at or below the floor; the seal waits only for the in-flight PUTs of that stream. A late PUT of a REJECTED ticket is refused, a late PUT of a PUBLISHED one at or below the floor is refused harmlessly (it only could have filled a fragment the rebuild path also fills). Reuses: the certificate file and its mutex stripes, the guard, the delete RPC, `retire_head`'s ordering. New state: 8 bytes per (uuid, epoch) on every member, dropped when the session floor passes the epoch (the existing seal). Safe against an in-flight PUT because the seal and the PUT guard are the same lock. Removes gates 1 to 3 for orphan records (the ledger record is the proof that the ticket retired), including the per-record ReadIndex. Cost: one durable certificate write per batch of records (the floor only rises: one seal covers all records of a stream up to the highest in the batch).

**(ii) The client attests that its uploads are complete.** `efs_client_put_fragments_parallel` knows when every fragment send has returned (acknowledged or refused). The settle request carries "quiesced"; the orphan record stores the bit; the collector skips the session gate for quiesced records. Reuses: settle, the ledger value (one bit), the member delete. New state: one bit per ticket. Safe because a PUT whose reply the client holds is complete on that member; any ticket with an unanswered send stays unquiesced and waits for the session gate. It relies on the client's report (a buggy or crashed client falls back to the gate by not settling; a lying client can leak a file, not publish one), and it still needs the member-side checks 3 and 4 of `server_put_orphan_delete`.

**(iii) Replaced objects.** The accounting says nothing is owed: they are 0.3 to 0.8 percent of the data and the collector keeps pace. What is owed is honesty of the counters: `pending_estimate` overshoots and `Abandoned uploads pending` is a cycle snapshot; both mislead a reader who watches for growth.

**(iv) Stop-gap, not a fix:** admission control on the orphan backlog (count orphan bytes in the usage inventory and refuse or slow writes above a share of the quota). It converts ENOSPC into a slow write, reuses `data_usage_bytes` and the ledger count, needs the count to be current (today it is a cycle snapshot), and does not collect anything.

**Recommendation: (i).** It bounds the space at the collector's rate independent of any client, covers the partial-PUT and crashed-client cases that (ii) leaves to the session gate, removes the per-record ReadIndex that is the likely reason the measured rate falls, and its new state is one integer per live stream. Do (iii) alongside it (a counter fix, small). Take (ii) only if (i)'s certificate write turns out to cost too much. Precondition for any of them: the collector must run faster than the production rate (38 records/s measured while writing); (i) removes the ReadIndex per record, the part most likely to limit it, but this was not measured.

## Side findings (not investigated)

- One orphan record never collects: in the 150 s run `pending=1` stayed for 390 s with `failures` rising by one per second (410 at 600 s) and one fragment file left (9 files: 8 live plus 1). The pre-guard run did not leave one.
- The cause of the throughput fall (section 4).

## Not verified

The cause of the 20 to 6 ops/s fall; the late drain rate of the orphan collector (why 34 records/s becomes 10); a full drain of the 300 s run; whether the raft log and KV are collected at all while mounted; the sequence-floor design was not prototyped (so its cost and the PUT path's lock behaviour are reasoning from the code); timings on nuc under other agents' load; one run per configuration (no repeats).

## Fix (Task HE, Nov 14): collection while the clients stay mounted

Branch `claude/task-he-k133`, cut from devel `416254f86` (wave 96, K136 site S1 fixed, replica detector in). Not merged.

### What was carried over from the parked branch `claude/task-gb-k133` (head `c9f85db32`), and what was dropped

The five parked commits were merged whole (`git merge claude/task-gb-k133`); there was **no conflict in `src/`**, only in `Makefile` (kept both binaries),
`tests/budgets.tsv` (kept both rows) and `tests/test_put_ticket.c` (kept both test calls). Wave 96's changes to `raft_host.c` and `pub_stage.c` do not touch the orphan code.

| Part of the parked branch | Decision | Why |
| --- | --- | --- |
| Per-stream sequence floor on the storage member (`put_fence.c`: `server_put_stream_begin/seal/floor`, certificate `EPF2`, 68 bytes) replacing the session gate for REJECTED tickets' bodies | **kept** | the coordinator's decision of wave 92 (option i of this page); read in full against the code (below) |
| Member delete trusts the collector's orphan record (no `EFS_MD_REQ_PUT_ORPHAN_STATUS` read; request 87 removed) | **kept** | the parked 900 s run showed every failed delete was the member's own replica answering NOT_FOUND (a moving set); a record never becomes live again. Also removes one read of replicated state from a delete path (K136 class) |
| Apply of `PUT_ORPHAN_ACK` without `efs_session_local_revoked` | **kept** | the apply read a row of the session shard, which can sit in the other Raft group (K136 reads); the record behind the stream's `PUT_FLOOR` is the proof |
| Batched collection (one delete call per member, one ACK entry per pass, highest sequence first), full batch runs the next pass at once | **kept**, with one change | the batching was unfinished: the pass was still slow (below) |
| Live ledger counters (`Abandoned uploads pending`, `gc-status pending`) counted from the KV | **kept** | the old counters were a cycle snapshot and an overshooting watermark (side finding of Task GB) |
| `tests/test_k133_orphan_bodies.py` (idle bound only) | **replaced** | it passed with 4,000 files per member at the end of the writers, i.e. it did not state the invariant; now a peak bound while writing (below) |
| `tests/test_put_drain.py`, `tests/test_gc_backlog_idle.py` | **adapted** | they still drove the parked branch's old collector interface and pacing line; no assertion weakened |

Dropped: nothing of `src/`. The session-revocation path for dead and departing clients is untouched (`host_put_drain_pass`, `efs_session_revoke`).

### Why the parked batching did not keep up (found, then fixed)

On the merged tree, 60 s of four writers on one chunk (the gate workload) left about 3,300 fragment files per member at the end of the writers (about 60 records/s
collected against about 80/s produced) and the store kept growing. `EFS_GC_DBG` now logs the phases of a pass (`us`, `del_us`, `ack_us`, `calls`): a pass of 32 records
took 0.65 to 1.3 s and **99 percent of it was the three member delete calls** (`del_us`), the Raft ACK entry 1 percent. Cause: every fragment delete did two durable
deletes, each with its own directory sync, plus a directory cleanup sync (about 3 syncs per fragment, 96 per pass). The replaced-object path avoids this with
deferred syncs and one `syncfs` per filesystem (`server_gc_sync_roots`, W124). The orphan delete now does the same: `server_delete_fragment_if_sum_deferred`
and `server_gc_superseded_delete(..., durable = 0)` per item, then **one `server_gc_sync_roots` per request**, after all of its deletes; an item is answered OK only
if that sync succeeded (a failed sync turns every OK item into the error: nothing is acknowledged that is not durably gone). No bound, budget, batch size or
sleep was raised. Result: the same 60 s workload ends at 96 to 340 files per member (peak 720 to 840 during the run) with about 230 records/s collected.

That was not yet enough over 900 s. Measured on the tree with this change alone (`8ee6d43bb`; raw `measure/` below), the stores no longer filled the quota but
still **rose in every run** (peak 333 to 676 MB per member, about 0.6 MB/s at the end, 8,000 files and climbing): the collector kept about 230 records/s against a production
of about the same, and its rate fell over the run (456/s in the first 30 s, about 200/s later). `EFS_GC_DBG` on a 200 s run: of a 45 ms pass, three member calls took 43 ms, and
**11.6 ms of each call was its `syncfs`** (three in a row, on the shared disk of the test host and in the deployment on three disks the same sum). The calls of one round are
independent, so `efs_put_orphan_collect` now sends them together (`PUT_ORPHAN_ROUND` 8 calls, one thread each for all but the first; only the host's ops ask for it, `parallel = 1`;
the host's counters are atomic). The batch size and the pacing (including the metadata-waiting yield) are unchanged. Same 420 s workload, no remounts: store 146 to 272 MB and
rising before, 13 to 58 MB and flat after; acknowledged rewrites 32,579 before, 39,451 after.

### Safety argument (what makes a deletion safe)

Scope: the bodies of **REJECTED tickets** (the class that filled the stores: 96 to 99.6 percent). Superseded (published, then replaced) objects keep the reclaim
journal and its proof of readers unchanged: nothing in this change touches them.

1. **What proves an object is unreachable.** An orphan record exists only when `retire_head` (`src/meta/put_ticket.c`) retired a REJECTED ticket: in one atomic KV batch it
   deletes the ticket row, **writes `PUT_FLOOR = seq`** of the stream (client uuid, session epoch, lane shard) and writes the orphan record. After that, at every
   replica of that group, ADMIT, PUBLISH and SETTLE of any sequence `<= seq` of the stream answer STALE (`efs_put_ticket_get` compares against the floor), so the
   ticket can never be published: no metadata row will ever name the body, and no read proof can contain it. The record is committed in the replicated log, and it
   never reverts (it only disappears once every fragment is acknowledged).
2. **A PUT still in flight (the race the old session gate existed for).** The storage member holds one durable certificate per stream (`meta/put-stream/<uuid>.<epoch>.<shard>`,
   checksummed, written to a synced temporary file, renamed, parents synced). Every ticketed PUT takes the **uuid's stripe mutex** in `server_put_stream_begin`, reads
   the floor and holds the mutex across its store (`put_upload.c`); the seal that precedes every delete takes the same mutex. So either the PUT finished first (its body
   exists and the delete that follows removes it) or the seal came first and the PUT is refused STALE (`seq <= floor`) before it stores anything. There is no third order.
   The delete happens only after the seal returned OK (`put_orphan.c`; test: `delete without the stream seal` mutant). The collector seals the highest sequence of a
   stream first, so a floor covers the lower records of the same call.
3. **Why refusing a lower sequence of the stream is harmless.** `retire_head` retires strictly in sequence order, so when a record at `s` exists every existing ticket
   `<= s` of the stream is retired, and a not-yet-admitted lower sequence is refused at metadata by the same floor. A late PUT of a *published* ticket `<= s` (a third
   member's copy arriving after quorum) is refused: the client's settle happens only after its sends returned or gave up (`put_ticket_owner.c`), and the fragment is
   refilled by the rebuild path, which does not go through `server_put_stream_begin` (the only caller is `put_upload.c`). The live gate shows no caller ever sees the refusal
   (every `pwrite`, `fsync` and `close` of about 20,000 rewrites per run returned 0).
4. **Leader change.** The collector runs on the group's leader but its only inputs are the replicated records and their acknowledged masks; the ledger's mask is the only
   progress state. A deposed leader's delete request is as true as a fresh one (a record never becomes live again), the seal is monotonic, the delete idempotent (an absent
   fragment is OK), and the ACK entry idempotent per item. A new leader rescans and resumes.
5. **Member restart or a member that was down.** The certificate is durable before the seal answers; after a restart the first seal or PUT re-reads the file (the in-memory
   `sealed` cache only skips a re-sync). A member that is down answers IO: its fragments stay in the record's mask, the record is not retired (the other members' fragments
   are acknowledged and not deleted twice), and the collector retries. A member that restarts cannot accept the old PUT afterwards: the floor is on disk.
6. **Dead and departing clients.** Unchanged: their tickets still drain through the session-revocation path (`host_put_drain_pass`), which produces records the same way.
7. **Delete named by checksum.** The member deletes only the fragment whose stored checksum equals the ticket's (`EFS_ERR_EXIST`: another body under this name is kept and
   reported PROTO); unchanged.
8. **Durability before acknowledgement.** The batch's unlinks are made durable by `syncfs` before any item is answered OK; the leader acknowledges only OK items.

Known limit (shortcut, as in the parked code): stream certificates are never removed (68 bytes per stream that ever had a collected orphan; one stream per client
session per lane); a sweep when the session floor passes the epoch is the upgrade. Not done here.

### Tests and mutants

| Check | Test | Mutant that it kills (`scripts/evidence/task-he/k133_mutants.py`, 15 mutants, all killed: 14 by the unit tests, the live one by the gate with `live`) |
| --- | --- | --- |
| a PUT of a sequence at or below the stream's floor is refused (also after a restart), a higher one accepted, the floor only rises, a failed sync never answers OK, a corrupt certificate refuses | `tests/test_put_seq_floor.c` | `stream floor not enforced on PUT`, `seal writes no certificate` |
| the member seals before it deletes; one `syncfs` per request after all its deletes; a failed sync turns OK items into the error | `tests/test_put_orphan_server.c` (new: the sync mock, `syncs == 1` after the delete, `sync_rc = IO`, `syncs == 4` after a two-item request) | `delete without the stream seal`, `batch syncfs failure ignored`, `batch never synced`, `stream floor not enforced on PUT` |
| every call of a round runs (inline or on a thread) and a failed member call counts nothing as deleted | `tests/test_put_orphan.c` (parallel ops, mock under a mutex; member down, lost ACKs, foreign body) | `a round runs no call inline`, `a failed member call counts as deleted` |
| **the gate**: with the mounts open the per-member fragment file count, sampled each second during 60 s of four writers on one chunk, stays under `PEAK_BOUND` 2,000; it drains to at most 12 with the ledger at 0; every `pwrite`, `fsync` and `close` returns 0; the chunk reads back as a written pattern; `assert_replicas_identical(c)` | `tests/test_k133_orphan_bodies.py` | `collector pass takes no work` (the live run fails) |
| the K136 detector ends every live test of this change | `assert_replicas_identical(c)` in the gate and in `scripts/evidence/task-he/k133_run.py` | not mutated here: the detector's own mutants are `tests/test_k136_replica_digest.py`'s |

The gate **fails on devel** `416254f86` (`AssertionError: stores grow while the mounts stay open: peak [12005, 12005, 12005] > 1000` after 20,444 rewrites, with `PEAK_BOUND` 1,000; the committed
bound is 2,000, 6 times below devel's value) and passes on the fix (peaks 720 to 840 in three runs on the tree before the parallel change). Adapted, not weakened: `tests/test_put_drain.py` and `tests/test_gc_backlog_idle.py`
(interface and pacing line of the new collector). The budget row of the gate (`tests/budgets.tsv`, 120 s) is unchanged.

### Measurement (amd, 3 loopback members, TCP, 8G quota each, buffered I/O, 3 + 3 alternating pairs)

Host: amd (AMD, 32 CPUs, Python 3.14), **not quiet**: Task HD's K136 runs shared it (load average 9 to 12 at most run starts, 1 to 3 at a few). Every run is followed by the next on the same host,
devel and fix alternating, so the pairs saw the same neighbour; the load average at each start and end is in `measure2/status`. Not a quiet-host number.
Driver: `scripts/evidence/task-he/k133_run.py` (four writers on two mounts rewrite the 8 chunks of one file, 900 s; with remounts: every 60 s all writers pause, both mounts are
unmounted and mounted again; at the end one acknowledged write of a final image, then the live mounts and fresh cold mounts on all three members must read exactly it, then
`assert_replicas_identical`); sequence: `scripts/evidence/task-he/k133_measure.sh`. Trees: devel `416254f86`; fix `8defccc7b` (build id `unknown`, `make -j12; make tests/faults/efsd`, src of `1ad762601`).
Raw logs (outside Git): amd `~/efs-artifacts/taskHE-20261114/measure2/` (final tree) and `measure/` (before the parallel change), `SHA256SUMS` in each, host status lines in `status`.

Final tree, store bytes of n1 (n2 and n3 within 1 percent), acknowledged rewrites, 900 s:

| # | tree | mode | acked rewrites | store peak | at 450 s | at 900 s | errors | reads = last write | replicas identical |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | devel | remount | 50,954 | 9,127 MB | 8,668 MB | 9,124 MB | 0 | yes | yes |
| 2 | fix | remount | 72,625 | 104 MB | 21 MB | 17 MB | 0 | yes | yes |
| 3 | fix | remount | 67,771 | 85 MB | 24 MB | 11 MB | 0 | yes | yes |
| 4 | devel | remount | 47,376 | 9,127 MB | 6,718 MB | 9,126 MB | 0 | yes | yes |
| 5 | devel | remount | 49,352 | 9,127 MB | 7,891 MB | 9,126 MB | 0 | yes | yes |
| 6 | fix | remount | 72,985 | 106 MB | 21 MB | 27 MB | 0 | yes | yes |
| 7 | fix | no remount | 68,399 | 69 MB | 13 MB | 25 MB | 0 | yes | yes |
| 8 | devel | no remount | 40,105 (stuck from 601 s) | 9,127 MB (cap, from 560 s) | 7,542 MB | 9,127 MB | writers wedged, final `close` ENOSPC (the symptom) | not reached | not reached |
| 9 | fix | no remount | 74,810 | 98 MB | 41 MB | 13 MB | 0 | yes | yes |

- **Bounded:** the 5 fix runs (2, 3, 6, 7, 9; 3 with remounts, 2 without) stay under 106 MB per member at every 30 s sample (devel: the 9.1 GB the quota allows, in 450 to 750 s with remounts, 560 s without), flat
  from the first minutes, 2 to 27 MB at 900 s; **5 of 5 identical replicas, 5 of 5 reads equal to the last acknowledged write**. Devel without remounts reaches the cap, its writers stop acknowledging and the run
  ends with ENOSPC; devel with remounts sits at the cap.
- **Throughput:** the three alternating pairs: devel 50,954, 47,376, 49,352 against fix 72,625, 67,771, 72,985 (**+43, +43, +48 percent**); the fix is never lower. The fix without remounts: 68,399 and 74,810.
- Before the parallel change (`measure/`, tree `8ee6d43bb`, 6 fix and devel runs on the same host): fix 58,733, 56,481, 61,408 against devel 39,865, 45,864, 47,395; fix no-remount 57,015 and 70,707 with peak stores 333 to 676 MB **rising until the end** (not bounded: see above); the devel no-remount run failed with ENOSPC as in run 8. Replicas
  were identical and reads equal in all 5 fix runs there too.

### Verification (exit codes, tree `8defccc7b` or its `src` identical `1ad762601`)

| Step | Host | Result |
| --- | --- | --- |
| `make -j12` and `make -j12 test` | amd | rc 0 |
| `python3 tests/test_make_test_recipe.py` | amd | rc 0 (709 commands, budgets PASS) |
| `tests/test_k136_replica_digest.py`, 3 rounds of 4 at once | intel2 | 12 of 12 rc 0 |
| `tests/test_k43_coordinator_kill.py`, `test_k122_late_report.py`, `test_k38_protection_now.py`, `test_k38_shared_chunk_pressure.py` (detector wired in) | amd | rc 0, 0, 0, 0 |
| `python3 scripts/tests_for.py <c> --run` for `server/put_orphan`, `server/put_fence`, `server/put_upload`, `meta/put_ticket`, `server/store`, `server/handler`, `server/raft_host` | amd | rc 0 for all; round 2: `meta/put_orphan` now runs the two put-orphan unit tests and the gate (rc 0) |
| `tests/sanitizer_check.sh asan` | intel2 | PASS, 79 run, 0 failed |
| `tests/sanitizer_check.sh tsan` | intel2 | PASS, 64 run, 0 failed (round 1; `test_put_orphan` was not in the list: run by hand, 3 runs, 0 reports) |
| `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py`, `make docs-check` | Mac | see the commit |

Reproduction: build both trees (`make -j8; make tests/faults/efsd`) on a host with FUSE, `TMPDIR` under `$HOME`, then
`scripts/evidence/task-he/k133_measure.sh <devel tree> <fix tree> <outdir> 900` (about 2.5 h, one run at a time); one run alone: `python3 scripts/evidence/task-he/k133_run.py 900 60` (remount every 60 s) or `... 900 0`;
mutants on a scratch copy: `python3 scripts/evidence/task-he/k133_mutants.py live`; gate: `python3 tests/test_k133_orphan_bodies.py`. Cleanup: `~/bin/edelete --force --delete` the work trees; a failed run keeps its directory (devel at the cap is 27 GB).

### Limits and not verified

- Not a quiet host (above); no second host's numbers for the 900 s runs; one workload (four writers, one file, 8 chunks, 128 KiB chunks, 2+1 coding). Orphan bodies of **dead** clients still wait for the session revocation (unchanged by design).
- The parallel round uses one thread per member call, created per pass; the cost on three hosts (network round trips overlap, so it should be better than on the loopback host) was not measured. The metadata-waiting yield still halves the collector's duty under foreground load.
- Stream certificates are never removed (limit above). The throughput fall from 20 to 6 ops/s (page above, section 4) was not re-examined: the fix runs show 70 to 80 acknowledged rewrites/s sustained over 900 s, so it is not visible in this workload.
- The 60 s gate test's budget (120 s) was not re-measured on the gate hosts (amd: 75 to 85 s).
- Wire change without compatibility (project rule): `EFS_MD_CMD_PUT_ORPHAN_ACK` carries a batch, `EFS_MSG_PUT_ORPHAN_DELETE` carries up to 32 items, `EFS_MD_REQ_PUT_ORPHAN_STATUS` (87) is gone, a new certificate file `meta/put-stream/` on members; a mixed-version cluster is not supported.
- The independent review (Nov 14, `ec07ceac4`) found no delete-safety hole and reproduced the headline (fix 71,244 acknowledged and 95 MB peak against devel 47,919 and the 9.1 GB cap); its blocking items (TSan list, a poll in the K54 test, six surviving mutants) are fixed in round 2 below.

### Round 2 verification (head `5f746873d`, tree built from it; raw logs amd and intel2 `~/efs-artifacts/taskHE-20261114/round2/`)

| Step | Host | Result |
| --- | --- | --- |
| `make -j12 test`; `tests/test_make_test_recipe.py` (710 commands, budgets PASS) | amd | rc 0; rc 0 |
| `test_put_seq_floor`, `test_put_upload_server`, `test_put_orphan_server`, `test_put_orphan`, `test_put_orphan_spin.py` | amd | rc 0 each |
| `k133_mutants.py live`: 15 mutants incl. the six survivors, the ACK-spin one and the live one | amd | 15 of 15 KILLED, rc 0 |
| `tests/test_k54_member_down_fence.py` x3 (poll removed, tag-87 probe) | amd | rc 0, 0, 0 |
| `tests/test_k133_orphan_bodies.py` x3 | amd | rc 0, 0, 0 (ends 541 / 99 / 124 files, idle 1) |
| `scripts/tests_for.py meta/put_orphan --run` | amd | rc 0 (runs the gate) |
| `tests/sanitizer_check.sh tsan` (now with `put_orphan`, `put_seq_floor`) | intel2 | PASS, 66 run, 0 failed |
| `tests/sanitizer_check.sh asan` (now with `put_seq_floor`) | intel2 | PASS, 80 run, 0 failed |
| graph rebuild, `test_code_graph.py`, `make docs-check` | Mac | see the commit |

One of the three gate runs shared amd with a K54 run; all three passed. Not re-run in round 2: K43, K122, K38, K136 digest x3 (round 1 results stand; the round only changed tests, the pass-rerun guard and removed dead code).

### Known limits found by the review (numbers; no code changed for these)

- **N1, who may ask a member to delete.** `server_put_orphan_delete` (`src/server/put_orphan.c`) deletes the fragment of any well-formed ticket whose object name derives from the ticket and
  whose node is this member, from any connection, without proving that an orphan record exists (the collector's record is the authority, K133 removed the per-request re-read). Same trust as
  the superseded-fragment delete path (`server_gc_superseded_delete`): the member network is trusted. A member cannot tell a forged ticket from a collected one. Open as a row at merge.
- **N3, stream certificates.** One 68-byte file per (client uuid, session epoch, lane shard) that ever had a collected orphan: 16 per member after two mounts wrote 8 chunks, i.e. grows with
  remounts times lane shards, never swept; temporary files of a crashed seal (`*.tmp` beside the certificate) are never swept either. Open as a row at merge.
- **N7, spread.** A 64-file round-robin workload (the reviewer's `manyfiles-fix-64`) peaked at **2,537** fragment files per member, above the gate's 2,000 bound (the gate's workload is four writers on one
  chunk). The bound is the gate's, not an invariant: the store is still bounded by what one collector pass keeps up with, and it drained.
- **N8, a truly full filesystem** cannot write the certificate (a synced temp file plus rename needs a few KB), so the seal answers IO and nothing is deleted there: the member that is full stays full until
  space is freed by other means (the superseded path and a dead client's drain still delete without a certificate only in the sense that the old session gate applies).
- **Status cost (N5).** `server_raft_host_ledger_count` counts the orphan and superseded ledgers on the replica's KV on each call. Its only callers are the `gc-status` and `status` requests
  (`src/server/handler.c`, `src/server/store.c`): operator RPCs, two prefix scans per call, no periodic caller (no loop, no heartbeat). Not on a hot path; no change. The scan is O(ledger records),
  which the fix keeps small; on devel the ledger holds all orphans (tens of thousands in the 9 GB runs) and was never counted that way.

### Round 2 (review fixes, Nov 14)

- B1: `put_orphan` (`tests/test_put_orphan`: 12 threads per run) and `put_seq_floor` (`tests/test_put_seq_floor`, one thread) are in the TSan list of `tests/sanitizer_check.sh`; `put_seq_floor` also in the ASan list.
- B2: the 15 s `time.sleep` poll is gone from `tests/test_k54_member_down_fence.py` (the certificate is asserted directly right after the late PUT's STALE reply); a probe puts the removed request back as a refusal:
  the member answers tag 87 on `EFS_MSG_RAFT_MKFS` with PROTO.
- B3: the reviewer's test lines (36, `proposed-tests.diff`, read first) are in `tests/test_put_upload_server.c`, `tests/test_put_orphan_server.c`, `tests/test_put_seq_floor.c`; the six surviving mutants are in
  `k133_mutants.py` (15 mutants now) and all killed: PUT takes only the session guard, PUT asks the wrong shard, PUT drops the guard before the store (`test_put_upload_server`); a failed seal still deletes
  (`test_put_orphan_server`); an equal-or-lower seal answers OK without a durable certificate, the floor may be lowered (`test_put_seq_floor`, whose new check runs the seal in a **fresh process**; the old
  "cold process" shared the process-static seal cache).
- N2: `host_put_orphan_full` (`src/server/raft_host.c`) reruns a pass at once only after a full batch whose collect result was OK **and** that retired records. Before, a refused ACK (the deletes
  stand and count) or re-deletes of absent fragments made every pass "full" and spun with one `syncfs` per member each time. Test: `tests/test_put_orphan_spin.py` (fails without the guard: mutant
  `a refused ACK reruns the pass at once`).
- N4: `meta/put_orphan` is on the budget rows of `test_put_orphan` and `test_put_orphan_server` (`tests/budgets.tsv`), so `scripts/tests_for.py --run meta/put_orphan` runs them.
- N6: the stale "no product code changed" line, the `efs-mgmt` "revocation-gated" comment (and two comments of the same words) and the caller-less `server_raft_host_storage_session_learn` are gone.
- Polls in the gate and driver (kept, as the coordinator allowed, if each is a poll with a deadline): the gate's 1 s sampling loop ends with its writers (a 60 s run); its drain wait is 120 polls of 1 s then fails; the driver's 1 s sampling loop ends at the run's `stop` time. One has **no deadline of its own**: the driver's remount rotation waits in a 0.05 s poll for writes in flight to finish (`k133_run.py`), bounded only by each pwrite/fsync returning; it is measurement tooling, not a gate.
