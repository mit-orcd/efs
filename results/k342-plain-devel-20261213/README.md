# Seven-mount suite on plain devel: dir_many_files, mount count, blocked calls (intel1, 2026-12-13 UTC)

Purpose: K342/K369 (does devel without stamps fail the cases the stamped K367 runs failed). Verdict: FAIL at seven mounts
(dir_many_files over its 75 s), PASS at one mount (6 of 6 runs). Slowness under this host's load, not a stuck call; the case
run alone shows no cost growing with the number of clients (see below for what the suite runs leave open). No release gate claimed.

## Result in POSIX terms
The case does open(O_CREAT)+write+close x300, readdir, unlink x300 in one directory per mount and must finish in 75 s.
At seven mounts with the whole suite running, every call returns success but too slowly: when killed, each mount was still
advancing, in open(O_CREAT) or close() around file 223-239 of the create loop (run b2) or in unlink() of file 54-153 (run b3),
the sampled call blocked 0-2 s (kernel wait request_wait_answer). No call hung, no wrong errno. No EIO in any of the runs.

## dir_many_files seconds against mount count (same host, same devel head)
| mounts | whole suite: seconds per mount | runs failing the case | case alone (one run): seconds |
| --- | --- | --- | --- |
| 1 | 37.8, 33.5, 18.6 (and 3 earlier passes, untimed) | 0 of 6 | 19.1 |
| 2 | 22.4-22.7 | 0 of 1 | 23.1-23.2 |
| 4 | 30.0-31.2 | 0 of 1 | 25.1-25.2 |
| 7 | 45.4-46.7 (1 timed pass); 75 = killed (3 runs); 3 passes untimed or above | 3 of 7 | 27.3-27.6 |
Case alone: 7 times the mounts take 1.44 times as long, so its own cost does not grow with the client count. In the whole
suite the passing runs also grow more slowly than the mounts (45.6 s against 18.6-37.8 s). The killed runs only give a lower
bound (75 s): extrapolating their progress (about 230 of 600 calls in b2, about 400 of 600 in b3; rough, assumes create and
unlink cost the same) gives roughly 110-200 s, which against the best one-mount time would be more than 7 times. So the
suite figures do not by themselves rule out growth faster than the mount count; an untimed-out run of those would.

## Runs and load (load1 mean/max; nvme0n1 %util mean, w_await mean/max ms, fdatasync await mean ms)
| series | mounts | run | suite s | case result | load1 | util | w_await | f_await |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| a | 7 | 1 | 182 | pass | 19.8/25.5 | 97 | 4.9/12.7 | 2.9 |
| a | 7 | 2 | 290 | killed, 7 of 7 | 21.7/31.6 | 99 | 7.6/39.6 | 5.0 |
| a | 7 | 3 | 226 | pass | 18.6/24.2 | 98 | 6.3/20.0 | 4.0 |
| a | 1 | 1-3 | 84, 61, 60 | pass | 12.5, 9.9, 7.6 | 89, 68, 61 | 5.6, 1.7, 1.6 | 3.9, 1.6, 1.6 |
| b | 7 | 1 | 184 | pass | 17.2/22.1 | 98 | 6.3/45.6 | 3.5 |
| b | 7 | 2 | 301 | killed, 7 of 7 | 22.6/37.0 | 99 | 8.0/20.0 | 5.2 |
| b | 7 | 3 | 242 | killed, 7 of 7 | 22.9/35.9 | 99 | 6.6/26.0 | 4.2 |
| scale | 1 | 1-3 | 105, 75, 59 | pass | 12.2, 10.3, 8.7 | 94, 84, 70 | 7.2, 3.6, 1.7 | 5.7, 2.9, 1.7 |
| scale | 2 | 1 | 67 | pass | 9.3/13.2 | 75 | 2.1/6.3 | 1.9 |
| scale | 4 | 1 | 94 | pass | 15.0/17.4 | 89 | 2.3/6.1 | 1.7 |
| scale | 7 | 1 | 202 | pass | 20.3/28.9 | 99 | 5.9/16.0 | 3.9 |
| alone | 1/2/4/7 | 1 | 24/28/31/32 | pass | 12.2/10.2/9.0/8.6 | 88/96/95/97 | 3.1/10.1/1.8/2.0 | 3.4/5.0/1.8/1.8 |

## Timed-out cases with the call each was blocked in (seven mounts)
call / path under the case directory / seconds that same call had been seen; "-" = not captured.
| run | mount | case | call | path | s |
| --- | --- | --- | --- | --- | --- |
| a2 | m1, m5 | dir_many_files | openat | f0262, f0261 | 0 |
| a2 | m0, m2, m3, m4, m6 | dir_many_files | close (inferred: capture dropped it) | - | - |
| a2 | m3, m4 | mtime_monotonic_many_writes | write | f | 0, 2 |
| b2 | m0, m4, m5 | dir_many_files | openat | f0239, f0228, f0237 | 0 |
| b2 | m1, m2, m3, m6 | dir_many_files | close | last path seen f0223, f0236, f0234, f0234 | 0-2 |
| b2 | m1, m4, m6 | mtime_monotonic_many_writes | write | f | 0-2 |
| b2 | m5 | mtime_monotonic_many_writes | openat | f | 0 |
| b2 | m4 | names_crazy_dirs | unlink | plus+equals=/inner | 0 |
| b3 | m0-m6 | dir_many_files | unlink | f0129, f0102, f0147, f0070, f0107, f0054, f0153 | 0 |

## Other
- One plain run (a1, passing) had a mid-suite leader change in both groups at 03:51:13Z, 18 s after the mounts formed.
- Source: devel 2bdfe7e216, the head when the runs started (devel merged source changes afterwards). Series a: that tree,
  tests/faults/efsd, efs-fuse, efs-mgmt built with libfuse 3.18.3; no stamps.
- Series b, scale, alone: same source plus the harness-only commits on claude/k342-plain-harness (b4aa24d5a: sample the
  blocked syscall of each case once a second, keep tracebacks and case durations, K21_CLIENTS, K21_FILTER). The sampling
  adds one /proc scan per second per mount. Series b run 1 has no durations.
- intel1: Rocky 10.3, 8 CPUs, one NVMe (XFS /data1) holds all three members; 3 members, TCP, EFS_RAFT_OBS=1 (not alone).

## Reproduce and clean up
    make EFS_FUSE_PREFIX=/data1/efs/libfuse/3.18.3 tests/faults/efsd efs-fuse efs-mgmt
    K21_CLIENTS=<n> KEEP_ALL=1 EFS_RAFT_OBS=1 bash scripts/evidence/k300/one_member.sh <runs> <logdir> plain=<tree>
    # case alone: add K21_FILTER=dir_many_files   (K21_* need the harness branch)
Run directories and mounts are removed by the script. Raw logs: intel1:/data1/efs/logs/2bdfe7e21600-k342cap (9 MB).
