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
- Not rerun under load with the fix: `two_starved`, `toggle`, `prlimit`, `handover`; `one_healthy` was, later (below).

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
[K387](../k/K387.md)'s mechanism, with two things (taken up below) **not shown**: whether the mount still held an answering connection to a member it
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
since the dial began, 5 s or more before. The replies that count are the ones passed to `efs_client_node_note_reply`
or `_note_ok`: inode RPC (`inode_rpc.c:1371`, `:2200`), PUT (`write.c:4963`, `:4978`), data commit (`data_commit.c:338`,
`:451`) and reads (`read.c:254`, `:387`, `:1010`). An answered declaration or any other exchange does not count. The kept logs do not say how many connections were held; `waits ended=N`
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

**The table above and the first follow-up's "members marked down" list only the dial marks.** There are four places in
`src/client/node_cache.c` (devel `48421d210`) that mark a member down:

| Path | Line | What it prints |
|---|---|---|
| dial: declaration unanswered for the whole bound (`node_mark_silent_locked`) | 1068 | `node-dial-silent` (1085) |
| reply waiter: its own exchange with the member unanswered for the whole bound | 1280 | `node-waiter-cut` (1284), only if it cut something |
| dial: fourth failed dial in a row | 1074 | nothing of its own |
| `efs_client_node_note_fail`: fourth failure in a row | 645 | nothing |

The first two check `NODE_ANSWERED_SINCE`, so "no answering connection" holds for both; streak marks are invisible in
the kept logs. `node-waiter-cut` appears in six of the ten kept copies: 1-1 (member 3, 1 held connection cut), 1-3
(member 3, 5; member 1, 2 and 4 dials), 2-4 (member 3, 4), 2-6 (member 3, 4), 3-1 (member 3, 2), 3-3 (member 3, 2 and 2
dials). In 2-6 that cut at 06:26:00 is the first mark of the run.

Copy 2-2 of the rerun returned `EIO` with no down mark: two refused dials (members 2 and 1), then
`dcache-flush-fail ... stage=put rc=-13` (`EFS_ERR_BUSY`) after 34 s and `fsync()` `EIO`. That is a second route
to `EIO` in `all_starved`, not K387's down mark.

## K395: cause reading and reproduction rate (Dec 14, second follow-up)

All on `fcstor003`, devel `dc4090580`, scenario `six`, 16 copies at once (the first series: 8 and 16). `efsd` /
`efs-fuse` sha256 prefixes: unpatched `440a0b682b7a` / `7fc25eb2dc2b`; diagnostic builds (`scripts/evidence/k395/probe.py`,
lines added over five series) `fde5ba174ad0` / `4784047a8d0b`, `fd3aa86c3d55` / `a0765e4239f7`, `2f4b6bb50857` /
`11bde4a6e895`, `39bab9f65a7d` / `a7b6a9a98cdc` (`gcc -g`), `bf17f0f5192e` with `tests/faults/efsd` `17b39bccf6ee` (`gcc -g`).

| Series | Runs | `hand-overs never settled` | `calls after the leaders settled did not happen in 20 s` |
|---|---|---|---|
| unpatched | 64 | 1 | 2 |
| diagnostic, series 1 (24 x 8, 32 x 16) | 56 | 3 | 0 |
| diagnostic, series 2 to 5 | 240 | 8 | 8 |
| diagnostic, keeping passing copies (`K106_KEEP=1`) | 32 | 0 | 1 |

**No red-before in these series.** About 1 in 20 on the unpatched build (3 of 64); the forced cell came later, [below](#k395-the-forced-cell-dec-14-third-follow-up).

**Hand-overs, who refused whom.** Member 3 (leader of both groups) hands over within about 20 ms of the flags: group 0
to member 1, and group 2 to member 2 first, which the core refuses because member 2 said it is starved
(`transfer group=2 to=2 peer_starved=1`), then to member 4. In some runs (the kept `da99dbd7f` copy among them) the send to
member 2 goes out before member 3 knows, and starved member 2 ends up leading group 2. No further hand-over follows.
Members 2 and 3 refuse new connections for the whole window.

**What the mount waited on, `never settled` shape.** Requests answered `EFS_INODE_RPC_BUSY`: `LOOKUP` (type 43, 16
attempts, about 18 s) and `REPORT_CHUNKS` (type 67, 41 attempts, 30 s), then `EIO` to the application (`reply-eio`
lines in the mount log of every such copy). The origin lines exist in series 5 only: `rc=-13` (`EFS_ERR_BUSY`) at the
final `set_inode_rc` of `host_lookup_once` (`raft_host.c:20906`) and `host_report_once` (`raft_host.c:33228`), lines of
devel `48421d210`. In `p5six-r3-6` member 2 logs them; in `p5six-r4-15`, where member 2 leads group 2, member 1 logs
most (from `host_report_once`). The call inside those two functions that first returns `-13` is **not identified**.

**`20 s` shape, in POSIX terms:** calls stall. The test's 100 calls do not complete within 20 s; no `errno` is seen to
reach the application (no `reply-eio` line in the mount logs), except in one unpatched copy (`q6-r3-4`: one `open()`
lookup after 18 s and one `fsync()` after 36 s, `EIO`). The `BUSY` replies member 1 logs from
`server_raft_host_create_retained` (type 125, `raft_host.c:21894`) appear as often in passing copies (8) as in the
failing ones (6), so they do not explain it.

**What separates failing from passing copies** (probe lines, last state while starved):

| Copies | Member 2's leader for group 0, term |
|---|---|
| 31 passing | member 1, term 3 (all 31) |
| `never settled`, 7 of 8 with a state line | **none**, term 2 (one of the seven also leads group 2) |
| `never settled`, the eighth | member 1, term 3; member 2 leads group 2 while starved |
| `20 s`, 5 of 9 | member 1, term 3 |
| `20 s`, 4 of 9 | **none**, term 2 |

Member 4's `LOOKUP` forward to starved member 2 is refused (`forward failed rpc=43 to=2 conn=0` in member 4's log) in
all 8 `20 s` copies read (the ninth, from the keep-logs series, was not read for it) and in 0 of the 31 passing ones.

