# K190 piece C, step 1: a REPORT carries at most 256 files (Dec 1)

Rows [K230](../k/K230.md) (many-file drain) and [K190](../k/K190.md), piece C of the
[design](k190-piece3-design-20261201.md). **Verdict: PASS for what was run (unmount drain of 1,024 and 1,300 files,
3 members on one host, intel2, 3 rounds). Not run: fsync()/close() cases at these sizes, the shared PREPARE/DECIDE
waves, a gate, TSan, fcstor009, more than one host.** K230 stays open: the drain is not faster (below).

Tested commit `20b65f6b3` (cap `62a1c5a02`, deadline change `20b65f6b3`), which holds devel `e6d3a2457`. Baseline: devel
`e6d3a2457` built the same way. Both: `make efsd efs-fuse efs-mgmt` on intel2, 3 warnings each.

## What changes for a program

A mount stops (`SIGTERM`, unmount) with 1,024 or 1,300 files each holding one multi-chunk `write()` that is not yet
published.

| | Devel | This commit |
|---|---|---|
| largest REPORT, records | 1,068 to 2,259 | 768 |
| REPORTs of 8 s or more at a member | 1 of 10 runs | 0 of 6 runs |
| client send budget expired ("outcome not known") | 3 of 10 runs | 0 of 6 runs |
| `read()` back on another mount, bytes short | 0 of 10 | 0 of 6 |
| drain time (`sync_s`) | 14.0 to 23.6 s | 13.1 to 21.9 s |

No errno is returned to an application by this path (the unmount has none to return); an unpublished file is what
the last row counts. Nothing is stored differently: the same records go in more, smaller REPORTs.

## Two changes

1. `report_units_shape`: a REPORT takes the units of at most 256 files, each file whole; the other files are held and
   go in the next REPORT (`REPORT_UNIT_FILES_MAX`). Before: one REPORT of any number of files. Unit test: 300 files,
   6 of 6 mutants killed (`tests/test_pub_units.py`).
2. `report_dirty_ino_complete`: **found by the first intel2 series.** With only the cap, 2 of 4 runs ended with 55 and
   36 files short at read-back and `report-sync-fail ... stage=report-retry rc=-13` (`EBUSY`). The drain is
   whole-mount (`only_ino` 0) and has no outer deadline, so every held round shared the first 8 s; 5 REPORTs of
   about 4 s did not fit. A whole-mount REPORT without a deadline now gets 8 s for each held round; a caller with a
   deadline, or for one file, is unchanged (K171 test kept, one case added, mutant killed).

## fsync() and close() (K230's first owed question)

Read from the code, not run at these sizes: `fsync()` and `close()` call the REPORT with their own inode (`only_ino`
non-zero). They take that inode's slot, wait if a whole-mount REPORT has it in flight, then publish what accumulated.
They do not join the whole-mount REPORT, so an errno they get comes from their own run under their own deadline.

## Not improved

The drain still takes 13 to 22 s: the REPORTs follow each other and each costs about 4 s per 768 records on intel2.
The cap bounds one REPORT, not the sum. Piece C's shared waves and piece D are what shorten it; these numbers are the
before for them.

## Environment and reproduction

intel2 (Linux x86_64, 8 cores, Python 3.12), 3 members and the writer mount on one host, TCP, buffered I/O,
`K190_ONE_WRITE=1`, 16 writer threads, 3 chunks of 128 KiB per file, `EFS_RAFT_OBS=1`, ports 19600 to 19699.

```
git archive e6d3a2457 | tar -x -C old; git archive 20b65f6b3 | tar -x -C new   # copy both to ~/efs-k190-c on the host
(cd old; make -j8 efsd efs-fuse efs-mgmt); (cd new; make -j8 efsd efs-fuse efs-mgmt)
bash run.sh 3 stop:1024 stop:1300      # script below; old and new alternate, one case per command, 290 s timeout
```

`run.sh` is `scripts/evidence/k190/run_drain_pair.sh` (committed with this page). Cleanup: it kills what it started under
its tree and unmounts; remove the tree with `edelete --force --delete`. Case driver: `scripts/evidence/k190/many_files.py`
(its header describes the output line).

Raw output is outside Git: `~/efs-artifacts/k190-20261130/drain-c4.tar.gz` on the author's Mac, sha256
`d26221ed2f82e664f0adceb31bac30d12426f564142e6fcaae936e3e4e79bd89` (first series, with the cap alone, in `prev/`).

## Limits

- One host, one load; intel2 costs 4 to 5 ms per record, fcstor009 about 0.6 ms, where devel does not fail either.
- 6 runs each; the table's counts are small. The result that matters is that the cap with the deadline change
  reproduced no failed REPORT and no short read.
- The first series (cap alone) failed in 2 of 4 runs; it is evidence for change 2, kept in the archive.

## Proposed row text (not edited)

K230: "Piece C step 1 (cap of 256 files per REPORT and 8 s for each held round of a whole-mount drain), `20b65f6b3`: on
intel2 0 of 6 drains of 1,024 or 1,300 files had a failed REPORT or an expired send budget (devel 3 of 10); the drain
still takes 13 to 22 s. Owed: shared waves, fsync()/close() cases at these sizes, a gate case."
