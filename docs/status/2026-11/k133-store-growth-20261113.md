# K133: where the bytes go while clients stay mounted, and what would bound them (Task GB, Nov 13)

**Current state (Nov 13): investigation and design note only; no product code changed; K133 stays OPEN (blocks alpha).** On devel `eeadf00d3` and on pre-guard devel `6290ca516` the store growth is the abandoned-upload (orphan) class: 98.8 percent of the data bytes at 150 s and about 99.6 percent at 300 s are bodies of REJECTED tickets that wait for the session-revocation gate; replaced objects are collected promptly (17 to 37 files behind). After both clients unmount the store returns to the live size (150 s run: 157 MB to 1.2 MB in 210 s). The 20 to 6 ops/s fall is **not** the garbage: it appears unchanged with one writer per file (no contention, no orphans) and with the collector switched off; its cause is not found. Recommendation: a per-stream PUT sequence floor on the storage member in place of the session gate (option i). Nothing is built; the coordinator decides.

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
