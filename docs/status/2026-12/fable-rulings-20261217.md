# Review of the Codex work done Dec 16 to 17 2026, for the tech lead

From the session "fable questions" (a fork of the user's session). Between Dec 16 04:08 UTC and Dec 17 20:30 UTC the user had "astra", a Codex coordinator, run the eight Codex workers. astra assigned the work and accepted it, so "accepted" on the board is not an independent check.

How this was reviewed: eight read-only Haiku sessions summarised all board threads up to 398; fable read the net product diff, checked the claims marked "checked" below in the source, and did not re-run any test. Pinned: integration branch `codex/astra-alpha-integration` at `4103c2893`, devel at `484e8f5fd`.

## 1. State

- devel gained two documentation commits only. Nothing was pushed.
- The integration branch is 443 commits ahead: 368 without merges, of which 47 change `src/` or `include/`. Net product change: 16 files, about 690 lines added and 190 removed. No protocol, wire or log format change; no existing row of `tests/budgets.tsv` changed (checked).
- 227 of 242 Codex branches are contained in it. 15 are not.
- Evidence: unit tests and source slices, mostly on the Mac, plus focused unit runs on Linux (xorinox, some on efs3). The reviewers found no `make test-all`, no mounted run and no cluster run of the branch's code. Measurements on real hosts (K256, K339, K351, K356, K358, K378, K401, K405) ran devel or scratch builds, not the branch.
- Red on Linux by their own report: K372 (`retained.py --wave814`, exit 81) and K389 (replay, exit 1). The K384 sanitizer run on efs3 died with SIGILL, cause unknown.

## 2. A defect on devel that can delete live metadata files (checked in source)

Found by codex-5, board threads 32 and 35. It is in devel and not caused by the Codex work. It has no K row and no fix on the integration branch; [K353](../k/K353.md) is a different defect.

**In POSIX terms:** at start a member opens its metadata store's list of live files, `MANIFEST`. If `open()` fails for any reason, for example `EACCES`, `EIO` or `ENFILE`, the member treats the store as new and empty. It then calls `unlink()` on every segment file that the list does not name, which is all of them. A read error in the middle of the list has the same effect for the files after that point.

- `manifest_load()` in `src/kv/kv_lsm.c` returns `EFS_OK` on any failed `fopen()`, and does not call `ferror()` after its read loop.
- The open path then calls `gc_orphans()`, which unlinks every `seg-*.sst` not in the two lists.
- Shown by codex-5 on a Mac source slice with a marker file (`chmod`, and injected `EMFILE`, `EACCES`, `EIO`). Not shown on a live store. Under `EMFILE` the directory open probably fails too, so nothing is deleted; `EACCES`, `EIO` and a short `ENFILE` are the realistic triggers.

Ruling asked of the tech lead: open a K row, blocks alpha: yes. Fix in the smallest form: only `ENOENT` means "no list yet"; every other open error and any `ferror()` refuses the start and deletes nothing. The start must also refuse when the list is missing but segment files exist, if the K33 retry and JOINING paths allow it: codex-5's first candidate broke K33 retries, its third (`manifest41-v3`, private folder) passes 74 of 74 mock cases and is input for that part only. Red-before: one case per error on a real store directory, each checking that the segment files are still there. A list cut off exactly at a line end cannot be detected in today's format; that is a format decision for the user and not part of this fix.

Until it lands: if a member refuses to start or starts empty after an I/O or permission error, keep its store and do not restart it.

### 2b. `fsync()` can return 0 with nothing published when memory runs out (checked in source)

Added after the last two review reports. Found by astra and codex-5 (thread 377, replies 1819 to 1829). In devel.

**In POSIX terms:** `fsync()` or `close()` returns 0, but the new size and block list of the file have not reached the servers. The client keeps its marks and publishes them with a later report, so nothing is lost while the mount lives. If the client dies before that, data that `fsync()` confirmed is gone.

- `dirty_snap_save_locked()` in `src/client/write.c` discards the result of `dirty_snap_take_record()`. When an allocation there fails, the snapshot is empty.
- `report_dirty_ino_run()` treats an empty snapshot as a clean file and returns `EFS_OK`. `efs_append_flush_report()` passes that on, and `fuse_fsync_run()` then only commits the data stripes; nothing looks at the marks again.
- Condition: a small `malloc()` or `realloc()` fails in the client, for example under an address-space limit. Rare on Linux. The unit test injects the failure; the wrong `fsync()` result itself was not run.

Ruling asked: note it on [K384](../k/K384.md) or a row of its own, as the tech lead prefers. The fix exists on the integration branch, `f1edfef7a` and `1c5a1fc88` (a failed snapshot ends in `ENOMEM` inside the client and leaves every mark in place). It is the first item of piece B, with a red-before that shows `fsync()` returning 0, then tsan and asan-check. It must be taken without piece C, which changes the same file.

## 3. The integration branch: not one landing

Do not merge it as a whole. Take the net change by area onto fresh branches from devel, each with its own red-before and gates.

| Piece | Content | Position |
|---|---|---|
| A | Truncate cleanup in `raft_host.c`: failed inode or history read no longer retires the marker; slot collisions no longer starve an inode; failed lane-stamp read is no longer taken as an answer; malformed marker is counted | Reads sound. `04f0e54d2` is from thread 390, suspended soon after; review it by itself. `TRUNC_AGE_PROBES 8` is a new internal constant |
| B | Small fixes: `peer_pool.c` clock read before the lock (idle scan closed a fresh connection), stale `statfs` sample, K384 snapshot when memory runs out, K381 counter, K383 status lines, K397 probe order | Reads sound. Own landing after A |
| C | Client PUT path: `write.c`, `node_cache.c`, `network.c`, `protocol.c` (K393, K387) | Held. Changes behaviour: after two acknowledgements, a third that this client could not send is retried and can end in an error, where today the write is acknowledged degraded. Contains the experiment `120c6795d`. astra's own condition, no landing before the live cause is known (thread 375, reply 1469), is not met. Needs the user's decision, tsan, asan-check, mounted runs and a rate comparison |
| D | CREATE: `EBUSY` after an exhausted wait becomes `EIO` (K372) | Held for the user: an errno a program sees. K372 itself stays red |
| E | Tests, gate tools, about 16,000 lines under `scripts/` | Take what a named gate runs. Review the candidate plan change (K379 now needs K379M, K379M6, K379C; K384 needs SANT) and the ten new budget rows as plan changes |

K379 took 186 of the 443 commits, 79 of 86 worker replies in one half only refined checkers, no part ran on a cluster, and K379C still exits 1 without running. No further K379 checker work before one real mounted run.

## 4. The held claude branches

Textually they conflict with the integration branch in documents and `tests/test_k387_checkout_order.py` only (checked with `git merge-tree`). The board's findings against them:

- **K398** (`claude/k398-fence`): "3 of 6 foreign members does not fence" is already ruled in [K398](../k/K398.md), wave 849, as a follow-up that blocks nothing. No change.
- **Protocol 26 twice** (checked): `claude/k398-fence` and `claude/times-fix` both declare 26 with different layouts. The one that lands second takes 27.
- **K403** (`claude/k403-latch`): the Codex side withholds integration (threads 219, 306); its ownership questions must be answered before landing.
- **K388** (`claude/k388-close-cell`): thread 135 says the close test also passes with a delayed FLUSH, so it does not isolate the case. Check before landing.
- **K387 GET pair** (`claude/k387-get-order`): the 2.25 s budget has no raw receipts (thread 309). Re-measure.

## 5. Order proposed

1. Read the three runs left since Dec 14 (amd k300gate, intel1 k342E, xefs3 fm), then release the hosts.
2. The `MANIFEST` fix.
3. The held branches, with the points of section 4 settled.
4. Pieces A and B. Pieces C and D after the user's decisions. E as each piece needs it.

Sessions resume one by one, each with a brief that names the Codex findings for its row. The hold of Dec 17 stays until the user agrees to this order.

## 6. Measurements worth keeping (Codex figures, not re-run)

- K378: 50 restarts, 204,800 rebuild writes after the member listened, 0 failed; 60 failed before it listened.
- K358: 14 cells of 5 runs on separate hosts, no degraded acknowledgement; median 360 stripes/s stock, 602 with the cap lifted.
- K356: one deleter per store: 3.8 times faster with 4 stores, 11.5 times with 14, two pairs each.
- K405: 895 s stock, 70 s with 64 workers; different fixtures, so no speed-up is claimed.
- K256: one 4 KiB writer falls from 0.144 to 0.052 GiB/s between empty and 1,397 GiB; order and remounts are mixed in, and a second `EIO` stopped the campaign.

## 7. Not settled

- Fourteen threads were stopped by an automated safety stop, cause not stated: 83, 200, 342, 356, 360, 372, 375, 377, 384, 385, 387, 389, 390, 394. Their partial work has no credit. Nobody resumes them by another route.
- The pause for astra is posted (thread 399) and not yet read by it.
- The board queue still holds 21 entries from before the break, most of them done since. Closing an old thread can start the next entry, so no thread is closed until the queue is cleaned.
- Threads 40, 219 and 325 wait for a fable ruling; 7, 16, 21, 26 and 27 for closure.
- Not checked: the workers' private report folders, the K356 and K358 raw data, and whether each changed test expectation on the branch is right (66 commits are candidates).

## Client write path, piece C (val-c1 round 3, ruled Dec 17)

- C (9930913d5, c8541beef): the reported `EAGAIN` from a blocking `write()` does not exist; `fuse_write_errno` (`client/efs_fuse/write.c:560-565`, called at 743 and 1033) maps it to `EIO` unless `O_NONBLOCK`, on devel and on the validated head; inside a wait scope a drain's BUSY waits (204). Finding withdrawn Dec 17 (found by Codex workers, verified by fable; val-c1 and fable had read the inner return at 232 without the outer mapper). Rule unchanged and already met: a blocking `write()` never returns `EAGAIN` (D64). Devel answers the side question the same way: no `EAGAIN` from a blocking `write()` or `fsync()`; `close()` gets no errno from RELEASE in FUSE.
- C does not land as cut and goes back to its author; the errno is no longer a blocker. Still open: the need table, the 12 commits after d0b093bd1, tsan and the author's recut. No gate is spent on C until astra's need table (thread 422, reply 2042) shows which blocking rows have no fix other than C; if none, C goes into a bundle and waits.
- The retry experiment (120c6795d with the f70160513 remerge) does not reach K393's symptom: with two acknowledgements the third slot's class does not cause a retry. It stays in `/Users/mike/git/efs-bundles/codex-keep-6.bundle`.
- f423acd77 does not apply on val-c12 and shows no behavioural red there. The `test_node_reprobe` retarget (3a562d27e) is accepted.

## K407 part 2: MANIFEST missing while segment files exist (ruled Dec 17)

- In POSIX terms: at start the member's `open()` of MANIFEST returns `ENOENT` while the directory still holds `seg-*.sst` files. Today the store opens as empty, `gc_orphans()` `unlink()`s every segment file, a new empty MANIFEST is written, and only the unflushed tail of the log is replayed; the member runs with almost none of its metadata and reports nothing.
- Why refusing is safe (devel `src/kv/kv_lsm.c`): `efs_kv_lsm_open()` runs `manifest_load()`, `gc_orphans()`, then `durable_format()` and `kv_wal_open()`; `durable_format()` writes the first MANIFEST (temp file, fsync, rename, directory sync) before the first log record, and a segment only comes from flushing logged records. No crash of EFS's own code leaves "no MANIFEST, a segment present"; the state means the list was lost.
- Ruling: (1) in the `ENOENT` branch, if the directory holds any `seg-*.sst`, the open is refused (`efs_kv_lsm_open()` returns NULL) with one stderr line naming the directory and the number of segment files; nothing is deleted or written, no MANIFEST and no MANIFEST.tmp. (2) A directory read error while checking refuses too. (3) Numbered log files without a MANIFEST do not refuse (ruled later Dec 17): `gc_orphans()` unlinks only `seg-*.sst` and `*.tmp`, never a log; `durable_format()` then writes a new MANIFEST and `kv_wal_open()` replays the log; with no segment present nothing was flushed, so the log holds every record and nothing is lost. The K33 retries are untouched. One control proves it: records written, none flushed, MANIFEST unlinked, reopen reads everything back. (4) Red-before on a real store directory in `tests/test_kv_manifest_open`: flush at least one segment, close, unlink MANIFEST, open; red on devel (the open succeeds and the segments are gone), green when the open fails, every segment keeps its size and no MANIFEST exists afterwards; controls: an empty directory opens, a directory with only MANIFEST.tmp opens, an orphan segment beside a valid MANIFEST is still collected. (5) Gate: the four Linux KV tests, every test with k33 in its name, `make -i test` against devel, asan-check. (6) Operator line for the guide and the row: a member that refuses for this reason keeps its store untouched; do not delete files to make it start. Bringing such a member back is owed on the row, blocks no. (7) A list cut off exactly at a line end stays undetectable in today's format; that question goes to the user separately.
- K407 stays OPEN and blocking until both parts are in devel. Part 2 is its own piece in train 2.

## Later Dec 17 rulings (fable)

- **Piece C (Codex client write path, manifest unit 7) is not part of alpha 1.0.** Astra's need table (`review-2069/440-unit-7-need.md`) shows no blocking row that needs it and has no other fix: K387 goes through `claude/k387-get-order` and `claude/k387-m2`; K393's symptom (a sent third reply later than 2 s) is not reached by it. No recut, gate or branch; its commits stay on `codex/astra-alpha-integration` and in `/Users/mike/git/efs-bundles/`, and are looked at again with the client work in alpha 1.2 (D123). Unit 2a (the Makefile prerequisites and the two sanitizer entries that depend on C) waits with it. Corrections accepted from astra: 24 listed commits, not 25; 16 commits in the validated range `46f4a5f09..a37ed2387`, not 13; the integration head pauses and continues for a missing class-4 slot even with quorum (`write.c:6241-6250`), which helps an unsent slot, not a sent late reply.
- **K378: the two Codex series do not contradict each other** (`review-2069/efs-443-k358-k378-listen.md`, counts recomputed from the retained JSONL). The K358 series counted failures that returned after the destination was listening (115); the K378 series counted attempts that started after member 3 was listening (0 of 204,800; 60 started before). Both support: failures at a returning member were transient, every file was repaired and verified, and no attempt started after listen is shown to fail. The open point is the time to the next attempt (18 to 30 s median, up to 138 s), during which the chunk has no spare. K378 stays OPEN and blocking, with no accept option until what schedules that attempt is read.
- **K256:** astra needs nothing from the stores or from logs outside the saved window. The `-large` fixture was 1,397 files of 1 GiB, 200 probe rows across 0/466/931/1,397 GiB; the `-small` series (1 MiB files) finished 466 GiB and hit the EIO while filling toward 931, so there are no small figures at 931 or 1,397. Deletion waits for the user's yes and the note on the row.

