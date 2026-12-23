# K393 and telemetry excerpts from retained #753 logs, December 23

All 21 mount logs contain exactly one degraded-acknowledgement summary. The sums across mounts are zero for each reason (`unreachable`, `no-spare`, `none`, `hard`, `budget`, and `busy`). No total for all chunks written is printed in these mount logs. The zero counters establish what these mounts counted on this workload. They do not provide a per-chunk denominator.

The tested source was `e3ce6ae8aba848e20eb4b5d9ec0f2320711715bf`. Client fcstor004, members fcstor005, fcstor010 and fcstor011, TCP. On the held client, read `run-003` through `run-005` under `/home/erbmi1/orcd/scratch/efs/e3ce6ae8aba8-sol-raft-753-01a2a398`. For each run, count exact occurrences of `degraded acknowledgements at unmount:` in `nodes/m0.log` through `nodes/m6.log`, and `telemetry: overflow=` in `nodes/n3.log`. These are read-only excerpts from the original run. No new workload ran.

## Member 3 overflow

The exact line cited from run 003 appears once at that timestamp.

```text
2026-12-23T16:08:27.729Z telemetry: overflow=263 sink_errors=0 (cumulative)
```

Run 003 member 3 printed 6,609 overflow reports. Of those, 84 carry the cumulative counter value 263. The last line is:

```text
2026-12-23T16:09:39.936Z telemetry: overflow=270 sink_errors=0 (cumulative)
```

Run 004 member 3 printed no overflow line. Run 005 member 3 printed 3,723 overflow reports. Its last line is:

```text
2026-12-23T16:13:35.634Z telemetry: overflow=17 sink_errors=0 (cumulative)
```

Across the three member-3 logs, 10,332 lines printed the overflow report. Repeated reports of the same cumulative value are repeated log lines.

## Per-mount lines

```text
run-003 mount 0 | 2026-12-23T16:09:17.998Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-003 mount 1 | 2026-12-23T16:09:17.871Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-003 mount 2 | 2026-12-23T16:09:17.951Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-003 mount 3 | 2026-12-23T16:09:18.001Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-003 mount 4 | 2026-12-23T16:09:17.860Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-003 mount 5 | 2026-12-23T16:09:17.870Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-003 mount 6 | 2026-12-23T16:09:17.903Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-004 mount 0 | 2026-12-23T16:11:10.382Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-004 mount 1 | 2026-12-23T16:11:10.432Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-004 mount 2 | 2026-12-23T16:11:10.380Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-004 mount 3 | 2026-12-23T16:11:10.477Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-004 mount 4 | 2026-12-23T16:11:10.481Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-004 mount 5 | 2026-12-23T16:11:10.393Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-004 mount 6 | 2026-12-23T16:11:10.480Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-005 mount 0 | 2026-12-23T16:13:21.684Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-005 mount 1 | 2026-12-23T16:13:21.691Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-005 mount 2 | 2026-12-23T16:13:21.678Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-005 mount 3 | 2026-12-23T16:13:21.685Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-005 mount 4 | 2026-12-23T16:13:21.695Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-005 mount 5 | 2026-12-23T16:13:21.688Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
run-005 mount 6 | 2026-12-23T16:13:21.668Z efs: degraded acknowledgements at unmount: unreachable=0 no-spare=0 none=0 hard=0 budget=0 busy=0
```
