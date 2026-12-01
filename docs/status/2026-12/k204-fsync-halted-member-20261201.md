# K204: fsync() up to 12 s with one member stopped (Dec 1)

Row: [K204](../k/K204.md). Release gate: NOTRUN (no change under `src/`).
**Verdict: measured, nothing fixed. `fsync()` returned 0 in 260 of 260 runs on devel, after 5.0 to 12.3 s. Not all of the
12 s is detection of the stop: in 17 of 24 traced slow runs a member was still waiting on the stopped member 0.5 to
1.7 s after its own down-mark of it, and in 2 more the mount acted on its own down-mark 2 s late.**

## In operator terms

A process calls `pwrite()` of 1 MiB and then `fsync()` on a mount, 1 s after one storage member is stopped
(`SIGSTOP`: connections stay open, nothing is answered). A quorum is running. `pwrite()` returns the full count within
1 ms. `fsync()` returns 0, no errno, after 5.0 to 12.3 s. POSIX sets no time limit; 0 means the data is on stable
storage (the bytes were not read back in these runs). The same two calls 20 s after the stop, on another file of the
same mount, take 25 ms or less.

## Distribution

TCP, one call per fresh cluster, 20 runs per cell, product binaries, no timing lines added. Condition: the stopped
member leads no metadata group (N), group 0 (I), group 2 (O), or has no metadata vote (D); the digit is its number.
Seconds spent in `fsync()` for the first call after the stop:

| Members:condition | min | median | 9th decile | max | runs over 7.1 s |
| --- | --- | --- | --- | --- | --- |
| 3:N1 | 5.006 | 5.016 | 6.067 | 6.067 | 0 |
| 3:N2 | 7.006 | 7.010 | 7.012 | 7.012 | 0 |
| 3:I1 | 6.057 | 6.059 | 6.060 | 6.061 | 0 |
| 3:I2 | 6.057 | 6.059 | 6.060 | 6.063 | 0 |
| 3:O1 | 6.056 | 6.059 | 6.060 | 6.062 | 0 |
| 3:O2 | 6.058 | 6.059 | 6.060 | 6.060 | 0 |
| 6:N1 | 7.012 | 7.013 | 7.026 | 7.039 | 0 |
| 6:N2 | 5.012 | 6.067 | 10.022 | 10.514 | 7 |
| 6:I1 | 6.058 | 6.061 | 6.065 | 6.071 | 0 |
| 6:I2 | 6.058 | 6.071 | 10.513 | 10.909 | 4 |
| 6:O2 | 6.058 | 9.299 | 10.515 | **12.314** | 13 |
| 6:O3 | 6.060 | 9.341 | 12.113 | 12.118 | 15 |
| 6:D5 | 7.012 | 7.014 | 7.022 | 7.032 | 0 |

39 of 260 runs took more than 7.1 s, all with six members and a stopped member 2 or 3.

## The waits, and what ends each

Times in this page's timelines are seconds after the `SIGSTOP`; `fsync()` starts at 1.0.

| Who waits on the stopped member | Ends at | Kind |
| --- | --- | --- |
| Mount: PUT admission and fragment uploads | its node cut (1 s silence and a 5 s exchange bound, `node-waiter-cut`) or an unanswered 5 s declaration (`node-dial-silent`) | detection by progress ([D64](../decisions.md)); the member is not yet known stopped |
| Mount: third fragment after two are acknowledged | at most 2,000 ms, then a fresh connection, on which the 5 s declaration starts (3:N2, 7.0 s) | fixed wait, member not yet known stopped |
| Member: session lookup forwarded to the stopped leader of group 2 | that member's own down-mark, 10.25 to 11.97 s | detection by heartbeat; ends on the event (limit of [K205](../k/K205.md)) |
| Member: PUT ticket status check forwarded to it | 400 ms per try on an open connection; a new connection runs to the 2 s connect bound, and the down-mark does not cut it | **fixed wait, goes on after the member is marked down (F2)** |
| Mount: upload attempt in `poll()` | the next wake: a reply, or the end of a slice of at most 2,000 ms; the mount's own mark does not wake it | **mark acted on up to 2 s late (F3)** |

In the traced runs of 3:N1, 3:N2, 3:I1, 6:N1, 6:I1 and 6:D5 (2 each) no member waited on the stopped member for this
call, and `fsync()` returned within 0.06 s of the mount's cut: detection. 3:I2, 3:O1 and 3:O2 were not traced.

