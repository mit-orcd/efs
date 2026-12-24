# K475: the take-over on distinct hosts with hardware RDMA (1.0.1 gate, part 9), prepared

**Limit:** the members run a fault build and the hang is a held persist thread, not a drive whose fsync() does not return.

**NOTRUN.** Script and judge only; no host was held or touched. Item: [K475](../k/K475.md). The user's word for running
part 9 over RDMA is recorded in the gate table of [the freeze page](alpha-1.0.1-freeze-20261223.md). Part 9 is this
cell; the 1.0 store take-over (`compat101/gate.sh 9`) is part 8b and another session's.

```bash
SESSION=<session id> scripts/evidence/k475/takeover.sh <commit>     # the head that becomes 1.0.1
scripts/evidence/k475/takeover.sh <commit> --dry                    # no host, no tracker
/usr/bin/python3 scripts/evidence/k475/takeover_cell.py selfcheck
```

## Hosts, stores and ports

No standing cluster, no tracker cluster row, nothing wiped or removed.

| | default | env |
| --- | --- | --- |
| members | fcstor008, fcstor009, fcstor010 (server only), RDMA `mlx5_2`, one each | `TAKEOVER_MEMBERS` |
| mount | fcstor006, `/tmp/efs/mounts/<run>`, RDMA `mlx5_2` | `TAKEOVER_MOUNT` |
| stores | `/data1/12/<run>/store` on each member; slot 01 to 13, refused when it holds `m1` or `m2` | `TAKEOVER_SLOT` |
| port | 18620 on each member | — |

The run takes a `cluster` hold on all four hosts before touching any and releases them at the end. It refuses a slot
that is not mounted, a busy port, an existing store and under 70 GiB free. The run directories stay until the tech lead
removes them.

## How the drive hangs, without root

Members run `tests/faults/efsd` of the commit (the fault build; `efs-fuse` and `efs-mgmt` are plain). Each is started
with `EFS_FAULT_RECV_PERSIST_FILE` naming a file on the shared home. While it holds `PAUSE`, the member's thread that
stores received Raft entries stops in front of its write and writes `<file>.entered` with its pid; its other threads
answer on. **Limit:** this is a fault build and a held thread, not a drive whose fsync() does not return. SIGSTOP is no
substitute: it gives a member that is DOWN, which is another case.

The hold goes to a member that leads no group. The poller runs in a screen on fstor007, so every time is one clock.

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

The first real run is a trial on the devel of that day, when the hosts are free; the run that counts is on the final head.