So the failing copies show three states: a starved member 2 that never learns group 0's new leader (it then has nowhere
to send a `ReadIndex`, and its `BUSY` replies pile up), a starved member 2 leading group 2, and a leader (member 4) that
cannot dial starved member 2. The first is explained below, in [the forced cell](#k395-the-forced-cell-dec-14-third-follow-up).

**Correction (third follow-up).** Checked on member 2's state lines of the kept `dc4090580` copies: the term while starved is at most one above the term before the flags (1 to 2 in 9, 2 to 3 in 6, unchanged in 4). An earlier version of this page read term 3 as an extra, unlogged election and named
K367 as a candidate. There is no extra election: term 1 is the boot election, the test's own `place_leaders` moves
group 0 to member 3 (term 2) when member 3 did not win at boot, and the starved hand-over back to member 1 is then term
3. Term 2 under starvation means member 3 won at boot.

**Refused member-to-member dials.** The `forward failed ... conn=0` lines are dials from one member to a starved one
being refused: the evidence K387's first ruling asked for before any peer exemption.

Logs of every failing copy of these series and three passing ones are kept until the finding is on a row, on the
workstation: `~/Library/Application Support/Claude/side-session-notes/local_f78da5ba-b5e9-4c85-9bfa-66d14d829502/byhand-k387-k395-logs-dc4090580.tar.gz`,
sha256 `1213c6d350c64d44674b051afa3790f8645e5b7b53be8b5d9a6c7d993c0ce2e0`.

## K395: the forced cell (Dec 14, third follow-up)

**Why member 2 has no leader.** A raft connection is opened by the sender on its first message. If member 1 has never led
group 0, it has never sent member 2 anything; when the starved hand-over makes it leader, its first dial to member 2 is
refused and so is every retry, and member 2 (which accepts nothing) hears no heartbeat of group 0. 48 copies of `six` on
devel `a732456d14` with dial and receive lines added (`fcstor005`, 16 at once):

| Group 0's leader at boot | Member 2 while starved | Copies (failed) |
|---|---|---|
| member 3 | cut off from group 0 | 3 (1) |
| member 1 | receives group 0's AppendEntries | 29 (2, both the `20 s` shape) |
| member 1 | window too short to tell | 14 (0) |
| member 2 | receives, or too short to tell | 2 (0) |

**The cell.** `tests/test_k106_accept_starved.py sixcut`: scenario `six` with member 1 restarted (and member 3 made leader
again) before the writers start, and 40 files committed before the flags so the mount holds connections to every member.
No product hook. One episode is not certain:

| `sixcut`, one episode per run | Failed of 16 |
|---|---|
| 2 writer threads, 4 files of warm-up | 14 |
| 8 writer threads (dropped: worse) | 10 |
| 2 writer threads, 40 files of warm-up | 12 |

In all 16 copies of the first row member 1's dials to member 2 failed; six of them were also read for what member 2
received, and all six got no group 0 AppendEntries. The two that passed had marked member 2 down (its connection went
silent for the whole exchange bound). One failing copy logged the same silent-connection cut, so what keeps a mount on
member 2 is **not explained**, and no forced condition for that side was found: the test runs up to four episodes and
fails on the first bad one.

**Control and cell side by side** (`xefs1`, 2 CPUs, one of each at a time, 8 pairs, same build of `0374a12d0`:
`tests/faults/efsd` `ffc4a350a92c`, `efsd` `f8f1612fd47c`, `efs-fuse` `7d28b6f3b2c4`). The control is `sixcut` with
`K395_CONTROL=1`: the same restart, then member 1 leads group 0 once (so it dials member 2 before the flags) before
member 3 takes it back.

| Arm | Failed | Detail |
|---|---|---|
| `sixcut` | 8 of 8 | all `hand-overs never settled` in the first episode; `fsync()` `EIO` in the test output of 4, `open()` `EIO` or `EBUSY` in all 8 |
| control | 1 of 8 | 7 passed all four episodes; the one failure is the `20 s` shape in its first episode, no failed call |

The control's one failure is what unforced `six` also shows. So the cell's `never settled` failures come from member 1
having no connection to member 2, not from the restart. Lines of the pairs: `byhand-k395-pairs-0374a12d0.tar.gz`
(sha256 `4e1b9ad091d3263f3a1369e6ffa08a804289a497ac1616c4417a5f5849abfa27`).

**The dial member 1 made to member 2, and how it failed** (line numbers of `0374a12d0`). It is the Raft sender's own
connection to a peer, not one from the pool: `host_sender` calls `server_peer_conn_new`
(`src/server/raft_host.c:1452`) → `peer_connect` (`src/server/peer_pool.c:338`; the sender sets no deadline, so `:342`
gives the whole setup `EFS_CONNECT_TIMEOUT_SEC`, 2 s) → `peer_setup`. `efs_connect_tcp` (`:290`) **succeeds**: the
kernel completes TCP although member 2's `accept()` fails with `EMFILE`. The protocol declaration after it,
`efs_conn_declare_server` (`:314`, `src/common/protocol.c:855`), gets no answer and returns `EFS_ERR_NET` (-6) at the
deadline (`errno` read then: 110), so `peer_setup` returns NULL (`:317`); the sender drops the frames it had popped and
dials again for the next ones. In one instrumented `sixcut` copy (`tests/faults/efsd` `777cb7e144ae`) member 1 logged
340 such failures to member 2's port, the first 2.0 s after it became leader, and no failed `connect`. So a starved
member does not refuse the connection: it takes it and never answers.

The dial and receive lines come from `scripts/evidence/k395/dial_rx.py` (diagnostic build `tests/faults/efsd`
`1b434f0dd757`, `efs-fuse` `eb2def746b9d`). The logs of the three 16-copy `sixcut` series were deleted with the run
directory; the 24 committed-cell copies and five diagnostic copies are kept.

**The cell as committed: red in 24 of 24** (8 copies x 3 rounds, `fcstor005`, devel `57d1a54baa` plus
the test edit, no diagnostic lines; `tests/faults/efsd` `704a977ad598`, `efsd` `26c07af99733`, `efs-fuse`
`36e47d9abf31`). 19 failed in the first episode, 5 in the second. 21 ended `hand-overs never settled`, 3 `calls after
the leaders settled did not happen in 20 s`. What the test's own output says the application saw:

| Copies | Calls |
|---|---|
| 12 | `fsync()` returned `EIO` (errno 5) after 30 to 125 s |
| 8 | only `never returned`: a writer thread was still inside a call 120 s after the writers were told to stop; which call is not printed |
| 1 | `open()` `EIO` only |
| 2 | `open()` `EBUSY` (errno 16) only |
| 1 | no failed call |

So `fsync()` `EIO` is in half the runs, not all; every run is red. The 30 to 125 s are longer than the 18 to 30 s of
the natural copies (not explained), and a call that never returns was not seen in them. In the mount logs, a retry stopped on `EFS_INODE_RPC_BUSY` (`last_status=5`) in 19
of the 24 and `fsync` was answered `EIO` in 19. Lines of all 24 are kept on the workstation,
`byhand-k395-sixcut-57d1a54baa.tar.gz` (sha256 `c5688c4e2f3aaaa789de3a14bbf8309937b9aab5ed209e65916c3fdc13d6e7c0`),
and of the diagnostic series, `byhand-k395-diag-a732456d14.tar.gz` (sha256
`f8df0b03a9b97b19ad529fb2f7ecc272c867726c150a9825fdfb6744c572bd2b`), in the folder named above.

Reproduce, from a built tree on a host with the usual store and mount directories:

```bash
EFS_STORE_ROOT=/data1/NN EFS_MOUNT_ROOT=/tmp/efs/mounts/RUN EFS_TRANSPORT=tcp EFS_EVIDENCE_PORTS=19000-19199 timeout -k 30 2400 python3 tests/test_k106_accept_starved.py sixcut
```

**The `20 s` shape** also occurs with member 2 fed (the two failures above), so the cell does not force that route (member
4's forward to starved member 2 refused). The fix's green check is `sixcut` plus `six`, 8 copies x 3 rounds.

## K395: the call that does not return, open() errno, the client half (Dec 14, fourth follow-up)

FAIL (K395); product unchanged. Tree: `claude/k393-k342-diag` at `fe66bf76a` (its `call-end` and `wait-over` lines),
devel's `test_k106_accept_starved.py` from `b3ebb6b2f`, and `scripts/evidence/k395/stuck.py TREE`; built on `fcstor003`
(`tests/faults/efsd` `817d8c381654`, `efsd` `2b064b003a16`, `efs-fuse` `f3c40cc92446`), TCP, stores in `/data1/05`,
`sixcut` 8 at once with `K106_KEEP=1` and `EFS_EVIDENCE_PORTS=$((19000+i*200))-$((19199+i*200))`. The first 8 copies all
ended `hand-overs never settled` with no stuck call (longest `fsync()` 90 to 91 s). In the next 8, two copies held
`fsync()` calls that had not returned after 260 s and 290 s.

### The stuck `fsync()`

It is in the put-ticket ADMIT of one chunk, sent to **member 1**, the leader of the ticket's group:
`fsync` → `efs_dcache_flush_ino` → … → `efs_client_put_admit` → `efs_client_rpc_put_ticket` → `rpc_put_ticket`
(`gdb -p` on both live mounts; `nid=1`, `attempt=11`, `lost=0`).

- Each try ends by itself: `wait-over check=no-progress` after 31.2 s (`since_ago` equal to `from_ago`: nothing moved the
  clock), then `k395wait: new` 20 ms later from `rpc_put_ticket`'s `efs_wait_begin`. No `reset` line in either mount (27
  and 28 `new`). **The clock is not reset; a new one is started.**
- What starts it is `efs_client_put_admit`'s loop (`src/client/put_ticket_owner.c`, `tries++ >= 50`): on BUSY it pauses
  20 ms and calls again, up to 50 times. A plain `fsync()` sets no deadline (`efs_fuse_fsync_ino` passes on the caller's,
  0; the `bounded = 1` in the frames is its wait scope), so nothing else ends the loop. From the code, one ticket can
  therefore hold `fsync()` for about 26 minutes (51 x 31 s); the end was not seen. That the loop is this one is inferred
  from the 20 ms gap and the code (`tries` was optimized out).
- Why member 1 answers BUSY (from the code and a 12 s trace of one stuck copy): before admitting it reads the client's
  session at the leader of the session's group, here group 2, which it does not host. A breakpoint on `host_rpc_submit`
  shows 16 requests to group 2 in 12 s (14 of them the session read, command 9 sub 0): 12 to member 2 and 4 to member 3,
  both starved, none to member 4. Member 3 logged that it handed group 2 to member 4; the logs and state of members 4 to
  6 were not checked. `host_pick_peer` (`src/server/raft_host.c`) takes the remembered leader, else the first other
  member that hosts the group in member order, and skips only the one that just failed, so it reaches the third one only
  if it remembers it or ranks an earlier one as not answering. What members 2 and 3 answered was not observed.
- No leadership line follows the hand-over in members 1 to 3's logs, and the starve flags were still set (the test was
  waiting for the writers). So the suspicion that each hand-over or leader change resets the clock is not borne out.
