# K475: the take-over on distinct hosts with hardware RDMA (1.0.1 gate, part 9), prepared

This is read as K475's own case, the drive that hangs. The same word is also used for 1.0.1 taking over 1.0's stores
(`scripts/evidence/compat101/gate.sh 9`, [the compatibility page](compat-1.0-to-1.0.1-20261223.md)); this page is not that.

**NOTRUN.** Script and judge only; no host was held or touched. Item: [K475](../k/K475.md). The user's word for running
part 9 over RDMA is recorded in the gate table of [the freeze page](alpha-1.0.1-freeze-20261223.md).

```bash
SESSION=<session id> scripts/evidence/k475/takeover.sh <commit>     # the head that becomes 1.0.1
scripts/evidence/k475/takeover.sh <commit> --dry                    # no host, no tracker
/usr/bin/python3 scripts/evidence/k475/takeover_cell.py selfcheck
```

## Which cluster

`orcd-medium1`, as `scripts/standing_cluster.sh` defines it (the script loads that file with `--lib`):

| | |
| --- | --- |
| members | fcstor007, fcstor008, fcstor009, one each, port 18200 (range 18200 to 18209), RDMA `mlx5_2` |
| stores | `/data1/14/m1` on each: **all three are wiped**, and nothing else is (user's rule of Dec 19) |
| mount | fstor007, `/data1/efs/mounts/medium1`, RDMA `mlx5_0` |

- The tracker row of `orcd-medium1` says 4 nodes; the definition has 3 members (fcstor010 is not used).
- `orcd-medium2` is not usable for this: it is TCP, and the tracker has fcstor013 as down.
- Before anything: the tracker row must read `down`, no other session may hold the cluster, the cluster hold is taken,
  and standing's own checks refuse a busy port, a running member or a store other than the allowed path.

## How the drive hangs, without root

Members run `tests/faults/efsd` of the commit (the fault build; `efs-fuse` and `efs-mgmt` are plain). Each is started
with `EFS_FAULT_RECV_PERSIST_FILE` naming a file on the shared home. While it holds `PAUSE`, the member's thread that
stores received Raft entries stops in front of its write and writes `<file>.entered` with its pid; its other threads
answer on. **Limit:** this is a fault build and a held thread, not a drive whose fsync() does not return. SIGSTOP is no
substitute: it gives a member that is DOWN, which is another case.

The hold goes to a member that leads no group. The poller runs in a screen on fstor007, so every time is one clock.

**After the run** `/data1/14/m1` on the three members holds this run's cluster. The script stops it, sets the
tracker's `build_commit` to its commit and removes standing's record of the last deploy, so `medium1 start` refuses
until a new `deploy`.

## What counts as pass

| arm | pass |
| --- | --- |
| reached | `.entered`, read on the member's host, holds the pid of its efsd, and in some group the leader's raft-status shows the member's match standing while commit moves. No `.entered`: **NOTRUN**, exit 3 |
| distinct-hosts, rdma | three member hosts, the client on a fourth; "RDMA transport up" on the right device in all four logs since this start |
| healthy, idle | status `OK` and `full` from every member; no other answer in 60 idle seconds |
| named | from 4 s after `PAUSE` is written, every poll (one a second, 60 s, at least 30): exit 1, `DEGRADED (3 up`, `Not storing: node N` or `Silent member: node N`, never `Protection: full` |
| named-sparse | four polls 5 s apart say the same |
| writes | at least 20 files written and fsync()ed under the hold, no error on any file, the writer not stuck |
| return | after release `OK` and `full`; the leader logged `stores nothing` at least once and `stores again` as often |

Left out, and run on one host by `tests/live/k475_silent_live.py`: the frozen member, one server stopped, the emptied
seed, the slow image import and install.

## Checked here

`selfcheck` (the judge with good data and with each arm broken: hold never entered, a poll saying `full`, a match that
moves, a wrong pid, a proof line missing, one host twice, a write error, a missing return line; and the polling code with
`efs-mgmt` stubbed) and `--dry` (every step of the driver with the hosts and the tracker stubbed, each remote script
syntax-checked). Neither runs a remote script's commands: the first real run is their first execution.
