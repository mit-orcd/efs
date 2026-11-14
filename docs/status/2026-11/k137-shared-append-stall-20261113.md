**Current state (Nov 13, UTC): cause found and confirmed by experiment; fix built on `claude/task-gh-k137` (round 2, sections e and f), not merged, not pushed.** Two healthy mounts that append to shared files stall because a mount's append that waits behind the other mount's OPEN reservation row keeps its operation identity for the whole wait (up to 25.7 s), and the identity window of a mount is 16 positions wide: while the oldest identity is held, the mount can issue 15 more and then every append, create, unlink, rename, setattr, link and open-acquire of that mount waits. The writers that own the rows the other mount waits for are among those waiters, so each mount's waiting appends hold up the other's. A copy of devel that releases the identity during the wait passes 13 of 13 runs (23 to 180 records per thread against 2 to 3). Not a regression: 7 trees from Nov 1 to devel fail 5 of 5.

# K137: two mounts appending to shared files stall (diagnosis)

Row: [K137](../k/K137.md). Evidence summary; raw output stays outside Git (location below). Verdict: **FAIL reproduced, cause confirmed on devel; fix on branch `claude/task-gh-k137` (sections e and f), not merged**. Sections a to d are the diagnosis (no product code was changed for them).

## Setup

- **Source:** devel `8b619076a` (= `13d2c6714` plus the K136 and K137 pages; no source change between) plus the driver [`scripts/evidence/task-gh/k137_shared.py`](../../../scripts/evidence/task-gh/k137_shared.py), added to each tree. Built with `make -j efs-fuse efs-mgmt tests/faults/efsd` (no git metadata: build id `unknown`).
- **Hosts:** amd (32 cores, 119 GB), intel2 (8 cores, 15 GB), both shared with other sessions (load at the start of each run 2.3 to 25, listed in the raw `results.tsv`; my own concurrent runs are part of it); nuc for the first five runs of the K129 report (quiet, load 0.7 to 1.7).
- **Cluster and mounts:** three loopback `efsd` members (fault build), TCP, one export; mount 0 on member 2, mount 1 on member 3 (`k33_daemons.Mount`), buffered I/O (default FUSE), no fault, nothing killed or stopped.
- **Workload (driver):** M mounts, T threads per mount, F shared files opened `O_WRONLY|O_CREAT|O_APPEND`; thread i of a mount appends 4 KiB records to file `i % F`, one `write()` per record, 50 ms between records, for 22 s. FAIL = any write returned an error; each failing call returned `EIO` after 25.5 to 28 s.
- **Reproduce:** `git archive <commit> | tar -x -C DIR`, copy the driver into `DIR/scripts/evidence/task-gh/`, `cd DIR && make -j efs-fuse efs-mgmt tests/faults/efsd`, then `TMPDIR=<scratch> python3 scripts/evidence/task-gh/k137_shared.py --mounts 2 --threads 12 --files 12` (about 40 s per run; `--dump-at S --out DIR` takes gdb stacks of every thread of every mount at S seconds; `K137_KEEP=DIR` keeps the mount and member logs; `EFS_OPID_STATS=1` makes the mounts log the identity window once a second). Needs `/dev/fuse`, `fusermount3`, gdb for the dump. Clean up: the driver removes its scratch tree and unmounts.

## a. Shapes (devel `8b619076a`, 5 runs each, failing runs of 5)

| mounts | threads per mount | shared files | amd | intel2 |
| --- | --- | --- | --- | --- |
| 2 | 1 | 1 | 0 | |
| 2 | 2 | 1 | 0 | |
| 2 | 12 | 1 | 0 | |
| 2 | 2 | 2 | 1 | 0 |
| 2 | 4 | 4 | 5 | 5 |
| 2 | 12 | 12 | 5 (and 1 of 1 earlier) | 5 |
| 3 | 4 | 4 | 5 | |