- Only 2 of 16 copies stuck. This path needs the client's session to belong to a group the ticket's leader does not host
  (the group comes from the client's random id); whether that is what set the two apart was **not explained**.

This path does not involve member 2 knowing group 0's leader, so a fix that only teaches member 2 the leader leaves it.
In fable's terms these are retries that move nothing for the call. Against the rows: K396 is a clock that is not reset
when it should be; K348 is one `fsync()` `EIO` under load; K300 is stalled directory calls;
[K171](../k/K171.md) is the same admission path, and its event wait covers a full put stream, not this branch (BUSY with
the stream not full). Of the rows that cite D64, and those naming these functions ([K168](../k/K168.md), the leader
hint), none records it.

### The 90 s `fsync()` of the first 8 copies

In one copy read in full, the call's stages ran about 30 s each. The clock restarts at 30 and 60 s were acknowledged data
fragments (`put_recv_reply` on `EFS_PUT_CHUNK_OK`, and `put_fragments_parallel_run` when the acknowledged count rose),
which count as progress by design; the other waits were new ones at later stages. The last stage was a REPORT answered
BUSY for 30 s, then `EIO`. Why the acknowledgements took 30 s is **not explained**. `by=` names only two of the stamp
entry points. The lines of these 8 copies were not kept.

The kept `sixcut` logs of `57d1a54baa` show three `fsync()` calls that lasted 326 to 332 s and returned `EIO` about 32 s
after the flags cleared, so such a call lasts as long as the starve does.

### `open()` errno on `xefs1`

From the test output of the 8 `sixcut` copies of the pairs (`0374a12d0`): the program's
`open(path, O_CREAT|O_WRONLY|O_EXCL)` returned -1 with **both** values.

| errno | Calls | Time in the call | Copies |
|---|---|---|---|
| `EIO` (5) | 36 | 16 to 55 s | 7 of 8 |
| `EBUSY` (16) | 4 | 30.0 s | 4 of 8 (one each) |

POSIX.1 `open()` does not list `EBUSY`, and lists `EIO` only for STREAMS files. An implementation may return further
errors (XSH 2.3), but not another number where the standard requires one. Here the file system should complete the
create or report an I/O failure; `EBUSY` tells the program something is in use, which is not so. Whether the file exists
afterwards: see the fifth follow-up.

### What keeps a mount on a starved member

`src/client/inode_rpc.c`:

- A request for one group goes to the noted leader if it is a voter and not marked down, else to the first voter in
  member order that is not down (`raft_voter_conn_skip`). Group 2 with no noted leader is therefore member 2.
- REPORT goes to a voter of both groups (`raft_dual_voter_conn`): members 2 and 3, which are exactly the starved ones,
  member 2 first, whatever leader is noted. Only with both marked down does it fall back to a group 0 voter.
- A BUSY answer changes nothing: the loop asks the same target again, the noted leader is forgotten only on
  `NOT_PRIMARY` or a lost exchange, and `efs_client_node_note_ok` runs before the status is read, so a member that answers
  BUSY is never cut for silence.

**What the kept runs show.** The `57d1a54baa` mount logs have REPORT answered BUSY to the end
(`retry-stop type=67 attempts=41 reason=no-progress last_status=5`, and `reason=deadline`), and new connections to member
2 failing (`node 2 refused or did not answer the protocol 25 declaration (rc=-6)`, `retry ... why=recv rc=-6 nid=2`).
**No kept line names the member that answered BUSY**: that member 2 is the REPORT target comes from the code above and
from `type=67 from=2` lines of the first 8 copies, which were not kept.

The kept lines and gdb stacks: `byhand-k395-stuck-fe66bf76a.tar.gz` (sha256
`9a36123f6a2ba7855338a511780287170b14781da96e18f26f340474b5df4a55`), in the folder named above.

## K397: client loops that call again after a try ended (Dec 14, fifth follow-up)

From the source at devel `a97471843`; only the first row was seen multiplying at run time. "Budget" is D64's 30 s without
progress. Method: loops counted by a `tries`, `attempt`, `round` or `pass` counter, and callers that go on after `BUSY`,
`NET`, `AGAIN` or `DRAIN_BUDGET`. The `for (;;)` loops of `write.c`, `read.c` and `append.c` were not all read.

**Multiplies the budget:**

| Loop | Tries | One try | Worst case | Seen |
|---|---|---|---|---|
| `efs_client_put_admit` (`put_ticket_owner.c`, `tries++ >= 50`; up to 8 of them session re-admits) | 51 | `rpc_put_ticket`, its own budget | 51 x 31 s, about 26 min | 260 s and 290 s, not returned |

Its callers check their own budget only **between** tries, so one try is this whole loop: the flush's put-retry loop
(`write.c`, `efs_wait_over(&loop)`) and `efs_client_put_fragments_parallel` (up to 128 attempts). Neither bounds it.

**One budget over the whole loop (does not multiply):**

| Call | Loop | What bounds it |
|---|---|---|
| metadata calls, `open()`'s LOOKUP and CREATE (`inode_rpc.c`, `attempt < 16`) | 16 sends | one `efs_wait_begin` before the loop. Without a deadline the 16 sends end LOOKUP first, at about 16 s (`retry-stop type=43 attempts=16`), under the 30 s budget |
| session commands, put ticket, degraded mark (`bounded \|\| attempt < 8`) | 8 | one wait before the loop |
| REPORT rounds (`write.c`, report loop; 7 attempts for a non-STALE error) | 7 | the caller's applied wait, or 8 s, checked at the top of every round; `report_resolve` has one wait |
| commit (`data_commit.c`) | 2 passes, 2 attempts | one deadline of one budget |
| append reservation (`append.c`, `attempt < 400`) | 400 | one `moving` wait checked every attempt |

A program saw `open()` return `EIO` after 16 to 38 s here (16 to 55 s in the pairs). The 32 s ones are consistent with two
`open(O_CREAT)` in one directory run one after the other by the kernel: completions came 16 s apart, one per thread in
turn. That reading is inferred, and the 48 to 55 s of the pairs are not explained.

Also read, none multiplies: `rpc_send_recv_admitted` sends again only after an answered `UNREGISTERED`;
`append_flush_room_run` goes on only after `DRAIN_BUDGET` and a wait for cache room; the publication ack and the read
re-probe repeat once.

`write.c`'s 16 held-record rounds end on a deadline, on the applied wait or on the K190 and K231 exits; which one ends a
held round with no deadline was not traced. `flock` (30 s clock), close's release (250 spins, the deadline), `rmdir`
(20 answered tries) and the start-up loops are not no-progress retries.

**Counted loops with no clock of their own:** publication, writer view, lane writer view, lane bootstrap, delegation
query and session revoke (8 each), query snapshot (16). Each repeat follows an answer or a lost exchange, and a lost one
with a silent member can take the connection's receive bound (30 s) before the next member is tried. Worst case by
count: 8 or 16 x 30 s if every member asked stays silent. Not observed, and whether a caller's deadline or scope covers
each of them was not traced.

### Member 4, and the file after a failed `open()` (fifth follow-up, runs)

FAIL (K397, K372); product unchanged. Same tree as the fourth follow-up (`fe66bf76a`, devel's test, the extended
`scripts/evidence/k395/stuck.py`, which now logs each failed request of a member for a group it does not host as
`k395ask:`, and `stat()`s each name whose `open()` failed through a fresh mount after the flags clear). `fcstor003`
(`tests/faults/efsd` `a978944a6573`, `efsd` `65cba18bc730`, `efs-fuse` `e5c3a758e69a`) and `fcstor005` (`2fa65998cf5d`,
`9d2988e698b3`, `6be81ef2074c`), two rounds of 8 `sixcut` copies each, stores in a run directory under `/data1/05`,
TCP. Stuck `fsync()`: 4 of 16 copies in round one, 3 of 16 in round two (260 to 290 s, not returned).

**Why member 4 was not asked.** During three stuck `fsync()`s of round two, `efs-mgmt raft-status` from outside, twice
20 s apart: member 4 `role=LEADER` of group 2, member 1 `group2=node0` (no leader known). In round one's four stuck
copies every one of member 1's 1,677 to 4,105 logged asks had `missed=0` (the heartbeat ranked members 2 and 3 as
answering) and none had member 4 as the noted leader (the log stops at 4,000 lines per process, so two copies are cut
short). Member 1 then takes the first member that hosts group 2: member 2. A silent member usually uses the whole 400 ms
of the ask, so the next ask starts again at member 2 (`skip=-1` on 1,901 of 2,687 in one copy); when there is time for a
second try it goes to member 3. Most failed asks are `rc=-13`: no connection in the time left, not a reply. Where they
did reply `NOT_PRIMARY`, the hint was empty or member 3, which had handed group 2 on.
Over round one's logs on both hosts there is one request to member 4. Of the 12 unstuck copies, 9 had members 2 and 3
marked as missing heartbeats at some point or had member 4 noted; the other 3 show neither. The stuck copies logged
1,080 to 2,085 failed session reads of group 2 (command 9 sub 0), the unstuck ones 0 to 4. Whether an unstuck copy's
client session belongs to group 0, so that member 1 never needs group 2, is **not determined**: these logs show failures
only.

**`close()` too, from the stack:** the first stuck copies had a `ll_flush_run` thread in the same `efs_client_put_admit`.
`close()` was not timed.

**Member state from inside the test cannot be read while the call is stuck:** starting any process from the test hangs,
most likely because the child closes its inherited descriptor on the mount. Read it from outside.

**The file after a failed `open(O_CREAT|O_WRONLY|O_EXCL)`:**

| errno | Calls | Time in the call | File afterwards |
|---|---|---|---|
| `EBUSY` | 3 | 30.0 to 30.4 s | **exists** (size 0) in 2, absent in 1 |
| `EIO` | 70 | 16 to 38 s | absent in all 70 |

So `open()` can report `EBUSY` for a create that happened, and a retry with `O_EXCL` then gets `EEXIST`. Absent means
absent at the check, 20 s or more after the flags cleared. Stuck copies of round one were killed by the run's time limit
before the check.

