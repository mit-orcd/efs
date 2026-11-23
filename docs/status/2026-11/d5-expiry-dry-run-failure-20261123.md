# d5-expiry in V2's loopback-3 dry run: the failure was a POSIX flock case, not expiry (Nov 23, Task S3)

**Purpose:** explain the `d5-expiry` FAIL of V2's `loopback-3` dry run (finding 5 of the [run map](stage2-run-map-20261122.md), item D5), and say whether it still fails on the wave 117 tree.
**Verdict:** **FAIL explained, not reproduced: NOTRUN as a regression gate.** The gate failed in its last step, the POSIX core suite that it runs on the expiry-on cluster, on the case `flock_second_fd_exclusive`. All 79 expiry checks before it passed. The symptom is the K146 signature (EAGAIN on a free flock). It did not recur in 14 of 14 runs on the wave 117 tree (which has the K146 fix) nor in 14 of 14 on V2's candidate, at host load 2 to 48. So this page cannot show that the fix removed it. No harness defect found; no change to expiry code or to any script.
This page changes no K row, ledger line, checklist item or status README; the coordinator owns them.

## The original failure (V2, read only)

Source: `~/efs-artifacts/v2-tcp-dry-20261122/ct3/gates/d5-expiry/` on node9900 (`07-d5-expiry.log`, `result.json`). Candidate `65cc5b54f`, topology `loopback-3`, host load 17 to 33 (`timing.tsv` of the run: 32.6 at the end of the topology).

- Gate result: `FAIL`, exit 1, 132.8 s. `fixture.checks` = `PASS 79, FAIL 1`.
- The expiry phases (policy off, then on/off/on, lifecycle, restarts, member and leader loss, reclamation) completed. The failing line is the one POSIX case:
  `FAIL flock_second_fd_exclusive        BlockingIOError: [Errno 11] Resource temporarily unavailable`
  and `POSIX suite: 217/218 pass, 1 fail, 0 skip, 0 notrun`.
- `tests/live/gc_reclamation.py:826` runs `tests/posix/posix_suite.py` with `check=True`, so one failed POSIX case fails the gate (`CalledProcessError ... returned non-zero exit status 1`).

## What the gate asserts

