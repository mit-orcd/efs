# A stop ends the rejoin thread's pause at once (Dec 1)

**Verdict: PASS on fcstor007 for the unit cases, two mutants, load, the sanitizer entries named below and member stop
times. The whole suite in a namespace has one failure devel's run did not, `test_k109_stalled_member_unmount.py`; devel
fails the same way when repeated ([below](#whole-suite-and-the-k109-stop)). NOTRUN: a gate outside a namespace, the full
sanitizer lists, a real (non-loopback) cluster.** Ruled by the coordinator on Nov 30 / Dec 1 after the K96 start-and-stop
measurement: a sleep in product code that a stop cannot end. Linked rows: K96 (the test that showed it), K1/W145 (a
stop is bounded).

## What was wrong

`rejoin_thread` (`src/server/cluster.c`) paused with `sleep(2)` between join attempts. A stop only cleared `running`,
and teardown joins that thread, so a member stopped within 2 s of its last attempt waited out the rest of the pause. This
hits a member that has not finished joining (a pending joiner, an unformed node, a restarted member no peer has
answered) and a joiner stopped shortly after its admission.

## The change

The heartbeat's interruptible wait became `stop_wait` / `stop_wake` / `stop_wait_init` / `stop_wait_destroy`, used by
both threads; `struct efsd_server` has a second mutex and condition variable for the rejoin pause.
`server_stop_rejoin` clears `running`, wakes the wait, then joins as before. Unchanged: the 2 s between attempts, and
an in-flight HELLO, which is never cancelled. As with the heartbeat, a failed `pthread_cond_timedwait` ends the thread
with a log line (`rejoin: wait failed`); a failed start now logs `rejoin: start failed` (it was silent).

`tests/test_heartbeat_shutdown.py` runs the real thread with stubbed peers: a stop in the pause before the first
attempt, and one between two attempts, returns in under 100 ms with no further attempt; a failed thread start leaves
nothing started. `tests/test_shutdown_bounded.py` got the new struct fields and helpers for its rejoin harness. No new
command, no budget row.

## Results

Source: devel `57058bbe5` plus this branch's `src` and `tests` diff (`rj.gz` SHA256
`01ebf8f0ecb033c9f37bc03ea162f93133cdffe2ffc317105dd2efced511fe15`); fcstor007 (24 cores, Rocky 9), three `efsd` on
loopback, TCP, one private network namespace per run, member stores on `/tmp`.

| Check | Result |
| --- | --- |
| `test_heartbeat_shutdown.py`, `test_shutdown_bounded.py` | PASS (shutdown_bounded also on macOS; the heartbeat test is Linux only, before and after) |
| Heartbeat test with TSan, with ASan + UBSan flags | PASS, 0 reports each |
| Heartbeat test repeated | 20 of 20 on all cores, 20 of 20 on one core |
| Mutant: stop does not wake the wait | FAIL as wanted (the 100 ms assertion) |
| Mutant: stop does not clear `running` | FAIL as wanted (the join hangs to the 15 s case limit) |
| TSan entries `member_limit`, `k96_status_slots_live` | 3 of 3 PASS each |
| The 100 ms bound under load: 48 copies of the heartbeat test at once, 5 rounds (`load.sh`) | 240 of 240 plain, 240 of 240 TSan flags, 240 of 240 ASan + UBSan flags |
| The unit's TSan and ASan list entries | 3 of 3 PASS each |

Member stop times, seconds, median (min to max) of 10 runs each, base and branch alternated; the setup probe of the K96
work (no writers: start, wait for members and voters, place two leaders, stop). `stop N` is the wait for member N after
the one before it exited; the harness looks every 50 ms. In `together` all three are signalled first.

| Mode, step | Base | Branch | Branch lower, of 10 pairs |
| --- | --- | --- | --- |
| seq, stop 2 | 0.789 (0.214 to 0.864) | 0.214 (0.213 to 0.564) | 9 |
| seq, whole run | 3.397 (3.300 to 3.604) | 3.294 (2.786 to 4.203) | 6 |
| together, stop 1 | 0.163 (0.163 to 0.214) | 0.214 (0.163 to 0.264) | 0 (higher in 6) |
| together, stop 2 | 0.314 (0.000 to 0.864) | 0.000 (0.000 to 0.015) | 9 |
| together, whole run | 3.209 (3.180 to 4.233) | 2.919 (2.469 to 3.226) | 9 |

An earlier series of the same trees and probe: stop 2 seq 0.339 to 0.264 (8 of 10 lower), together 0.439 to 0.001
(10 of 10); whole run seq 3.399 to 3.022 (8 of 10), together 3.208 to 2.870 (10 of 10); `together` stop 1 0.163 in
both (2 of 10 lower). So stop 2 and the `together` total are lower in both series; the sequential total is lower in
the median but noisy; the `together` stop 1 was one 50 ms look later in the second series (cause not examined; members
2 and 3 now shut down while member 1 does).

The K96 test itself runs writers for longer than the pause, so by its stop a joiner's thread has normally ended: no gain
is claimed for that test.

## The unit's 100 ms bound under load (devel `09c8e12f6`)

Review asked whether the unit's rejoin stop bound (0.1 s; the heartbeat cases of the same file allow 0.8 s) is tight.
`scripts/evidence/rejoin-wait/stop-latency.sh` runs the unit 48 at once, 5 rounds, on fcstor007 (24 cores) and prints
each `server_stop_rejoin` duration (two per run), plain and with the TSan flags:

```bash
bash scripts/evidence/rejoin-wait/stop-latency.sh "$PWD"
```

| Build | Runs / failed | Stops | Median | p99 | Maximum |
| --- | --- | --- | --- | --- | --- |
| plain | 240 / 0 | 480 | 0.015 ms | 0.023 ms | 0.037 ms |
| TSan flags | 240 / 0 | 480 | 0.044 ms | 0.100 ms | 0.501 ms |

The coordinator's rule: widen to 0.8 s only if the maximum comes within a factor of three of 0.1 s (33 ms or more). It
is about 200 times under the bound, so the bound stays. Not measured: valgrind, a host with other load. The load is the
other copies (their compiles included), so not every stop met 48 running threads. Raw: ORCD
`~/efs-artifacts/gate-followups-20261201/`.

## Whole suite and the K109 stop

`make test-all` through `scripts/make_test_summary.sh`, 8 jobs, fcstor007, one private network, mount and pid namespace
per run (`scripts/evidence/rejoin-wait/gate.sh`), 990 commands each:

| Tree | FAIL | NOTRUN | Over budget |
| --- | --- | --- | --- |
| branch: `57058bbe5` plus the `src` and `tests` diff | 19 | 4 | 8 |
| devel `8e31fc39d` (differs from `57058bbe5` in the K96 test, its harness and documents) | 18 | 4 | 6 |

The 18 devel failures are the same 18 commands on the branch (RDMA programs, tests that time out waiting for a child in
the pid namespace, `posix_expiry.py --private`, and others; none passes on one tree and fails on the other). The 19th is
K109's `--sigstop` case: node 1's stop was forced after 50 s in phase `raft-host` (`rc=3`). The two extra over-budget
rows on the branch: `test_query_delta` 5.1 of 5 s, `test_k96_status_slots_live.py` 11.0 of 10 s.

The case alone, 8 per tree at once (`scripts/evidence/rejoin-wait/k109-rep.sh`):

| Series | devel forced | branch forced |
| --- | --- | --- |
| 48 runs per tree | 0 | 2 |
| 112 runs per tree, stacks captured 42 s after the SIGTERM (`scripts/evidence/rejoin-wait/k109-dbg-patch.py`) | 4 | 3 |

Orderly stops took 35.1 to 35.6 s on both trees (first series). All 7 captured forced stops, 4 on devel, show the
same two stacks: the teardown thread in `server_raft_host_stop` joining, and a `host_sender` in `server_peer_conn_new`
-> `peer_connect` -> `efs_conn_declare` -> `recv`, dialing the frozen member. So this is older than this change and not
in code it touches. In the user's terms: `SIGTERM` to a member while another member is stopped (accepts, never answers)
can end with exit status 3 instead of 0 after 50 s; the log says `put_sync`, `reclaim_journal` and `usage_flush` were
done. By reading, the dial is not armed with a cut flag, so the stop cannot end it before its 30 s receive timeout; not
fixed here. (The `--silent2` case, repeated by mistake first, passed 80 of 80 on each tree.)

The [K109 page](../2026-11/k109-stalled-member-unmount-20261110.md) already records about 30 s of the `--sigstop` stop
as spent in the raft-host phase on the frozen member, not attributed (45.5 s on its devel). The series below shows
that in orderly stops that time is this dial. No K row or known-errors entry names it (Dec 1 search).

## Reproducer of the K109 stop (devel `b781e3508`, Dec 1)

Linux, from a source tree to be tested; needs `eu-stack`, unprivileged user namespaces and libfuse (the script sets
`EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse`). It writes the untracked `tests/live/k109_dbg.py` into the tree. About 7
minutes. Not on a host that is running a gate.

```bash
EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse make -j24 efsd efs-fuse efs-bench efs-mgmt tests/faults/efsd
```

```bash
python3 scripts/evidence/rejoin-wait/k109-dbg-patch.py .
```

```bash
O=/tmp/efs-gate-k109rep K109_DRIVER=k109_dbg.py K109_CASE='--sigstop --runs 1 --keep' bash scripts/evidence/rejoin-wait/k109-rep.sh 7 16 "$PWD"
```

7 rounds of 16 runs at once (the earlier series ran two trees, 8 each, 14 rounds). `$O/results` ends in the counts.
`K109_DUMP_AT='5'` (or `'10 42'`) also samples the stops that will end in order; a sample moves their end (below).

| fcstor007, `b781e3508`, 16 at once | Runs | Forced (exit 3, `raft-host`) | Orderly stop, s: min / median / max | Samples with a sender dialing |
| --- | --- | --- | --- | --- |
| the command above (sample at 42 s) | 112 | 13 | 35.1 / 35.4 / 35.6 | at 42 s: 13 of 13 |
| `K109_DUMP_AT='10 42'` | 112 | 6 | 45.1 / 45.3 / 45.5 | at 10 s: 112 of 112; at 42 s: 6 of 6 |
| `K109_DUMP_AT=5`, 16 runs | 16 | 0 | 40.1 / 40.4 / 40.6 | at 5 s: 16 of 16 |

"A sender dialing": one thread with both `host_sender` and `efs_conn_declare` on its stack. A sampled orderly stop
(read at 5 s): that thread in `recv`, the teardown thread joining in `server_raft_host_stop`.

By reading of `efs_recv_all` (the timings fit): taking a sample stops the process for a moment, the `recv` with its
receive timeout returns `EINTR`, the retry starts the 30 s again. So the orderly stop ends later by the time of the sample (35.4 s, 40.4 s at 5,
45.3 s at 10): its length is set by that one `recv`. About 30 s of every orderly `--sigstop` stop is this wait; the
rest holds the 5 s parked exit record. The forced counts of sampled series are not comparable with unsampled ones.

In the command's series (no earlier sample) a dial still open 42 s after the SIGTERM cannot be one that began before it,
which would have ended by 30 s: by timing, a sender starts a dial after the stop was asked. A fix has to refuse new
dials as well as cut the one in flight.

Why a dial could begin after the SIGTERM (join order read on devel `b781e3508`; the mechanism is by reading and timing,
no run instruments `tx_running`): `server_raft_host_stop` joins the member thread and the GC thread before
`host_stop_senders`, which is what clears `tx_running`. While one of those joins waits out its own 30 s dial to the
frozen member, a `host_sender` whose dial times out dials again, and the stop passes 50 s. All 19 forced stops of the
first two series show such a second wait. Second series: at the 10 s sample a thread other than a sender is in
`efs_conn_declare` in all 6, the GC thread in a segment-rebuild probe in 5 and the member thread in the membership
notice pump in 2 (one run both). First series: its 42 s sample shows no such thread (that wait had ended) and each of the
13 logs a `gc-pass` of 30,114 to 30,486 ms (its orderly runs keep no node log, so there is nothing to compare them
with). Second series: 5 of the 6 forced stops log a pass of 40,282 to 40,477 ms; the longest pass in the node logs of
its 106 orderly stops, as sampled at 10 and 42 s, is 5,508 ms.

Since wave 207 (`f12ce47fc`, [K223 page](k223-stop-peer-waits-20261201.md)) `sd_raft` calls `server_peer_pool_stop`
before these joins: it shuts every socket in a hello and the socket of every pooled connection in use, and no
handshake or checkout starts afterwards.

The gates' own runs of `tests/test_k109_stalled_member_unmount.py`, waves 183 to 202 (`timings.tsv`, `tsan.log`,
`asan.log` under ORCD `~/efs-artifacts/merge-wave*`):