## Traced runs

61 traced runs, 24 over 7.1 s. Of those 24:

| What ended the call late | Runs |
| --- | --- |
| A member waiting on the stopped member past its own mark by 0.538 to 1.674 s (F2) | 17 |
| The mount acting on its own mark late: returned 1.99 s after it (F3) | 2 |
| A member's session lookup that ended at its mark, no wait past it (returned at 10.28 to 10.32) | 4 |
| The mount's 2 s wait for the reply of member 1, which was itself waiting on the stopped member; ended before member 1's mark | 1 |

In the two F3 runs the mount marked the member at 7.02. Upload attempts whose last reply had come at 1.41 ended at 7.42;
those whose last reply had come at 3.01 ended at 9.02, the first end of a 2 s slice after the mark, and `fsync()`
returned then. `fsync_waits.py` counts the mount as "past its own cut" in 4 runs: in the other 2 (both also F2) the
timeline shows the attempt waiting for member 1's reply, so they are not counted here.

No DATA_COMMIT of 50 ms or more was logged in any of the 61 runs (the line has no positive control here).

### Longest traced call: 11.06 s (6 members, stopped member 2 leads group 0)

| From, to | Wait | Ended by | Kind |
| --- | --- | --- | --- |
| 1.01 to 7.01 | mount asks member 2: PUT admissions (5,993 ms) and its fragments | mount's node cut | progress detection |
| 1.01 to 1.41 | member 6 asks member 2 for ticket status | 400 ms read bound | fixed, member not yet known stopped |
| 7.01 to 7.41 | the first attempts for those three chunks go on | the end of a 2 s slice (F3); their replacements succeed by 7.47 | mark noticed late |
| 7.06 to 7.91 | member 1 asks member 2 for ticket status, two tries | 400 ms each, busy to the mount | fixed, member not yet marked by member 1 |
| 7.47 to 9.47, 7.96 to 9.97 | the same, on new connections | 2 s connect bound | fixed, member not yet marked by member 1 |
| 9.47 to 11.47 | the same; member 1 marks member 2 down at 10.44 | 2 s connect bound | **fixed, 1.03 s past the mark (F2)** |
| 10.02 to 12.02 | the same | 2 s connect bound | **fixed, 1.575 s past the mark (F2)** |
| 12.07 | member 1 asks member 3, the leader: answered; `fsync()` returns 0 | | |

Member 1 asks member 2 during the whole call although member 2 was never the leader of group 2 (F1); the mount knew
from 7.01 that member 2 was stopped.

### Longest untraced call: 12.31 s (stopped member 2 leads group 2)

Logged: group 2 has a new leader at 0.70; the mount cuts member 2 at 7.01; member 1 refuses fragment uploads as busy
from 7.42 on; members mark member 2 down between 10.04 and 11.97 (member 1: 11.97); the mount places the last two
chunks elsewhere at 13.27 and 13.32 and `fsync()` returns 0 at 13.32; member 1 refuses those two fragments at 13.42 and
13.47, 1.45 to 1.50 s after its own mark. That these were the same 2 s connection attempts is inferred from the traced
runs (this run has no timing lines). The mount's own 2 s drain ended the last wait; member 1's attempt, begun before its
mark, was still open when `fsync()` returned.

## Why member 1 asks the stopped member (F1)

With six members, member 1 holds a replica of group 2 from the first formation and retires it when the group's voters
move (`raft-host: group 2 replica retired: this node is not a voter under 4 members`). A retired replica never learns a
later leader. An upload to member 1 for a group 2 file needs a ticket status check, and `server_raft_host_submit`
(`src/server/raft_host.c:16920`) passes this frozen leader as the preferred member:

```
hint=authority.has && authority.leader!=h->raft_id?authority.leader:-1;
```

`host_local_leader()` and `host_halted_hint()` exclude a retired replica for this reason (K168). A preferred member
also bypasses the choice that avoids a member with a missed heartbeat (`host_pick_peer`), so each try spends its whole
bound on the stopped member and answers busy; the mount asks member 1 again.

- Healthy cluster, same mistake: in the 26 traced I2 and N2 runs, before the stop member 1 sent 128 of 336 group 2
  status forwards to member 2, which was not the leader; each was answered "not leader" and sent on.
