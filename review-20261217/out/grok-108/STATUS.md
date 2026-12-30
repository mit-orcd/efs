# EFS 1.0.8 (speed, many readers on one mount): status of grok/108

Base: v1.0.3-alpha = cb0b11071875293ca12c922ddaca019176bfc16a. Worktree /Users/mike/git/efs-wt-grok-108, branch grok/108.
Brief: review-20261217/in/grok-108-start-20261230.md.

| Row | State (measured / not reproduced / dropped, below 5 % / changed / no gain shown / stopped / NOTRUN) | Figures before and after | Test commit | Change commit | Median B over A | Tests run and result | Left on hosts (full paths) |
|---|---|---|---|---|---|---|---|
| K604 | no gain shown overall; commit stays, proposed to leave out | unit: 15 of 62 -> 62 of 62 workers; node9900 alone, 2 GiB, A cb0b110718 / B 2279a2f433, 6 runs: RDMA 16 readers 7.862 -> 8.270 GiB/s, 32 readers 7.398 -> 7.559; TCP 16 readers 8.957 -> 8.816, 32 readers 7.721 -> 7.688; RDMA 1 reader and own read() slower | 3c7d6d8f00, bound corrected ee299e7239 | 2279a2f433 | RDMA 16: 1.052; RDMA 32: 1.022; TCP 16: 0.984; TCP 32: 0.996 | read units, K473/K485 units, mounted K185/K187/K195/K212/K217/K668/K401-remote PASS on base and change; TSan 8/8 PASS, ASan 6/6 PASS on fcstor004; graph and docs-check PASS | fcstor004: /data1/06/grok108-k604/ and mounts /tmp/efs/mounts/grok108-k604stop-tcp, grok108-k607-tcp, grok108-k607b-tcp, grok108-k607c-tcp, grok108-k607d-tcp |
| K607 | not reproduced (count on the base) | fcstor004, TCP, base: one read() with open and close of the 256 KiB sparse file: 1 lookup, 3 GETATTR, 2 GETCHUNKS; the read beyond open adds 2 GETATTR and 1 GETCHUNKS | | | | | same dir |
| K665 | no gain shown; commit stays, proposed to leave out | fcstor004 shared, TCP, base cb0b110718, 2 GiB file: fetched chunks per delivered chunk 1.002 / 1.011 / 1.169 at 8 / 16 / 32 readers; fetch pool saturated in all three. node9900 alone, 2 GiB, A cb0b110718 / B 6c4fd65f60, 6 runs: RDMA 32 readers 7.290 -> 7.312 GiB/s, TCP 32 readers 7.741 -> 7.652 | a666b6ede7 | 6c4fd65f60 | RDMA 16: 0.979; RDMA 32: 1.003; TCP 16: 1.012; TCP 32: 0.988 | fcstor004: own test red on base, green on change; all selected read units, K473/K485 units, K401 remote, K473 release cells, K485/K482 and stopped-member read PASS; TSan 8/8, ASan 6/6 PASS; Mac graph and docs-check PASS | fcstor004: /data1/06/grok108-k665/, /data1/06/grok108-k665b/, /tmp/efs/mounts/grok108-k665, /tmp/efs/mounts/grok108-k665b; /data1/06/grok108-k665c/ (including c-sr2f3e99), /tmp/efs/mounts/grok108-k665c, /data1/06/grok108-k665d/, /tmp/efs/mounts/grok108-k665d |
| K667 | changed; proposed to leave out because 16 and 32 readers are slower | unit: 48 of 64 -> 1 in-order read waited; node9900 alone, 2 GiB, A cb0b110718 / B a12bb722b1, 6 runs, mixed 1 / 16 / 32 readers: RDMA 0.625 / 5.993 / 7.461 -> 0.659 / 5.048 / 5.345 GiB/s; TCP 0.510 / 5.646 / 8.283 -> 0.570 / 4.788 / 5.380 | 3e0bb35847 | a12bb722b1 | RDMA mixed 1: 1.054; 16: 0.842; 32: 0.716; TCP mixed 1: 1.117; 16: 0.848; 32: 0.650 | Mac and fcstor004: own test red before, green after; fcstor004: all 31 selected read and K485 units, K473, K401 remote, K473 nopause and leader, K485 with K482 PASS; K665 unit, stopped-member read, TSan 8/8 and ASan 6/6 PASS; Mac graph and docs-check PASS | fcstor004: /data1/06/grok108-k667/, /tmp/efs/mounts/grok108-k667, /data1/06/grok108-k667b/, /tmp/efs/mounts/grok108-k667b, /data1/06/grok108-k667c/, /tmp/efs/mounts/grok108-k667c |
| K322 | measured; counter not visible, no code | node9900 alone, TCP, base cb0b110718, 32 readers, 2 GiB, 1 run: 7.648 GiB/s, 4.086 ms per read; 2 of 111,834 perf samples in read_view_paired, 0 on the read_pairs updates | | | | perf record PASS; other tests not applicable (measurement only) | node9900: /data1/efs/runs/grok108-k667-k322/, /data1/efs/runs/grok108-k667-perf/k322/ |

