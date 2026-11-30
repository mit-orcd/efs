# K216: `test_pump_logging` waits for each member's statistics line (Nov 30)

**Verdict: PASS** on fcstor007 for the test change: 100 of 100 runs, 4 at a time. The coordinator's gate hosts are
NOTRUN. No product code changes.

## The failure

Wave 175 gate, node9900, once: `AssertionError: data ops served but no iostats line`, member 2, 12 requests
(6 `get_chunk`, 6 `disk_read`) at 57 s uptime. A member prints the `iostats:` line from its periodic render, at most
once per 5 s and only after a data operation (`efs_iostats_dump_to`, `src/server/iostats.c`); it prints none at
shutdown. In the kept logs member 2's last periodic render is at 15:53:44.2 and its orderly shutdown begins at
15:53:48.2; it logged no `iostats:` line, so no render saw its operations. The test reads `efs-mgmt io-stats` before
the stop and the member logs after it.

## The change

`pump_logging_profile.py` (opt-in `await_iostats`, set by the test's first run): after the `io-stats` read, while the
members still run, wait for the `iostats:` line in the log of every member that reports operations. It is the existing
log-event wait with its existing 30 s bound; no sleep added, no budget row changed (95 s, 2 slots). A member that
never logs the line fails there. The condition is the test's own (the same `ops=` expression as its assertion, over the
`io-stats` classes, any of which makes the member print the line).

Not done: a statistics line at shutdown. It is a change to the member's shutdown path (the telemetry mailbox may drop
a render, and a blocked log sink must not hold up exit, K79). For an operator it adds little: the counters can be
read from a running member with `efs-mgmt io-stats`, and the line would only add what the last 5 s before a stop did.

## Tested

- Head `5d792ab76` (devel `e0d74a62a` plus the two files). Host tree: base tarball `6ede10a1e` plus
  `git diff --binary 6ede10a1e` (gzip SHA256 `b763be55e82393c1e2263cdc9bdbad4deb78fabc1b31285cfd2be0269b922ddf`);
  the two changed files and three server and harness files checked equal to the commit by SHA256.
- fcstor007, Linux 5.14.0-687.39.1.el9_8, gcc 11.5.0, libfuse from `$HOME/efs-deps/libfuse`; three members and one
  mount on loopback TCP in a private user, network and mount namespace; work under `/tmp`; the test's own sizes.

| Arm | Runs | Result |
|---|---|---|
| member whose line waits 20 s, test of `e0d74a62a` | 3, then 1 | all fail, `data ops served but no iostats line` |
| member whose line waits 20 s, fixed test | 3, then 1 | all pass (105 to 114 s) |
| member that logs the line only when forced, fixed test | 3, then 1 | all fail, `node 1: 'iostats: ' not seen` |
| unmodified member, fixed test, 4 at a time | 100 | 100 pass; 83 to 94 s, median 88 s |
| unmodified member, fixed test, 4 at a time (script check) | 4 | 4 pass; 87 to 90 s |

The "then 1" and "script check" rows are the committed script run once as committed (`REPS=1 RUNS=4`); the other
rows are the session scripts it was assembled from (in the archive).

Merged head `54d8e2cc7` (devel `f1d2ead3f` merged in; the same base tarball plus patch, gzip SHA256
`445f83716b3333cd88065970696c089f7a2397b3495895569335762160e9b7ea`): `test_pump_logging` 3 of 3 (86, 88, 90 s) and
`test_stop_blocked_stderr`, the other test that uses the profile, 1 of 1. The 100 runs were not repeated there.

Cost, 5 runs each, alternated, one at a time: without the change 82.3 to 91.4 s (median 85.8), with it 83.5 to
90.8 s (median 87.7). The ranges overlap. The wait returns at once when the line is already logged, so only a run in
which a line is still missing pays: up to one 5 s period, two if a render is dropped. The 95 s row has little room on
this host with or without the change. If a gate host exceeds it because of this wait, the wait can move to after the
checked unmount, while the members still run, so that the unmount's own seconds cover the period; not done.

Load during the 100 runs: 1-minute load average 6.5, 7.9 and 5.1 at three samples during the loop (24 cores).

## Runs that do not count

- A first "late" build delayed the whole periodic render to 20 s. Both tests failed earlier, `no overflow
  accounting`, so it proved nothing about this window; replaced by the line-only delay.
- A first load loop ran each of 4 parallel tests in its own user namespace. All 4 runs of its first round ended at the
  300 s outer limit with `unclean unmount`: `scripts/client.sh stop` refused (`Permission denied:
  /proc/PID/cwd`, the other run's `efs-fuse`). Stopped in the second round; the 100 runs share one namespace. Seen
  besides, not investigated: after that refusal the test process did not exit by itself.

## Reproduce

Build `efs-fuse`, `efs-mgmt` and `tests/faults/efsd` in a checkout of the head; put `tests/test_pump_logging.py` and
`scripts/evidence/pump-logging/pump_logging_profile.py` of `e0d74a62a` under `BASE_DIR` at the same paths; then, with
an empty `WORK` directory:

```bash
export PKG_CONFIG_PATH=$HOME/efs-deps/libfuse/lib64/pkgconfig LD_LIBRARY_PATH=$HOME/efs-deps/libfuse/lib64
```

```bash
export MAKE_ARGS="FUSE_LIBS=$(pkg-config --libs fuse3) -Wl,-rpath,$LD_LIBRARY_PATH"
```

```bash
BASE_DIR=/tmp/k216-base bash scripts/evidence/pump-logging/k216-runs.sh /tmp/k216-work /path/to/checkout
```

(`lib` instead of `lib64` where libfuse installed there.) The script needs unprivileged user namespaces and a tree
delete tool (`EDELETE`, default `~/bin/edelete`) for passing runs' directories; delete `WORK` afterwards.

Raw logs: ORCD home `~/efs-artifacts/k216-20261130/k216-logs.tar.gz`, SHA256
`48375e408d2cd7435149fac7ccefbb61afceaffc9b95de5a5bb3bd69c712b9b8`. The failed gate run's directory:
`~/efs-artifacts/w175-pump-logging-case-870.tar.gz`. Merged-head logs: `k216-merged-logs.tar.gz` in the same
directory, SHA256 `d1983de3e1ffe1f480361bfc33770d48af129c318ea29134633c3cea43a21df1`.
