# K341 natural-election verification, December 23

**NOTRUN for the 400 ms case.** Three natural-load trials completed. The largest observed drain + tick sample was 10.611 ms. No sampled result established a leader holding its host mutex for at least 400 ms. The stock build reports periodic maxima and individual read timeout lines without a timestamp for the pass behind a maximum. A read overlapping a qualifying leader hold remains unverified.

The seven-mount POSIX workload **passed all three trials**. All 21 suites exited 0, all 21 normal stops returned 0 with clean revoke, and all nine member exits returned 0. Each result table was complete with 223 passing cases, zero failures and one skip. The sole reported errno was `ENODEV` (19), returned by `mmap()` in the suite's unsupported-mmap check on each mount. The caller saw no reported unexpected errno and the retained logs contain no `reply-eio` or read-timeout lines. The 812 sampled stats queries all exited 0.

## Seven-mount workload

| Run | Initial leaders (group 0, group 2) | Suite wall time | Stats queries returning 0 | Observed natural leadership acquisitions (g0, g2) | Maximum sampled drain | Maximum sampled drain + tick | Observed read timeout lines |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: |
| 003 | n3, n1 | 58 s | 301 | 0, 0 | 10.121 ms | 10.122 ms | 0 |
| 004 | n1, n2 | 54 s | 280 | 0, 0 | 10.610 ms | 10.611 ms | 0 |
| 005 | n2, n3 | 45 s | 231 | 0, 0 | 10.270 ms | 10.274 ms | 0 |

Member telemetry was bounded by the client's pre-mount and pre-daemon-stop markers, using both log byte offsets and event timestamps. Some placement records were flushed after the first marker even though they carried earlier timestamps. Both setup transfers and shutdown elections were excluded. Member telemetry reported cumulative overflow during the workload, so the counts and maxima describe retained observations. The sampled maxima reset at capture and have no individual pass timestamp or leader role; the drain + tick metric omits other code in the mutex interval.

## Candidate and workload

Stock devel `e3ce6ae8aba848e20eb4b5d9ec0f2320711715bf` was pinned at the start of launch preparation and built from `git archive` on fcstor004 in screen. The build recorded exit 0 and embedded the full source ID. The earlier preparation build at `46c6abdc098a69d0cc48cd376e5d79028b056a2d` also exited 0 and was superseded before the mounted workload.

```sh
make -j2 EFS_GIT_ID=e3ce6ae8aba848e20eb4b5d9ec0f2320711715bf EFS_GIT_BRANCH=devel efsd efs-fuse efs-mgmt
```

| Binary | SHA-256 |
| --- | --- |
| efsd | `607f34a9b0864bf0012efef801eb27fb02b7308fc946f1f457d28919ef047b78` |
| efs-fuse | `f92444f26e3d99423adb086303c653a3cdb6d5919f266738f759f053fb3232bf` |
| efs-mgmt | `0bc831105457ffc68f1421c17ecfbd479fc5ae6421c118069769c21844d344bc` |

The client was ORCD fcstor004 with the private libfuse 3.18.3. Members ran on fcstor005, fcstor010 and fcstor011, one member per host, over TCP at ports 24531–24533 respectively. The hosts are 24-core EPYC fcstor systems on RHEL 9.8. The client ran the existing K21 full POSIX suite with eight jobs on each of seven mounts, concurrent `.efs/stats` queries, and normal unmount. Members had 16 GiB quotas. Groups 0 and 2 were intentionally put on different leaders before the workload. Elections counted during setup and shutdown do not enter the workload totals. The earlier K342 series used intel1 with client and servers on the same host. This changes the hardware and topology.

The tracker-approved controller acquired shared cluster grants, checked resources, and used the ORCD wrapper for all four hosts. The launched command from the verification worktree was:

```sh
python3 -u scripts/evidence/k753/distributed.py e3ce6ae8aba848e20eb4b5d9ec0f2320711715bf 3 3
```

The trailing arguments request three trials, starting from the unused label 003. The launcher uses `EFS_RAFT_OBS=1` and `EFS_READ_PROF=1`, retains stdout and exit receipts, and signals only verified private daemon PIDs. The analyzer was run read-only through the ORCD wrapper, using the committed script on stdin as `python3 - "$K753_RUN"` on the held client. The run root is `/home/erbmi1/orcd/scratch/efs/e3ce6ae8aba8-sol-raft-753-01a2a398`.

## Setup attempts excluded from workload counts

Tracker refused fcstor014, which was down, and the ORCD login socket refused forwarding to fcstor013. The controller released partial grants on both attempts. The replacement server was fcstor005. Run 001 waited for the first joiner before starting the second. It stopped after the formation wait, before mounting. Run 002 formed the cluster, but the client adapter lacked the empty process registry used by the log wait. It also stopped before mounting. The member exit receipts were 0 for every member started in those attempts.

## Retained paths

- `/home/erbmi1/orcd/scratch/efs/e3ce6ae8aba8-sol-raft-753-01a2a398` (launch build, source, per-run logs and exit receipts)
- `/home/erbmi1/orcd/scratch/efs/46c6abdc098a-sol-raft-753-01a2a398` (initial build, source and log)
- `/home/erbmi1/efs/sol-raft-753-01a2a398-screen/fcstor004` on fcstor004 (screen socket directory)
- `/home/erbmi1/efs/sol-raft-753-01a2a398-screen/fcstor005` on fcstor005 (screen socket directory)
- `/home/erbmi1/efs/sol-raft-753-01a2a398-screen/fcstor010` on fcstor010 (screen socket directory)
- `/home/erbmi1/efs/sol-raft-753-01a2a398-screen/fcstor011` on fcstor011 (screen socket directory)
- `/home/erbmi1/efs/sol-raft-753-01a2a398-screen` on fcstor004 (parent and build screen socket directory)
- `/tmp/efs/mounts/e3ce6ae8aba8-sol-raft-753-01a2a398-run-002` on fcstor004 (client run directory)
- `/tmp/efs/mounts/e3ce6ae8aba8-sol-raft-753-01a2a398-run-003` on fcstor004 (client run directory)
- `/tmp/efs/mounts/e3ce6ae8aba8-sol-raft-753-01a2a398-run-004` on fcstor004 (client run directory)
- `/tmp/efs/mounts/e3ce6ae8aba8-sol-raft-753-01a2a398-run-005` on fcstor004 (client run directory)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-001/n1` on fcstor005 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-001/n2` on fcstor010 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-002/n1` on fcstor005 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-002/n2` on fcstor010 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-002/n3` on fcstor011 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-003/n1` on fcstor005 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-003/n2` on fcstor010 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-003/n3` on fcstor011 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-004/n1` on fcstor005 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-004/n2` on fcstor010 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-004/n3` on fcstor011 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-005/n1` on fcstor005 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-005/n2` on fcstor010 (private store)
- `/data1/01/e3ce6ae8aba8-sol-raft-753-01a2a398-run-005/n3` on fcstor011 (private store)

The controller and the final read-only inspection released every grant. No mounts remained under the run paths. The run directories, logs and stores were kept.