## Waiting for Mike

Nothing.

## Declined or skipped steps

- K604 4f before/after rate runs were delayed while every allowed mount host was held by others; ran 23:49 to 23:58 on node9900.
- First sanitizer try named entries that are not on that mode's list (client_memory on TSan; k263_read_pair, k264_rdcache, k485_row_floor on ASan) and ran nothing. Rerun with the entries of each list: PASS.

- K665 run script on fcstor004 had a quoting error: it did not send SIGTERM to its servers. All six were stopped by their own pids after the mounts were gone; every one outcome=orderly rc=0.

- K322 first perf record on node9900 was unreadable because perf inherited an ignored SIGINT from screen; the second run succeeded.

- K667 grok108-k667b script stopped before the stopped-member read and sanitizers: C was unbound at T=$C/src. No mount or process remained. Those tests were started in grok108-k667c. The K667 unit list also omitted test_k665_bucket_keep.py, which the final make test includes.

## Progress notes

- K604 change: cursor advances by the batch size in `get_pool_run_budgeted()`.
- Member 3 stopped by SIGTERM (outcome=orderly rc=0), K604 change, fcstor004 TCP, 2 GiB file: seq 1 MiB 1 reader 2.19 GiB/s, 8 readers 3.13 GiB/s, every byte checked; sparse read correct. Shared host, so these rates are not 4f figures.
- K607 counts come from the client RPC profile, which prints at most every 2 s on a later request; one `stat` after 2.5 s forces the line. Profile counts by request type, not range.
- K665 scratch probe: /tmp/grok108-probe665.py on the Mac (never commit).

## 4h final tests

- make test (scripts/make_test_summary.sh, EFS_TEST_TARGET=test), fcstor008, same host: base cb0b110718 TOTAL 981, FAIL 0, NOTRUN 3; grok/108 a12bb722b1 TOTAL 984, FAIL 0, NOTRUN 3. Both exit 3 (INCOMPLETE). No new red line. The same three NOTRUN on both: test_efs_build.py (exported tree has no .git), test_cluster_stop.py (/home/erbmi1/git/cluster absent), test_rdma_memcheck.py (valgrind/memcheck.h not installed). Both had the same 6 OVERBUDGET entries.
- POSIX suites on fcstor005, commit a12bb722b1, three members, two mounts, once per transport: Q3T (TCP) and Q3R (RDMA) both PASS, exit 0. Each: posix-core 218 PASS, posix-extras 5 PASS and 1 SKIP (mmap_write_read: mmap unsupported, ENODEV, as recorded for K005), posix-2client 72 PASS, posix-durability 27 PASS. Starting and ending identity PASS; RDMA on mlx5_2 shown for every Q3R gate. All servers stopped with outcome=orderly rc=0.
- Command: `python3 scripts/qualify.py run --matrix scripts/qualify_matrix.json --topology loopback-3 --candidate a12bb722b1c99c95ac0bc2dce4b200bb446fbefd --work /data1/10/grok108-posix/<q>/w --out /data1/10/grok108-posix/<q>/o --keep-work --allow remount --gates identity,posix-core,posix-extras,posix-2client,posix-durability --port-base <port> --private-port-base <port+10>`, with `--rdma-dev mlx5_2 --rdma-ip 172.16.223.59` for q3r. Full script /Users/mike/grok108/posix-run.sh.
- Only src/client/read.c changed in the source. Its kept view, known-file slots, and handling of failed fetches and missing members were not changed. All other source files are the same as in v1.0.3-alpha = cb0b110718.

## Commits of grok/108 in order

