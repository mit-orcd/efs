# K190 piece C, step 1: a REPORT carries at most 768 records of whole files, and the unmount waits (Dec 1)

Rows [K230](../k/K230.md) (many-file drain) and [K190](../k/K190.md), piece C of the
[design](k190-piece3-design-20261201.md). **Verdict: PASS for what was run (unmount of 512 to 1,300 files, 3 members on
one host, intel2). Not run: fsync()/close() at these sizes, the shared PREPARE/DECIDE waves, a gate, a second host.** K230 stays open: the drain is not faster (below).

Tested source: branch `claude/k190-piece-c`, devel `756cbaa71` merged. The intel2 drain series of the first table ran
on `fcd269546`; the second (below) on the merge with devel `fde2d658a`; the mounted cases and the checks on the head named
under "Checks on the final head". Baseline: devel built the same way (`make efsd efs-fuse efs-mgmt`, 3 warnings each).

## What a program sees

A mount stops (`SIGTERM`, unmount) while 1,024 or 1,300 files, each written by one multi-chunk `write()`, are not yet
published. The stop returns at once in both trees; what differs is whether another mount `read()`s the files back.

**Defect found on the way, present on devel:** the unmount's first whole-mount REPORT returned OK about 1 ms after it
began, because every dirty file was already in the hands of background REPORTs and a whole-mount REPORT skips files in
flight. The unmount loop took that OK as "drained" (`drc=0 mrc=0` in the trace) and went on to shut down. The
background REPORTs then failed (`report-sync-fail ... rc=-13`, send budget over) or held files back and re-marked them;
the shutdown's last REPORT (result ignored) did not finish them. Nothing was logged as `UNMOUNT DATA LOSS`. Result: a
later `read()` of those files returned fewer bytes than were written, with no errno at the writer. Seen on devel in 2 of
16 runs of the reproduction series (287 files short, 1 `EBUSY`; 2 files short, 1 `EBUSY`), and in 5 of 8 runs with the first form of
the cap (files held by the cap are re-marked and nothing asked again).

| intel2, 3 members, 1 host | Devel `05aab9b0c` | Head `fcd269546` |
|---|---|---|
| runs (1,024 and 1,300 files, 3 chunks; 512 files, 8 chunks) | 10 | 10 |
| files short at `read()` back | 0 | 0 |
| client send budget expired ("outcome not known") | 6 of 10 | 0 of 10 |
| largest REPORT, records | 1,116 to 2,982 | 768 |
| drain time | 11.6 to 22.4 s | 11.8 to 22.1 s |

Earlier series on the same host, kept in the archive: cap alone 5 of 8 runs short; cap with per-round 8 s only 6 of 6
clean (before the shared-hands defect was understood, so luck-dependent). The final series is the one above.

## Changes

1. `report_units_shape`: a REPORT takes the records of whole files up to 768, the first file always (`REPORT_UNIT_RECORDS_MAX`);
   the rest are held for the next REPORT. A background REPORT that held files for the cap enqueues the next one
   (`t_shape_capped`, `meta_flush_enqueue_in(0, 10)`); a sync caller runs the next round itself.
   Derivation: a unit's sets are decided within 5 s of the REPORT's mint (K219); on intel2 a REPORT of 768 records took
   3.1 to 4.2 s (4 to 5 ms a record; fcstor009 0.6 ms). The earlier count of files (256) was wrong for files of many
   chunks (4,096 records for 256 files of 16 chunks).
2. `report_dirty_ino_complete`: a whole-mount REPORT with no deadline gets 8 s for each held round, only after a round
   that applied records; a round that applied nothing ends the attempt (D64). A caller with a deadline or one file is
   unchanged.
3. The unmount drain (`efs_fuse/main.c`, `efs_client_drain_wait` in `write.c`): each attempt runs in a wait scope, as
   fsync() does since wave 226, so a REPORT of it ends one no-progress budget (30 s) after the last record the store
   acknowledged, not after a fixed 8 s that a slow but healthy store passes (D64). After each attempt the loop asks whether
   the mount is drained: nothing dirty, no REPORT in flight. If REPORTs are in flight it waits for a slot to be released
   (`pub_cv`, which every release broadcasts); if none is, it runs the next REPORT, after at most 200 ms when the last
   one failed (the wait begins at the current `pub_cv` generation, so a release before the call is not a wake: review
   found a busy loop there). It gives up when the files not stored (dirty plus the snapshots of REPORTs in flight) and
   the chunks not put have not gone down for 30 s; REPORTs that re-mark do not count as progress. No fixed 60 s, no sleep.