**`K106_KEEP`:** `tests/store_root.py` now prints `kept store <path>` at exit for every store it keeps (any test, kept on
purpose or after a failure). A test killed by a signal prints nothing.

Lines kept, in the folder named above:

- `byhand-k397-r1-fcstor003.tar.gz` sha256 `d65e154b04daaceedc041c9cb9ca6965c32c2eadee44275806324756b90fccb5`
- `byhand-k397-r1-fcstor005.tar.gz` sha256 `bd057be90ab1448bef794eeab748e1d9cb62821047b209192d425f270688778b`
- `byhand-k397-r2-fcstor003.tar.gz` sha256 `029ee88f50bbbe042a9d374393fc089ebb61dccb6b2570f208c26d4034576316`
- `byhand-k397-r2-fcstor005.tar.gz` sha256 `f1fc038479b05b4b62c434ac4cc89b092fc0b3a2a4f9796f6b5b528c2177cac1`

Every tree and store of these runs was removed and both hosts released.

To reproduce: take `fe66bf76a`, put devel's `tests/test_k106_accept_starved.py` over it, run
`python3 scripts/evidence/k395/stuck.py TREE`, `make all efsd efs-fuse efs-mgmt tests/faults/efsd`, then 8 copies at once
(`i` = 0 to 7), each with its own port range; the watcher that reads the members is in the script's docstring.

```bash
EFS_STORE_ROOT=/data1/NN/RUN EFS_MOUNT_ROOT=/tmp/efs/mounts/RUN EFS_TRANSPORT=tcp EFS_EVIDENCE_REUSE=1 K106_KEEP=1 EFS_EVIDENCE_PORTS=19000-19199 timeout -k 30 1500 python3 tests/test_k106_accept_starved.py sixcut
```

### K397 part 1: three checks before a go

From the kept logs and source; no new run. `scripts/evidence/k395/wait_ends.py` prints the sixcut table from the kept
round-one and round-two files.

**(a) Scope of the stuck `ADMIT` thread: a normal one.** In the kept stacks `efs_client_put_admit` runs inline on a FUSE
request thread, in `fsync()` and in `close()`. `efs_fuse_fsync_ino` enters the scope for the first,
`efs_append_flush_report` for the second, each for one call. A follow-only scope or none would label an end `deadline`,
and these read `no-progress`.

**(b) What raises the call's record.** A `BUSY` or `NOT_PRIMARY` reply raises nothing. These do:

- a ticket command answered `OK`, a new fragment acknowledgement, an answered `REPORT` or commit group, a settled proof,
  a joined set's progress;
- without moving this ticket: room being reclaimed on a full member (K176), another caller's answered commit group,
  cache room coming nearer (`bufpool.c`), a delegation recall's progress. Whether these count is not ruled.

In sixcut nothing raised it between tries: the chained ends read `ack_ago=-1`, apart from 0 to 4 per copy whose event is
as old as the try itself.

| stuck copies | ends per copy | each try | first try begins after `fsync()` starts |
|---|---|---|---|
| 7 | 29 to 77 | 30.0 to 32.8 s | 0 s in 3; in 2 an earlier try is another call's (`close()`); **30.0 s in 2** |

So marking the call stalled at the first end would give `EIO` at about 31 s in five and about 61 s in two. What took the
first 30 s is not in the logs. The stuck calls did return later: after 391 to 451 s in round two, where the test cleared
the fault, and about 1,200 s in round one.

**(c) The K387 probe build's 159 s `fsync()` (`kept-4-5`, build `cbc5d6882`): the same loop.** Three `ADMIT` tries ended
`no-progress` at 10:07:17, 10:07:54 and 10:08:30, each beginning where the last ended, on a record with no event. A later
try was admitted, one fragment answered `BUSY`, and the PUT's own wait, never renewed, ended the call. No `BUSY` kept a
wait alive. The first try began 29 s into the call, so the mark would have returned at about 68 s. It is a sighting on an
unmerged build, not a red-before on devel. The callers were resolved with a rebuild of that commit.

### K397 part 1: timed `sixcut` on the fix alone

**Not green.** `5403a72c4` (`rpc_put_ticket`'s wait-over exit marks the operation stalled) plus the timestamps of
`scripts/evidence/k397/timed.py`; fcstor005, two rounds of eight copies at once, tcp, stores on `/data1/05`, run with the
command above. The unit case in `tests/test_k171_ticket_wait.py` was 51 budgets before the fix and 1 after.

No `fsync()` stayed stuck in 16 copies (before: 7 of 32 past 260 s). All 16 copies still ended `FAIL` (14 on
`hand-overs never settled`, 2 on `calls after the leaders settled did not happen in 20 s`, both seen before the fix).
The 21 failed `fsync()` calls, all `EIO`, timed from the call's start:

| duration | calls | where the time went |
|---|---|---|
| 30 to 37 s | 6 | one wait: the ticket `ADMIT`, or the `REPORT` |
| 60 to 64 s | 12 | 30 s before the ticket `ADMIT`, then the `ADMIT` (7) or the `REPORT` (5) |
| about 90 s | 3 | that 30 s twice, then 30 s more |

**Where the first 30 s goes was not placed by these stamps**; the rerun below places it. Lines kept:
`byhand-k397-part1-timed-5403a72c4.tar.gz` sha256 `91e15775dd93abaa867d248858c6fa310ba6ed5619c1c75ec18656abde5be760`.

**`write()`'s pressure publish (from source).** It has no try count, but it cannot repeat without movement: before every
drain and while asleep the writer's own pressure wait is asked, which ends 30 s after it began or last moved (room came
nearer), and `write()` returns `EAGAIN`. That movement is the buffer pool's, not this file's publish. A drain's scope
borrows `write()`'s record, so part 1 also ends a repeated publish's `ADMIT` at once. The background pressure thread
drains under the same `holder_op=pressure` name with a fresh scope each time and no caller waiting. The K342 `intel1`
lines of the sighting were not read.

### K372: why the file exists after a failed `open()`

**Source trace** (devel `f6d407eef`). `efs_fuse_create_at` gives the create 30 s: a probe, the session admit, then the
`CREATE` itself, which marks the request `attempted`. With no receipt at the end of those 30 s the result is set to
`BUSY` whatever the last reply was, and reaches the program as `EBUSY`. Because the request was attempted and not
answered, `efs_pending_create_queue` gives it to a background worker, and `efs_pending_create_step` calls
`efs_client_create_resume`, which **probes and then sends the same `CREATE` again** until a receipt. On success it only
clears the pending token; by its own comment it never unlinks a name after an ambiguous result. So the create is not
withdrawn: the client goes on making it after `open()` has failed.

**Sample.** `scripts/evidence/k372/when.py` on top of `stuck.py`, tree `fe66bf76a` with devel's test, fcstor003, two
rounds of eight `sixcut` copies. 21 failed `open()` calls: 20 `EIO`, none with a file afterwards; 1 `EBUSY`, with the
file there (size 0). For that one the worker got the receipt, result `OK`, **on its own re-send 5.0 s after `open()`
returned**; its probe just before showed none. With the earlier rounds: `EBUSY` 4 calls, file present in 3; `EIO` 90
calls, present in none. One timed sample: it shows the re-send can be what completes the create, not how often.

The `EIO` calls never reached the create (none logged `create NAME failed`): they failed in a step before it.