1. 3c7d6d8f0026daeec239aa6aadfc95d13dc73f02 test(K604): 8 batches of 8 chunk fetches run on 15 of 62 fetch workers on the base
2. ee299e72397aab1daecf98acf32790cef3ff2142 test(K604): pass when the 64 fetches use all 62 data workers, not 64
3. 2279a2f433fd9d8bd6b48267a5c6cb81bed8a753 perf(K604): advance the fetch-pool cursor by the batch size so batches spread over the workers
4. a666b6ede788c73e52106a87ae8e6f223bec42cd test(K665): a full read-cache bucket drops unread read-ahead while a read body is beside it
5. 6c4fd65f609e509e58ed3faa82e460f56a23a753 perf(K665): replace a read body first when a new chunk takes a way of its own bucket
6. 3e0bb358478a587a47c91ce05982fe32ad7d17b0 test(K667): an in-order reader waits for most reads while twenty random reads share its open file
7. a12bb722b1c99c95ac0bc2dce4b200bb446fbefd perf(K667): give an in-order reader its read-ahead back after random reads replaced its cursor

## Runs and holds

No runs are going and grok-108 holds no host.

Also on fcstor004: /data1/06/grok108-k667c/, /tmp/efs/mounts/grok108-k667c.


- node9900 and fcstor008 were released by grok-108 at about 00:29 (Bogota), after their runs ended with 0 mounts, 0 efs-fuse and 0 efsd.
- fcstor004 was released by grok-108 at 00:41 (Bogota) after grok108-k667c ended with 0 own mounts, 0 own efs-fuse and 0 own efsd; all servers outcome=orderly rc=0.

- fcstor005 was released by grok-108 at 00:38 (Bogota) after the POSIX suites ended and its servers stopped in order.

Left on fcstor005: /data1/10/grok108-posix/, /tmp/efs/mounts/grok108-posix/.

Left on node9900: /data1/efs/src/cb0b11071875293ca12c922ddaca019176bfc16a/, /data1/efs/src/2279a2f433fd9d8bd6b48267a5c6cb81bed8a753/, /data1/efs/src/6c4fd65f609e509e58ed3faa82e460f56a23a753/, /data1/efs/src/a12bb722b1c99c95ac0bc2dce4b200bb446fbefd/, /data1/efs/runs/grok108-k604-perf/, /data1/efs/mounts/grok108-k604-perf/, /data1/efs/runs/grok108-k665-perf/, /data1/efs/mounts/grok108-k665-perf/, /data1/efs/runs/grok108-k667-k322/, /data1/efs/mounts/grok108-k667-k322/, /data1/efs/runs/grok108-k667-perf/, /data1/efs/mounts/grok108-k667-perf/, /data1/efs/mounts/grok108-k667-k322b/.
Also on fcstor004: /data1/06/grok108-k665b/, /tmp/efs/mounts/grok108-k665b, /data1/06/grok108-k665c/, /tmp/efs/mounts/grok108-k665c, /data1/06/grok108-k665d/, /tmp/efs/mounts/grok108-k665d, /data1/06/grok108-k667/, /tmp/efs/mounts/grok108-k667.

Also on fcstor004: /data1/06/grok108-k667b/, /tmp/efs/mounts/grok108-k667b; that run also built under /data1/06/grok108-k667b/src.
fcstor008: /data1/08/grok108-final/.

## Final summary

1.0.8 as recommended would contain no change to read.c and would leave the read path as in v1.0.3-alpha, together with the 1.0.4 repairs joined before it: K604 and K665 are no gain shown overall (K604 reached 1.05 only with 16 readers over RDMA), and K667 is left out because, although one interrupted in-order reader gains 1.054 over RDMA and 1.117 over TCP, 16 and 32 readers are 15% to 35% slower; all three commits remain on grok/108 for the tech lead to take or drop separately, and the tests of dropped rows go out with them. K607 was not reproduced, and K322 showed no cost for the shared counter, so neither has code. Correctness: the 4e tests of the three changes passed, make test on fcstor008 had no failure on the base or on a12bb722b1, and the four POSIX suites passed once over TCP and once over RDMA on fcstor005. Not tested: the final commit's rate runs do not separate each change from the earlier changes under it; the recommended combination without any of the three changes was not run separately, since it is the base; posix-extras skipped mmap_write_read over both transports because mmap is unsupported there (K005); make test had the same three NOTRUN entries on both trees; K322 was profiled over TCP only and without perf c2c; the RPC profile could not tell whether K607's two GETCHUNKS requests covered the same range; no comparison with NFS was run.