4. One statement of loss, after `efs_client_shutdown()`, whose last whole-mount REPORT (`efs_client_stop_meta_flush`; it
   now also runs when only the metadata flag is set) is no longer ignored. The line `UNMOUNT DATA LOSS: <N files not
   stored after the last REPORT, K chunks never put, metadata not published> (<why>)` is printed when the last REPORT left
   files in the table or metadata unpublished, or the drain gave up with chunks never PUT; the stop is then unclean. If the
   drain gave up and the last REPORT stored the rest, the information line "the drain gave up ... the last REPORT stored
   what was left" is printed and the stop is clean: line and status say the same in all four cases (files left; chunks
   never put with the last REPORT OK; metadata only; gave up but all stored). A failed last REPORT with nothing left in the
   table claims no count.

**What `umount(2)` returns:** 0 in every case. efs-fuse's destroy runs after the kernel has unmounted, so neither a
failed drain nor a loss reaches the caller of `umount`. The daemon's log line is the signal for a loss. The daemon's
exit status is 1 when the unmount was unclean only if efs-fuse is stopped through `umount(2)` or `fusermount`; after
`SIGTERM` it is 15 whether or not data was lost, so the mounted test's `exit=15` proves nothing and `data-loss=` and
`read=` are its checks.

## Answers to the review

- **Single-chunk files** (no units) are not capped by this code. Measured on the first-form head (`cdac704cd`): 4,096 and
  10,000 files of one chunk drained in 3.4 to 11.6 s, no failed REPORT, none over 8 s, all files read back (devel
  likewise). Their REPORTs stay small (largest 374 records) because writes of one chunk are reported as they land.
- **The cap counts only records of files with units.** Files without units and records outside units always go, so a
  REPORT can exceed 768 records. Largest seen with 10,000 single-chunk files on intel2: 374 records, 3.4 to 11.6 s for
  the whole drain, no REPORT near 8 s; other shapes (many plain records dirtied at once) are not measured and could pass
  8 s at 4 to 5 ms a record from about 1,600 records. Follow-up, not in this change.
- **fsync() and close()** run on their own inode (`only_ino` non-zero), wait for the inode's slot and publish what
  accumulated; they do not join a whole-mount REPORT and an errno comes from their own run (code read; not run at these sizes).
- **Starvation:** files are taken in inode order, so under writes that re-dirty more than 768 records of low inodes
  between REPORTs, the highest inodes of the background path wait. Bounded only by fsync(), close(), the 4,096-operation
  kick and the unmount, which all take the file whatever its position. Not fixed here; a cursor would.
