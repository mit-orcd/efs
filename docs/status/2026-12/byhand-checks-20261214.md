# By-hand cases behind VERIFIED blocks-alpha rows: three runs each on devel (Dec 14)

Rows: K106, K126, K128, K189, K190, K220, K234, K235, K249, K253, K262. Purpose: each of these rows rests on a case
that no gate group runs; K211 had one and regressed unseen (K388). Release gate: NOTRUN (case results and a placement
proposal; no product change).

**Verdict: ten cases pass 3 of 3. K220's `mount_check.py --check` fails 3 of 3 on devel (a regression, now
[K392](../k/K392.md); passes on candidate 1).**

## Tested builds and hosts

- devel `fa49460a7` (release tree; for K249 a second tree built `make EFS_FAULTS=1 all tests/faults/efsd`), candidate 1
  `de9775ccc` for the red case. Source copied with `git archive`; `make all efsd efs-fuse efs-mgmt tests/faults/efsd`; private libfuse 3.18.3
  (candidate 1 built the same version in its own `deps/`).
- `amd` (32 CPUs, Ubuntu 26.04, kernel 7.0.0-44, login `amd_efs`): stores in `/data1/efs/runs/<run>/stores`.
  sha256 prefixes: `efsd` `8fc3c007a8b4a742`, `efs-fuse` `46f17493c20083b1`, `tests/faults/efsd` `e9ca0157382c0136`;
  fault tree `efs-fuse` `caa93ee3a719fac5`, `tests/faults/efsd` `500f6a673b3da7bc`; candidate 1 `efsd` `44f8326250aa9850`, `efs-fuse` `e2c99dce2d968cb5`.
- `fcstor005` (24 CPUs, EPYC 7402P, RHEL 9.8, Python 3.9): stores in `/data1/05`, mounts under `/tmp/efs/mounts`.
  `efsd` `c71678cb6cc560db`, `efs-fuse` `3aa0ea7602b88e07`, `tests/faults/efsd` `e5370c7d84de7768`.
- `efs3` (aarch64 VM, Fedora 42) for K253; `efs1` for the uid 0 cell of K392.
- Every cluster: three members (six where the case says) on one host, TCP loopback, buffered FUSE.

## Results, devel `fa49460a7`

| Row | Case (from the repository root of the built tree) | Host | Runs | Result |
|---|---|---|---|---|
| K190 | `python3 scripts/evidence/k190/extend_shapes.py SHAPE` for `mib chunk async unit overlap rewrite`, 100 files of 8 MiB each | amd | 3 of each | PASS: 0 files with zeros, no errno, every final read equal |
| K262 | `python3 tests/test_k262_same_mount.py` | amd | 3 | PASS: 0 torn of 5,770 / 12,547 / 5,886 reads |
| K235 | `python3 scripts/evidence/k235/owner_reuse.py 1000` | amd | 3 | PASS: 0 of 1,000 rounds still locked after 3 s. The lock-owner counts need the uncommitted `K235TRACE` line and were not taken |
| K128 | `python3 tests/test_k128_writer_stall.py` | amd | 3 | PASS: 0 failed `utimensat()` of 200; writer at 0.52, 0.57, 0.55 of its alone rate |
| K106 | `python3 tests/test_k106_accept_starved.py all_starved two_starved toggle prlimit one_healthy`, then `... six` | amd | 3 | PASS |
| K249 | `python3 tests/test_k249_slot_put_mounted.py --work $TMPDIR/efs-K249-N --out DIR --build-root <EFS_FAULTS=1 tree>`, run from that tree | amd | 3 (10 iterations each) | PASS: `stored` 30 of 30; the `take` and `slot-put` holds reached |
| K220 | `python3 scripts/evidence/k220/mount_check.py <tree> --check` | amd | 3 | **FAIL** 3 of 3: cell `own_chmod`, `write()` returns -1 `EIO` |
| K220 | `EFS_K220_WHO=nonroot sh scripts/evidence/k220/run_leader.sh <tree> <out> 3 3` (run number 1, 2, 3) | amd | 3 | PASS, stop and kill: no `write()` failed; longest 5.2 to 6.0 s (stop), 0.7 to 0.8 s (kill). uid 0 cells NOTRUN (they need `unshare`) |
| K234 | `bash scripts/evidence/k234/throttle.sh <copy of the tree whose efsd runs under taskset -c 0> <label> 4 1300` | amd | 3 | PASS: 1,300 of 1,300 files read back, `data-loss=0`; drain 60 to 66 s, 2 or 3 member REPORTs of 8 s or more, so the throttle bit |
| K189 | `python3 tests/test_k189_name_matrix.py SHAPE` for `root nested splitting split-during hashed root-during` (the whole matrix, gate cells included) | fcstor005 | 3 | PASS: 408 of 408 cells each time. The 10 K193 errno cells the row mentions pass. `--load` rounds not run |
| K126 | `python3 tests/test_k121_dirop.py unlink` and `rename` | fcstor005 | 3 of each | PASS: RESULT B, the order was produced |
| K253 | `scripts/evidence/amd-root-posix/run.sh <commit> <scratch> <evidence> 19100` as root, unmodified | efs3 | 3 | PASS: 58 PASS, 4 SKIP, 0 FAIL; `timestamp_touch_group_write` PASS |

