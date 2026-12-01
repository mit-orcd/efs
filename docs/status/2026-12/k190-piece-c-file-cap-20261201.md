# K190 piece C, step 1: a REPORT carries at most 768 records of whole files, and the unmount waits (Dec 1)

Rows [K230](../k/K230.md) (many-file drain) and [K190](../k/K190.md), piece C of the
[design](k190-piece3-design-20261201.md). **Verdict: PASS for what was run (unmount of 512 to 1,300 files, 3 members on
one host, intel2). Not run: fsync()/close() at these sizes, the shared PREPARE/DECIDE waves, a gate, TSan, a second
host.** K230 stays open: the drain is not faster (below).

Tested source: branch `claude/k190-piece-c`, head `fcd269546` (devel `05aab9b0c` merged; code commits `62a1c5a02`,
`20b65f6b3`, `cdac704cd`, `0643fa5b4`). Baseline: devel `05aab9b0c` built the same way (`make efsd efs-fuse efs-mgmt`,
3 warnings each).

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
3. `efs_client_report_idle()` and the unmount loop (`efs_fuse/main.c`): OK from the REPORT counts only when nothing is
   dirty and no REPORT is in flight; otherwise the loop retries for up to 60 s and ends with `UNMOUNT DATA LOSS`.

## Answers to the review

- **Single-chunk files** (no units) are not capped by this code. Measured on the first-form head (`cdac704cd`): 4,096 and
  10,000 files of one chunk drained in 3.4 to 11.6 s, no failed REPORT, none over 8 s, all files read back (devel
  likewise). Their REPORTs stay small (largest 374 records) because writes of one chunk are reported as they land.
- **fsync() and close()** run on their own inode (`only_ino` non-zero), wait for the inode's slot and publish what
  accumulated; they do not join a whole-mount REPORT and an errno comes from their own run (code read; not run at these sizes).
- **Starvation:** files are taken in inode order, so under writes that re-dirty more than 768 records of low inodes
  between REPORTs, the highest inodes of the background path wait. Bounded only by fsync(), close(), the 4,096-operation
  kick and the unmount, which all take the file whatever its position. Not fixed here; a cursor would.
- **Owed tests:** the unit cases cover the cap (record count, a file once, the first file above the cap, 6 mutants killed),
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

## Proposed row text (not edited)

K230: "Piece C step 1 (`fcd269546`): REPORT capped at 768 records of whole files, 8 s per held round of a whole-mount drain
after progress, unmount waits until nothing is dirty or in flight. intel2, 10 drains of 512 to 1,300 files: 0 files short,
0 expired send budgets (devel 6 of 10). Found on devel: the unmount took OK from a REPORT that skipped files in other
REPORTs' hands, and lost them silently (2 of 16 runs short). Owed: waves, fsync()/close() at size, gate case."
