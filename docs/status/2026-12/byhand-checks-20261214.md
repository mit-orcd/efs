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
| K106 | `python3 tests/test_k106_accept_starved.py all_starved two_starved toggle prlimit one_healthy`, then `... six` | amd | 3 | PASS, but that test did not check calls in flight (see Follow-up) |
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
| K262 same mount | 24 of 24 after the port fix (see Follow-up) | 19.1 | 25 | **test-long** |
| K128 writer stall | 24 of 24 | 47.2 | 59 | **test-long, in place of** `test_k128_utimens_writer.py` (budget 20 today): the same run plus the writer-fraction assertion |
| K106 five scenarios | **red**: `all_starved` fails 10 of 24 with the fixed test (see Follow-up) | 34.7, and 111.6 in two copies (old test) | - | none while red |
| K106 `six` | **red**: 23 of 24 again with the fixed test | 55.6 | - | none while red |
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

**Seen in the timing rounds (under eight copies, not in the three required runs):** K106 `six` failed once with
`hand-overs never settled`, and `all_starved` printed PASS in two copies where an `fsync()` had returned `EIO`. The test
did not check the calls in flight while leadership moved, so none of the earlier K106 passes says those calls succeeded.
It does now; the rerun is below.

## Follow-up (Dec 14)

### K106: any `write()`, `fsync()` or `close()` error now fails the scenario

`da99dbd7f` (test only; `src/` and `include/` as `fa49460a7`) asserts it in every scenario that runs writers:
`all_starved`, `one_healthy`, `six`, `calls` and `sixcalls`. `handover` (the gated one), `two_starved`, `toggle` and
`prlimit` run no writers. Tree `~/efs/src/da99dbd7f799-byhand` on `fcstor003` (`fcstor005` was held by another
session), libfuse 3.18.3, `efsd` sha256 `ecb8824cd843`, `efs-fuse` `3b388181ef7c`.

- Alone, once each: the default scenarios PASS, `six` PASS.
- `all_starved`, eight copies at once, three rounds: **10 of 24 FAIL**, each because `fsync()` returned `EIO`
  (`close()` too, in the mount log) on a call in flight, after 31 to 61 s. Passing copies took 8 to 12 s.
- `six`, the same: 23 of 24. One `hand-overs never settled` again.
- Not rerun under load with the fix: `one_healthy`, `two_starved`, `toggle`, `prlimit`, `handover`.