- **Mounted cases** (`tests/test_k190_unmount_hold.py hold|slow|loss`; only `hold` is in `make test-long`, with one
  budgets row; `slow` and `loss` are run by hand, alone on intel2 56.7 and 37.8 s, and this page is their record). The fault client (`tests/faults/fullwait-client`) takes
  `EFS_FAULT_REPORT_HOLD` `<ms> <n> [<slow>]`.
  - `hold`: the first background whole-set REPORT keeps 800 files (one 3-chunk `write()` each) for 4 s and fails, the
    first synchronous REPORT after it fails; SIGTERM follows the hold line at once. Head: all 800 read back whole, no
    loss line, the drain did not give up; 8 copies at once on intel2 42.6 to 51.1 s (budgets row 65 s at first; 15 s since wave 237, whose gate hosts took 10.3 s). Red on the old
    unmount (devel `fde2d658a`'s `main.c`, the same hooks): 3 of 3 runs short (471, 619, 361 of 800); 2 of 4 at 500 files and
    4 s were whole, and a 2.5 s hold at 500 files was whole 3 of 3, so 800 files and 4 s are the least that is red. On
    plain devel's whole tree the hook does not exist and the driver stops with "no background REPORT took the files".
    Independent witness (facts session, 1,024 files, 10 s hold): devel `fde2d658a` with the hooks short in 5 of 11 runs,
    `a0028bc2a` 0 of 11, `b28cf6bf1` 0 of 11; throttled members (768 records in 11 to 16 s): devel `dbe85425c` 4 of 8
    short, `b28cf6bf1` 0 of 8. Their forced hold on devel `dbe85425c` itself was whole 0 of 22: the unmount of devel
    changed since `fde2d658a` or their hook differs; the red proof above is the old `main.c`.
  - `slow`: every synchronous whole-mount REPORT takes 14 ms for each record before it is sent (a REPORT of 768 records
    takes 10.7 s, over 8 s). Head: 1,024 files read back whole, no loss line, the drain did not give up. The same head with
    the wait scope removed from `main.c`: 313 of 1,024 short, `UNMOUNT DATA LOSS` once, 84.6 s (4 REPORTs of over 8 s
    failed). The delay is a client-side sleep before the send, so the deadlines see a slow store; the store is not slow.
  - `loss`: every REPORT after the hold fails: the drain gives up after 30 s and one `UNMOUNT DATA LOSS` line is printed,
    files read back short (37.8 s).
- **Unit case** `tests/test_k190_drain_wait.py` (real `progress.c`): a failed attempt with nothing in flight takes one
  REPORT per wake (10 calls in 1 s at a 100 ms retry; the mutant without the generation line made 5,000 calls in 3 ms),
  a call with a REPORT in flight returns at its slot release (304 ms against a 5 s budget), BUSY at the budget, OK when idle.
- **First file above the cap:** unit case with a file of 832 records (13 units): it goes alone and whole, the next file
  is held (mutant without the first-file guard killed).
- **Owed tests (earlier):** the unit cases cover the cap (record count, a file once, the first file above the cap, 6 mutants killed),
  the no-progress end and the per-round 8 s (K171 deadline harness, mutant killed), and the held-file kick (flag and
  source). The unmount loop (Linux-only) has source checks plus the live series; no deterministic harness of a later round
  failing at unmount exists.

## Not improved

The drain still takes 11 to 22 s: REPORTs run one after another. Shared PREPARE/DECIDE waves and piece D shorten it.

## Environment and reproduction

intel2 (Linux x86_64, 8 cores, Python 3.12), 3 members and one writer mount on the host, TCP, buffered I/O,
`K190_ONE_WRITE=1`, 16 writer threads, 128 KiB chunks, `EFS_RAFT_OBS=1`, ports 19600 to 19699.

```
git archive 05aab9b0c | tar -x -C old; git archive fcd269546 | tar -x -C new2   # both to ~/efs-k190-c on the host
(cd old; make -j8 efsd efs-fuse efs-mgmt); (cd new2; make -j8 efsd efs-fuse efs-mgmt)
bash run2.sh 4 stop:1024 stop:1300; K190_CHUNKS=8 bash run2.sh 2 stop:512
```

`run2.sh` is `scripts/evidence/k190/run_drain_pair.sh` with the tree names `old` and `new2`. Cleanup: `edelete --force --delete`
on the tree. Driver: `scripts/evidence/k190/many_files.py`.

Raw output is outside Git, on the author's Mac in `~/efs-artifacts/k190-20261130/`: `drain-c4.tar.gz` (cap alone and
a trace build, sha256 `d26221ed2f82e664f0adceb31bac30d12426f564142e6fcaae936e3e4e79bd89`) and `drain-c5.tar.gz`
(final series and the earlier ones, sha256 `4bcf358a5927d7dbb2410e187c7d4103457dbb647868756221c19c48611ec55f`).
The traces that located the defect used a temporary `fprintf` at the unmount loop and at the entry and exit of
`report_dirty_ino_complete`; they are not committed.

## Limits

- One host and one load; 10 runs each; intel2 costs 4 to 5 ms a record.
- The 768 is derived on intel2; on a slower host a REPORT of 768 records may still pass 5 s.
- The no-loss result rests on the runs above plus the code argument; the defect is intermittent.

## How this meets K171 step 3 (devel `756cbaa71`, merged)