**Same shape elsewhere.** Only `open(O_CREAT)` (and an open's adoption) keeps a request and sends it again in the
background. `mkdir()`, `mknod()`, `symlink()` and `link()` send within the call's own time; a lost reply there leaves the
outcome unknown, but nothing sends again after the call returned. Not tested.

**For the design.** Stopping the re-send alone is not enough: the first send can still be on its way, and the request's
slot is only freed by a receipt. Withdrawing needs a member-side step that orders with the create, answering either "made"
or "will never be made". Not designed further.

Lines kept: `byhand-k372-fe66bf76a.tar.gz` sha256 `42524db2b6b9516fd703b00823e6ece5ce643c52ac1aadf9fc5541b9d9d4d127`.

### K397: rerun with every step and member exchange stamped

**The extra 30 s is the delegation request: a second site of this row, older than part 1.** `ledger_add`
(`put_ticket_owner.c`) asks `file_grant` (`delegation.c`) before it takes a slot. When the file's delegation has
`mirror_due` set, `file_grant` repeats the delegation read while the member answers `BUSY`, for one whole budget. It then
returns the grant it already had, sets no stall mark, and the admission goes on with a new budget. It is not the ledger's
slot wait.

Same commit and host as above, plus `scripts/evidence/k397/exchanges.py`; two rounds of eight copies;
`scripts/evidence/k397/classify.py` on the sixteen mount logs. A movement below is an `ADMIT` answered `OK`, which raises
the call's record (`rpc_put_ticket`); a delegation `OK` raises nothing.

| 27 failed `fsync()` calls over 31 s | count |
|---|---|
| went on after a delegation wait that ran out with only `BUSY` (1, 2 or 3 such waits: 14, 6, 1) | 21 |
| over 32 s since the last movement (all 62 to 63 s: no movement at all) | 10 |
| neither | 6 |

- The 62 s calls are one delegation wait, then an `ADMIT` loop answered only `BUSY`.
- The longer calls repeat the delegation wait: the same call admits chunk 0 again and `file_grant` pays 30 s again. The
  member asked is 1 each time, which the test does not starve (it starves 2 and 3); it answers `BUSY` after 2 to 3 s, so
  it is not silent. Why one `fsync()` admits chunk 0 more than once is not known: the stamps carry no inode.
- The last 30 s, by what was logged as it ended: the `ADMIT` loop (10), `report-loop` `BUSY` (13),
  `dcache-flush-fail stage=put` (4). The last two waits' own exchanges are not recorded.

Lines kept: `byhand-k397-exchanges-5403a72c4.tar.gz` sha256 `28b47ec3f57937a2479e9a582088a6d506b4d3ca3ebc32665044b9327abc87d3`.

### K397 part 1b: is the grant `file_grant` returns safe to use after its wait?

**No, by source; not reproduced.** The request is not a refresh of something the mount already holds. `mirror_due` means a
`create` gave this mount the rights (grant 1) from the file's home group, and the other group has not been told. The
member's answer to the rights query first tells it (`host_delegation_view`: `host_delegation_sync`, two commits), and
says `BUSY` while the row is still `mirror_pending`, or when a step of the telling says `BUSY`.

A publication under the grant before that is not accepted:

- on the home group's lanes, `efs_delegation_publish` answers `BUSY` while `mirror_pending`;
- on the other group's lanes, a missing mirror row reads as "no holder", so the publication is refused with
  `ERR_DELEGATION`. The receipt is terminal, and the client keeps the bytes and returns the error
  (`write.c`, `EFS_PUBLICATION_REJECTED`), so that publication cannot later succeed.

`file_grant` has one user, `ledger_add` (through `g_client.delegation_grant`), for every ticket admission. It returns
grant 1 after any failure of the query, not only after the budget. `ADMIT` does not check the grant, so it answers `OK`
and the refusal can only come at `REPORT`. So waiting is needed (in one call the answer turned `OK` at 29 s), and
returning the grant after a failed wait is a defect. A stall mark alone does not end the call: the `ADMIT` that follows
answers `OK`, which raises the record. The admission has to fail. These runs logged no `ERR_DELEGATION` refusal; a mounted
case that holds the telling past a budget (the `created-view` and `grant-view` faults of `test_k236_cross_mount.py`) would
show it.

**Why member 1 answers `BUSY` for 30 s.** Member 1 leads group 0, the home group, and does not hold group 2 (voters 2, 3
and 4), so it tells group 2 through member 4. Members 2 and 3 are starved. Its answers take 2 to 3 s, the apply wait, and
its own log has `report-busy ... phase=wait fail_rc=-13` for the same stretch, which is the home-group refusal above. Which
of the two commits does not finish, and whether member 1 failed to reach group 2's leader (part 2's cause) or group 2 could
not commit with two voters starved, **is not shown** by these logs.

**The 27 calls, all ending `EIO`:**

| calls | delegation waits that ran out | what moved | duration |
|---|---|---|---|
| 10 | 1 | nothing; then an `ADMIT` loop answered only `BUSY` for 30 s | 62 to 63 s |
| 11 | 1, 2 or 3 (4, 6, 1 calls) | `ADMIT` `OK` after the last wait, then 30 s of `BUSY` in `report-loop` or the dcache flush | 60 to 125 s |
| 6 | 0 | `ADMIT` `OK` (at 1 to 3 s, or 36 s), then 30 s of `BUSY` | 31 to 66 s |

**The 6 calls with no ran-out wait** did not go on after a no-progress end: each returned `EIO` at the end of its last
wait, 30 to 31 s after its last `ADMIT` `OK`.

| calls (duration) | last wait | how it ended |
|---|---|---|
| 4 (31, 34, 34, 66 s) | the `REPORT`, answered only `BUSY` | `retry-stop type=67 reason=no-progress`, then `report-resolve ... outcome=unknown ... queries=0 ... over=deadline`: no lookup sent, `EIO` |
| 2 (33, 34 s) | the fragment upload after `ADMIT` | `dcache-flush-fail stage=put rc=-13`, `EIO` |

- What the upload waited for is not recorded (`exchanges.py` covers raft commands only). Member 3, starved, was cut as
  silent 5 to 6 s into those calls. The only raft answers in that stretch are the background delegation poll's.
- The 66 s call first had a delegation wait that was answered `OK` after 29 to 30 s, so it did not run out. That `OK`
  raised nothing (K396 (i)).
- These calls' rights queries answered `OK`, which a member gives only once the other group has been told, so their
  `REPORT` `BUSY` is not shown to be that refusal. Its cause is not shown.

Owed: a rerun whose stamps carry inode and chunk, to say why one `fsync()` admits chunk 0 more than once.

### K397 part 1: gates

`claude/k397-part1` at `ae1b3073d` (product commit `2e1bed8da` and one test stub made atomic), based on devel `6447db943`.

| gate | where | tree | result |
|---|---|---|---|
| `make -i test` | xefs1, devel `f6d407eef` against the fix | `5403a72c4` (same product change; devel changed no `src`, `include` or `Makefile` line in between) | 825 tests each, 0 differences |
| `asan-check` | xefs1 | `5403a72c4` | 144 run, 0 failed |
| `tsan-check` | fcstor005 (xefs1 has no tsan runtime) | `2e1bed8da` | 132 run, 1 failed, no sanitizer warning |

The one failure is `tsan_tsd_destructor` (`this toolchain does not show the case`), a check on the compiler's runtime. It
fails the same way on devel `6447db943` on that host.

Lines kept: `byhand-k397p1-gates-5403a72c4.tar.gz` sha256 `a0619328029080b6f083009eb98ac85a9c84ec0731e72f34e6ec3aed28bcef10`,
`byhand-k397p1-tsan-2e1bed8da.tar.gz` sha256 `40ed2d30ceb0a255f65aac5bc0514cddead0d10f7ba781b64eaebf8f10273c82`.

### K397 1b: what protects the window while group 2 has not been told (by source, devel `6447db943`)

**For K397's row.** Group 2's lanes **would** accept a publication with no grant (`mirror_get` reads a missing row as "no
holder", `permits`). Only the home group's refusals protect the file: every rights change answers `BUSY` while
`mirror_pending` (`efs_delegation_apply_attrs`, `delegation.c`), and a rights query is answered `OK` only after the other
group is told (`host_delegation_view`, `raft_host.c`). So another mount gets no descriptor in the window. A path
`truncate()` or `chmod()` is refused too.

**This rests on: only `open()` or `create()` yields a handle a mount can publish with.** `efs_file_open` is called only
from `open.c` and `namespace.c`, each followed by the rights attach, and a failed attach fails the call. There is no
export by handle (`plock_init.c` clears `FUSE_CAP_EXPORT_SUPPORT`, D42), no `tmpfile` handler, and no other program links
the write path. A change that gives a mount a handle without that attach must revisit this.

**Inode numbers are not handed out again.** A generation does not separate two lives of a number: every create writes
`row.generation = 1` (`create.c`). What closes it is the allocator (`init.c`, `alloc_next_free`, `alloc_hint_or_next`): a
number is taken only at or above the shard's watermark, which each allocation moves past it, and a number whose inode key
has transaction history is skipped. The code also allows for a watermark that lags; I found no writer that lowers it, and
a removed file with no transaction history under a lowered watermark would not be caught. `architecture.md` says the
generation changes on reuse, which `create.c` does not do.

**What another mount's `open()` sees.** It returns success: its own rights query makes the member tell group 2 (two
commits), then the creator's rights are recalled. If the telling keeps failing, the query answers `BUSY` and the `open()`
waits within its own budget, then fails. Measured on a healthy three-member cluster (xefs2, `6447db943` plus part 1,
without 1b: the archived head did not carry it; `scripts/evidence/k397/other_open.py 500`: create on one mount, open at once from another while the creator holds it):
500 opens, 0 errors, median 26.7 ms, p99 66.7 ms, max 92.6 ms. That time includes the recall, and the run does not show
how many of the opens arrived before the telling had finished.

### K397 1b: the stamped `sixcut` with parts 1 and 1b, without part 2

`c427a917a` with `timed.py` and `exchanges.py`, `sixcut` eight copies at once, two rounds, `fcstor003`. All 16 runs
still fail (14 `hand-overs never settled`, 2 `calls after the leaders settled did not happen`): a green needs part 2.
53 `fsync()` calls returned `EIO`:

| group | calls | returned after |
|---|---|---|
| a delegation wait ran out with nothing moved: the admission fails at that wait | 42 | 30 s |
| an `ADMIT` was answered `OK` (movement), a later stage then failed | 9 | 31 to 35 s |
| no `ADMIT` answered `OK`: the `BUSY` loop to the end of its budget | 2 | 33 s |

