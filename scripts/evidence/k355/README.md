# K355 measurement scripts (2026-12-23)

Evidence page: docs/status/2026-12/k355-reclaim-measure-20261223.md. No raw data is committed; each run writes
its output under the mount host's /tmp/efs/runs/<RUN> and each member's ~/k355/out.

Hosts: mount host fcstor005 (mount_root /tmp/efs/mounts/<RUN>); members fcstor007, fcstor008, fcstor012 at
10.1.223.61, .62, .66 on port 9301; stores /data1/NN/k355-<RUN>. Run `checkout.sh` for each host before any
run, and release each hold when done. The ORCD helper `.claude/coord-scripts/orcd HOST 'cmd'` runs remote commands.

| File | Role |
|---|---|
| run_round2_v4.sh | Orchestrator: starts members (no retry: an efsd that wrote no log line, or is not ready, stops the arm), mounts, runs the driver, pulls results, stops members. Arm spec: `tag:cell:size_MiB:files:stores:deleters:settle:extra`. |
| run_small.sh | Same, with no launch retry (a failed start stops the arm). |
| run_curve.sh | Same, with `extra=unlinkN=K` (unlink K of the files; directory-size curve). |
| k355_drive4.py | Driver: fill, settle gate, timed calls, drain with the flat-count wait (df inodes and bytes flat 10 s). |
| k355_drive6.py | Driver as drive4, plus UNLINK_N and a per-call trace (calls.csv). |
| member.sh | Starts one efsd member in a screen with a screen log ($LOG.screen) and the command's exit code in $LOG.rc. EFSD_BIN selects the binary. |
| member_sample2.sh | Per-member sampler: df inodes and bytes, efsd CPU ticks, disk io per device. |
| dircount.sh | Files, fragments and directories per store root. |
| analyze3.py | Per member: freed, drain window, fragments/s, efsd CPU, disk busy per store. Use `NDEV=<stores> python3 analyze3.py <RUN>`. |
| analyze2.py | Earlier per-call analysis; superseded by analyze3.py. |
| journal_vs_files.py | Journal-empty time against the df settle time, per member. |
| residual.py | df change after journal-empty, per member. |
| curve_calls.py | Per-call median, p95 and thirds from calls.csv. |
| curve_cpu.py | Seed CPU during the call window, from the sampler. |
| killwatch.sh | SIGKILL of one member at journal-empty, then restart with the same argv. |
| perfwatch.sh | 15 s `perf record -g` on the efsd process, starting when the journal first reads above 0. |

The arm spec and the store layout are read from the orchestrator's header; the scripts were run as
they are committed here, from a checkout of the commit named in the page.
