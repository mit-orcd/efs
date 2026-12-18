# Case 1, batch 2 of 3: K170, K171, K173, K175, K176, K199, K202, K205

Source: Codex pages review-2466/574.md to 578.md (read only). Devel e34ed47b9. State and Blocks alpha are read from docs/status/k/<row>.md on devel. Register and limits search, run per row: git grep
-l -i -E -e 'A' -e 'B' e34ed47b9 -- docs/status/k docs/status/decisions.md docs/using/alpha-1.0-posix.md docs/release-notes/alpha-1.0.md. Own row excluded. No state changes; drafts for fable.

## K170 (VERIFIED, blocks yes)
- Codex: claim too wide if read as permitting only timeout or impossible fit. Fixes a5d922c2b, 27cf53d92 and 3ade5a654 are the scoped flush and cache-room fixes.
- (i) Narrowed invariant: a blocking write() that meets temporary client cache contention retries admission as room frees, within its wait bound; a temporarily full cache alone does not cause an
  immediate ENOMEM.
- (ii) Remainder: EIO on fencing, an unexpected wait failure, or expiry with an unresolved drain outcome; ENOMEM on a non-BUSY reservation refusal; the report inside truncate can still return ENOMEM
  (K170's Owed).
- (iii) Partly in the row: K170's Owed names write() EAGAIN at the deadline, fsync() and close() EIO, truncate EAGAIN or EBUSY. Search -e 'EAGAIN.*deadline' -e 'ENOMEM.*truncate' -> K153, K171, K172,
  K176, K185, K191, K201, K205, K208, K248, decisions. K172 (VERIFIED, blocks yes) covers write() EAGAIN on a slow store. No POSIX row for ENOMEM.
- (iv) Proposed Blocks: yes, unchanged. Reason: ENOMEM or EIO from write() on a healthy cluster is the row's own invariant; the truncate-report ENOMEM falls inside that claim.

## K171 (VERIFIED, blocks yes)
- Codex: claim too wide. c5f2376dd implements owned flushes; the old flush remains for the paths named in K171.md line 13.
- (i) Narrowed invariant: for an eligible unshared buffered file, close() waits for the data it must flush and succeeds while a concurrent writer keeps uploading later data.
- (ii) Remainder: truncate, utimensat, fallocate, O_APPEND and shared writes keep the old flush; the exact errno for each excluded path is unproved; a healthy cluster does not guarantee every such
  close succeeds.
- (iii) Published limit: POSIX page P28 (K171: only close(), fsync() and O_SYNC writes flush their own bytes) names the same paths. Search -e 'P28' -e 'owned flush' -e 'old flush' -> P28 and K258
  (text). No new row for the listed paths.
- (iv) Proposed Blocks: yes, unchanged. Reason: the owed mounted cell (close beside a non-stop rewriter) is still open, and that cell is the row's own claim; P28 covers the excluded paths only.

## K173 (VERIFIED, blocks yes)
- Codex: claim too wide as a product guarantee. Commit 31013a05a (merged via 57f4d0997) changes the qualification criterion.
- (i) Narrowed invariant: qualification, not a POSIX call, accepts an index that keeps advancing within the pending-age bound while compaction runs; the verdict does not depend on when compaction
  starts.
- (ii) Remainder: a possible green drain during continuing index work under the checked predicates; another endless writer of index changes is hidden while compaction keeps moving files.
- (iii) In the row: K173's Owed names the endless-writer limit. Packer findings are K179 to K181 (VERIFIED, blocks no). Search -e 'endless writer' -e 'green drain' -> K173 only. No POSIX row; L31
  covers packer lag under create load, a different case.
- (iv) Proposed Blocks: no. Reason: a qualification verdict under an endless index writer, not a client-visible POSIX result; Codex found no stale path or wrong return.

## K175 (VERIFIED, blocks yes)
- Codex: global claim not established. Fix 511d782c2 stops a reduction scan waiting for the coordinator while it holds its KV view.
- (i) Narrowed invariant: a LOOKUP that needs directory-stat reduction does not wait for the coordinator while the reduction scan holds its KV view.
- (ii) Remainder: other Raft-waiting KV readers are not enumerated; no specific still-blocked POSIX call is established.
- (iii) In the row: K175's Owed names the known limit (a lane with about 1,700 to 21,000 decided but unresolved records answers BUSY to a directory stat). Search -e 'reduce-collect' -e 'KV read
  section' -> K175 only. No POSIX row, no decision.
- (iv) Proposed Blocks: no. Reason: the remainder is an unnamed second reader; the named BUSY case needs 109,000 or more operations in flight and is already a known limit in the Owed.

## K176 (VERIFIED, blocks yes)
- Codex: claim too wide. Fixes 24fee3538 and 7ebd23059 map quota refusals to ENOSPC; a flush error without a quota verdict maps to EIO.
- (i) Narrowed invariant: on a blocking writer, a write that accepts nothing and whose admission identifies quota exhaustion returns ENOSPC; a write with an accepted prefix returns its count; fsync()
  or close() whose flush reports quota exhaustion returns ENOSPC.
- (ii) Remainder: a short count does not latch an errno for the next call; if a flush exchange fails before a quota verdict, fsync() or the writer's close() can return EIO.
- (iii) In the row: K176's Owed refers the fsync() EIO before the verdict and write() EAGAIN behind a hold to K171. Search -e 'quota verdict' -e 'short count.*ENOSPC' -> K171, K201, K252. No POSIX row
  for fsync() EIO before a quota verdict; P28 covers only the flush paths.
- (iv) Proposed Blocks: yes, unchanged. Reason: EIO from fsync() on a full cluster is the case the invariant excludes; the referred item sits in K171, which is yes.

## K199 (VERIFIED, blocks yes)
- Codex: claim too wide. Commit 5f914e04f adds the apply-ceiling halt; the retry rule should cover only transient failures.
- (i) Narrowed invariant: a committed entry rejected as incompatible stops its group's service without advancing its applied index; the diagnostic gives group and index, and an over-limit RESOLVE
  includes its transaction ID and shard.
- (ii) Remainder: a malformed or unsupported entry can halt with only group, index and encoding fields; other failures can leave the apply cursor in place without proving they clear.
- (iii) In the row: K199's Owed names the early size check that counts per thread and can miss, and the ceiling halt behind it. Search -e 'ceiling halt' -e 'malformed or unsupported' -> no file other
  than K199. No POSIX row, no decision.
- (iv) Proposed Blocks: no. Reason: the remainder is halt diagnostics and cursor retention in a group that already stops; no client-visible POSIX return is named. Reconsider if a cursor stall without
  a halt is shown.

## K202 (VERIFIED, blocks yes)
- Codex: claim too wide. Commit b67cad4e8 bounds protocol declaration and skips peers marked silent; a peer that declared successfully still gets the ordinary 30 s reply timeout.
- (i) Narrowed invariant: with one peer silent from its first protocol declaration and the others serving, foreground and background mounts come up; a silent declaration costs a 3 s receive timeout
  and bootstrap skips that peer.
- (ii) Remainder: a peer can answer declaration and then hang on membership or Raft status; the exchange can spend the ordinary reply timeout, and the background parent's ready wait can expire
  (main.c:1130 to 1141).
- (iii) In the row: K202's Owed gives 19 s for the start-up steps and 62 to 65 s for -f with two members silent. Search -e 'silent member' -e 'declares then hang' -> K106, K107, K136, K148, K205,
  K223, K226, K263 (text); none is a separate row for the hang. No POSIX row for mount start-up.
- (iv) Proposed Blocks: yes, unchanged. Reason: a mount that cannot come up with one hung member is the row's invariant; the remainder is the same mount start with a longer wait.

## K205 (VERIFIED, blocks yes)
- Codex: not established. Fixes 2fab5241c, 51a648c17 and 35d07861b cover client connection cuts, PREPARE replay and append reservation replay; a finite transport budget can still end a cut with EIO.
- (i) Invariant as written in the row, which Codex could not confirm from source: with one of three members stopped, a blocking write() returns the full count once its data is admitted, with no EIO,
  EAGAIN or short count after 30 s.
- (ii) Remainder: static reading cannot show whether a single stopped member, with the other two serving, can still drive a blocking mounted write to EIO, EAGAIN or a short count (write.c:557 to 565,
  926 to 936).
- (iii) No row carries the stopped-member write exit. Search -e 'one of three members stopped' -e 'stopped member' -> K036, K041, K106, K148, K171, K204, K263, K365, K372, K389; none is a reached
  write exit. K205's own reproducer shows fsync() EIO at 30 s before the fix and 0 after.
- (iv) Proposed Blocks: yes, unchanged, until a mounted run settles reachability. Reason: the row's invariant is a write with one member down; the open question needs a mounted cell, not a new row
  yet.
