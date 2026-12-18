# Case 1, batch 3 of 3: K209, K218, K219, K224, K234, K252, K273

Source: Codex pages review-2466/574.md to 578.md (read only). Devel e34ed47b9. State and Blocks alpha are read from docs/status/k/<row>.md on devel. Register and limits search, run per row: git grep
-l -i -E -e 'A' -e 'B' e34ed47b9 -- docs/status/k docs/status/decisions.md docs/using/alpha-1.0-posix.md docs/release-notes/alpha-1.0.md. Own row excluded. No state changes; drafts for fable.

## K209 (VERIFIED, blocks yes)
- Codex: claim too wide. Commit 52569c160 skips restaging a published record; 60a6bc6d5 lets recovery continue past a refusing shard; a late copy of a never-published record can still stage it.
- (i) Narrowed invariant: after an already-published write races a shrink, replay of its PREPARE does not make the surviving range unreadable or unwritable.
- (ii) Remainder: a late copy carrying a record that was never published can still stage it; K215 documents an apply-level order in which a shrink strands the stage and read() returns EBUSY until
  cleanup.
- (iii) Already a K row: K215 (OPEN, blocks no) records the three late-copy orders. It is also a published rare observation on the POSIX page (read() EBUSY, fsync() and close() EIO until cleanup or
  append close). Search -e 'K215' -e 'late copy' -> many files (K165, K205, K208, K211, K215, K218, K336, K382, K389) and the POSIX page; K215 is the row that carries it.
- (iv) Proposed Blocks for the remainder: yes, changing K215 from no. Reason: K209's invariant says no file stays unreadable on a healthy cluster, and K215's read() EBUSY until cleanup is that case.
  For fable to rule.

## K218 (VERIFIED, blocks yes)
- Codex: claim too wide. Fixes 470570a13 and 2aee8b3ac separate receipt handling; BUSY still maps to EBUSY in support.c.
- (i) Narrowed invariant: with every member running, utimensat() and futimens() on distinct files through one mount return 0; a busy answer inside the cluster is repeated, not returned as EBUSY, when
  timestamp updates share a receipt.
- (ii) Remainder: sustained SETATTR contention can exhaust the retries and leave the times unchanged (K410: 76.7 s then EBUSY); with no quorum in the coordinator group a call can return an error and
  its first copy commit after quorum returns.
- (iii) In the row: K218's Owed names the no-quorum case, against D53 and not built. K410 (OPEN, blocks no) holds the sustained contention. Search -e 'K410' -e 'D53' -e 'no quorum' -> includes K410,
  K128, K379, decisions.md (D53: do not break POSIX, close the remaining window) and the POSIX page (P22 no quorum).
- (iv) Proposed Blocks: yes, unchanged. Reason: the row says EBUSY never reaches an application with every member running; K410's path is that case, and K410's own note makes it blocking if K128's
  cell reaches it.

## K219 (VERIFIED, blocks yes)
- Codex: claim too wide. Fixes dbeb2f4d3 and bd3f18c90 rerun the covered paths after recognizing ABORT; fenced and session cleanup, and abandon, keep the plain decision path.
- (i) Narrowed invariant: while ordinary O_APPEND reservation, cleanup and publication steps stay retryable, an age-sweep abort is retried in the same call; write() returns the full count, fsync()
  returns 0, and the record is stored once.
- (ii) Remainder: a PREPARE arriving after its recorded ABORT is accepted and its intents stay until resolution or another sweep (about 5 s); fenced and session cleanup, tail release and abandon keep
  the plain decision path.
- (iii) In the row: K219's Owed names the late-PREPARE case and plain decide. Search -e 'late PREPARE' -e 'plain decide' -> K121 (text only). No POSIX row for intent retention and no decision; the 5 s
  intents are not a published limit.
- (iv) Proposed Blocks: yes, unchanged. Reason: a slow member on a healthy cluster must cost time, never an errno; the late PREPARE is inside that invariant, and its own intent-resolution assertion is
  the owed arm.

