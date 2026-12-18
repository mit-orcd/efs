# Case 1, batch 1 of 3: K128, K130, K145, K146, K147, K148, K156, K161

Source: Codex pages review-2466/574.md to 578.md (read only). Devel e34ed47b9. State and Blocks alpha are read from docs/status/k/<row>.md on devel. Register and limits search, run per row: git grep
-l -i -E -e 'A' -e 'B' e34ed47b9 -- docs/status/k docs/status/decisions.md docs/using/alpha-1.0-posix.md docs/release-notes/alpha-1.0.md. Own row excluded. No state changes; drafts for fable.

## K128 (VERIFIED, blocks yes)
- Codex: claim too wide. Fix 3c6bdcfc3 covers the stale lane image in utimens; c9286a000 still maps a second STALE to BUSY.
- (i) Narrowed invariant: utimensat() and futimens() on a healthy cluster, while another client writes the same file, do not return EIO from a stale lane-image refusal; the call recaptures or retries.
- (ii) Remainder: repeated forced PREPARE refusal makes utimensat() wait 76.7 s with no deadline and then return EBUSY; a kill or leader change inside utimens was reasoned from code only.
- (iii) Already a K row: K410 (OPEN, blocks no) holds the 76.7 s EBUSY, parked under D67. K128's Owed holds the kill and leader-change cell. Search -e '76\.7 s' -> status/k/K410.md only. No POSIX-page
  row, no decision.
- (iv) Proposed Blocks for the remainder: no for K410 now; yes if K128's kill cell reaches EBUSY without a hook. Reason: K218's invariant says EBUSY never reaches the application on a healthy cluster.

## K130 (VERIFIED, blocks yes)
- Codex: claim too wide. Fix e583db7fd covers the FOLD_LIST refusal and replay of a whole-chunk rewrite after a published span.
- (i) Narrowed invariant: on a healthy cluster, a full-chunk pwrite over a published span followed by fsync() returns 0 and the bytes read back are the replacement; the stale span view is retried.
- (ii) Remainder: the first REPORT of a rewrite can still take the stale or replay path; a leader change during the pull is unproven.
- (iii) Already in the row: K130's Owed names the first-REPORT base and the fault or leader-change run. Search -e 'FOLD_LIST' -e 'leader change during' -e 'stale span' -> no file other than K130. No
  POSIX-page row, no decision.
- (iv) Proposed Blocks: yes, unchanged. Reason: wrong bytes or a spurious EIO after fsync() on a healthy cluster is the row's own claim; the remainder is that claim under a leader change.

## K145 (VERIFIED, blocks yes)
- Codex: claim too wide. Fixes ccd03010a and 0db8b14eb make loopback stop and restart use the mount's TMPDIR and the configured client environment.
- (i) Narrowed invariant: qualification stops or restarts its loopback mounts with the temporary directory used to start them, and stops owned private mounts with their configured start environment.
- (ii) Remainder: if an owned mount's clean stop still fails, teardown returns 1 and leaves its servers running.
- (iii) No K row names this teardown failure. Search -e 'teardown' -> decisions.md, K001, K051, K177, K223. K177 (VERIFIED, blocks no) is a lazily detached client, a different path. No limit row, no
  decision.
- (iv) Proposed Blocks: no. Reason: a qualification harness leaving its own servers running; no client-facing POSIX call is named.

## K146 (VERIFIED, blocks yes)
- Codex: claim too wide. Fixes e8cb34a15, e462467d0 and 705ca7906 wait for identity-window admission and retain a failed unlock for retry.
- (i) Narrowed invariant: close() of the last descriptor of a flock-owning open description attempts the unlock even with a full identity window; a failed release is retained and drained before the
  next local flock acquire.
- (ii) Remainder: after a failed release the server lock can stay held after close() returns; a remote flock with LOCK_EX and LOCK_NB then sees contention until release. The wait is bounded at 30 s;
  FUSE INTERRUPT does not cut it.
- (iii) Partly in the row: K146's Owed names the 30 s window and INTERRUPT. Search -e 'INTERRUPT' -e 'failed unlock' -e 'unlock.*retry' -> many files, none about remote contention after a failed
  release. POSIX page line 92 (flock across clients) has no limit row.
- (iv) Proposed Blocks: yes, unchanged. Reason: flock released at close() is a healthy-cluster call; the remainder needs a failed server release, so an Owed line on K146 is enough.

