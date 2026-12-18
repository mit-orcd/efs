# Case 1: B (eleven rows), C (three source questions), D (three Invariant lines)

Source: devel d86d58e98 (includes wave 980; ancestor of devel head; wave 978 K219 Owed read from this head). Lines are file:line at d86d58e98. No state changes. Drafts for fable.
Rule used: (1) wrong result on a healthy cluster without fault: VERIFY with cell owed. (2) reachability unproven: Invariant as written, VERIFY with mounted cell owed. (3) only under a fault: limit candidate,
  Invariant narrowed.

## B. The eleven "yes, unchanged" rows

### K130: choice (2), Invariant as written, VERIFY
- Invariant: An application write must not get EIO on a healthy cluster. (restored: not narrowed)
- Remainder source: src/client/write.c:2361-2362 says a client that added its own span names seq 0 and "replays under the fresh view"; write.c:2378-2380 returns 0 on a view mismatch.
- Why (2): the remainder needs a leader change during the first REPORT pull; no fault-free path shown. Reachability unproven, so the Owed cell stays.
- Owed (unchanged): first-REPORT base and a run with a fault or a leader change during the pull. Blocks: yes.

### K146: choice (3), narrowed Invariant, limit candidate
- Invariant (narrowed): Closing an fd releases its flock before close returns, unless the server release fails; then the release is retained (below).
- Source: src/client/efs_fuse/open.c:243-246 (held FLOCK ledger guarantees CLOSE can retain an unissued UNLOCK); open.c:294-296 (last CLOSE converts ledger to a retained release).
- Limit line: call close() on the last fd of a flock owner; condition: the server UNLOCK fails (fault); result: lock held after close() returns, remote flock(LOCK_EX with LOCK_NB) sees contention; wait: at most 30 s
    (K146 Owed).

### K148: choice (3), narrowed Invariant, limit candidate
- Invariant (narrowed): After a leader change, a REPORT completes within the 3 s bound, except when it waits on a dead issuer's decided transaction (limit below).
- Source: src/server/raft_host.c:33558-33569 (loop; returns at the bound with status still BUSY); raft_host.c:33573-33574 (dead-issuer recovery, then look again).
- Limit line: call fsync() whose size publication waits on a killed member's decided transaction, after a leader change; condition: the issuer is dead and the record unresolved; result: BUSY at the 3 s bound; wait:
    3 s, then BUSY.

### K170: choice (1), VERIFY, Invariant as written
- Invariant: A write that meets cache pressure waits for reclaim up to its deadline while the members are taking data; it fails only at the deadline or when the request can never fit.
- Remainder source: the Owed line (truncate report ENOMEM). Searched: git grep ENOMEM at d86d58e98 in src/client/efs_fuse finds no truncate or setattr site (only getattr.c:465). The source line is NOT found, so this
    is an Owed claim, not a quoted line.
- Ruling asked: VERIFY with the truncate ENOMEM cell owed; site to be located before the cell is written. Blocks: yes.

### K176: choice (3), narrowed Invariant, limit candidate
- Invariant (narrowed): On a full cluster a blocking write() that accepts nothing returns ENOSPC; fsync() and close() report ENOSPC, unless a flush exchange fails before the quota verdict.
- Source: src/client/efs_fuse/write.c:1068-1074 (fsync: quota gives ENOSPC, any other rc gives EIO); write.c:1138-1139 (close: any rc other than QUOTA is EIO).
- Limit line: call fsync() or close() on a full cluster; condition: a flush exchange fails before the quota verdict (fault); result: EIO at once; wait: none. K171 owns the EAGAIN case.

### K202: choice (3), narrowed Invariant, limit candidate
- Invariant (narrowed): A mount of a cluster with one silent member comes up, foreground and background; one silent member costs each start-up step a few seconds, unless the member declares and then hangs.
- Source: src/client/efs_fuse/main.c:622 (raft_bootstrap_metadata, the parent wait); main.c:723 (its call site).
- Limit line: call mount (background or -f); condition: a peer answers its declaration then hangs on membership or Raft status (fault); result: start-up waits on that peer; wait: not measured on devel (K202 Owed
    gives 19 s for a silent declaration and 62 to 65 s for -f with two silent).