| Lane | Runs | Failed | Seconds: min / median / max | Not run |
| --- | --- | --- | --- | --- |
| `make test-all`, fstor007 and node9900 (one re-run) | 39 | 0 | 78.1 / 79.9 / 83.1 (row 125) | node9900, waves 192 and 193 |
| TSan, node9900 (one wave twice) | 18 | 0 | 94 / 97 / 98 | waves 188, 192, 193 |
| ASan, node9901 | 20 | 0 | 79 / 80 / 82 | none |

No run failed or stood out in time. That each of them holds the 30 s wait is inferred from the series above; the gates
keep no stop times for a passing run, and no stack was taken there. Why the gates show a lower forced rate is not
known: every forced stop above was on fcstor007 inside a namespace, and the command was not tried outside one or on
another host. 0 of 77 is not immunity. Raw: ORCD `~/efs-artifacts/k109-repro-20261201/` (`SHA256SUMS`).

## Reproduce

`scripts/evidence/rejoin-wait/run.sh` (header: the three inputs and the work directory), then
`scripts/evidence/rejoin-wait/load.sh`. The probe is
`git show 804eaea3e:scripts/evidence/k96/k96-setup-probe.py`. About 9 minutes; `gate.sh` about 20 minutes per tree. Raw logs and inputs: ORCD
`~/efs-artifacts/rejoin-wait-20261201/` (`SHA256SUMS`); no build trees are kept.

## Left alone

`server_stop_rejoin` still ends in `for (;;) sleep(1)` when `pthread_join` fails (on purpose: the shutdown deadline
ends the process). `join_pause` in `efsd.c` polls `running` every 100 ms; it belongs to the joiner question.
