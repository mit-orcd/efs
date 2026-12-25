# K395 cells over the connection cap (by hand, not a gate)

Linux, one host alone, FUSE, the private libfuse. Each cell starts three loopback
members and its mounts itself. Run from the root of a built tree.

Tree: a fresh export of the commit, `EFS_SERVER_MAX_CONNS` set to 128 in
`src/server/server_internal.h` (not for `nofault_cell.py`), then, for an
instrumented build only, from the tree root and in this order:
`prints_server.py branch` (`devel` on a tree without the member allowance),
`prints_client.py`, `prints_decl.py`, `prints_dial.py`, `prints_leader.py`.
Never commit a patched tree. Build: `make -j all tests/faults/efsd`.

    export EFS_STORE_ROOT=<run dir on the data volume> TMPDIR=$EFS_STORE_ROOT/tmp
    export K387_MOUNTS=12 K387_WRITERS=8 CAP_STAGGER_S=4
    python3 <this dir>/<cell>.py ARM ROUND <new out dir>

ARM is a name only. Alternate the arms; pair k is the k-th run of each.

| cell | load | result line | summary |
|---|---|---|---|
| failed_calls_cell.py | each writer one call set, mounts 4 s apart | `CAP CELL` | by hand |
| reader_cell.py | free-running writers, 30 fresh readers, one attempt each | `RD CELL` | sum_reader.py |
| waves_cell.py | writers together every 15 s, then 30 fresh readers, 150 s at least | `RD CELL` | sum_waves.py |
| patient_cell.py | free-running writers; 3 readers that retry the mount once a second, up to 120 s | `PT CELL` | by hand |
| count_cell.py | 8-writer mounts added one at a time until one is refused | `CNT CELL` | the line itself |
| accept_rate_cell.py | reader_cell.py plus a 30 s sample of each member; needs a private `K395REF <s> <refusals>` line in efsd's over-cap branch | `ACC CELL` | the line itself |
| limit_restart_cell.py | 12 busy mounts, member 3 restarted | `RL CELL` | the line itself |
| restart_cell.py | waves; the group 0 leader restarted at +40.5 s | `RS CELL` | sum_restart.py, sum_handovers.py |
| nofault_cell.py | waves for 180 s, default cap, no fault | `NF COUNT` | the line itself |

`sum_refused.py` counts refused mounts and calls failed for the free-writer set.
`sum_degraded.py SET` counts degraded acknowledgements at unmount and marks
from the kept client logs. The summaries read `<set>.log` (one `== <set> round N
arm A ... <out dir>` line per run, followed by the run's result line) under the
run directory named at the top of each script; change that path for a new run.

Cleanup: the cells stop their own members and mounts. Out directories are kept.

`prints_held.py` (private, applied after the other prints) logs connections held and in use once a second; `sum_held.py OUTDIR...` summarizes them.