## K147 (VERIFIED, blocks yes)
- Codex: claim too wide as a product guarantee. Fix f76b429f4 makes closed small files eligible for packing earlier under quota pressure.
- (i) Narrowed invariant: under quota pressure a write from a creator is not refused ENOSPC merely because packing lags closed files; the packer makes those files eligible sooner.
- (ii) Remainder: pwrite() returns ENOSPC when no eligible stripe placement can accept the write, though aggregate capacity remains on other members (write.c:6361 to 6384; efs_fuse/write.c:463 to
  466).
- (iii) Not a K row for this. Search -e 'placement.*ENOSPC' -e 'ENOSPC.*eligible' -e 'no eligible stripe' -> K379 (VERIFY: space never returns) and K403 (OPEN: later writes after EIO). Both are other
  routes. K147's Owed names only the packer lag (K151). No POSIX placement row (P4 and P35 are other cases). No decision.
- (iv) Proposed Blocks for the remainder: yes, as a new row. Reason: write() refused ENOSPC while the cluster has room on other members contradicts K147's own invariant on a healthy cluster.

## K148 (VERIFIED, blocks yes)
- Codex: claim too wide. Fixes 1ff287f39, ce3e0f378 and merge c5e1a0940 add early recovery to REPORT waits.
- (i) Narrowed invariant: after a leader change on a healthy cluster, fsync() whose size publication waits on an eligible dead issuer's transaction recovers it before waiting; no recovery starts after
  the 3 s bound.
- (ii) Remainder: a recovery already in progress can cross the deadline; the publication wait can also exit BUSY while its dependency stays blocked (raft_host.c:30166 to 30198, 33558 to 33575).
- (iii) Partly in the row: K148's Owed names the untested cases (a killed member's decided transaction, a failed DECIDE with no leader, the finisher queue). Search -e 'dead issuer' -e 'decided but
  unresolved' -> K043, K175, K263, K293; none names a BUSY exit. No POSIX row, no decision.
- (iv) Proposed Blocks: yes, unchanged. Reason: fsync() answering BUSY for a dead issuer's transaction on a healthy cluster after a leader change falls inside the row's invariant.

## K156 (VERIFIED, blocks yes)
- Codex: claim too wide. Fix d338a8128 preserves retryable coordinator ReadIndex outcomes; 2c08b64eb handles a non-serving member.
- (i) Narrowed invariant: a stat() or open() whose lookup meets a retryable coordinator ReadIndex refusal retries within its budget; the instrumented EIO exit logs its stage and status.
- (ii) Remainder: a regular-file LOOKUP can return an error from its later metadata-barrier path directly; repeated EIO exits can exceed the detailed log allowance; the cause of the original rare EIO
  is inferred.
- (iii) No K row names the barrier path. Search -e 'regular-file LOOKUP' -e 'LOOKUP.*barrier' -> K236, K301 (text only), POSIX P22 (no quorum; stat and open EIO, another cause). K156's Owed says the
  original cause is not proven. No decision.
- (iv) Proposed Blocks for the remainder: yes, as a new row. Reason: stat() or open() returning EIO on a healthy cluster is the row's own invariant, and the barrier path is the same call family.

## K161 (VERIFIED, blocks yes)
- Codex: claim too wide. Fixes b548c1c77, 426ba456b and 0c8d8afa9 make parent readers intent-aware.
- (i) Narrowed invariant: after a successful cross-group mkdir(), a later operation that reads the parent row uses the committed directory; an apply that needs the physical row and finds only the
  exclusive intent returns retryable BUSY, not ENOENT.
- (ii) Remainder: a later open(O_CREAT) can proceed through the retained CREATE handler before RESOLVE when that handler reads a committed intent, so the BUSY answer is conditional.
- (iii) No K row names the CREATE read-through. Search -e 'O_CREAT.*RESOLVE' -e 'retained CREATE' -e 'committed intent' -> K148 only. K189 (two creates of one name) is a separate family. POSIX L44 is
  EIO from open(O_CREAT) without a majority: different. No decision.
- (iv) Proposed Blocks for the remainder: yes, as a new row. Reason: open(O_CREAT) after a successful mkdir on a healthy cluster is inside K161's invariant; the wrong answer is an ordering error once
  the handler is reached.
