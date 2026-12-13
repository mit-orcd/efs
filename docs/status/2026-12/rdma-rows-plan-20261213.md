# RDMA rows K015, K021, K029: run plan (Dec 13)

A plan, not a result. Nothing was built or started for it. Read at devel `e9240f91c`. Verdicts: K015 NOTRUN, K021 NOTRUN, K029 NOTRUN for the parts listed here; the rows stay VERIFY and block alpha 1.0.

## Rulings (Dec 13, agreed by fable; relayed by the tech lead)

These replace the proposals where they differ. The sections below that describe an `S1` run or the W52 A/B are kept as the record of what was considered; neither runs.

1. **Tested commit:** the full runs go on the head candidate 4 is cut from. The harness changes are written now and each new mode is smoked once on devel first, so cut day does not start with a harness fault.
2. **K029** closes on the candidate's `SR` soak (D63). No distinct-host S1 run.
3. **K021:** the layout as proposed (members fcstor011-013, seven mounts on fcstor003-006).
4. **K015 W52 A/B: NOTRUN**, dropped: both trees predate the libfuse pin (D116). The lost-reply mode and the cold-remount read stay owed.

## The cases and what runs them today

| row | owed case | nearest harness | gap | change |
| --- | --- | --- | --- | --- |
| [K015](../k/K015.md) | lost-reply mode on distinct hosts | `scripts/evidence/task-gd/k15_append.py` (distinct hosts; [batch R](../2026-11/batch-r-rdma-reruns-20261111.md) ran W52 20k and step-down 8k, 12 of 12) | no lost-reply mode: any write error fails it | accept injected losses with `account()` / `client_events()` of `tests/live/append_failover.py`; about 30 lines |
| K015 | cold-remount read | same | reads through the two warm mounts only | stop both mounts and all members, start them, read again (cold as `append_failover.py` means it); about 20 lines |
| K015 | historical W52 A/B | `tests/live/append_failover.py --records 20000` (one host, loopback) | none known; old trees untried | none |
| [K021](../k/K021.md) | W119 shape: seven clients, query load, concurrent clean stops (W65 beyond TCP) | `scripts/evidence/k21/seven_clients.py` (one host; candidate group `Hc` over TCP, `OR` over RDMA) | all members and mounts on one host | a distinct-host plugin with the same body; about 80 lines |
| [K029](../k/K029.md) | RDMA append under sustained load (S1) | `scripts/soak.py --transport rdma` (group `SR`, one host); `scripts/evidence/ez/ez_soak.py` (four-host S1) | ez_soak forces `EFS_TRANSPORT=tcp` | ruling 2; if S1: a transport option and the start-line check, about 25 lines |

Shared changes for the K015 and K021 distinct-host cells (`qualify.py` driver-owned cluster):

- `check_private_cluster` in `scripts/qualify.py` requires every mount under `private_cluster.root`, which is `/data1/NN` for the stores. It needs a `mount_root` key for `/tmp/efs/mounts/<run>` (the harness change D117 lists as owed); about 5 lines.
- The `ssh` key of the cluster file takes the `orcd` wrapper (`/Users/mike/git/efs/.claude/coord-scripts/orcd`); `gd_lib.py` hardcoded `task_gd_ssh.sh`, which refuses fcstor003-006. Written: it takes the cluster file's `ssh`, by default [`orcd_ssh.sh`](../../../scripts/evidence/task-gd/orcd_ssh.sh), which drops two `.bashrc` warnings from `orcd` output.
- The fault client (`EFS_FAULTS=1`) is selected by pointing `sources` for the writer mount's host (fcstor003) at the faults tree. The fault variables go in `private_cluster.env`, which also reaches fcstor004 and the members; their normal builds ignore them, so only one mount loses replies and the other is the peer whose writers must finish.

All of this can be written and unit-checked without hosts, about 1 to 2 hours (estimate).

## Hosts

All seven are `mlx5_2`, one subnet (tracker): fcstor003-006 = `172.16.223.57`-`.60`, fcstor011-013 = `172.16.223.65`-`.67`. Cross-host RDMA between these two groups carried data in the [Oct 15 run](../2026-10/orcd-devel-qualification-20261015.md) (on older software); the pre-flight below checks it again. A host booked as a client is not also a cluster member (D117).

| run | members | mounts | hosts busy |
| --- | --- | --- | --- |
| K015 lost-reply + cold read | fcstor011, 012, 013 | fcstor003 (losing), 004 (peer) | 5 |
| K015 W52 A/B | loopback on one host | same host | 1 (fcstor006) |
| K021 | fcstor011, 012, 013 | fcstor003 x2, 004 x2, 005 x2, 006 x1 | 7 |
| K029, only if S1 is ruled | fcstor011, 012, 013, 005 | fcstor003 (two mounts) | 5 |

A host is used as a member or as a client, never both (D117). Three members and not four for K021: a fourth member would have to come from fcstor003-006 and leave three client hosts.