No request is sent after a wait that ran out (0 delegation or `ADMIT` exchanges). This is what was expected: the calls
that waited twice or more now end at the first wait. The part 1 run was on another host, so its count of failed calls
(30) is not a before figure.

Three calls returned more than 32 s after their last movement: the two `BUSY` loops (grant confirmed at 0.0 s, last
answer at 31.6 s, return at 33.4 s) and one of the nine (`ADMIT` `OK` at 0.1 s, nothing these stamps see until the
return at 32.9 s). The stamps do not place the last stretch of any of them.

Lines: `byhand-k397-1b-sixcut-c427a917a.tar.gz` sha256 `8b8f874f52c344b523fbd8382c6761cf769ebd8e95799bbe95a05e1bdede4414`.

### K397 1b: three points owed before VERIFY

**The three calls more than 32 s past their last movement.**

- Two `ADMIT` loops (33.4 s): the last request was sent at 29.6 s and answered `BUSY` at 31.6 s (2.0 s, as each before
  it), so it was in flight when the budget ended. The return came 1.8 s **after** that answer, with no request sent. By
  source that stretch is `efs_client_put_admit`'s own retry loop (`put_ticket_owner.c`): on `BUSY` it sleeps 20 ms and
  calls again, up to 50 times. Part 1 made each of those calls return at once (the record is marked stalled), so the loop
  adds at least 1 s of sleeping and no request. It is bounded, but it is the call going on after its budget ended.
- The third (32.9 s): its last stamped exchange is the `ADMIT` `OK` at 0.1 s. The fragment upload (not stamped) ended at
  about 2.4 s; the `REPORT` then had its own 30.4 s (`reason=no-progress`, outcome unknown). Within the rule.

**What the program gets when `file_grant` answers `BUSY`.**

- `fsync()` and `close()`: `EIO` (run: `after_eio.py`, 30.0 s each).
- `write()` on a blocking descriptor: never `EBUSY` or `EAGAIN` (by source). Both entry points pass the result through
  `fuse_write_errno` (`efs_fuse/write.c`), which makes it `EIO`; `ENOSPC` if the store is full (`fuse_write_full`).
  `O_NONBLOCK` gets `EAGAIN`.
- `write()`'s pressure drain does **not** end at once: a drain's `BUSY` inside the call's wait scope is "no verdict"
  (`fuse_write_admit_run`), so the writer waits for room and drains again. Each later attempt gets no new budget (stall
  mark); the writer's own pressure wait ends the call 30 s after room last moved, with `EIO` as above. Not run.

