# K106: `test_k114_read_sites_live.py mkdir` and the two lines that cut a wait

Date: Dec 1 2026. Branch `claude/k106-waiter-cut-test` (one commit on devel `05aab9b0c`). Row [K106](../k/K106.md).
Verdict: **PASS** (test only; 0 failures in 480 runs after, 26 of 480 before).

## What failed

Wave 220's gate: `python3 tests/test_k114_read_sites_live.py mkdir` waited 40 s for the mount's `node-waiter-cut: node=1 `
and did not see it. In POSIX terms the test checks that `mkdir()` returns 0 after its member is stopped, within the
bound, once, and that the wait was ended by the mark. The mark has two makers: the waiter whose exchange ran the whole
bound (`node-waiter-cut`) and a dial that found the member silent (`node-dial-silent: ... waits ended=N`, printed by
`efs_client_conn_get`). Whichever runs first marks the member and ends the replay-safe waits; the other finds the
member already marked and prints nothing. For the caller it is one event: the wait ends, `inode-rpc: retry ... cut=conn`
follows. The queue rule (wave 219) added the second maker; the test knew only the first.

## Change

`tests/k33_daemons.py` `client_cut_re(node_id)`: either line, the dial line only with `waits ended` of 1 or more (a mark
that ended no wait is not the cut the test waits for). Used by `test_k114_read_sites_live.py` and
`test_k114_false_cut.py`; `test_k106_halt_fsync_live.py` (no-member-stopped variant: either line is a false cut),
`test_k121_late_truncate.py` and `test_k171_halted_leader_abandon.py` print or collect both lines. No source change.
Other tests that name `node-waiter-cut` (`test_node_waiter_cut.py` and the `scripts/evidence/k205*` summaries) drive the
client directly or count lines and are not affected by which thread marks.

## Red rate

fcstor013 (24 cores, 5.14 kernel), 8 copies of the mkdir case at once, each with its own port range and `TMPDIR`, 30 rounds
(240 runs) per row, [`k106-fcstor013-race.sh`](../../../scripts/evidence/k106/fcstor013/k106-fcstor013-race.sh):

| Devel | Tests | Failures |
|---|---|---|
| `0b52686da` (before wave 220) | old | **19 of 240** |
| `0b52686da` | fixed | 0 of 240 |
| `05aab9b0c` (wave 220) | old | **7 of 240** |
| `05aab9b0c` | fixed | 0 of 240 |

All 26 failures were `node-waiter-cut: node=1 not seen` with a `node-dial-silent ... waits ended=1` line in the same
mount log; the failure reproduces on devel before wave 220, so K232 part 1 is not its cause. Unfixed rates differ
between the two bases (19 and 7 of 240); 26 of 480 failures is the figure for the race, not a rate per base.

## Limits

One host, loopback, TCP. Not rerun under the gate's load. Raw failing logs: fcstor013
`~/efs-artifacts/k106-waitercut-20261201/` (`race-*.out`, `fail-logs-dev.tar.gz`, `fail-logs-new.tar.gz`, `SHA256SUMS`).

## Reproduce

Trees of the two devel commits built as on the [queue page](k106-queue-20261201.md#reproduce) (`dev`, `new`), the fixed
tests copied over a copy (`fix`, `newfix`); in a `screen`: `bash k106-fcstor013-race.sh <root> <tree> 30`. Cleanup: delete `<root>`.
