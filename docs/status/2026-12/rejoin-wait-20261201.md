# A stop ends the rejoin thread's pause at once (Dec 1)

**Verdict: PASS on fcstor007 for the unit cases, two mutants, TSan runs and member stop times. NOTRUN: a whole gate, the
ASan list, a real (non-loopback) cluster.** Ruled by the coordinator on Nov 30 / Dec 1 after the K96 start-and-stop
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

## Reproduce

`scripts/evidence/rejoin-wait/run.sh` (header: the three inputs and the work directory), then `load.sh` in the same
directory. The probe is
`git show 804eaea3e:scripts/evidence/k96/k96-setup-probe.py`. About 9 minutes. Raw logs and inputs: ORCD
`~/efs-artifacts/rejoin-wait-20261201/` (`SHA256SUMS`); no build trees are kept.

## Left alone

`server_stop_rejoin` still ends in `for (;;) sleep(1)` when `pthread_join` fails (on purpose: the shutdown deadline
ends the process). `join_pause` in `efsd.c` polls `running` every 100 ms; it belongs to the joiner question.