**K018 and the K363 session.** It answered on Dec 13: K018 step 1 has not started (it waits on the K363 hand-over). No hosts, `/data1/NN` slots or hold time are picked and no host was checked. Its brief has a client and three members from fcstor003-006 and 011-013, released before the candidate 4 cut. So the timing here cannot be fixed yet: these runs follow K018's release, and its duration is unknown. K018 goes first; re-read `/api/held` before the start.

## Order and duration

After K018 releases, on the head of ruling 1:

| step | run | planned wall (estimates unless stated) |
| --- | --- | --- |
| 0 | build both trees, link pre-flight | 20 min |
| 1 | K015 lost-reply + cold read, 3 runs RDMA and 3 TCP | 1 h (Task N lost-reply runs took 44 to 229 s each) |
| 2 | K021, 3 runs | 40 min (one-host suite walls were 49 to 51 s on fcstor003, [K300](../k/K300.md)) |
| 3 | K015 W52 A/B, one run per tree | 20 to 100 min (Task N 20k runs took 554 to 2,878 s on intel1) |
| 4 | K029 S1, only if ruled | 4 h 30 min (batch S: 14,647 s plus setup) |

Without S1: about 2.5 to 4 h before the candidate 4 start. With S1: about 7 to 8.5 h; step 3 can then run on fcstor006 beside step 4. Candidate 4 needs fcstor003-006 as lanes A-D, so none of this overlaps its groups. Release each host when its last step ends.

## Commands (step 2; none run yet)

Variables: `S` = the commit of ruling 1, `ORCD=/Users/mike/git/efs/.claude/coord-scripts/orcd`, `SID` = the running session's id, `NN` = the store slot from the checkout.