What the failing copies show. The shim makes every member's `accept()` fail with `EMFILE` for the whole scenario
(the members' `accept: Too many open files` lines are the injection, not a connection cap). Times are seconds after
the members raised the flag; "lost" counts `put-ticket: lost exchange` lines ending `another voter` / `NET`.

| Copy | `fsync()` `EIO` after, s | first `refused or did not answer the protocol 25 declaration (rc=-6)` | first `node-dial-silent: ... marked down` | members marked down | lost |
|---|---|---|---|---|---|
| 1-0 | 60.4, 60.4 | +5.2 | +5.2 | 3, 1, 2 | 145 / 8 |
| 1-1 | 36.3, 60.4 | +5.1 | +5.7 | 1, 2 | 41 / 0 |
| 1-3 | 60.4, 60.4 | +11.7 | +11.7 | 2 | 145 / 8 |
| 2-2 | 60.4, 60.4 | +5.1 | +5.1 | 3, 1, 2 | 145 / 8 |
| 2-4 | 44.7, 60.4 | +14.5 | +14.5 | 2, 1 | 41 / 0 |
| 2-6 | 35.4, 40.4 | +11.1 | +35.4 | 2, 3 | 6 / 0 |
| 3-1 | 31.1 (one call) | +5.6 | +5.6 | 1, 2, 1 | 0 / 0 |
| 3-3 | 35.1, 61.0 | +6.9 | +34.4 | 2 | 24 / 0 |
| 3-5 | 60.4, 60.4 | +5.1 | +5.1 | 3, 1, 2 | 238 / 22 |
| 3-7 | 60.4, 60.4 | +5.1 | +5.1 | 3, 1, 2 | 145 / 8 |

Nine of the ten have a new dial refused, then that member marked down, then the `EIO`. Copy 2-6 differs: its five
refused lines all name member 1, which is never marked down; members 2 and 3 are marked down about 24 s later with no
refused line for either, and the first `reply-eio` has the same timestamp as the first down-mark. The nine are consistent with
[K387](../k/K387.md)'s mechanism, with two things **not shown**: whether the mount still held an answering connection to a member it
marked down (members logged 5 to 18 live connections when the flag rose, peers included), and whether passing copies
mark members down too (they kept no mount log).

The `six` copy is the second sighting of [K395](../k/K395.md), and a different shape from the table: no refused dial, no down-mark and no lost exchange in its mount log, yet
`reply-eio` for `fsync()` after 90 s and for `close()` after 30 s, and the test stopped at
`hand-overs never settled` before it reached the writers' check, so unlike the first sighting's summary, errors did
reach application calls here. Not diagnosed.

Member lines of that copy (members 2 and 3 starved), all the hand-over, election and accept-starved lines there are:

| Time (Z) | Member | Line |
|---|---|---|
| 06:29:03.061, 06:29:03.840 | 1, 3 | became leader, group 0 (member 1) and group 2 (member 3), term 1 |
| 06:29:04.900 | 2, 3 | `accept-starved: set`, 13 and 28 live connections |
| 06:29:04.904, .905 | 3 | group 2 handed to member 2, group 0 handed to member 1 |
| 06:31:07.186 | 2, 3 | `accept-starved: cleared`, 11 and 23 live connections |
| 06:31:07.187 | 2 | group 2: `ended: stayed leader, no follower could take over (0 handed over and did not lead)` |

For the 122 s between, no member logs a further line of those kinds. The check that failed is 60 s with no new
hand-over and no `fsync()` completed; the mount's `fsync()` calls that returned `EIO` after 90 s began at about the
time of the hand-over. The logs do not show whether member 1 took group 0.

### K262: ports

`tests/test_k262_same_mount.py` now takes its three ports from `EFS_EVIDENCE_PORTS` (default 31000-31999), with an
abstract-socket lock per block, instead of a random base. Eight copies at once, three rounds, on `fcstor003`:
24 of 24 PASS, 16 to 19 s.

### K128: the stall test checks what the gated utimens case checks

`tests/test_k128_writer_stall.py` is `test_k128_utimens_writer.main(stall=True)`; the gate runs the same `main()` with
`stall=False`. `grep -n stall tests/test_k128_utimens_writer.py` shows the flag only in the two printed lines and in one
added check. Both modes therefore assert, from the same code:

| Gated assertion (`test_k128_utimens_writer.py`) | In the stall test |
|---|---|
| every `utimensat()` of the loop returns 0 | same |
| the loop finishes within its deadline, the writer stops within 60 s | same |
| the writer has no error, alone and beside the loop | same |
| the writer completes an operation after the loop | same |
| after the writer stops, `utimensat()` succeeds and both mounts read back the exact atime and mtime | same |
| none | writer beside the loop at least 0.02 of its alone rate (added) |

So the stall test can replace the gated command. Its eight-copy wall (47.2 s) is above the gated row's 20 s budget,
which was set from solo runs; the gated command does the same work.

### Proposed candidate groups

One group per row, TCP, three members. "Last green" is the commit and host of the three passing runs.

| Case | Proposed group | Last green | Host |
|---|---|---|---|
| K106 five scenarios and `six` | `K106` (add the commands to the existing group) | `da99dbd7f`, alone, once each; red under eight copies (above) | fcstor003 |
| K126 `unlink`, `rename` | new `K126` | `fa49460a7` | fcstor005 |
| K189, six shapes | new `K189` | `fa49460a7` | fcstor005 |
| K190, six shapes | new `K190` | `fa49460a7` | amd |
| K220 `run_leader.sh` | new `K220` (non-root cells) | `fa49460a7` | amd |
| K234 `throttle.sh` | new `K234`, alone on its host | `fa49460a7` | amd |
| K235 `owner_reuse.py` | new `K235` | `fa49460a7` | amd |
| K249 mounted case | new `K249` (`EFS_FAULTS=1` tree) | `fa49460a7` | amd |
| K253 root suite | a step on a VM as root, not a driver group | `fa49460a7` | efs3 (aarch64) |

## K387 questions and `one_healthy` (Dec 14, second follow-up)

`one_healthy`, eight copies at once, three rounds, devel `dc4090580`, `fcstor003`: **24 of 24 PASS**.

**Copy 2-6 is a failed dial too.** The `refused or did not answer` line is printed at most five times per mount
(`warned < 5`, `src/client/node_cache.c`), and that copy's five were all spent on member 1. Its two
`node-dial-silent` lines come from the only place that prints them: a dial whose TCP connect was accepted and whose
declaration stayed unanswered for the whole 5 s bound (`efs_client_conn_get`, the `whole` branch calling
`node_mark_silent_locked`). No new row is needed on that account.

**Was there an answering connection at the mark?** No, for every logged mark: that branch is taken only when
`NODE_ANSWERED_SINCE(idx, dial_from)` is false, so no reply from the member had been accepted on any connection
since the dial began, 5 s or more before. The kept logs do not say how many connections were held; `waits ended=N`
counts the held ones cut while waiting for a reply. Per kept failing copy, `member: waits ended`:

| Copy | Answering | `node-dial-silent`, member: waits ended |
|---|---|---|
| 1-0 | no | 3: 5, 1: 2, 2: 0 |
| 1-1 | no | 1: 0, 2: 0 |
| 1-3 | no | 2: 1 |
| 2-2 | no | 3: 6, 1: 1, 2: 1 |
| 2-4 | no | 2: 0, 1: 1 |
| 2-6 (the variant) | no | 2: 0, 3: 1 |
| 3-1 | no | 1: 2, 2: 0, 1: 0 |
| 3-3 | no | 2: 0 |
| 3-5 | no | 3: 6, 1: 1, 2: 1 |
| 3-7 | no | 3: 5, 1: 2, 2: 1 |

**Held connections, from a rerun with diagnostic lines** (`scripts/evidence/k395/probe.py`, not for merge; same
devel; `all_starved` 8 x 3: 5 of 24 failed). At each mark the mount printed the member's held, busy and waiting
connections and the age of its last accepted reply:

| Rerun copy | member: held / waiting / last reply, s |
|---|---|
| 1-0 | 3: 7/6/6.0, 1: 3/3/11.0, 2: 1/1/16.0 |
| 1-5 | 3: 8/7/5.1, 1: 2/2/10.2, 2: 2/2/15.2 |
| 1-6 | 2: 0/0/5.5, 1: 1/0/5.3, later 2: 0/0/47, 1: 0/0/47, 3: 3/2/11.7 |
| 2-4 | 3: 5/4/5.6, 1: 2/2/7.1, 2: 0/0/5.1 |
| 2-2 | **no member marked down at all** |

So the mount usually did hold connections when it marked a member, mostly all with a request outstanding and
unanswered; idle live ones were 0 to 2, and sometimes none were held at all. A kept idle connection per member
would not by itself have shown the member answering unless the mount asked something on it.

Copy 2-2 of the rerun returned `EIO` with no down mark: two refused dials (members 2 and 1), then
`dcache-flush-fail ... stage=put rc=-13` (`EFS_ERR_BUSY`) after 34 s and `fsync()` `EIO`. That is a second route
to `EIO` in `all_starved`, not K387's down mark.

## Limits

- K234: `budget-expired=0` in all three runs, so the throttle made REPORTs of 8 s or more but no send budget expired;
  milder than the intel2 cell of Dec 1.
- One host per case, TCP only; RDMA NOTRUN.
- K190 and K189 were run without fault hooks or with the test's own, as written; no new cell was added except K392's.
- K253's script mounts under its own `/tmp` scratch, which its guards require, not under `/data1/efs/mounts`.

## Cleanup

Run, mount and store directories on `amd`, `fcstor005`, `efs1` and `efs3` were removed with `edelete`. The raw logs of
every series but the K249 rerun and its eight copies were removed with them, before this page was merged, including the
kept fixture of the failed K106 `six` copy. Those K249 logs are in `amd:/data1/efs/logs/fa49460a7992/byhand-d1be`.

Follow-up (`fcstor003`): the logs of the eleven failing K106 copies (test output, mount and member logs) are kept
until the finding is on a row, outside Git, on the workstation that ran the session:
`~/Library/Application Support/Claude/side-session-notes/local_f78da5ba-b5e9-4c85-9bfa-66d14d829502/byhand-k106-fail-logs-da99dbd7f.tar.gz`,
sha256 `8dd99f7a99d38bd4d8f9fe1354de2dc2485f89e9c831b57ce762ff8cdb893fd5`. Its store, log and build directories on
the host were removed with `edelete`. Rerun: `for i in 0..7` `EFS_TRANSPORT=tcp python3
tests/test_k106_accept_starved.py all_starved` at once, with `TMPDIR` and `EFS_STORE_ROOT` in the run's store
directory and `EFS_MOUNT_ROOT` under `/tmp/efs/mounts`.