Smallest shape that fails: 2 mounts, 2 threads, 2 files (1 run of 10, one failing thread pair); reliable from 4 threads on 4 files. Shared files alone are not enough: any number of threads on one file passes (one mount owns the file, the other's appends wait and the owner has no waiter of its own). It takes at least two files with an owner on each mount. A larger or faster host does not remove it: amd (32 cores) and intel2 (8 cores) both fail 5 of 5 at 2x12x12 and 2x4x4; the 2x2x2 case failed once on amd, never on intel2 (rate too low to tell host from chance); the first five runs on quiet nuc (K129 report) failed 5 of 5. Load of the host did not decide it.

## b. Wait-for graph

Snapshot of a failing devel run at 12 s (gdb stacks of both mounts, amd, `logs/dump1`): of the 12 writer threads per mount, mount A has 2 appends in the reserve loop (files 7 and 8) and 10 in the identity wait (files 1 to 6, 9 to 12); mount B has 1 in the reserve loop (file 1) and 10 in the identity wait (files 2 to 10 and 12). Nobody else is doing anything. The cycle:

```text
A.append(f7)  waits in the reserve loop (append.c:399 RPC, :411 backoff; 400 attempts or 25.7 s)
   |  every attempt answered BUSY: the leader finds a foreign OPEN row (raft_host.c:19696 efs_meta_capture_append
   |  -> append_foreign_open, meta_apply/append.c:233, called at :546 and :737)
   v
B's OPEN reservation row on f7, owner = B.append(f7)'s earlier write (unpublished)
   |  that row can only be closed by B's publication: the write path publishes at the entry of the next write
   |  (write.c:200, :377 -> append_publish_burst, append.c:478), which this writer already passed; the idle pass
   |  skips a row with a write in flight (open.c:817 append_row_idle; the in-flight count is held from write.c:174/349
   |  to the write's return, also while it waits)
   v
B.append(f7)  is itself blocked at append_identity_begin (append.c:316, called :386) -> efs_client_append_begin
   (inode_rpc.c:510) -> opid_begin (inode_rpc.c:401, wait loop on opid_cv): no identity may be issued because
   opid_next - low >= EFS_OPID_REPLY_CACHE (16)  (opid_take_locked, inode_rpc.c:369; include/efs/opid.h:20)
   |  `low` is the oldest identity still held on mount B
   v
B.append(f1)  the loser on mount B: it took its identity at append.c:386 and keeps it until append.c:423, i.e. through
   the whole wait; its attempts are BUSY because of A's OPEN row on f1
   v
A's OPEN row on f1, owner = A.append(f1)  blocked at append_identity_begin on mount A
   |  by the same window rule, `low` = A.append(f7) (and f8)
   v
back to A.append(f7)
```

Every edge is in the snapshot: B's identity wait contains f7, A's contains f1. Which row blocks which request on the leader, from a traced run (temporary print in a host copy of `append_foreign_open`, first occurrence per file, session uuids `f94e` = A, `05d1` = B): B refused by A's rows on files 1 to 6 within 0.1 s of the start, on files 7 to 12 within 1.2 s; A refused by B's rows on files 8 to 12 at 1.2 s; the same again at 12 s. The windows, with `EFS_OPID_STATS=1` (both mounts): `taken` stops at 43 (A) and 274 (B) after about 4 s, `refused_window` grows by about 120 per second, and the age of the oldest identity grows 11 ms, 2.9 s, 7.9 s, 17.9 s: the one identity the mount cannot get rid of is the waiting append's. The wait that runs out in the end is the reserve loop (400 of 400 attempts BUSY, `rc=-13`, 25.7 s; temporary print in a host copy, K129 page). Also visible in the dump: an `open()` of a file in the same wait (`efs_client_opid_wait` from `efs_open_acquire_fileid_mode`, mount A): the identity window is shared with every namespace operation of the mount (`opid_begin` is called from create, unlink, rename, setattr, link, open-acquire and append reserve, `inode_rpc.c` 1462, 1557, 2247, 2941, 2990, 3047, 3305, 520), so one waiting append also holds up creates and renames on that mount. A REPORT does not take an identity, so publication itself is not behind the window.

Why a loser is not served when the owner publishes: this was not traced further. An owner that keeps writing publishes every second (burst bound) and opens a 100 ms window (`append_handoff_ms`), and that is how alternation works when nothing is pinned (20 to 25 records per thread in 22 s in the intel2 run of the K129 review); with a pinned window the owner's writes are the ones that stop.

### Causal experiments (copies of devel on amd; diffs in the raw directory; base shape 2x12x12)

| Copy | Change | Runs failing | Records in 22 s (run 1) |
| --- | --- | --- | --- |
| devel | none | 5 of 5 | 18 (2 to 3 per thread) |
| expB | the reserve loop ends its identity after a BUSY reply and takes a new one after the backoff (`append.c`, +4 lines; not safe, see option 1) | 0 of 5; shape 2x4x4 0 of 5; 3x4x4 0 of 3 | 2,483 (23 to 180 per thread) |
| expA | idle publication also takes rows with a write in flight (`open.c:817`) | 5 of 5 (failures after 48 s, calls of 26 s) | 721 (17 to 43 per thread) |

The window pin is the cause: releasing it removes the failure in every shape tried and gives 140 times the progress. The in-flight rule of the idle publication is not: lifting it improves progress and does not stop the stall (the pinned window still holds up the next owner each round).

## c. Is it a regression? No

The same driver, base shape, 5 runs each on amd (every tree fails 5 of 5):

| Tree | Commit | What it contains | Failing runs |
| --- | --- | --- | --- |
| wave 51 | `f00531f4d` (Nov 1) | the oldest tree the harness runs on | 5 of 5 |
| wave 89 | `8e639ae86` | before the idle publication and the session-row guard (K129 wave 90) | 5 of 5 |
| wave 90 | `db1ec1262` | K129 idle publication merged | 5 of 5 |
| wave 91 | `2148e8bd8` | | 5 of 5 |
| before K132 | `53f379344` | parent of the K132 merge | 5 of 5 |
| K132 | `48b1006b3` | session-row guard under the ATOMIC entry | 5 of 5 |
| devel | `8b619076a` | | 5 of 5 (and 11 more runs in the shape table) |

The first failing tree is the oldest one tested (Nov 1). The identity that lives across the BUSY retry loop was introduced on Oct 8 (`9ddcf7a2a`, "persist append reservations with bounded acknowledgement replay"); trees before Oct 24 have no `k33_daemons` harness and the Oct 24 tree does not build with the fault target, so nothing older was run. So wave 90's idle publication and K132 neither cause nor change it; nothing in the tested range is to blame.

## d. Options (no fix is made here)

1. **Do not hold the identity while waiting for a foreign row (recommended).** After the leader answers that the reserve is refused only because another session's row is OPEN, end the identity (`efs_client_append_end`), back off without a slot, take a new identity and ask again. The experiment (expB) does this for every BUSY and passes; that is not safe as it stands: `host_append_transaction` also returns BUSY after durable cleanup pages or an exact-image conflict (`raft_host.c` 19660 to 19715, comments "BUSY retains the caller's identity"), where a new identity could allocate a second reservation. So the leader must say which BUSY it is: a distinct status for the foreign-OPEN refusal (it comes from `efs_meta_capture_append` before any mutation) that the client treats as "nothing happened, free the slot". Cost: one new reply status and its wire/decode path (`rc_to_inode_status`, `rpc_status_to_efs`), about 20 lines in `append_reserve_offset`, the abandon rule (no abandon after a freed slot), an update of the budget test `test_append_reserve_budget.py` and a new live gate that runs this driver (2x4x4, 2x12x12), mutants for the status and for the slot release. Risk: the exactly-once argument for the new status has to be written down and reviewed.
2. **Probe without an identity.** The waiter polls with a read-only "is the file free for me" request (no identity, no receipt) and takes an identity only for the one reserve that follows. Same effect as option 1 without the question which BUSY is which; cost: a new request type or a probe flag on the reserve message and its handler, one extra round trip per contended append, and a race (free at the probe, taken at the reserve) that just loops. Larger than option 1.
3. **A second identity window for waiting appends, or a bigger window.** Raising `EFS_OPID_REPLY_CACHE` raises a bound and the server's receipt cache with it (the window is sized to the smallest receipt cache, `inode_rpc.c` comment before `opid_begin`), and only moves the point where the window fills; a separate window for waiters needs its own server-side receipt space. Not recommended.
4. **Make the owner publish when it is blocked.** Lifting the in-flight rule (expB's sibling expA) does not cure it, because the window pin keeps starting new waits. Alone it is not a fix.

Recommendation: option 1, with the distinct status, then the gate with this driver. Neither K129 design 2 nor the fence changes this; K129's waiter path is the same loop and should be decided after this one (coordinator).

## e. Fix: exactly-once argument, written before the code (round 2, probe design)

Round 1 (head `970e78a45`) fenced the identity with an abandon on every foreign-OPEN refusal and waited by polling real reserves. The review measured the cost: a waiting poll was a durable transaction (400 abandons per failed write against 1 on devel; 48 waiters wrote 19,200 abandons and 115,725 Raft entries in 55 s, 19.5 MB of store growth per member). Round 2 keeps the distinct status (`EFS_ERR_FOREIGN_OPEN`, wire `EFS_INODE_RPC_FOREIGN_OPEN` = 17, fresh clusters only) and changes how the client waits.

**Design.** (1) A reserve refused with FOREIGN_OPEN is fenced once with the existing abandon (one Raft transaction), then its slot is freed. (2) The wait polls with a **probe**: the append request with `len | EFS_APPEND_PROBE` (bit 62, next to the abandon bit 63). The leader runs the reserve's authority and session admission and then `efs_meta_capture_append` only, and answers OK ("not foreign-OPEN now") or the capture's status. It reads the identity's receipt twice (capture's replay check and its receipt-image load; read-only), creates and retires none, and proposes nothing: a probe writes nothing to the Raft log. Since round 3 it also runs outside the per-inode handler lock. (3) A probe takes a fresh identity q' for the length of one RPC (`append_identity_begin`, then end on FOREIGN_OPEN), so the waiter holds no slot while it backs off. (4) Only FOREIGN_OPEN is waited out. Any other answer (OK, or an error of the reads) sends the real reserve under that same q' (slot held for the reserve); its answer is the one acted on (capture answers BUSY while durable cleanup is due, and only a real reserve performs the cleanup). A first version of this round waited out every probe BUSY (capture answers BUSY while cleanup is due) and starved a loser for the whole run (live gate: 8 of 12 threads EIO); the unit test and a mutant pin the rule. A real reserve refused again (the other mount reopened in between) is fenced once more and the wait restarts. Abandons are therefore one per real reserve refused with FOREIGN_OPEN, never one per poll. The bound in the code is one per loop iteration, so up to 400 per write (the loop count); it is reached only if every iteration's probe answers something other than FOREIGN_OPEN and the real reserve is then refused (see the round 3 argument below; round 2 reached it through the handler lock). "At most one per write" is not a bound this design gives. The existing backoff (2 to 64 ms) and the call's deadline are the only bounds; the loop count (400) is shared by probes and reserves, so the time to EIO does not exceed devel's, and a write that expires while waiting sends no final abandon (its identity was fenced already).

**Why it is exactly-once.**

1. **Nothing was allocated under a refused identity.** Capture refuses before any image, receipt or reservation is built (`meta_apply/append.c`, the `append_foreign_open` check in capture); `host_append_transaction` returns before `host_append_execute_*`. A probe is capture alone, so it allocates nothing under any delivery order.
2. **A probe is harmless in every delivery.** It reads and answers. A copy of a probe that is duplicated, forwarded, delayed past the holder's close, or arrives after the real reserve of the same q' is again a probe: it creates no state, and its answer is dropped by the client that sent it (or read as the answer of the real reserve it is not: replies are matched by request, as for the abandon that already reuses a reserve's identity).
3. **A late copy of a refused real reserve cannot allocate.** Copies exist (`rpc_resolve_identified` resends after a lost reply, `rpc_send_recv_admitted` resends once after UNREGISTERED, a forwarder may hold one). Before the slot is freed the client sends the abandon (`efs_meta_abandon_append`, `meta/append_plan.c:1087`). With no receipt it claims the identity with a retired entry (`rc=STALE`, `ino=len`) in one exact-image transaction; a later copy meets it in `efs_meta_append_result` before capture (`raft_host.c:19674`, STALE) and a copy that had already captured loses on the receipt image of its own plan (STALE becomes BUSY at `raft_host.c:19706`) and allocates nothing. This holds when the holder has closed in between: the copy is refused by the retired entry, not by the foreign row.
4. **Abandon applied, reply lost.** The client repeats the same abandon until OK or its bound (the caller's deadline). A repeat of an applied abandon finds the retired entry and answers OK (`retired=0`), pinned by a test. If the bound ends first the slot is **not** freed and the identity is kept; the next real reserve under it meets the retired entry and answers STALE, so the write ends with EIO (the same end as a devel write whose final abandon was delivered). This needs a fault on the abandon path for 10 s or the whole budget; it does not corrupt anything.
5. **A late copy after a newer identity succeeded.** The new identity is taken only after the abandon of the old one returned OK, and its success rests on its own receipt. The old identity's copies answer STALE or lose as in 3 whatever the new one did; the new one never shares a region with it.
6. **A copy that applies before the fence (round 3, no hole).** A copy of the same identity that applies *before* the fence reaches the leader (copy 1 refused while the other mount held, the other mount closes, copy 2 applies, then the fence) allocated a region, and round 2 retired it as a hole while the write continued at a later offset: a successful write that left `len` zero bytes inside the file, which devel does not do (devel keeps the identity across the refusal, and the replay of the same identity returns the applied offset). Round 3 fences with `EFS_APPEND_ABANDON | EFS_APPEND_KEEP` (bit 61, valid only with the abandon bit): with no receipt it claims the identity exactly as before; with an applied receipt for the same `len` it changes nothing and answers `retired=2` ("applied, kept"); with a retired receipt it answers OK, `retired=0`. On `retired=2` the client keeps the identity and sends the real reserve again, which replays the applied offset (`efs_meta_append_result`): the write completes in the region the copy allocated, as on devel. A late copy afterwards is a replay of the identity that is still in use. The abandon at the end of a failed write (no KEEP, K15/W64) still retires an applied reservation as a hole: that write failed and its region must not block the frontier.
7. **Window not exhausted by waiters.** A waiter holds a slot only while one reserve, probe or abandon is in flight; 16 waiters cannot pin 16 slots. The fence's seq leaves the window only after the abandon returned OK.

### Round 3: the review of `6a797a613` (B1, N2), argued before the code

**B1: what went wrong.** `server_raft_host_append` takes a per-inode handler lock with `trylock` (64 locks, `(ino ^ ino>>SHARD_BITS) % 64`, so unrelated inodes share a bucket) and answers BUSY when it is held, *before* it looks at the flags. An abandon holds the lock for its whole transaction. With two or more waiter mounts on one held file, the other waiters' probes met BUSY, the client sent the real reserve for any answer other than FOREIGN_OPEN (the rule that fixed the starvation), the reserve was refused FOREIGN_OPEN and abandoned in turn, and each abandon made more probes BUSY. Measured by the review: 8 mounts with one waiter each on one held file: devel +130 Raft entries (8 abandons), fix 6a797a613 +4,913 to +5,557 (912 abandons). My gate had one waiter mount and could not see it.

**Round 3 change: a probe does not take the handler lock.** The probe path of `host_append_owner` is reached before the `trylock` (`len & EFS_APPEND_PROBE`); reserve and abandon keep it. Argument, in the three parts the review asked for.

*What capture reads without the lock.* Only local reads, no write, no allocation outside a local plan buffer: the session accept, the receipt (`efs_meta_append_result`, and `append_receipt_load`), the inode row and lanes with the pending-intent overlay (`inode_read_tx`, `efs_txn_reduce_read_ex`), the append cursor and the reservation rows (`efs_kv_get`, the `append_foreign_open` scan), `efs_meta_append_prune_due`, and the closing `efs_txn_pending_recheck`. Each read is individually consistent (the kv's own locking). A reserve or abandon applies its images as separate log entries, so a concurrent probe can see the state *between* them (cursor applied, reservation row not yet, or an intent pending): capture already says so in its comment (a committed-but-unresolved cursor overlaid on an old scan can miss a foreign owner) and ends with a recheck that answers BUSY if an intent moved. A first version of this round replaced the probe's capture by a dedicated materialized read to avoid the overlay; the measurements showed it was not needed (see f) and it was removed again.

*Can a half-applied or stale view cause more than one extra real reserve?* No. A probe answer is a hint and never an allocation. (a) A wrong FOREIGN_OPEN (the hold just ended): the waiter waits one backoff (at most 64 ms) and probes again. (b) A wrong non-FOREIGN answer (OK or BUSY while a foreign OPEN exists, or BUSY from a moved intent): the client sends one real reserve, which runs the same capture under the handler lock and then PREPAREs exact images (inode, cursor, receipt, reservation, lanes, owner row); it is the only thing that can allocate and a stale view fails its compare. Refused FOREIGN_OPEN it is fenced once and the wait restarts: one extra reserve and one fence, not a loop, because every further probe of the same state answers FOREIGN_OPEN again. The same bound (one real reserve and at most one fence per probe that answered wrongly) holds if probes race each other.

*Does the abandon need the lock for its whole transaction?* Not for correctness: it is one exact-image transaction (`efs_meta_abandon_append`: owner session row, inode, receipt, reservation, cursor, lanes), and two transactions over the same images cannot both commit (the second PREPARE meets the changed image, STALE becomes BUSY), which is also what makes a reserve safe. The lock only keeps same-inode reserve and abandon handlers one at a time, so simultaneous retries of one identity do not propose twice and the reply insertion stays with the reserve ("Cache locking alone does not own a cache miss"). I keep it for them: removing it would turn one waiting handler into concurrent conflicting PREPAREs (more BUSY retries) and is not needed. A probe has no reply to insert and no proposal to serialise, so the lock gives it nothing but the BUSY.

**True bound on abandons.** One acknowledged abandon per real reserve refused with FOREIGN_OPEN. The code bound is one per loop iteration (400 per write, the loop count; at the 64 ms backoff cap about the whole 25.6 s budget), reached only if between every probe and its reserve another mount's reservation opens again (or the probe's view lags the reserve's every time). With the probe outside the lock a refused real reserve needs a real change by the other mount; the measured cost is one acknowledged abandon per waiter (tables in f). Abandon *requests* can exceed that: waiters on one inode that fence at the same moment guard the same inode row, the later transactions are answered BUSY and the client sends the abandon again (the exact-image transactions serialize); the retries stop when the fences are done and are at most one per other waiter.

**Known limit (N3, not fixed here).** The wait is a poll without a queue: a waiter that probes when the hold is clear loses to another waiter's reserve and waits again, so one waiter can be served late, up to the 400-attempt bound. The review measured the longest call at up to 24.1 s with 8 waiter mounts against the 25.6 s bound; no fairness is designed.

**N2: the hole on a successful write** is point 6 above (round 3: `EFS_APPEND_KEEP`).

Tests: the unit tests of `test_append_reserve_budget.py` (probe count, one abandon, slot not held while waiting, real return value of `append_abandon_identity`, the bounded clamp), `test_append_transaction` (probe writes nothing and does not touch a receipt; the copies in 3, 4 and 6), the randomized model of `test_append_interleave` following the client (fence, new identity, late copy), and the live gate.

## f. Fix results (round 2: intel2 for the shapes and the hold, amd for the verification list; fix `0ca47d41e` against devel `9f8ed6ff0`)

Round 1's numbers (head `970e78a45`, measured against `ca23b7279`, which is a branch commit, not devel `8b619076a`) are superseded: the review showed its cost under a foreign hold (section e) and everything below was measured again on round 2. Binaries from `git archive` copies (`~/efs-taskGH4/fix`, `dev` on intel2), built with `make -j8 efs-fuse efs-mgmt tests/faults/efsd`; three loopback daemons, TCP, buffered I/O, no fault, 22 s of writes, 4 KiB records, 50 ms pause; fix and devel alternating run by run. intel2 was shared (load 0.3 to 28; the 2x16x1 pairs raised it themselves).

**Shapes (item 6; failing runs of 5).** FAIL = any write returned an error.

| shape | devel failing | fix failing | records in 22 s, devel | records in 22 s, fix | longest call on fix (last 3 runs per shape) |
| --- | --- | --- | --- | --- | --- |
| 2x4x4 | 1 of 5 | 0 of 5 | 1061 to 1124 (4 passing), 29 (failing) | 1003 to 1099 | 1.2, 1.8, 1.2 s |
| 2x12x12 | 5 of 5 | 0 of 5 | 14 to 281 | 1644 to 1925 | 4.2, 4.9, 3.5 s |
| 3x4x4 | 5 of 5 | 0 of 5 | 27 to 231 | 934 to 1010 | 5.5, 4.2, 5.2 s |

Devel's failing calls last 25.8 to 25.9 s (the reserve budget). Every fix run ended `VERDICT PASS`, which includes the data check (every record exactly once in every file, read from every mount): 15 of 15 plus 9 more runs for the longest-call column. The longest call was not printed in the first 15 runs (driver change after them); its first appends of every thread wait for the other mount's file at the start of a run, as in the diagnosis.

**Foreign hold (the review's driver `scripts/evidence/task-gh/k137_hold.py`, intel2).** Mount A appends one record to each of T files and is stopped (its reservations stay OPEN); T threads of mount B each append one record to their file. Raft commit index = group 0 + group 2 on member 1, before and after; the abandon lines of the mount log count devel's abandons (the fix logs only a failed or applied abandon).

| waiters | tree | Raft entries during the run | wall | call to EIO | abandon transactions |
| --- | --- | --- | --- | --- | --- |
| 1 | devel | +62 (two runs) | 26.0 s | 25.5, 25.7, 25.8 s | 1 (log) |
| 1 | fix | +61 | 26.0 s | 25.8 s | not logged; one fence, none by the poll (unit test) |
| 48 | devel | +985 | 82 to 86 s | 25.5 to 30.0 s (30 of 48 threads recorded a write result) | 30 to 32 (log) |
| 48 | fix | +827 | 52 s | 25.6 s for 46, 51.2 s for 2 | not logged; at most one per refused reserve (unit test) |

The base cost of the run (creating and opening the files) is in every row; round 1 of this fix wrote 115,725 entries in 55 s for 48 waiters (review), so the polls now add nothing measurable: 1 waiter +61 against devel +62, and the live gate `tests/test_k137_foreign_hold.py` (flat commit index over 6 s of waiting, +12 idle against +12 waiting; the same test fails on a mutant that fences per poll). The time to EIO of a single waiter equals devel's (25.8 against 25.5 to 25.8 s). With 48 waiters two fix writes ended at 51 s because the mount has 32 FUSE workers (`max_threads=32`): they were queued in the kernel until a worker freed at 25.6 s and then ran their own 25.6 s; devel's other 18 threads did not record a write result (I did not check why, most likely an open that failed), so its maximum is lower. The wall time of the whole run is 52 s against 82 to 86 s. The store growth columns of the review's driver are flush noise in these runs (0 to 1.2 MB per member, the same for devel) and are not used.

**Single-mount append / 2x16x1 (alternating pairs, 15 s, `--pause 0`, records written).** devel 816, 815, 890, 830, 840, 826 (mean 836); fix 860, 806, 872, 817, 825, 804 (mean 831): 0.7% lower, the ranges overlap (the review saw 3.4% lower). Not shown equal on a quiet host: the pairs raised the load to 28 themselves. The single-mount 4 and 64 thread rates of round 1 were not repeated (that path is code-identical up to the compare).

**Mutants (each run, each killed).**

| mutant | killed by |
| --- | --- |
| client: skip the abandon, free the slot | `test_append_reserve_budget.py` |
| client: keep the old identity after the slot is freed | `test_append_reserve_budget.py` |
| client: free the slot on every BUSY | `test_append_reserve_budget.py` |
| client: hold the slot during the probe wait | `test_append_reserve_budget.py` |
| client: abandon on every probe refusal (the round-1 behaviour) | `test_append_reserve_budget.py` (abandon count), live `test_k137_foreign_hold.py` (commit index) |
| client: poll with the real reserve instead of a probe | `test_append_reserve_budget.py` |
| client: wait out a probe BUSY too (starved a loser in the first version of this round: gate failed 8 of 12) | `test_append_reserve_budget.py` |
| client: `append_abandon_identity` returns 1 (review N1) | `test_append_reserve_budget.py` (the function's real return value) |
| client: fence not bounded by the caller's deadline (review N5) | `test_append_reserve_budget.py` (deadline seen by the abandon) |
| leader: capture answers plain BUSY for a foreign OPEN | `test_append_transaction` |
| leader: maps the new status to ERROR on the wire | live gate `test_k137_shared_append.py` |
| client: maps the new status to BUSY | live gate `test_k137_shared_append.py` |
| leader: the probe writes (runs the abandon) | live gate `test_k137_foreign_hold.py` |

Raw output (not in Git): intel2 `~/efs-taskGH4/logs/` (`shapes.log`, `shapes2.log`, `hold2.log`, `hold3.log`) and amd `~/efs-taskGH4/logs/` (`verify.out`, `mutants.out`), copied to the Mac under `~/efs-artifacts/taskGH-20261114-k137round2/` with `SHA256SUMS`. Reproduction: build the two trees as above and run `scripts/evidence/task-gh/k137_shared.py --mounts M --threads T --files F --seconds 22` and `k137_hold.py T` from the tree root; the hold driver needs `efs-mgmt` and a Linux host with `/dev/fuse`.

## Not verified

- Why exactly a loser is not served when the owner publishes in the run without a pinned window (the intel2 run of the K129 review made progress at about one record per thread and second); not needed for the cause.
- The cycle is shown by one full snapshot (dump at 12 s, gdb) and by the window counters in a second run; three more dumps (traced runs) had other mixes of waiters (some with no thread in the identity wait at 10 s) and were not analysed further.
- Fix (round 2): shapes and the hold on intel2 (shared host), the verification list on amd; only TCP, three loopback members (every member hosts both groups, so a request **forwarded** to another member, which carries the probe flag unchanged through `host_fwd_append`, was not exercised live), buffered I/O; no RDMA, no direct I/O, no real cluster.
- Why a loser is served late in the unpinned copy (item 4) is not traced: the fix removes the stall (longest call 1.2 to 5.5 s in 9 runs), the fairness between the mounts is measured, not designed. The earlier version of this round that waited out a probe BUSY starved a loser for 25 s; the cause (the probe skips the durable cleanup) is shown by the fix, not by a trace.
- The 2x16x1 pairs ran under a load of up to 28 that they raised themselves; parity with devel on a quiet host is not shown (0.7% lower, ranges overlap). The 4 and 64 thread single-mount rates were not repeated in round 2.
- The review's hole case (copy applied before the fence) is pinned by a unit test only, not by a live run; the abandon-applied-reply-lost case that ends with EIO (section e, 4) is not reproduced live either.
- With 48 waiters devel's other 18 threads recorded no write result; I did not check why.
- Older than Nov 1 not run (no harness, build). Only TCP, three loopback members, buffered I/O; no RDMA, no direct I/O, no real cluster.
- Hosts were shared; the table does not separate load from chance for the 2x2x2 shape (1 of 10).

Raw output (not in Git; Mac): `~/efs-artifacts/taskGH-20261113-k137/` (`amd/`, `intel2/`: `results.tsv`, per-run logs, gdb stacks `logs/dump1`, traced-run logs, `expA.diff`, `expB.diff`, `trace.diff`; `SHA256SUMS`). On the hosts the work trees are removed.