Step 3 puts the waits of a call in a wait scope on progress: one B after the last progress, and a wait in a queue leaves
the call the rest of that B. The unmount drain is now under that rule itself: `efs_fuse_destroy` enters a wait scope
around each attempt (the first form had none, so each attempt was cut at 8 s plus the 8 s resolve allowance, and review
showed a slow but healthy store losing files after 30 s). In the scope `applied` is set, so a whole-mount REPORT keeps
step 3's rule: it fails one B after the last record the store acknowledged. The extra rules of this change
(no-progress end of a round, per-round 8 s in `report_dirty_ino_complete`) stay for a whole-mount REPORT with no scope
and no deadline (other callers of a whole-mount REPORT); the shutdown's last REPORT is in a wait scope too. Across attempts
`efs_client_drain_wait` gives up B = 30 s after the last time the files not stored (or chunks not put) went down; a REPORT
that fails and re-marks is not progress in either.

## With K231 piece 3 (devel `ec752fca7`, merged)

A whole-mount REPORT now holds the records of a file with no size record and returns EIO
([page](k231-renamed-over-open-20261201.md), "Whole-mount sync and unmount"). In the unmount drain that EIO is a failed
attempt (`failed` in `efs_client_drain_wait`): it waits at most 200 ms for a slot release and runs the next REPORT, which
sizes the file. The drain gives up only 30 s after the files not stored (dirty plus in a REPORT's snapshot) and the chunks
not put last went down, not after K231's 60 s of rounds; a file that stays unsized for 30 s while nothing else is
stored ends in the loss line with the count of files left, which is the truth. The conflict was only the thread-local
declarations of the sliced harnesses and the concern map; no source line of either change was edited.

## Checks on the final head

Merged with devel `ec752fca7` (head `ab1284bb2`), intel2: build rc 0, `make -k test` rc 0, `hold` PASS, `make tsan-check` VERDICT PASS
(103 run, 0 failed, 781 s), `make asan-check` VERDICT PASS (118 run, 0 failed, 598 s). Mac: docs-check, gen_settings,
gen_diagnostics, code graph rebuild and `tests/test_code_graph.py` pass. The paragraphs below are from earlier heads.

Drain series on the merged head (intel2, 3 runs of 1,024 and 1,300 files, 3 chunks, devel `fde2d658a` against head): files
short at `read()` back 0 of 6 and 0 of 6; client send budget expired 4 of 6 on devel, 0 of 6 on the head; largest REPORT
2,166 to 2,793 records on devel, 768 on the head; drain 10.3 to 19.1 s on devel, 12.5 to 21.6 s on the head (not faster).
Raw: `~/efs-artifacts/k190-20261130/drain-final.tar.gz`, sha256 in the hand-over note.

Head `3f177d4db` (devel `dbe85425c` merged, the three review fixes in), intel2, one run each: build rc 0; the mounted
cases `hold`, `slow`, `loss` PASS; `make -k test` rc 0; `make tsan-check` VERDICT PASS (103 run, 0 failed, 780 s);
`make asan-check` VERDICT PASS (118 run, 0 failed, 603 s). Raw logs outside Git: `~/efs-artifacts/k190-20261130/k190-final-logs.tar.gz`
(sha256 5e93a8d9e7ab1014c431e3e12e7b3df91345c8df12317b0f94ed002b20123a39). Earlier heads: `7cf8ce74c` passed the same set except ASan and the review fixes.
Independent witness (facts session, K234, intel2): devel with only the hold hooks read short in 5 of 11 runs (213, 818,
682, 850, 837 of 1,024 files short, no loss line); `a0028bc2a` 0 of 11; a rerun on `3f177d4db` is theirs to report.

## Stale text for the lead

K230's owners line says "a cap of 256 such files per report"; it should say "a cap of 768 records of whole files per
report, and an unmount that waits for REPORTs in flight". The design page ([k190-piece3-design-20261201.md](k190-piece3-design-20261201.md),
line 117) still says 256 files with two or more records; it is the design, left as written.

## Proposed row text (not edited)

K230: "Piece C step 1 (`fcd269546`): REPORT capped at 768 records of whole files, 8 s per held round of a whole-mount drain
after progress, unmount waits until nothing is dirty or in flight. intel2, 10 drains of 512 to 1,300 files: 0 files short,
0 expired send budgets (devel 6 of 10). Found on devel: the unmount took OK from a REPORT that skipped files in other
REPORTs' hands, and lost them silently (2 of 16 runs short). Owed: waves, fsync()/close() at size, gate case."