- Member 1 logged the retirement in all 55 traced six-member runs. In the nine runs of the second traced set (which log
  each `host_pick_peer` choice, `scripts/evidence/halted-member/fsync_route.py`), 51 of 51 failed forwards of member 1 to
  the stopped member were made without asking `host_pick_peer`: the caller's hint was used. 14 of 14 failed forwards of
  members 5 and 6, which are not retired, were its choice: they asked the stopped member before enough heartbeats had
  missed, which is detection. A retired replica given no hint takes the same choice as they do
  (`host_remote_cmd_impl`: `host_local_leader` is -1, then `host_pick_peer`).
- Traced, 24 slow runs: upload refusals only by a retired replica in 15, by it and member 6 in 3, only by member 6 in
  2, none in 4. Every one of the 23 refusing member and group pairs sent its failed forwards only to the stopped member.
  So the refusals of member 1 are the hint path (shown by the trace); that the hint is the frozen leader rests on the
  code and on the runs in which member 1 had group 2 status traffic before the stop: in 12 of those 19 runs (I2, N2, O3)
  it asked member 2 first and was answered "not leader". Runs without such traffic say nothing either way. Member 6's
  refusals are the choice path; why it picks member 2 was not established, and the candidate below does not change it.
- Untraced, 39 slow runs: refusals only by a retired replica in 23, with a member that is not retired among them in 5,
  none in 11.

This is shown by the code, the trace and the logs. **No fixed build was run.** A candidate, not applied and not tested:

```
hint=host_local_leader(h,group); if(hint==h->raft_id)hint=-1;
```

`tests/test_forward_once.py` slices this block and asserts the current hint for a replica that is not hosted; it needs a
retired case. The same hint pattern for other forwarded commands (about line 17162) was read, not shown to be reached.

## Findings, none fixed

| | Where | What |
| --- | --- | --- |
| F1 | `raft_host.c:16920` | a retired replica's frozen leader is preferred for ticket status |
| F2 | `src/server/peer_pool.c:421-424` | a caller's 400 ms deadline is extended to the 2 s connect bound; the dial of a read-only forward cannot be cut by the down-mark |
| F3 | `src/client/write.c`, `put_fragments_parallel_once` | the mount's down mark is read once per poll slice (at most 2 s) and does not wake the poll |

The lines of F1 to F3 are unchanged on devel `9305a129f`.

## Do forwards carry the caller's remaining time?

By reading `14e68cbd0`, not forced here. No: server request threads set no deadline.

| Forward | Bound | Cut by the down-mark |
| --- | --- | --- |
| Read-only (ticket status, read index, orphan proof) | own 400 ms; a dial up to 2 s | no |
| Resendable (session lookup, decide, resolve, drop, retire, some prepares) | 30 s socket timeout | yes, or at a new leader |
| Resendable inode reads (GETATTR, LOOKUP, READDIR) | 30 s socket timeout | yes (mark only) |
| Every other mutation (for example ticket admission) | 30 s socket timeout, dial hello included | no |

In the traced runs the commands seen going to the stopped member were ticket status, session lookup and the background
expiry switch.

## Method

- Source: devel `14e68cbd0`; built from base `6ede10a1e` plus `git diff --binary 6ede10a1e 14e68cbd0 -- . ':!graphify-out' | gzip -9`
  (patch sha256 `8a27f5547a29eb9af970c9fe6ebd8000b1e8257494bb462cb6b5b400a5174193`).
- Product binaries (distribution): `efsd` sha256 `433bf4cf24a37a173134e79fd40e70422fcb58d2659ecf624ba34a9d2e726e9f`,
  `efs-fuse` `98b670f1b8afc0a79e41116560962a2727d59fd58d6f9e0a82687d58f33e8da1`. Traced binaries: first set (52 runs)
  `efsd` `15a95d4521906020ef6c9c019f09071855a8fc6ee4532a2cca4dd1284d201b9f`, `efs-fuse`
  `bafa2e1b18d4628a72387a7210dc845c8ec129e8dba2f04599e4518bab675dc6`; second set (9 runs) `efsd`
  `dfd08a24f2dfc4e35c0395cd91bdf36404d2e11b4abbe6c3e19e8ef39078acfb`, `efs-fuse`
  `5e341bc220ab51c0960d614725d286914f3d3b4534d7651c5de0aa3f5a2477cf`.