`scripts/qualify.py` `b_d5` runs `tests/posix/posix_expiry.py --suite expiry`, which runs `tests/live/gc_reclamation.py --expiry --expiry-only` on its own four-member TCP cluster (D43): expiry policy off by default, on/off/on at runtime, folder coverage, lifecycle, restarts, member and leader loss, physical reclamation; then the POSIX core suite (218 cases) with expiry on. The case that failed, `tests/posix/posix_suite.py:3077`, takes `flock(LOCK_EX|LOCK_NB)` on fd 1 and expects EAGAIN on fd 2 of the same file. A `BlockingIOError` escaping the case is not the expected EAGAIN of the second lock (that one is caught): it comes from a lock call on a **free** lock (fd 1's first lock, or the unlock in `finally`).

## Why this is K146, by the record

[K146](../k/K146.md) (client flock release and the 16-position identity window): "a non-blocking or unlock flock that met a full 16-position identity window got BUSY and answered EAGAIN" on a free lock. The row lists the `d5-expiry` mount among the places it was seen, and the [Z3 page](k120-k146-flock-20261122.md) names `flock_second_fd_exclusive` with `flock_unlock_on_close` and `flock_two_proc_exclusive` as its three signatures. V2's candidate `65cc5b54f` does not contain the fix `f0536ad1f` (`git merge-base --is-ancestor f0536ad1f 65cc5b54f` fails); wave 117, this branch's base, does. I did not find or read the server line that returned BUSY here; the match is by symptom and case name.

## Rerun table

Build: `git archive` of each commit (without `graphify-out`; the old tree also without `docs` and `results`), built on node9900 with `make -j16 efsd efs-fuse efs-mgmt EFS_GIT_ID=<commit> EFS_GIT_DESCRIBE=... EFS_GIT_BRANCH=...` (`efsd --version` shows the commit), gcc 11.5.0, kernel 5.14.0-687.39.1.el9_8, Python 3.9.25, libfuse `/data1/efs/deps/libfuse`, TCP loopback, TMPDIR `/tmp/efs-s3-tmp`. Each run: `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate <commit> --gates d5-expiry --work W --out O` (ports as the script below). Verdict = the gate's own `result.json`/log line; the driver's overall exit is 3 (NOTRUN) in every run because only one gate is selected.

| set | tree | runs | load (1-min average) | PASS | FAIL | time per run |
|---|---|---|---|---|---|---|
| A, serial | `fd14c1cf3` (wave 117) | 6 | 1.8 to 8.1 (start/end) | 6 | 0 | 129 to 131 s, 81 checks each |
| B, serial | `65cc5b54f` (V2's candidate) | 6 | 2.0 to 10.2 | 6 | 0 | 133 to 137 s |
| C, 4 at once | old, then new | 4 + 4 | 1.7 to 8.4 | 8 | 0 | about 2.3 min |
| D, 4 at once + 40 `yes` burners | old, then new | 4 + 4 | 32 to 48 (1-min), 24 to 32 (5-min) | 8 | 0 | about 2.3 min |

Totals: wave 117 tree 14 of 14 PASS; candidate `65cc5b54f` 14 of 14 PASS; 0 failures of 28. The set D load is above V2's 17 to 33; it is CPU load (192-core host), V2's was a mix of other sessions' builds and clusters.

Not run: load made of disk I/O or of other EFS clusters; more than four gates at once; a run beside the other three gates of V2's chain.

## Classification

**Not an expiry defect, not a gate-script defect, not reproduced.** The expiry phases passed in V2's run and in all 28 of mine (81 PASS each). The one failing check lives in the POSIX suite and matches K146. Whether it is "load only" is not shown: the old candidate passed at load 48. Whether the K146 fix removes it is not shown either (no run failed on the old tree). K146's own account says it failed 4 of 10 in the seven-client harness; the single-mount `d5-expiry` mount failed once in V2's set, so the rate here is low, and 14 clean runs of the old tree are consistent with a per-run rate below about 20% (95% bound), no more.

No harness fix was made: nothing in the check or its timing was found wrong. No reproducer for a product defect exists, so there is nothing to hand to the coordinator for K161's functions.

## What is not verified

- That the K146 fix removes this failure (the failure was not reproduced on the unfixed tree).
- Which call raised the `BlockingIOError` in V2's run (V2's log has the exception text only).
- Behaviour on fstor007, over RDMA, or with 6 or 9 member driver clusters beside the gate.
- `make test`, `make test-long` and the sanitizer lanes (no product code changed).
- The wave 117 tree on the host lacked `graphify-out` (not used by the build or the gate).

## Reproduction

On node9900 (or any host with the libfuse prefix): upload `git archive --format=tar.gz <commit> -- . ':(exclude)graphify-out'`, `tar -xz`, then

```
export TMPDIR=/tmp/efs-s3-tmp EFS_FUSE_PREFIX=<libfuse prefix>
make -j16 efsd efs-fuse efs-mgmt EFS_GIT_ID=<commit> EFS_GIT_DESCRIBE=<9 digits> EFS_GIT_BRANCH=<branch>
python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 \
  --candidate <commit> --gates d5-expiry --work /tmp/efs-s3-w1 --out /tmp/efs-s3-o1 \
  --port-base 21340 --private-port-base 21300
```

Set C and D start four of these at once with distinct `--port-base` and `--private-port-base` (23100, 23200, 23300, 23400 and 22900 plus the same offset). Set D first starts 40 `timeout 900 yes > /dev/null`. Cleanup: kill the burners by exact pid, `~/bin/edelete --force --delete` the work and source trees. Record `uptime` before and after each run.

Raw logs (not in Git): `~/efs-artifacts/s3-20261123/` on node9900 (`run*.log`, `old*.log`, `par-*.log`, `hot-*.log`, `*.tsv`, `r*.result.json`), `SHA256SUMS` of the logs and tsv files has sha256 `3d25a8c47c3660397cb698929ff6aefc09223d19719240ddf41bddbfbd4c9ed5` (the `r*.result.json` copies were added after it). `efsd` sha256 on node9900: `404bc9c5…bd44d` (wave 117 tree), `2f971b90…7d37` (`65cc5b54f`). Work and source trees deleted.