## K224 (VERIFIED, blocks yes)
- Codex: claim too wide. Fixes 70934a6a5 and 34dc2be02 protect the table reads with idx_mu; universal client survival is unestablished.
- (i) Narrowed invariant: during concurrent inode-table growth on a healthy cluster, truncate(), ftruncate(), a root stat() and write() keep the mount connection through the repaired table reads.
- (ii) Remainder: the client process surviving every call sequence is not established; no further crash is attributed to this race; no Linux clang build was run.
- (iii) In the row: K224's Owed says the fix was checked by reading only and no clang build ran. Search -e 'clang' -e 'survive' -> many K rows (text only). No POSIX row and no decision for process
  survival.
- (iv) Proposed Blocks: yes, unchanged. Reason: the client process ending on a healthy cluster is the row's own invariant; the remainder is evidence, which the Owed already names.

## K234 (VERIFIED, blocks yes)
- Codex: claim too wide on diagnostics. Fix 468f8ffd7 makes unmount wait for the drain; a detected loss makes efs-fuse exit nonzero with a diagnostic.
- (i) Narrowed invariant: an orderly unmount waits for in-flight publication; after it returns, every byte a write() accepted is stored, or the client exits non-zero with a diagnostic.
- (ii) Remainder: the unmount syscall can still return 0 (fusermount3 -u returns at once; efs-fuse exits 1 after about 111 s); the final loss summary can name only chunks or metadata.
- (iii) Already a K row: K397 (OPEN, blocks yes) records the unmount cell (UNMOUNT DATA LOSS, exit after about 111 s). K234's Owed says umount(2) returns 0 either way. Search -e 'UNMOUNT DATA LOSS' -e
  'umount(2)' -> K090, K397, release notes. No POSIX row.
- (iv) Proposed Blocks: yes, unchanged. Reason: an unmount that returns 0 while accepted data is lost is the row's invariant; K397 already blocks alpha, so the remainder sits under a yes row.

## K252 (VERIFIED, blocks yes)
- Codex: claim too wide. Fix 753afb63f implements that a cached piece counts even when its upload fails; D93 synchronous writes can return -1 with accepted bytes visible locally.
- (i) Narrowed invariant: for an ordinary buffered write() or pwrite(), a piece accepted into cache counts in the returned count even if its upload fails; a piece rejected before acceptance is absent
  from the count and from later flushes.
- (ii) Remainder: a synchronous write (O_SYNC or O_DSYNC, D93) can return -1 at the sync step while its accepted bytes are visible locally and eligible for a later flush.
- (iii) Published limit: POSIX page P29 (after an O_SYNC or O_DSYNC write() fails, the range is unknown) and decision D93 (decisions.md line 388). Search -e 'D93' -e 'O_SYNC.*-1' -> decisions.md,
  K020, K170, K171, K245, K271, P29.
- (iv) Proposed Blocks: yes, unchanged. Reason: the buffered count invariant is the row's claim; the synchronous -1 is already a published limit (P29), and the Owed names the mounted short-count cell
  still to run.

## K273 (VERIFIED, blocks yes)
- Codex: ordering fixed, general wait claim unestablished. Fix 08f0cdc96 publishes the mount's pending append before staging an extending non-append write.
- (i) Narrowed invariant: on a healthy one-mount sequence, an append lands after this mount's earlier extending write, and fsync() returns 0 with every counted byte stored.
- (ii) Remainder: the leader still has no way out of a claim past its own open reservation (other routes give EIO after 30 s per call); another mount's pwrite() past an append is K211; the earlier
  append's publication error can reach the extending write.
- (iii) K211 (VERIFIED, blocks yes) covers another mount's pwrite() past an append. The own-reservation route is named in K273's Owed. Search -e 'K211' -e 'claim past' -> K211, K215, K219 and
  decisions.md (text). No separate POSIX row for the reservation route.
- (iv) Proposed Blocks: yes, unchanged. Reason: an EIO after 30 s with no progress on a healthy cluster is the row's invariant; the other-mount route is K211, also yes.
