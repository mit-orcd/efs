# RDMA rows K015, K021, K029: run plan (Dec 13)

A plan, not a result. Nothing was built or started for it. Read at devel `e9240f91c`. Verdicts: K015 NOTRUN, K021 NOTRUN, K029 NOTRUN for the parts listed here; the rows stay VERIFY and block alpha 1.0.

## Rulings needed before any run

1. **Tested commit.** The [candidate 4 run book](candidate-4-runbook-20261213.md) says K015 and K029 results taken before the K363, K367 and K342 changes do not hold, and K021's is a live gate over the same code. Proposed: run these rows on the head candidate 4 is cut from, after the last of the five landings and before the candidate starts. That is after the cut point, not before it as the planning brief asked: a run on an earlier head would have to be repeated.
2. **K029: is candidate 4's `SR` soak enough?** [D63](../decisions.md) says the four-hour RDMA soak (`scripts/soak.py --transport rdma`, one host) is the evidence K015, K029 and K043 wait for. `SR` passed on the [candidate 3 RDMA run](candidate-3-rdma-20261210.md) and candidate 4 runs it again on fcstor003. The row's Owed line still says "sustained load (S1)", and S1 is the four-host soak, which has only run over TCP. Proposed: `SR` answers it (no extra run). The alternative is the distinct-host RDMA S1 below (about 4.5 h and a harness change).
3. **K021: does seven mounts on four hosts count?** The Oct 15 W119 shape had four daemons on fcstor003-006 and seven client hosts fcstor007-013. Today only fcstor003-006 may mount (D117). Proposed: members on fcstor011-013, seven mounts on fcstor003-006 (2, 2, 2, 1). It takes all seven hosts.
4. **K015: the historical W52 A/B.** The Oct 22 page planned the baseline `2f92f2f46` against the then-current tree, about 80 client commits apart. Proposed instead: `2f92f2f46` against its child `32b472c5b`, one server commit, so only that change differs (both have the client timer fix `f52cd2dd`). TCP, as in October. Both trees predate the libfuse pin (D116), so the result would be a marked comparison, not alpha evidence. Whether the old trees build on fcstor today, and whether today's harness drives them, is not checked. Proposed: run it last and drop it (NOTRUN with the reason) if either does not work without source changes.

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
- The `ssh` key of the cluster file takes the `orcd` wrapper (`/Users/mike/git/efs/.claude/coord-scripts/orcd`); `gd_lib.py` hardcodes `task_gd_ssh.sh`, which refuses fcstor003-006. One line.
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

K015 and K021 cells (cluster files and the two plugins are written in step 2; port 18432, stores `/data1/NN/<run>/`, mounts `/tmp/efs/mounts/<run>/`, `EFS_RDMA_DEV=mlx5_2`):

```bash
python3 scripts/qualify.py run --cluster rdma-k015.json --out OUT/k015-1 --gates identity,topology,k15-lostreply --allow restart,turnover,remount
```

```bash
python3 scripts/qualify.py run --cluster rdma-k021.json --out OUT/k021-1 --gates identity,topology,k21-clients --allow restart,turnover,remount
```

The K015 TCP arm uses the same command with a second cluster file, `"transport": "tcp"`. W52 A/B, on fcstor006, once per tree (`$T` = the built tree of `2f92f2f46` or `32b472c5b`; add `--client-label default` for the baseline):

```bash
EFS_MOUNT_ROOT=/tmp/efs/mounts python3 tests/live/append_failover.py --rel $T --root /data1/NN/w52ab --port 18300 --records 20000 --writers 4
```

K029 S1, only if ruled, from fcstor003 with `ez_agent.py` in a screen on each member host, after the transport option exists. Unchecked: that `ez_soak.py` works with its controller and mounts on a host that is no member (batch S mounted on a member host), and the mount path under D117:

```bash
python3 scripts/evidence/ez/ez_soak.py --transport rdma --ctl ~/efs/ctl --work /tmp/efs/runs/s1 --out /tmp/efs/logs/$S/s1 --bin /tmp/efs/bin/$S --store-root /data1/NN/s1 --source $S --member fcstor011=172.16.223.65:18441 --member fcstor012=172.16.223.66:18442 --member fcstor013=172.16.223.67:18443 --member fcstor005=172.16.223.59:18444 --hours 4
```

Cleanup after every run: the driver unmounts and stops its own daemons; remove only the run's own `/data1/NN/<run>` and `/tmp/efs/{runs,mounts}/<run>` with `edelete --force --delete`; check no `efsd` or `efs-fuse` of the run remains; release in the tracker.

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