### K220: the failure

A non-root owner on one mount: `open(O_CREAT|O_EXCL)`, `close()`, `open(O_WRONLY)`, `chmod(path, 06755)`,
`write(fd, 4096)`. POSIX: 4096 is returned and the set-ID bits are cleared. devel: -1 `EIO`; the member logs
`raft-host: apply setattr rc=-14`. Candidate 1, same script and host: 4096, mode 0755. So it is a regression.

`mount_check.py <tree> --k392` (added on this branch), one run each, devel on amd:

| Cell, descriptor held open | devel | candidate 1 |
|---|---|---|
| `chmod 06755` before `open` | 4096 | 4096 |
| `chmod 0600` (no set-ID bit) | 4096 | 4096 |
| `fchmod(fd, 06755)` | `EIO` | 4096 |
| `chmod(path, 06755)`, with or without the other mount's `stat()` | `EIO` | 4096 (with `stat()`) |

After the `EIO`: a second `write()` also returns `EIO`; `fsync()` and `close()` return 0; a fresh mount shows size 0 and
mode 06755 (nothing stored). `close()` and `open(O_WRONLY)` again on the same mount: `write()` returns 4096, mode 0755.
`open()` and `write()` on the other mount: 4096. As uid 0 on `efs1`, every cell writes 4096 and the mode stays 06755
(the rule for root). That run used a 128 MiB store quota: the script's 2 GiB is refused on that VM's data volume.

### K249: a first series that does not count

The first three runs pointed `--build-root` at the release tree, which has no client hold, and read NOTRUN
(`notreached-take` 30 of 30). The case refuses nothing in that setup: it needs the `EFS_FAULTS=1` tree.

## How to reproduce

Linux with `/dev/fuse` and libfuse 3.18.3; a tree from `git archive`, built as above. For each shell:

```bash
export TMPDIR=/data1/efs/runs/<run>/tmp EFS_STORE_ROOT=/data1/efs/runs/<run>/stores EFS_TRANSPORT=tcp
export EFS_EVIDENCE_PORTS=19000-19699 EFS_EVIDENCE_REUSE=1
ulimit -n 16384
```

On a numbered-slot host: `EFS_STORE_ROOT=/data1/NN`, `TMPDIR=/data1/NN/<run>/tmp`,
`EFS_MOUNT_ROOT=/tmp/efs/mounts/<run>`. Then run the command of the row. For K234 the copy of the tree has `efsd`
renamed to `efsd.real` and replaced by `#!/bin/sh` / `exec taskset -c 0 "$(dirname "$0")/efsd.real" "$@"`, and `HOME`
holds `efs-facts-k234/env.sh` (may be empty). Eight copies: the same command eight times in parallel, each with its own
200-port `EFS_EVIDENCE_PORTS` range and, for K249, its own `--work` and `--out`; wait for all, take the longest wall.
Remove the run's `runs`, `mounts` and store directories afterwards.

## Wall times and placement