**When can `file_grant` see `NOT_FOUND` while this mount holds the file open?** By source, not while its session is
live: `efs_meta_apply_reclaim` answers `BUSY` while `nlink` is not 0 or any open lease exists (`efs_lease_any`), the
rights row is marked reclaimed only in that same deletion, and another mount's `unlink()` or `rename()` over the name
keeps the row. What reaches it: unsent bytes left after the last descriptor was released (a `close()` that failed; the
release sends the lease's `CLOSE` whatever is still dirty, `open.c`) and then removed, and a fenced session, whose calls
fail for the fence first (the [sessions page](../../how-it-works/protocols/sessions.md); not traced in code). In the
first the flush drops the bytes and no descriptor is left to tell. So the earlier "`fsync()` and `close()` return `EIO`"
for a removed file describes a case a live holder does not meet.

### K397 1b: bytes stored after `fsync()` answered `EIO` (four facts)

POSIX: `fsync()` `EIO` says the data may or may not be on stable storage, so POSIX allows it to be stored later. EFS's
own bar is stricter in one place: D128 (user, Dec 13) accepts no limit for bytes the mount **discarded** after an I/O
error appearing later. Here the mount keeps the bytes. Whether D128 also covers a failed `fsync()` or `close()` is not
decided here.

Runs: `scripts/evidence/k397/after_eio.py [more]` on trees stamped as in "rerun with every step and
member exchange stamped" above, `xefs2`, members stopped so group 2 has no quorum.
"Without 1b" is `71e86bcad5` (part 1 only), "with 1b" is `03f66a5f2`. 9 bytes written, `fsync()` failed. Held and
closed cases: two identical runs per build. Release-during-outage and failed-`fsync()` append: one run per build.

**1. Does 1b cause it?** No: without 1b the bytes are stored too. The trigger differs:

| after the members are back | without 1b | with 1b |
|---|---|---|
| file held open, no call for 60 s | not stored | not stored |
| next `fsync()` | `EIO` once more (30 s); stored when another mount then asked | returns 0, and stores them |
| `close()` done, members back right after it | not stored until another mount asked | stored about 2 s later by the FUSE release, no program call |
| `close()` and release both over while members still stopped | stored when another mount asked | the same |

"Another mount asked": the mount's log shows the other mount's request recalling its delegation (command 112) just
before it publishes; its own `stat()`, run just before, sends nothing.

So 1b changes more than when the error comes: a repeated `fsync()` can now succeed, and a release can store the bytes by
itself.

**2. Who stores them, and when.** A later call on the file, another mount's access, or (with 1b) the release that
follows `close()`. Nothing was seen to store them by time alone in 60 s; longer was not watched. They can be stored
after `close()` and after the last descriptor is gone.

**3. What the program sees.** Right after the `EIO`: `stat()` on this mount says 9; `stat()` on another mount answers
`EIO` after 30 s while the members are stopped. After the bytes are stored: another mount's `stat()` says 9 and
`open()`+`read()` returns them. `read()` on this mount was not run.

**4. `O_APPEND`.** If the record's `write()` itself answered `EIO` (outage already on): nothing was stored, a retry adds
no second copy. If `write()` returned 9 and its `fsync()` answered `EIO` (outage starts between them): the record is
stored later **and** the program's retry appends it again: `record-0, record-1, record-1`. Both builds, one run each.
A local Linux file system also leaves an appended record in the file after a failed `fsync()`, so the same retry duplicates
there too (general behaviour, not run here).

**The same question on `close()`, and the two paths end to end** (by source, `devel`; the run lines are the closed cases
above).

- `close()` is the FLUSH request (`efs_fuse_flush_ino`, `efs_fuse/write.c`): it publishes the file and answers `EIO` on
  any failure except quota (`ENOSPC` for a descriptor that could write, 0 for a read-only one). So a `close()` `EIO` is
  the same "may or may not be stored" answer as `fsync()`'s, on a second path, and the descriptor is gone either way.
- `fsync()` (`fuse_fsync_run`): publish (admission, fragments, REPORT), then the description's writeback errors, then
  COMMIT on the nodes holding the fragments. Quota is `ENOSPC`, everything else `EIO`.
- A publication that fails on either path re-marks the bytes dirty: "the bytes stay and are offered again"
  (`client/write.c`, `report_refused_end`'s comment and `dirty_snap_remark_locked`). The one exception is bytes the
  members refuse for good (`STALE`, D86): the failing call discards them, so nothing of them appears later.
- `write()` on this path: a buffered `write()` does not publish. It returns the count, and the failure is reported by
  the later `fsync()`/`close()`. An `O_SYNC`/`O_DSYNC` `write()` is `write()` then that `fsync()` and returns its
  `EIO`/`ENOSPC` (D93), with the bytes still cached. An `O_APPEND` `write()` must first reserve its range at the members,
  so with them out it fails itself (`EIO`, run above) and stores nothing. A blocking `write()` that finds no cache room
  and sees none for 30 s answers `EIO`, `O_NONBLOCK` `EAGAIN`.
- Not run: `close()` with quota, a `STALE` discard, `O_SYNC`.

Logs of every run (mounts `a.log`, `b.log`, members `n*.log`, scripts): `byhand-k397-four-facts-20261214.tar.gz`, sha256
`4ac204389123f0d2b3ca5f45d269f0503553e403c181c677182570e8e26db69e`.

**Sighting: `create()` answers `EBUSY` with group 2 down, in some clusters.** With members 3 and 4 stopped, `create()`
answered `EBUSY` after about 30 s in 7 of the 14 runs, on both builds (`devel.log`, `devel-5`, `head-3`, `-4`, `-5`,
`-7`, `-8`); the other clusters created at once. In all 7 the first group-0 leader was member 1; in the 7 good ones it
was member 1 twice.

**Correction.** This page said no retry in such a cluster ever succeeds. That was wrong: each of the 24 retries stopped
members 3 and 4 again before calling `create()`. Retries made after the members returned succeed (below).

### After the `EBUSY`, and a clean unmount with kept bytes

`scripts/evidence/k397/more_facts.py`, `devel` `074b1dc0b`, `xefs3`, a new six-member cluster per run.

**Clean unmount while the members are still away** (`umount`, 2 runs, both the same; a third run's `create()` kept
answering `EBUSY`, NOTRUN). `fsync()` `EIO` after 30 s; `read()` on the same descriptor at once: the 9 bytes; a new
`open()`+`read()` on that mount: `EIO` after 30 s; `close()`: `EIO` after 30 s. Then `fusermount3 -u`: **returns 0 at
once**; `efs-fuse` stays 111 s, exits 1 and logs `UNMOUNT DATA LOSS: 1 chunks never put`. After the members return,
another mount reads the file as size 0. So the kept bytes are dropped, and the unmount command reports success. The log
line also says the writes "were never reported", which is wrong here.

**After the members return** (`ebusy-first`, the stop before the cluster's first create: 2 of 5 clusters hit `EBUSY`,
36 s). 20 s after the continue: `stat()` of the failed name `ENOENT`; 4 of 4 new names created at once; the first name
created; `mkdir()` and a create in it; a fresh mount creates; a create 150 s later. Group 0: member 1 leads, term 1,
commit and applied 66 on all three voters. With a file and a directory made before the stop (`ebusy`), 6 of 6 clusters
created with group 2 down. Small counts. Not run: writes to a file that existed before an `EBUSY`; `mkdir()` while the
members are still stopped.

Logs: `byhand-k397-unmount-ebusy-20261214.tar.gz`, sha256
`9ca46ae1284e52e90ac8acf5e3e63b962c7980ed19497fc0de0e6cd59e204fe1`.

### Which call fails, the reopen after the return, and a return during the unmount

Same script, product code at `devel` `5d447bcce`, probe at `2e03d62e4`, `xefs3`, a new six-member cluster per run, one
file made before the stop. Errno and time are the caller's. `outage` keeps the written descriptor open;
`outage-closed` closes it first. Two runs of each.

| Call, after `fsync()` returned `EIO` | Descriptor held (2 runs) | Descriptor closed, `close()` `EIO` 30 s (2 runs) |
| --- | --- | --- |
| `stat()` on this mount | 9 bytes at once | `EIO` after 16.5, 16.6 s |
| `read()` on the held descriptor | the 9 bytes at once | none |
| new `open()` on this mount | `EIO` after 30.0 s | `EIO` after 8.0 s |
| `open()` on a second mount | `EIO` after 30.0, 30.2 s | `EIO` after 30.0, 30.8 s |
| `stat()` on the second mount | `EIO` after 30 s | `EIO` after 30 s |
| new `open()`+`read()` after the return, at once and 30 s later, both mounts | the 9 bytes | the 9 bytes |

`open()` is the call that fails; `read()` is never reached. So `stat()` answers 9 at once from the mount's own rights
only while a descriptor is open; after `close()` it waits and fails like the other calls.

**Members return 30 s into the unmount wait** (`return30`, 3 runs, all the same): `close()` had returned `EIO`;
`fusermount3 -u` returns 0 at once; `efs-fuse` is still running at 30 s; after the continue it exits **0** about 1 s
later (31.2 s after the unmount began), with no `UNMOUNT DATA LOSS` line, and the second mount reads the 9 bytes.

The first round of `outage` and `outage-closed` (no file made before the stop) is NOTRUN: all 6 `create()` tries of each
returned `EBUSY`, each try with members 3 and 4 stopped again; group leaders were not recorded.

Logs: `byhand-k397-unmount-cells-20261214.tar.gz` (`xefs3`, `~admin/evidence/`), sha256
`be6e2bb30edbe33e3286f5d59a16a8b38ec761d910fc6f89de662978e73aacc3`.

### K217's give-up: the cells past its test (the third class of `fsync()` `EIO`)

`scripts/evidence/k217/after_giveup.py`, product code at `devel`, `xefs3`, three members, one record given up with the
hook (`EFS_FAULT_GIVE_UP`, what `report-stuck` does), three runs, all the same. The hook fires **once**: it removes its
trigger file before it gives up, and each mount log has one `fault-give-up` line. The range is below the file's published
size.

| After the first `fsync()` `EIO` | Result |
| --- | --- |
| `read()` of the range, writing descriptor and a new one | the stored bytes |
| second and third `fsync()`, `write()` on the writing descriptor | `EIO` |
| every descriptor closed, `open()` again, `write()`/`fsync()`/`close()`: same range, below it, above it | `EIO` |
| another file on the same mount | works |
| second mount: reads, then writes this file | works |
| this mount after that: `write()` of the range | `EIO`; `read()` returns the second mount's bytes |
| `ftruncate()` to the lost chunk, then to 0, on this mount | returns 0; `write()`/`fsync()` still `EIO` |
| `fusermount3 -u` | 0, `efs-fuse` exit 0, no `UNMOUNT DATA LOSS` |
| fresh mount | reads and writes the file |

So the file stays unwritable on that mount until it is remounted. This is not L42's behaviour.

**What latches it, by source.** The give-up path calls `wb_error_record_add` (`src/client/write.c:4027` for
`report-stuck`): `unresolved` goes up and `efs_wb_error_sync` answers `EIO` while it is not 0; `wb_error_retire` keeps the
node while it is not 0, so closing every descriptor changes nothing. Only a publication of that record or
`wb_loss_settle` lowers it. `wb_loss_settle` needs `given_up`, which is counted only when a lost byte was noted, and
`efs_client_lost_note` (`src/client/ops.c:493`) notes one only for bytes **past** the published size. Below it, nothing
clears the error for the life of the mount. Past it, a truncate below the lost byte does (`ops.c:463`, K201).

**Why D86's route differs.** `report_refused_end` (`write.c:4260`) calls `efs_dcache_take_back` and records no
unresolved error, so only the failing call reports and the next `fsync()` returns 0.

**Other causes, by source, not run.** `report-span-lost` reads the mount's own landed span back from the members; it fails
only if the fragments are gone or wrong there. No hook forces it. A cut past a lost byte (`report_drop_rest`) removes the
cached entries, so `read()` returns stored bytes (K201's mounted test). A removed inode (`dcache_retire_gone`) is another
mount's removal of a file this mount still holds dirty bytes of with no open descriptor (K102's shape); an open
descriptor keeps an unlinked file alive, on the same and on another mount (`peer_open_unlink_nlink`).

`report-stuck` is a route real runs took ([K038](../k/K038.md), [K017](../k/K017.md)).

Logs: `byhand-k217-latch-20261214.tar.gz` (`xefs3`, `~admin/evidence/`), sha256
`b5866b7e1d628cfb25dc92c8edfddfa2c1f1a6eb5680c63feeeff8029edb6a20`.

### Private libfuse 3.18.3 and lazy unmount (by source)

`fuse_session_unmount` calls `fuse_kern_unmount` (`lib/mount.c`, tag `fuse-3.18.3`, read upstream: no source tree is kept
on the hosts). If the connection is already gone (`POLLERR`: an external `fusermount3 -u`, or an abort) it does nothing.
If the file system is **still mounted**, every path is lazy: as root `fuse_mnt_umount(..., lazy=1)`; otherwise
`umount2(MNT_DETACH)`, then `fusermount3 --unmount --quiet --lazy`. `efs-fuse` reaches it still mounted when its
session loop ends on its own side: `SIGTERM`, `SIGINT` or `SIGHUP` (`fuse_set_signal_handlers`), a loop error, or a start
failure after the mount. The detach comes before the last drain, so the path disappears while the client may still report
`UNMOUNT DATA LOSS`. `SIGKILL` and `_exit` never reach it and leave a dead mount. A fenced mount does not end by itself,
and the data-loss exit 1 after `fusermount3 -u` detaches nothing. K398's "clean unmount works" is a real
`fusermount3 -u`: the test asserts `cluster.notes` is empty, and the harness writes a note when it has to fall back to
`fusermount3 -uz` (`Mount.lazy` in `tests/k33_daemons.py`; `scripts/client.sh` `--force-discard` also detaches lazily).

Rule for evidence (fable, Dec 14): a "clean unmount" cell is `fusermount3 -u` returning 0 while `efs-fuse` is alive, then
the process exit code. A kill followed by the mount point being gone is never cited for unmounting. Does `efs-fuse` end
by itself while mounted? No `fuse_session_exit` or `fuse_exit` call exists under `src/client`; the `exit` sites are the
launcher and the `perf` child. What is left is `abort()` on broken invariants (`progress.c`, `node_cache.c`,
`inode_rpc.c`, `write.c`, `append.c`, `writeback.c`, `open.c`, `put_ticket_owner.c` in fault builds) and fatal signals.
Fenced and replaced mounts stay and answer `EIO`. The operator guide says so under "Mount and unmount a client".

### Which bound ends the `stat()` of the file after `close()` answered `EIO`

`scripts/evidence/k397/more_facts.py stat-0`, `stat-45`, `stat-first`, product code at `devel`, `xefs3`, two runs each.
`stat()` issued 0 s and 45 s after `close()` returned: in one run of each it returned `EIO` after **16.3 s**, the next
`stat()` after 8.0 s; in the other it answered 9 bytes at once from the mount's own rights. The same time at 0 s and at
45 s: the bound is counted **from the call**, not from the start of the outage. The mount's log shows the calls are
`LOOKUP`s: `reply-eio call=ll_lookup ms=8248`, `8014`, `8018`, so one lookup gives up after about 8 s and `stat()` makes
two. By source, not verified: a flush by a caller with no wait scope starts no round later than
`EFS_FLUSH_ROUNDS_MS` = 8000 (`src/client/write.c`), and this mount holds unpublished bytes of the file; no flush line in
the log confirms that the lookup runs it. It is not L37's 16 s (`LL_DATA_DEADLINE_MS`, data requests). `stat-first` (a
stored, closed file, asked the moment the members stop) answered at once on both mounts, so it says nothing about the bound.

Logs: `byhand-k397-statbound-20261214.tar.gz` (`xefs3`, `~admin/evidence/`), sha256 `bb430c2a812606d9b649100bb9020459f4e670aa083abc919954d58633aa114a`.

### K106 passes cited by this session, after the unknown-cell-name hole

- **`sixcut` control, 7 of 8 (xefs1):** shown to have run. Each of the seven passing controls counted four
  `K106 accept starved: six: N hand-overs` lines, which only `sixcut` prints four of. The raw log of one (`ctl-1.log`) is
  kept in `byhand-k395-pairs-0374a12d0.tar.gz`; for the other six the count was recorded and the logs were not kept.
- **The "3 of 3" control** on [the K387 proofs page](k387-proofs-20261214.md) is another session's run; not audited here.
- **`one_healthy`, 24 of 24 (`dc4090580`):** **void**, only exit codes and seconds were kept. Run again: `71e86bcad5`,
  eight copies at once, three rounds, `fcstor003`: **24 of 24 PASS**, each with its `one_healthy: N hand-overs` line
  (`byhand-k106-one-healthy-71e86bcad5.tar.gz` sha256 `dcb226dd79faef00fb807ac33fd482b0721ca5da594438113e1e6344a9d4a87b`).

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
The fourth follow-up's trees on `fcstor003` were removed. Its kept copies also left their cluster stores directly under
`/data1/05` (and earlier series under `/data1/05` of `fcstor005`): 94 and 136 directories, all matched to this work by
their logs or name lists and removed on Dec 14.

### Removal by name pattern on `fcstor005` (Dec 14, 16:12Z)

One removal used patterns (`/data1/09/byhand-*`, `/tmp/efs/runs/byhand-*`, `/tmp/efs/mounts/byhand-*`,
`~/efs/src/*-tsan`, `~/efs/src/*-k398san`) and did not list first; its output shows only what was left. `~/efs/src` is one
shared ORCD home. By this session's command log these existed and matched, all made by it: `/data1/09/byhand-tsan`,
`/tmp/efs/runs/byhand-tsan`, `/tmp/efs/mounts/byhand-tsan`, `~/efs/src/0db1e28cd-tsan`, `~/efs/src/6d7c9ff3d-tsan`,
`~/efs/src/b4c9aedb9389-k398san`. The log cannot show that nothing else matched: a missing tree whose name ends in `-tsan`
or `-k398san` should be matched against this time. `/data1/09` was empty afterwards.

### `stat()` at the first moment of a one-member stop (arm (a), `fcstor005`)

`scripts/evidence/k397/more_facts.py moment-a3` (group 2's leader stopped 20 s) and `moment-a4` (a follower), 3 runs
each, `devel` `eda933d1e`, all the same: at the stop `stat()` of a file with and without unwritten bytes,
`open()`+`read()` and a second `write()` all succeed, and so do `fsync()`, `close()` and the second mount's read after.
No error. An earlier pass on the server-only `fcstor012` is not evidence (D117).
### K403: why the error was "unresolved", and the change (branch `claude/k403-latch`; no mounted run yet)
### K403: why the error was "unresolved", and the change (branch `claude/k403-latch`)

**Why it exists.** `unresolved` is D27's sticky state (user, Oct 2): a stalled record keeps its dirty bytes, every
`fsync()`/`close()` answers `EIO` while it does, and only its publication ends that. `publish-stalled` still does exactly
that. K38's `report-stuck` and `report-span-lost` (commit `48c78447a`) took the same counter but **abandon** the record:
nothing is retained, so nothing can ever publish it and lower the count. K201 later gave one way out, for a lost byte
past the published size (a truncate).

**The change.** All three give-ups (hook, `report-stuck`, `report-span-lost`: the route of cell 3b) pass
`dcache_identity_abandon`. With no lost byte, the error now ends once the chunk's copies are gone: at once in
`dcache_given_up_drop`, when the PUT in flight ends, at once when newer bytes wait (they are what publishes) or when the
unit is dead (the claim drops every member before anything is sent). It leaves `EIO` once on each description open then
(`efs_wb_error_lose`), as after D86's discard. Only this give-up's own count is lowered; a D27 stalled record keeps the
file failing (`tests/test_wb_runtime.py`). A lost byte past the published size keeps K201's behaviour: `EIO` until a
truncate. A give-up in a background report with no description open tells nobody: the `close()` that left the bytes had
already answered `EIO`. `dcache_retire_rejected` passes the same function for a deleted, closed file, where no
description exists.

Run so far (Mac): the sliced harnesses `test_k201_ordered_size`, `test_k38_stale_span_replay`, `test_k38_report_bound`,
`test_wb_runtime` and eight others pass. Owed: `tests/test_k403_write_latch.py` red on `devel` and green here; the K190,
K382, K217 and K201 mounted cells; ASan and TSan; `make -i test` against `devel`; a `tests/budgets.tsv` row for the new
test, from a measured run.

**Mounted runs (Dec 14, `fcstor005`, TCP, loopback, three members; `devel` `eda933d1e` against the branch,
`4dc24dd6f`).** `tests/test_k403_write_latch.py`: red on `devel` 3 of 3 (31 failed checks each: the retried `fsync()`
and every later `write()`, `fsync()`, `close()` are `EIO` in all five cells), green on the branch 3 of 3. The full gates
on that head are under "K403: gates" below. An earlier pass on `fcstor012` is not evidence: that host is server-only
and may not mount (D114, D117).

**Past the published size** (`... past`, printed, no assert), 3 runs each, the same on `devel` and on the branch: after
the first `fsync()` `EIO`, `stat()` gives the published size 262144, and in all three cells (write at that size; the same
through `O_APPEND`; a write leaving a gap) `write()`, `fsync()` and `close()` return `EIO` and the size stays.

Logs (`fcstor005`, with the arm (a) runs): `byhand-k403-k397-fcstor005-cells-20261214.tar.gz`, sha256
`d9cb0f2a80bd84605094f7669f16add24ba8f1efcbd33028b00cfe6d597a829b`.

### `stat()` at the first moment of a one-member stop (arm (a), `fcstor005`)

`scripts/evidence/k397/more_facts.py moment-a3` (group 2's leader stopped 20 s) and `moment-a4` (a follower), 3 runs
each, `devel` `eda933d1e`, all the same: at the stop `stat()` of a file with and without unwritten bytes,
`open()`+`read()` and a second `write()` all succeed, and so do `fsync()`, `close()` and the second mount's read after.
No error. An earlier pass on the server-only `fcstor012` is not evidence (D117).

The answers to
`stat()`, `write()`, `open()` and `read()` took 0.0 s, so they came from the mount's own state; what reached the members
during the stop is the write-back at the `close()` of the reading descriptor, which in two `moment-a3` runs took 5.0 s
and succeeded.

### Removal by name pattern on `fcstor005` (Dec 14, 16:12Z)

One removal used patterns (`/data1/09/byhand-*`, `/tmp/efs/runs/byhand-*`, `/tmp/efs/mounts/byhand-*`,
`~/efs/src/*-tsan`, `~/efs/src/*-k398san`) and did not list first; its output shows only what was left. `~/efs/src` is one
shared ORCD home. By this session's command log these existed and matched, all made by it: `/data1/09/byhand-tsan`,
`/tmp/efs/runs/byhand-tsan`, `/tmp/efs/mounts/byhand-tsan`, `~/efs/src/0db1e28cd-tsan`, `~/efs/src/6d7c9ff3d-tsan`,
`~/efs/src/b4c9aedb9389-k398san`. The log cannot show that nothing else matched: a missing tree whose name ends in `-tsan`
or `-k398san` should be matched against this time. `/data1/09` was empty afterwards.

### K403: gates (Dec 14, `fcstor005`, head `4dc24dd6f`; NOT green)

`make -i test`: 0 ignored, as on `devel` `eda933d1e`. `asan-check`: 144 run, 0 failed. `tsan-check`: 133 run, 1 failed
(`tsan_tsd_destructor` NOTRUN, the known entry). `make -i test-long`: 4 ignored (no `devel` `test-long` run beside it):

- `test_k201_mounted.py dropped`: the `below` round pinned the old sticky `EIO`. Updated in `ec71de2e4`, after this head;
  by name it is green 3 of 3 on the branch and red on `devel`.
- `test_k217_dropped_read.py` `before`: expects `write()` to answer `EIO` after a given-up record below the size, and
  `EIO` on a later descriptor's `write()`, `fsync()`, `close()`. That is the behaviour this change removes. NOT updated:
  K403 cannot land until it is, and its later asserts have not run.
- `test_k211_turn_content.py` `past`: known on `devel` (K388).
- `test_make_test_recipe.py`: `test_k403_write_latch.py` has no `tests/budgets.tsv` row. Owed.

Logs: `byhand-k403-gates-4dc24dd6f-20261214.tar.gz`, sha256
`b9882753aa0831f4452c53b7a186f2e3e73bc9ccc312cac5982cfae649280755`.