- Host: one host (fcstor011, AMD EPYC 7402P, 24 cores, 250 GB, Linux 5.14.0-687.39.1.el9_8, gcc 11.5.0,
  Python 3.9.25), all members and the mount on it, TCP over loopback, stores on XFS under `/tmp`, ports 19200 to 19299.
- Fixture: 3 or 6 `efsd` with `--quota 8G --writers 2`, otherwise defaults, formatted fresh per run; buffered FUSE
  (no `O_DIRECT`). One cluster at a time, one call per run. Stop at 0 s, first call at 1 s, second at 20 s, then
  `SIGCONT`; the harness reports a call blocked after 120 s. Prerequisites: Linux, FUSE, a private libfuse copy.
- Checks: `pwrite()` returned 1 MiB; `fsync()` returned 0. A run counts when its verdict is RUN and both calls exist;
  none was lost.

Build and distribution, in a run directory `$R` holding `in/devel.patch.gz`:

```
sh scripts/evidence/k219/build.sh $R devel
. $R/env; cd $R/devel
EFS_PUT_TICKET_DBG=1 EFS_EVIDENCE_PORTS=19200-19299 EFS_HALT_TAG=d EFS_HALT_RM="$HOME/bin/edelete --force --delete" \
  sh scripts/evidence/halted-member/run_halted.sh $R/devel $R/series 20 "tcp:3:N1 tcp:3:N2 tcp:3:I1 tcp:3:I2 \
  tcp:3:O1 tcp:3:O2 tcp:6:N1 tcp:6:N2 tcp:6:I1 tcp:6:I2 tcp:6:O2 tcp:6:O3 tcp:6:D5" write_fsync
```

Traced runs add the timing lines to the built copy and rebuild (the scripts are not in the base tree; run them from
this branch). The first set used `trace_fsync.py` as of commit `662b965d4`, the second as of `9c2bbaf45`:

```
python3 scripts/evidence/k205/trace_forward.py $R/devel
python3 scripts/evidence/halted-member/trace_fsync.py $R/devel
make -j20 all
export EFS_PUT_TICKET_DBG=1 EFS_K205_ALL_FORWARD=1 EFS_EVIDENCE_PORTS=19200-19299 EFS_HALT_TAG=t \
  EFS_HALT_RM="$HOME/bin/edelete --force --delete"
sh scripts/evidence/halted-member/run_halted.sh $R/devel $R/trace 10 "tcp:6:O2 tcp:6:O3 tcp:6:N2 tcp:6:I2" write_fsync
sh scripts/evidence/halted-member/run_halted.sh $R/devel $R/trace2 2 \
  "tcp:3:N1 tcp:3:N2 tcp:3:I1 tcp:6:N1 tcp:6:D5 tcp:6:I1" write_fsync
# second set, a fresh run directory:
sh scripts/evidence/halted-member/run_halted.sh $R/devel $R/trace 3 "tcp:6:O2 tcp:6:I2 tcp:6:N2" write_fsync
```

Results:

* `scripts/evidence/halted-member/fsync_dist.py $R/series`: the distribution.
* `scripts/evidence/halted-member/fsync_waits.py [-v] RUNDIR...`: waits past a mark.
* `scripts/evidence/halted-member/fsync_stale.py [-v] RUNDIR...`: who refused uploads.
* `scripts/evidence/halted-member/fsync_timeline.py RUNDIR [REGEX]`: one run as a timeline.

Cleanup: the harness removes each run's stores; delete `$R` afterwards.

Logs and results outside Git: `~/efs-artifacts/k204-fsync-20261201/` on the test host (`run47.tar.gz` distribution,
`run48.tar.gz` and `run49.tar.gz` traced, `BINARIES.txt`), `SHA256SUMS` sha256
`2dc08749255d0e89e23d811e2be474d01274b7d0d9cce8dc2dea15a438564191`. Stores were not kept.

## Limits and what remains

- NOTRUN: RDMA, members on separate hosts, any fix, read-back of the written bytes, other write sizes, `close()`.
- One file, one mount through member 1, one call per cluster: the counts are not a rate for a loaded system.
- The traced runs are a build with extra log lines and the pre-chosen slow cells; their share of slow runs is not
  comparable with the distribution's.
- Removing F2 and F3 would not bring the call under the detection time: the mount needs about 5 to 7 s to cut a
  stopped member, and a member up to about 12 s to mark it. Whether F1 alone brings the six-member cells to the
  three-member figures is untested.