Eight copies of each case at once on `fcstor005`, devel; max wall over the passing copies. Three rounds for the
short cases, one for the long ones. The budget figure is 1.25 x that max, rounded up.

| Case | copies passed | max wall, s | budget, s | proposed place |
|---|---|---|---|---|
| K262 same mount | 23 of 24 (one port collision, see Limits) | 19.1 | 25 | **test-long** |
| K128 writer stall | 24 of 24 | 47.2 | 59 | **test-long, in place of** `test_k128_utimens_writer.py` (budget 20 today): the same run plus the writer-fraction assertion |
| K106 five scenarios | 24 of 24 | 34.7, and 111.6 in two copies | 140 | candidate group |
| K106 `six` | 23 of 24 | 55.6 | 70 | candidate group, after the failure below is looked at |
| K126 `unlink`, `rename` | 24 of 24, 24 of 24 | 83.6, 39.8 | 105, 50 | candidate group (exit 3, order not produced, is possible) |
| K189, six shapes | 8 of 8 each | 43.9, 42.3, 151.7, 69.6, 154.5, 290.4 | 945 together | candidate group |
| K190 `extend_shapes`, six shapes | 8 of 8 each, 0 files with zeros | 285.9, 488.1, 101.3, 369.9, 302.8, 361.5 | 2,390 together | candidate group |
| K235 `owner_reuse.py 1000` | 8 of 8 | 208.7 | 265 | candidate group |
| K220 `run_leader.sh`, one run | 8 of 8 | 156.6 | 200 | candidate group |
| K234 `throttle.sh` | not measured: it pins the members and busy loops to CPU 0 | alone: 95 to 112 | - | candidate group, alone on its host; the script needs a wrapper that builds the throttled tree copy (it reads `$HOME/efs-facts-k234`) |
| K253 root suite | not measured: root, on a VM | - | - | candidate step on a VM |
| K249 (on `amd`) | 24 of 24 | 45.9 | 60 | candidate group (needs the `EFS_FAULTS=1` tree) |
| K220 `mount_check` | red | - | - | none until K392 is fixed |

**Gate room** (K387's and K388's rows and K382's 55 s are not priced; 122 s of headroom before them). The `tests/test_make_test_recipe.py` model gives 1,620 s of 1,750 s on devel `02b308c71`. With the K262
row added and the K128 command swapped it gives 1,628 s. K382's, K387's and K388's rows are not on that devel and are
not in either figure. K262's phase is already run by the qualification gate `k14-torn-read`, so it can be left out if
room is short.

**Seen in the timing rounds (under eight copies, not in the three required runs):**

- K106 `six`, 1 of 24: `AssertionError: hand-overs never settled` after 60 s. Not diagnosed.
- K106 `all_starved`, 2 of 24: the scenario passes, but a call in flight while leadership moved failed after 60.4 s,
  `fsync()` with `EIO` (and in one copy `open()` with `EIO` after 24.5 s). [K106](../k/K106.md) already records
  `fsync()` `EIO` with every voter out of descriptors under load as not assigned. In the three required runs every call
  in flight returned 0.

## Limits

- K234: `budget-expired=0` in all three runs, so the throttle made REPORTs of 8 s or more but no send budget expired;
  milder than the intel2 cell of Dec 1.
- One host per case, TCP only; RDMA NOTRUN.
- K190 and K189 were run without fault hooks or with the test's own, as written; no new cell was added except K392's.
- K253's script mounts under its own `/tmp` scratch, which its guards require, not under `/data1/efs/mounts`.
- K262 in the timing rounds: one of 24 copies failed to start a member, `bind ... Address already in use`
  (`k14_atomic_cluster.sh` takes a random port base that another copy can take). A gate that runs it can fail this way.

## Cleanup

Run, mount and store directories on `amd`, `fcstor005`, `efs1` and `efs3` were removed with `edelete`. The raw logs of
every series but the K249 rerun and its eight copies were removed with them, before this page was merged, including the
kept fixture of the failed K106 `six` copy. Those K249 logs are in `amd:/data1/efs/logs/fa49460a7992/byhand-d1be`.
