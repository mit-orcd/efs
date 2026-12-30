# H2 · Time in sync calls at the create limit

**In the partial traces, member 3 accumulated 13.42% and 3.86% of one wall interval in sync calls at four and eight mounts, with 1.972 and 2.865 committed entries per sync across both groups.** Both B runs reached the three-times cutoff. These measurements cannot establish how much of the untraced throughput limit comes from sync waits.

| Mounts | Run | Creates/s in sum | Committed entries, group 0 / group 2 | Sync calls, member 3 | Entries/sync | Mean s/sync | Summed sync time / interval |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | A | 3,007.53 | 160,055 / 160,043 | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ |
| 4 | B | NOTRUN² | 88,350 / 130,516 | 110,982 | 1.972 | 0.000489791 | 13.42% |
| 8 | A | 3,071.52 | 319,976 / 320,150 | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ | NOTRUN¹ |
| 8 | B | NOTRUN² | 83,142 / 115,094 | 69,201 | 2.865 | 0.000443012 | 3.86% |

¹ **NOTRUN** by design. No tracer ran in A.  
² **NOTRUN** for completed-workload throughput. The writers were still running at the cutoff and had no final count. All other B cells refer to the observed partial interval only. The shares are upper bounds on the fraction of time any traced thread was inside sync. **NOTRUN** for exact non-overlapping wall time because the summary loses individual start and end times.

**Shared hosts.** The requested fcstor003 was shared with another worker's builds. No measured case ran there because F's mount exited with SIGILL before the workload. After checking the tracker for release holds I used fstor007. H2 ran beside H4's background split on separate volumes and ports. A release hold appeared on fstor007 at 18:45 UTC, during 8B, after all A runs. Treat 8B as potentially affected by contention.

## Threads and established mount connections at the end of A

| Mounts | Member 1, threads / sockets | Member 2, threads / sockets | Member 3, threads / sockets | Mount sockets, total |
| --- | --- | --- | --- | --- |
| 4 | 50 / 4 | 298 / 217 | 337 / 256 | 477 |
| 8 | 54 / 8 | 592 / 512 | 592 / 512 | 1032 |

The untraced rate rose only 2.13% on doubling. At eight mounts each leader had 592 threads and 512 mount connections. I read `Threads` in each child's `/proc/PID/status` at the end signal and counted established TCP connections before detaching the mounts. I matched socket inodes held by the mount PIDs to the three private destination ports. The control channel is excluded.

## Sync accounting and interval boundaries

| Run | Interval, s | fdatasync calls / s | fsync calls / s | sync_file_range calls / s | pwrite64 calls / s | pwritev calls / s | Total sync s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 4B | 405.000580 | 106,896 / 52.354075 | 2,964 / 1.833911 | 1,122 / 0.170010 | 460,227 / 52.950092 | 0 / 0.000000 | 54.357996 |
| 8B | 795.000549 | 59,337 / 25.834952 | 7,140 / 3.881544 | 2,724 / 0.940399 | 468,095 / 137.401038 | 0 / 0.000000 | 30.656895 |

Each paired cell gives count and summed seconds. No syscall errors were reported. Sync includes the first three kinds only. I added `-w` because on this host strace 6.12 defaults to system CPU time. The share divides summed wall latency across threads by the server's monotonic interval from releasing the writers to receiving the end signal. The tracer attached to all leader threads immediately before this interval and detached immediately after. The syscall summary's own percentage has a different denominator.

The ratios use each group's leader commit delta, summed and divided by all sync calls on member 3, which also hosts group 2 as a follower. Group 0 alone gives 0.796 and 1.201 entries per observed sync. These are aggregate ratios. There is no per-sync record tying a call to a particular Raft batch. Commit readings follow one another, and operations can still commit as the tracer detaches. The raw readings make this skew visible.

| Case | Reading | Group 0 commit, members 1 / 2 / 3 | Group 2 commit, members 1 / 2 / 3 |
| --- | --- | --- | --- |
| limit4a | start | 1,024 / 1,024 / 1,024 | 586 / 586 / 586 |
| limit4a | end | 161,075 / 161,077 / 161,079 | 160,628 / 160,629 / 160,629 |
| limit4b | start | 161,169 / 161,169 / 161,169 | 160,693 / 160,693 / 160,693 |
| limit4b | end | 249,408 / 249,462 / 249,519 | 291,165 / 291,209 / 291,232 |
| limit8a | start | 251,471 / 251,471 / 251,471 | 295,653 / 295,653 / 295,653 |
| limit8a | end | 571,300 / 571,353 / 571,447 | 615,769 / 615,803 / 615,820 |
| limit8b | start | 571,901 / 571,901 / 571,901 | 616,121 / 616,121 / 616,121 |
| limit8b | end | 655,031 / 655,041 / 655,043 | 731,086 / 731,215 / 731,112 |

## Method and commands

EFS `v1.0.3-alpha` at `cb0b11071875293ca12c922ddaca019176bfc16a`. Three private members on fcstor012, private efs-fuse mounts on fstor007, TCP, normal login `erbmi1`. Both hosts were shared under tracker activity `cluster`. One store per member, 16 GiB quota per member. Each case ran once with the verified binaries retained from F and G. Ports 24230–24232. Fresh cluster for the four runs, fresh mounts and directories for each run. Twelve writers per mount, one directory per writer and 10,000 exclusive empty creates and closes per mount. A rates use the interval from the first open to the last close across all mounts. The leader at both endpoints of every run was member 3 for group 0 and member 2 for group 2. All terms were 1.

- 4B reached 3 × 135 s. Last writer line before shutdown was `worker limit4b-m3 3923696 10000 12`. The full timeout and command are in `nexth/limit4b-stop.txt`.
- 8B reached 3 × 265 s. Last writer line before shutdown was `worker limit8b-m7 3934247 10000 12`. The full timeout and command are in `nexth/limit8b-stop.txt`.

The supervisor stopped its own writer PIDs on timeout. All mounts detached. The eight 8B FUSE children needed SIGTERM after their 10 s exit waits and returned −15. The final exception was `RuntimeError: mount exit`, following the original writer timeout recorded in `run.err`. All three servers stopped normally. The PID, mount and port checks passed. No run was repeated.

These are the original driver commands on the Mac. The four saved scripts per run in [paths.md](paths.md) give the literal stage and launch commands and inline code. The run paths are single-use. Reproduction requires free ports, fresh names and tracker holds.

```sh
cd /Users/mike/Documents/Codex/2026-12-28/from-mike-and-fable-after-the
python3 -Bu nexth/series.py limit >nexth/limit.log 2>&1
```

The following commands ran on fcstor012. The first line describes each of the eight endpoint collections.

```sh
for port in 24230 24231 24232; do "$HOME/orcd/scratch/efs/astra-f-build-fcstor012-20261229f/efs-mgmt" raft-status "10.1.223.66:$port"; done
strace -f -c -w -e trace=fsync,fdatasync,sync_file_range,pwrite64,pwritev -o /data1/08/astra-h-limit-20261230h/limit4b.summary -p 3907797
strace -f -c -w -e trace=fsync,fdatasync,sync_file_range,pwrite64,pwritev -o /data1/08/astra-h-limit-20261230h/limit8b.summary -p 3907797
```

The local reduction was `python3 -B nexth/report2.py`. See [retained files](paths.md) for the individual readings, summaries and stop records.