Checkout, once per host, and release after (fields as the tracker's `GET /api/` lists them; a host checkout carries no client or member role, so D117 is kept by the host table above):

```bash
curl -s -X POST 127.0.0.1:8765/api/checkout -H 'Content-Type: application/json' -d '{"session_id":"'$SID'","agent":"claude","title":"RDMA rows K015 K021 K029","purpose":"K015","host":"fcstor011"}'
```

```bash
curl -s -X POST 127.0.0.1:8765/api/release -H 'Content-Type: application/json' -d '{"session_id":"'$SID'","host":"fcstor011"}'
```

Build (binaries in `/tmp/efs/bin/$S`, source in `~/efs/src/$S`, libfuse 3.18.3 already deployed):

```bash
EFS_SESSION_ID=$SID scripts/efs-build.sh $S fcstor003 fcstor004 fcstor005 fcstor006 fcstor011 fcstor012 fcstor013
```

The faults tree is a second `git archive` of `$S` built with `EFS_FAULTS=1`, as in the [candidate instructions](../2026-11/candidate-run-instructions-20261130.md); `efs-build.sh` makes none.

Link pre-flight, each of the seven hosts:

```bash
$ORCD fcstor003 'cat /sys/class/infiniband/mlx5_2/ports/1/state; ibv_devinfo -d mlx5_2 | grep -E "state|link_layer"'
```

Across the two groups, from each of fcstor003-006 to each of fcstor011-013 (IPoIB reachability only; the RDMA path is shown by the runs' transport lines):

```bash
$ORCD fcstor003 'for h in 65 66 67; do ping -c1 -W2 172.16.223.$h >/dev/null && echo ok $h || echo FAIL $h; done'
```

K015 and K021 cells. The harness is written (Dec 13): [`mk_cluster.py`](../../../scripts/evidence/task-gd/mk_cluster.py) writes the cluster description, [`k15_append.py`](../../../scripts/evidence/task-gd/k15_append.py) `--lost-reply --cold` and [`k21_clients.py`](../../../scripts/evidence/task-gd/k21_clients.py) are the plugins, and `qualify.py` takes `private_cluster.mount_root`. Run from the repository root; `$B` = `/tmp/efs/bin/$S` or the built tree, `$F` = the faults tree, `RUN` = a run name.

```bash
python3 scripts/evidence/task-gd/mk_cluster.py k015 rdma-k015.json --transport rdma --source $B --faults $F --store-root /data1/NN/RUN --mount-root /tmp/efs/mounts/RUN --node fcstor011=172.16.223.65:18432 --node fcstor012=172.16.223.66:18432 --node fcstor013=172.16.223.67:18432 --mount fcstor003 --mount fcstor004
```

```bash
python3 scripts/qualify.py run --cluster rdma-k015.json --out OUT/k015-1 --candidate $S --gates identity,topology,k15-lostreply --allow restart,turnover,remount
```

K021 is the same with `k021`, the gate `k21-clients` and `--mount` given seven times (fcstor003, 003, 004, 004, 005, 005, 006).

Cleanup after every run: the driver unmounts and stops its own daemons; remove only the run's own `/data1/NN/<run>` and `/tmp/efs/{runs,mounts}/<run>` with `edelete --force --delete`; check no `efsd` or `efs-fuse` of the run remains; release in the tracker.

## Harness smoke (Dec 13)

Purpose: show that the new harness modes run end to end before cut day, for K015 and K021. Verdict: PASS for the three plugin runs. Not a row result: each was one run, on devel's product code before the candidate is cut, so both rows stay VERIFY.

- Source: `021922c15` (this branch; `src/` as devel `9801a3326`), built on fcstor003 in `/tmp/efs/runs/rdma-rows/{src,faults}` (`EFS_FAULTS=1` for faults) with libfuse 3.18.3 and `EFS_GIT_ID=021922c15387`, copied to the other hosts. Not built with `efs-build.sh`: the shared home has no inodes left (below). The driver and plugins ran from the Mac worktree with the fixes of this commit (`orcd_ssh.sh`, `private.host`, the restart after K021's stops).
- Environment: three members on fcstor011-013, stores `/data1/08/rdma-rows-*`, 16G quota, `--direct-io` as `_node start` runs them, mounts on fcstor003-006 under `/tmp/efs/mounts/`; `mlx5_2`.
- Commands: `mk_cluster.py` and `qualify.py run --candidate 021922c15387` as above.

| run | transport | result |
| --- | --- | --- |
| K015 lost-reply + cold restart, 2000 records | RDMA | PASS: 1,996 acknowledged records exact in 4 views (warm and cold, both mounts), 4 lost replies, 102.8 s |
| K015, same | TCP | PASS: same counts, 43.4 s |
| K021, seven mounts on four hosts | RDMA | PASS: 7 suites exit 0 in 36.8 s, `.efs/stats` exit 0 only, 7 clean stops, members stop |

`identity` PASS and `topology` NOTRUN (no declared shape, so the driver's overall verdict is NOTRUN) in all three. Members and mounts print `transport rdma: rdma on mlx5_2` (RDMA runs) in their logs.

**Risk for candidate 4:** the `erbmi1` shared home is at its file-count quota (1,125k of 1,125k). `efs-build.sh` failed there with `Disk quota exceeded` on Dec 13, so the candidate's build on fcstor will fail until files are removed. The directories under `~/efs/src/` belong to other sessions and were not touched.

## Pass criteria

Every RDMA run must also show the start line (`transport rdma: rdma on mlx5_2`) from every member and mount; without it the run does not count. A failing run is reported as FAIL; no time bound is raised.

**K015, lost-reply** (3 of 3 on RDMA and 3 of 3 on TCP: the plan file marks the row "either (both needed)"; the run count is mine):

- Each run injects at least one lost reply; a run with none does not count.
- Four writers on two hosts append 4096-byte records to one file opened `O_APPEND`. A `write()` may fail only where the client logged an injected lost reply, and each such loss has an `append-abandon ... rc=0` line. Every other `write()` returns 4096; `fsync()` and `close()` return 0; no `write()` takes 30 s.
- Every acknowledged record is read back exactly once, intact and in each writer's order; no failed write's record is visible; zero bytes appear only as whole 4096-byte holes, at most one per injected loss; the file size is 4096 x (acknowledged + holes).
- The two writers on the peer mount complete all their records (the lost replies never strand the append frontier).
- That holds through both mounts, and again after both mounts and all members are stopped and started.
- No REPORT receive timeout in either client log.

**K015, W52 A/B:** same checks without losses; the fixed tree has 0 REPORT receive timeouts and every final `fsync()` returns 0 within 30 s. The baseline's result is recorded, not judged.

**K021** (3 runs of 3; the run count is mine):

- `posix_suite.py --suite all --jobs 8 --timeout-s 30` on all seven mounts at once exits 0 on each.
- While it runs, reading `.efs/stats` on every mount exits 0 or 75 (not indexed yet), never anything else.
- Then all seven unmount at once: each stop exits 0 within 600 s, each `efs-fuse` exits 0 and logs `session revoked at unmount ... rc=0`; no `stop-refused`.
- Then each `efsd` exits 0 on `SIGTERM` (W65 over RDMA).
- Each run records which member leads each metadata group. A timeout of `dir_many_files` or `names_crazy_dirs` with one member leading both is read against [K300](../k/K300.md) and [K256](../k/K256.md) before any verdict; it is still a FAIL of the run.

**K029** (whichever soak ruling 2 picks):

- Every `write()`, `fsync()` and `close()` on the shared `O_APPEND` file succeeds: no `EIO`, no `EBUSY`, also across the member kills.
- Every acknowledged record is exact through both mounts at each verify and after the final remount.
- No REPORT receive timeout in a client log.
- "No stall": no whole minute without an acknowledged append `fsync()`, outside a kill or restart event and its recovery (at most 300 s). The one-minute threshold is mine. `ez_soak.py` writes a cumulative append count to `progress.log` every minute; `soak.py` (group `SR`) records only the total. If ruling 2 picks `SR` and this criterion is wanted, the per-minute count has to land in `soak.py` before the candidate is cut.

## Not covered

- Seven physical client hosts, and a fabric other than this InfiniBand subnet.
- The Oct 15 run's cross-host peer suite and post-restart persistence gates: the K021 row's Owed line does not name them.
- Kill modes of the append gate (K110's row), the combined kill and lost-reply mode.
- No append throughput bar: none of the three rows sets one.