### K205: choice (2), Invariant as written, VERIFY
- Invariant: With one of three members stopped, write() blocks until its data is admitted and returns the full count; no EIO, no EAGAIN, no short count because 30 s passed.
- Remainder source: src/client/efs_fuse/write.c:557-565 (fuse_write_errno: a blocking descriptor's EAGAIN becomes EIO); write.c:251-283 (admission loop returns -EAGAIN at :283 when no progress).
- Why (2): no source path shows a single stopped member drives the blocking write there; reachability unproven. Mounted cell owed (one member stopped, blocking write, errno and count). Blocks: yes.

### K218: choice (3) for the no-quorum case, plus D narrowing (see D)
- Invariant: as D below (narrowed to exclude K410).
- Source: decisions.md is docs/status/decisions.md:610 (D53: do not break POSIX, close the remaining window; not built). Owed: no quorum in the coordinator group; the call returns an error and its first copy commit
    lands after quorum returns.
- Limit line: call utimensat() or futimens(); condition: no quorum in the coordinator group (fault); result: an error returned, and the first copy commit lands after quorum returns; wait: until quorum returns.

### K219: choice (3), narrowed Invariant, limit candidate
- Invariant (narrowed): With every member running, a slow member costs time, never an errno, except a PREPARE that arrives after its recovery ABORT (limit below).
- Source: src/server/raft_host.c:23063-23073 (PREPAREs proposed after a recovery ABORT stand until then); raft_host.c:23906-23911 (a late PREPARE refusal takes the ABORT path).
- Limit line: call fsync() while a slow member's PREPARE arrives after a recovery ABORT (fault: slow member); result: the PREPARE is accepted and its intents stay; wait: about 5 s (K219 Owed, current head).

### K224: choice (2), Invariant as written, VERIFY
- Invariant: No sequence of calls on a healthy cluster ends the client process; a reader of the mount's inode table never touches a slab another thread can free or replace.
- Remainder source: src/client/efs_fuse/append.c:520-524 and 1282-1288 (idx_mu taken around index work); src/client/efs_fuse/main.c:21-27 (idx_mu_held check).
- Why (2): K224 Owed says by reading only, no Linux clang build; process survival under other sequences unproven. Mounted cell owed (sanitized client, clang build). Blocks: yes.

### K273: choice (3), narrowed Invariant, limit candidate
- Invariant (narrowed): On a healthy cluster an append lands after this mount's own earlier writes and fsync() returns 0; unless this mount's own append reservation stays open past the write (limit below).
- Source: src/client/efs_fuse/write.c:335-337 (a write past an unpublished append of this mount publishes it first); write.c:342-343 (round 8 returns -EBUSY); write.c:344-348 (BUSY or AGAIN gives -EAGAIN).
- Limit line: call pwrite() extending the file while this mount's append reservation is open (leader route); condition: the reservation is not published (fault or stalled claim); result: EIO after 30 s (K273 Owed);
    wait: 30 s.

## C. Source questions

### C1 K147: can ENOSPC come while three or more members still have room? Answer: yes, by source, only on a late refusal
- Placement cap: src/client/write.c:6297 (loop) and :6356-6358 (break when placement >= EFS_NUM_FRAGMENTS - 1, i.e. 2; EFS_NUM_FRAGMENTS is 3 at include/efs/common.h:47).
- The break at :6356-6358 runs before reroute_untried_fragments at :6364, so after the third refused placement it returns QUOTA without asking for a spare.
- Spares: reroute skips members marked full (write.c:5906-5908, node_is_full); mark lasts PUT_FULL_MARK_MS 10000 (write.c:5810). A third placement refused as full means a member filled or its mark expired during the
    call.
- Mapping: src/client/efs_fuse/write.c:463-466 (QUOTA gives -ENOSPC). Reachable without a fault: not on a stable cluster; needs a late refusal.

### C2 K156: is there an EIO on a healthy cluster via the LOOKUP barrier? Answer: inference only, becomes an Owed line
- src/client/efs_fuse/lookup.c:304-305 (efs_metadata_begin; the barrier), lookup.c:307-310 (lookup_parent; BUSY or NOT_PRIMARY becomes NO_QUORUM).
- src/client/efs_fuse/lookup.c:319-320: if the reply has no directory row and result is 0, result = -EIO. Reachable only if efs_client_rpc_lookup_parent returns OK with no directory row; not checked at the server.
- Owed line: EIO at lookup.c:319-320 when lookup_parent returns OK without a directory row; not shown reachable on a healthy cluster.

### C3 K161: where does open(O_CREAT) read through a committed intent before RESOLVE? Answer: not located; reachable without a fault: not shown
- Read path: src/server/raft_host.c:25165-25167 (host_still_local: a directory just made is an intent until RESOLVE applies; falls back to host_get_dir_row).
- K161 comment: src/server/raft_host.c:8770-8773 (plain getter answers NOT_FOUND for an intent; host_get_dir_row answers BUSY or the row).
- Client after CREATE: src/client/efs_fuse/ll_run.c:816-826 (created row fills the entry; else lookup_fill).
- Not found: a create that proceeds into a directory that then proves absent. Owed line: O_CREAT after mkdir, intent read path, not reproduced on devel.

## D. Three Invariant lines (narrowed per fable's ruling; K215 and K410 parked, blocks no, D67)

### K128
- Invariant: A metadata call on a healthy cluster does not fail because another client writes the same file, except the forced worst case of K410 (sustained PREPARE refusal: utimensat waits 76.7 s and returns EBUSY;
    parked, D67, blocks no).

### K209
- Invariant: A write that was committed becomes readable; no file stays unreadable or unwritable on a healthy cluster, except the late-copy orders parked as K215 (D67, blocks no); read() does not return EBUSY
    outside them.

### K218
- Invariant: With every member running, utimens() and futimens() return 0; a busy answer inside the cluster is waited out or repeated and never reaches the application as EBUSY, except the sustained contention
    parked as K410 (D67, blocks no).

## E. Follow-ups (tech lead, Codex cross-check)

### K176: L41 against the remainder (fsync EIO before the quota verdict)
- L41 (docs/release-notes/alpha-1.0.md:75): fsync() or close() returns EIO because the servers cannot be reached; the bytes are kept and stored later (D131); unmount loss is K397.
- Covered by L41: the EIO-from-fsync or close with bytes kept for a later store, when the servers are unreachable.
- Uncovered (the only part to sort): an fsync() on a full cluster that returns EIO, not ENOSPC, because the flush exchange failed before the quota verdict (write.c:1068-1074, EIO for any rc other than QUOTA; close
    at write.c:1138-1139).
- L41 names no full cluster and no ENOSPC expectation, so this part stays uncovered by L41.
- Three-way sort for that part only: (1) not a healthy-cluster wrong result, since it needs a failed exchange; (2) not an unproven reach, since the path is shown; (3) under a failure: limit candidate. Limit line as
    in B (K176): call fsync() on a full cluster; condition: flush exchange fails before quota verdict; result: EIO at once.

### K170: does the category wording name its call and condition?
- Kind line (K170.md:5): "client, write admission under dcache pressure". It names a category and a condition (cache pressure), not a call set beyond write.
- Summary (K170.md:9) names write, fsync, close, fallocate, utimensat and truncate for the wait, but not the errors.
- Truncate ENOMEM appears only in Owed (K170.md:13): "The report inside truncate can still give ENOMEM", with no condition.
- So the category wording does not name the truncate ENOMEM call or its condition. Only Owed names it. Covered by category alone: no.
- Source for the truncate site: still not located at d86d58e98 (grep ENOMEM in src/client finds only getattr.c:465 near truncate). Cell owed as in C.

### K218: which part K410 does not cover
- K410 Invariant (K410.md:14) names utimensat() only; K218 names utimens() and futimens(). K410's POSIX terms (K410.md:19) mention futimens() but its Invariant does not.
- K410 covers: sustained SETATTR contention on a file being written, 76.7 s then EBUSY, parked (D67, blocks no).
- K410 does not cover: (a) the no-quorum case in the coordinator group, where the call returns an error and its first copy commit lands after quorum returns (K218 Owed; D53 at docs/status/decisions.md:610, not
    built); (b) its Owed proposes EIO at the end of the wait, not EBUSY, after 1.0 (K410.md:15), so K410 does not bind the errno to EBUSY-free behaviour before alpha.
- The no-quorum case is the (3) limit line in B (K218); the futimens() wording is a gap in K410's Invariant, not a new case.

### C1 K147 (file:line for each claim)
- Loop: src/client/write.c:6297. Per-placement refusal: write.c:6298 (quota_mask), 6356 (rc == EFS_ERR_QUOTA, placement check).
- Cap: write.c:6356-6358 breaks when placement >= EFS_NUM_FRAGMENTS - 1; EFS_NUM_FRAGMENTS is 3 (include/efs/common.h:47), so the break fires at placement 2.
- Spare search skipped on the break: reroute_untried_fragments is called at write.c:6364, after the break.
- Spare filter: reroute_untried_fragments (write.c:5899) skips members with node_is_full (write.c:5906-5908); node_note_full sets PUT_FULL_MARK_MS, 10000 (write.c:5810, 5813-5817).
- ENOSPC mapping: src/client/efs_fuse/write.c:463-466 (EFS_ERR_QUOTA gives -ENOSPC); the QUOTA return at write.c:6383-6384 is the BUSY-to-QUOTA rewrite.
- Answer: yes, by source, only after a third refusal (placement 2) whose members were not marked full. Not run on a host.

### C2 K156 (file:line for each claim)
- Barrier entry: src/client/efs_fuse/lookup.c:304 (efs_metadata_begin) inside lookup_regular_barrier (lookup.c:288-330).
- Error mapping: lookup.c:307-310 (BUSY or NOT_PRIMARY becomes NO_QUORUM); lookup.c:311-318 (directory row checks, -ESTALE or access).
- EIO: lookup.c:319-320, "else if (!result) result = -EIO;" when directory.ino is 0 and no error.
- Not checked: the server reply that could give OK with an empty directory row (efs_client_rpc_lookup_parent handler not located in src/server by grep for lookup_parent).
- Answer: inference only; Owed line.

### C3 K161 (file:line for each claim)
- Intent read on the server: src/server/raft_host.c:25165-25167 (host_still_local: a directory just made is an intent until RESOLVE applies; NOT_FOUND falls back to host_get_dir_row).
- Intent comment: raft_host.c:8770-8773 (plain getter answers NOT_FOUND for the intent; host_get_dir_row answers the row or refusal).
- Client after CREATE: src/client/efs_fuse/ll_run.c:816-826 (created row fills the entry; else lookup_fill).
- Not found: a create path that proceeds into a directory which then proves absent. Owed line.
