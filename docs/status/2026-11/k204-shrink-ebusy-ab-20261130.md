# K204: did the wave 169 client change raise the `ftruncate()` `EBUSY` rate? (Nov 30)

Row: [K204](../k/K204.md). Question from the [K209](k209-stuck-publication-20261130.md) series: 8 or 9 of 24 runs with
`EBUSY` on the later trees against 2 of 24 on `442c86344`. **Verdict: not shown.** By the rule fixed before the first
run, 3 of 24 runs on `442c86344` against 7 of 24 on `003062e13`, Fisher two-sided p = 0.29. The direction is the one
suspected; 24 pairs cannot confirm it. Release gate: NOTRUN (an investigation; no fix, no product change).

## In POSIX terms

Mount A has 16 threads, one a file, each `pwrite()` 1 MiB then `fsync()`. Mount B `ftruncate()`s one file after another,
4 KiB off the far end, cutting none of A's bytes (`K208_GAP_S=0.3`). POSIX: both calls succeed. In the affected runs
mount B's shrinks all but stop: `ftruncate()` returns -1 `EBUSY` after about 8 s.

## Trees

`442c86344` (a) and `003062e13` (b, wave 169). Under `src`, `include`, `Makefile` and `deps` they differ in
`src/client/write.c` only (K208: a refused record whose epoch is behind a newer one the client has seen is sent again at
once). So the members run the same source. Built from `efs-base-6ede10a1e.tar.gz` plus
`git diff --binary 6ede10a1e <commit> -- . ':!graphify-out'`, then the same harness files over both
(`scripts/evidence/k209/stress.py` sha256 `111a7a68f1f02c06`, `k208/stuck_resolve.py` `980f4b50aa82bad4`,
`k185/gate_ports.py` `4835d5525c49c9d0`), `make -j16 all tests/faults/efsd libefs.a`, 10 warnings each. Binaries,
sha256 prefixes (`tests/faults/efsd`, `efs-fuse`): a `10d0a348107c26fa`, `8c8e0aa3da71bcec`; b `f53e5cf8ad480a73`,
`dd9198a2a3519edf`. Neither tree has the K209 fix.

## Method

fcstor011 (24 cores, kernel 5.14.0-687.39.1.el9_8, `/tmp` on local md RAID, load 0.00 at the probe before the build),
Nov 30 12:56 to 14:04 UTC. 3 members (`tests/faults/efsd`, no fault switched on, 1 GiB quota) and 2 FUSE mounts on
127.0.0.1, TCP, `EFS_RAFT_DBG` unset, 150 s a run, 16 files. 24 pairs: one run of each tree at the same time, the two
port ranges (19200-19249, 19250-19299) swapped every pair. Rule, in the script's header before the first run: runs with
at least one `ftruncate()` `EBUSY`, a against b, Fisher two-sided p < 0.05; calls per shrink as a second look.

## Results

| 24 runs of 150 s | a `442c86344` | b `003062e13` |
|---|---|---|
| **runs with at least one `ftruncate()` `EBUSY`** | **3** | **7** |
| `ftruncate()` `EBUSY` calls | 18 | 82 |
| `ftruncate()` that returned 0 | 8,091 | 6,534 |
| runs with fewer than 100 shrinks returned 0 | 4 | 7 |
| runs with at least one `fsync()` `EIO` (calls) | 6 (22) | 5 (7) |
| `fsync()` that returned 0 | 173,738 | 236,085 |
| runs ending with a stranded stage | 0 | 0 |

The calls are not independent trials: they come in bursts inside the affected runs, so they are a count, not a test.
The low-shrink runs, shrinks returned 0 / `EBUSY` calls / time of the first one:

| a | b |
|---|---|
| run 5: 39 / 1 / 56 s | run 1: 15 / 11 / 54 s |
| run 6: 47 / 0 / none | run 4: 14 / 12 / 41 s |
| run 9: 26 / 5 / 87 s | run 7: 15 / 12 / 45 s |
| run 19: 15 / 12 / 46 s | run 8: 16 / 14 / 34 s |
| | run 12: 21 / 10 / 57 s |
| | run 13: 14 / 13 / 28 s |
| | run 20: 22 / 10 / 46 s |

## What follows, and what does not

* The state does not need the wave 169 change: a run 19 has it on `442c86344` (15 shrinks, 12 `EBUSY`, the first three
  8.3 s apart), as b's affected runs do.
* Observed, not tested: b's seven low-shrink runs all have 10 to 14 `EBUSY`; three of a's four have 0, 1 and 5.
* `fsync()` returned 0 about 36% more often on b (more on b in 22 of the 24 pairs). That more publications beside the
  shrinker bring the state on more often is a guess: what the refused `ftruncate()` waits on was not read.
* Since the question's own condition (the change is the rise) is not met, no cause is named.
* Both sides repeat their earlier counts roughly: `442c86344` 2 of 24 in the K209 series, 3 here; with the client change,
  8 and 9 of 24 on the later trees there, 7 here.

## Reproduction

On the test host, after building the two trees into `/tmp/efs-k204-11/a` and `b` with a private libfuse under
`/tmp/efs-k204-11/fuse` (as the K201 driver note: copy `~/efs-deps/libfuse`, rewrite `prefix` and `libdir` in
`fuse3.pc`):

```bash
SCREENDIR=$HOME/.screen screen -dmS k204-ab bash $PWD/scripts/evidence/k204/ab_ebusy.sh 24
```

```bash
python3 scripts/evidence/k204/ab_ebusy_sum.py
```

Cleanup: remove `/tmp/efs-k204-11`.

## Limits

One host; each run shares it with the run of the other tree, so each arm loads the other. TCP only; RDMA, 6 or more
members, separate hosts NOTRUN. Debug logging off, so the member logs do not say why a shrink was refused. A pass or
fail answer needs a new paired series with its size and rule fixed first (not more runs added to this one); from 12.5%
against 29%, about 94 pairs, about 4.5 hours, for 80% power.

Raw logs: fcstor011 `~/efs-artifacts/k204-ebusy-ab-20261130/` (`SHA256SUMS`, sha256
`370ec6369095bc6cd190d390f5d16f7c64a50cbc06b7bd5c81e7746d2896af65`; `PRUNED.txt`): build and run logs of all 48 runs, the
logs of the 14 runs with a failed call; member stores removed. The run tree `/tmp/efs-k204-11` was deleted.
