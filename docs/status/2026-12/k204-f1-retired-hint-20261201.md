# K204 F1: a retired replica's frozen leader steered `fsync()` to the stopped member (Dec 1)

Row: [K204](../k/K204.md). Follows [the fsync() trace](k204-fsync-halted-member-20261201.md). Release gate: NOTRUN.
**Verdict: PASS for the change's purpose. With six members and one stopped, `fsync()` still returns 0 in 140 of 140
runs on both trees; the forwards that member 1 sent to the stopped member by preference went from 385 to 0, the slow
runs (over 7.1 s) from 29 to 20 of 140, the longest from 12.1 s to 10.4 s. Three members: unchanged. What is left is
detection of the stop.**

## In operator terms

One of six storage members is stopped (`SIGSTOP`), a quorum runs. A process writes 1 MiB and calls `fsync()` 1 s later.
POSIX expects 0 once the data is stable; there is no time limit. Both trees return 0, no errno. Member 1 holds a
retired replica of group 2 (it is not a voter under four members); that replica's leader is the one frozen at
formation, which can be the stopped member. The put-ticket status of the upload was forwarded to that member first
and waited for an answer that never came. Now member 1 picks a member that answered its last heartbeat, like the
other forwards.

## Change

`src/server/raft_host.c`, PUT ticket status branch of `server_raft_host_submit`: the preferred member is the group
view's leader only if the replica is not retired (`!host_group_retired(h, group)`); otherwise -1, so the forward goes
through `host_pick_peer`. Unit case red before, green after: `tests/test_forward_once.py` (hint with a live view
passed; hint with a retired view is -1 and the forwarded request answers NOT_PRIMARY with no hint).
Also run, green: `test_host_read_deadline.py`, `test_put_submission_proof.py`, `test_put_ticket_rpc.py`,
`test_read_retry_budget.py`.

## Forced runs (fcstor011, TCP, 20 runs per cell, first call after the stop)

Both trees ran at the same time on disjoint ports (19200 to 19249 before, 19250 to 19299 after), which the earlier
one-cluster-at-a-time series did not; the three-member cells are identical on both and serve as the check that it
changed nothing. Seconds in `fsync()` (`scripts/evidence/halted-member/fsync_dist.py`):

| Members:condition | before min / median / 9th decile / max | over 7.1 s | after min / median / 9th decile / max | over 7.1 s |
| --- | --- | --- | --- | --- |
| 6:O2 | 6.062 / 9.276 / 10.513 / 10.615 | 13 | 6.057 / 9.269 / 9.316 / 10.432 | 11 |
| 6:O3 | 6.058 / 6.076 / 12.114 / 12.116 | 9 | 6.059 / 6.072 / 9.335 / 9.349 | 6 |
| 6:I2 | 6.060 / 6.071 / 10.513 / 11.013 | 4 | 6.058 / 6.063 / 6.461 / 6.463 | 0 |
| 6:N2 | 5.019 / 6.067 / 8.063 / 10.523 | 3 | 5.018 / 6.067 / 8.062 / 8.063 | 3 |
| 3:N2 | 7.008 / 7.010 / 7.012 / 7.012 | 20 | 7.008 / 7.011 / 7.012 / 7.012 | 20 |
| 3:I2 | 6.058 / 6.059 / 6.060 / 6.061 | 0 | 6.057 / 6.059 / 6.061 / 6.064 | 0 |
| 3:O2 | 6.058 / 6.059 / 6.060 / 6.061 | 0 | 6.057 / 6.059 / 6.060 / 6.066 | 0 |

All `pwrite()` returned the full count in 1 ms or less; 0 runs lost; errno: none.

What decided the wait (`fsync_route.py`, `fsync_waits.py`, `fsync_stale.py` over the traced runs):

| | before | after |
| --- | --- | --- |
| member 1: ticket-status forwards that chose the stopped member as the preferred one | 385 | 0 (5 picked by `host_pick_peer`) |
| upload refusals by the retired replica | 13 | 0 |
| slow runs, of 140 | 29 | 20 |
| slow, a member waited past its own down-mark (dial in flight) | 16 | 0 |
| slow, the mount past its own cut (F3) | 5 | 3 |
| slow, none of these: returned at member 1's mark of the stopped member | 12 | 17 |

So the 17 slow runs left wait for the heartbeat mark (about 9.3 to 10.4 s after the stop) and for nothing else the
scripts name; that is the progress-bound detection of a stopped member.
F2 (a dial in flight that the mark does not cut) did not appear in the after set (16 to 0) because the forwards that
started those dials no longer go to the stopped member; the cut itself is not built (session K106) and the cause
still exists for any other forward to a stopped member.

## What else reads a retired replica's leader field

By reading, not run: `host_local_leader` and `host_halted_hint` already skip retired replicas. A forwarded submit to a
retired replica answers `host_hint_leader`, guarded. Not guarded: the leader hint a non-leader replica returns on a
refused submit (`out->leader_hint = v.leader`, reachable by a client submit to member 1 for group 2), and the
publication read fence (`*hint = v.leader`, the K190 files). Either hands a client the frozen leader once; the client
retries another member after a refusal, so the cost is one wasted attempt, not a wrong answer. Not changed here.

## Method

Trees: `before` is devel `e6d3a2457` plus the trace edits; `after` is `29e0d6178` (the same plus this change) plus the
same trace edits. Binaries: before efsd `b22b9167e83a9ffbf22e26209226674f2ce2b9c6960ec52b56cf40f3bf9e24da`,
efs-fuse `2ce0f0958a2c3d7fb87743f96a29ae9bb66dd0a11ca6a091845eac5e7c6dda95`; after efsd
`f6995512158fc9192406ba56c5a82ff1cba36e62abb2d9228f894860d082dcc8`, efs-fuse
`9a292aa0b0f8f290e82a947a0117d4b2764ca1b8de27078f90f3c582c39f8627`. Build and trace steps are those of
[the fsync() trace page](k204-fsync-halted-member-20261201.md) (`scripts/evidence/halted-member/trace_fsync.py`,
`EFS_PUT_TICKET_DBG=1 EFS_K205_ALL_FORWARD=1`). Run per tree: `sh scripts/evidence/halted-member/run_halted.sh TREE
OUT 20 "tcp:6:O2 tcp:6:O3 tcp:6:I2 tcp:6:N2 tcp:3:N2 tcp:3:I2 tcp:3:O2" write_fsync`, then
`scripts/evidence/halted-member/fsync_dist.py OUT`, `fsync_route.py`, `fsync_waits.py`, `fsync_stale.py` on the run
directories. Raw logs outside Git: fcstor011 `~/efs-artifacts/k204-f1-20261201/` (`SHA256SUMS` sha256
`67575ff47eab983cd69e75337bce320b6521c994b64a50079bfa3abfc6eef3c7`); run tree deleted.

## Limits

TCP only; one host; stops by `SIGSTOP`. `fsync_route.py` counts how each member chose the stopped member, not every
forward. The 20 runs per cell cannot show a small shift in the median (O2 median 9.28 s on both). The 10.4 s maximum
and 8 to 9 s medians are the stop detection (heartbeat mark at 10.25 to 11.97 s in other runs, the client's own 1 s
and 5 s bounds); not shortened here.
