# Step 0 · RDMA transport on 1.0.2-alpha

**Decision rule.** A change requires a measured, removable cost of at least 5% of call time or the affected process's CPU. A whole wait includes peer service. A whole poller includes delivery of useful work. Neither alone establishes the saving. K300 needs an actual deadline overrun before a repair. K424 is outside this baseline.

**Build.** `v1.0.2-alpha`, `4cdd730c418fd956f6159bcb3577854b9510a452`. On fcstor005, `git rev-parse 'src/4cdd730c418f-tree^{tree}'` matched the local tag's tree `e10c8c7842f58dc4f07fa0675945b263d2523517`. Built from the unmodified Makefile, include, src, tests, scripts and deps with the release flags. K588 is absent from this binary. Private libfuse 3.18.3, io_uring off.

| Program | SHA-256 |
| --- | --- |
| efsd | `327a0b09af3a0df2b98e7024474d3060efaff40aef629c58251ace3be12cc58f` |
| efs-fuse | `7a26ef46027d8c9222da27e3b5fb22b29b9b1eebb14805abe2aafbc09a94ea67` |
| efs-mgmt | `aa088beac89ed2e272b0a9dd1ea1f1749c3977e8b0bc415eed1c7a5d299d6af7` |
| efs-bench | `72a5de0bdf3afc5068e4ccda134a9b6560f0ae5beb0b2aba07c9612f5dc199b5` |

**Physical run.** All numeric results below refer to the same stock commit above and the same exclusive 2+1 cluster on 29 December 2026. One efsd per host, fcstor007 (`172.16.223.61:24381`), fcstor008 (`172.16.223.62:24382`), fcstor009 (`172.16.223.63:24383`). Client fcstor004 (`172.16.223.58`). Each host used real InfiniBand, `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2`. Discovery off, two writers and 16 GiB quota per member, new XFS-backed stores on slot 09. The cluster formed at 15:42:13 UTC. The client observed all members at 15:42:15, waited 60 seconds, checked status, mounted and wrote the fixtures. The first timed call window began after 15:43:17 UTC. No virtual hosts or historical rates enter the decision.

## Decision table

| Row | Call or load | Threads | Time per call or rate | Share that can be saved | Stays (yes / no) |
| --- | --- | --- | --- | --- | --- |
| K646 | stat() | 1 | 403.021 µs | 0.035% attributed on fcstor008 | No |
| K646 | stat() | 16 | 1044.112 µs | 0.021% attributed on fcstor008 | No |
| K646 | open() | 1 | 1901.021 µs | 0.083% attributed on fcstor004 | No |
| K646 | open() | 16 | 3566.860 µs | 0.024% attributed on fcstor004 | No |
| K646 | 64 KiB read | 1 | 171.628 µs | 0.000% attributed across all hosts | No |
| K646 | 64 KiB read | 16 | 724.461 µs | 0.039% attributed on fcstor004 | No |
| K646 | rename() | 1 | 3471.000 µs | 0.000% attributed across all hosts | No |
| K646 | rename() | 16 | 66215.208 µs | 0.035% attributed on fcstor008 | No |
| K279 | stat() | 1 | 403.021 µs | Unknown. Empty loop peaks at 4.00% on fcstor008 | No change, stopped |
| K279 | stat() | 16 | 1044.112 µs | Unknown. Empty loop peaks at 2.15% on fcstor008 | No change, stopped |
| K279 | open() | 1 | 1901.021 µs | Unknown. Empty loop peaks at 2.56% on fcstor008 | No change, stopped |
| K279 | open() | 16 | 3566.860 µs | Unknown. Empty loop peaks at 2.99% on fcstor004 | No change, stopped |
| K279 | 64 KiB read | 1 | 171.628 µs | Unknown. Empty loop peaks at 1.64% on fcstor008 | No change, stopped |
| K279 | 64 KiB read | 16 | 724.461 µs | Unknown. Empty loop peaks at 1.77% on fcstor008 | No change, stopped |
| K279 | rename() | 1 | 3471.000 µs | Unknown. Empty loop peaks at 2.29% on fcstor004 | No change, stopped |
| K279 | rename() | 16 | 66215.208 µs | Unknown. Empty loop peaks at 2.31% on fcstor004 | No change, stopped |
| K321 | 1 busy connection per member | 1 | NOTRUN, setup failed | Unknown | No |
| K321 | 8 busy connections per member | 8 | NOTRUN, setup failed | Unknown | No |
| K321 | 32 busy connections per member | 32 | NOTRUN, setup failed | Unknown | No |
| K300 | Three passes on seven mounts | 8 jobs per mount | 0 timeouts in 42 target cases | No reproduced delay | No |

K646 and K279 share the same 357,655 calls. For each K646 cell the table gives the largest fraction of CPU attributed to the four named sites across the four processes. The K279 peak is a measured component of poller CPU. It does not count unavoidable notifications as savings.

## Single-call measurements

One seven-second window per cell. Times are arithmetic means of individual successful calls across all workers. The rate uses the full wall interval. Caller CPU is the driving threads' CPU for the loop, which includes validation and closing descriptors. Mount CPU comes from the efs-fuse process's user and system ticks, divided by completed calls. These costs have different scopes. CPU sampling and scheduling capture were active during the calls.

| Operation | Threads | Calls | Mean µs | Calls/s | Caller CPU µs/call | Mount CPU µs/call |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| stat() | 1 | 17352 | 403.021 | 2478.693 | 9.173 | 87.598 |
| stat() | 16 | 107144 | 1044.112 | 15302.281 | 16.448 | 84.092 |
| open() | 1 | 3657 | 1901.021 | 522.37 | 13.963 | 289.855 |
| open() | 16 | 31172 | 3566.86 | 4449.045 | 28.314 | 422.815 |
| 64 KiB direct read | 1 | 40579 | 171.628 | 5796.752 | 6.186 | 57.665 |
| 64 KiB direct read | 16 | 154034 | 724.461 | 22000.074 | 12.495 | 65.051 |
| rename() | 1 | 2017 | 3471.0 | 288.045 | 12.877 | 337.134 |
| rename() | 16 | 1700 | 66215.208 | 240.468 | 23.419 | 352.941 |

Each worker had an 8 MiB file with a distinct byte pattern. The read used a page-aligned 64 KiB buffer, `O_DIRECT` and `preadv` with one vector, cycling through 128 offsets and checking length and the first and last bytes. This measures positional reads on the same path as the K424 reference. It does not measure buffered `read(2)`. Stat checked the file size. Open timed the open itself and closed each descriptor outside the timed call. Rename alternated two names for the same file in one directory, with a final size check.

## Where the base spends the work

| Row | Attribution on the tag | Interpretation |
| --- | --- | --- |
| K646 | `src/common/rdma.c:1701` in `efs_rdma_send_frame`, `src/common/rdma_message.c:201,212` in `efs_rmsg_rx_feed`, and line 123 in `efs_rmsg_rx_take` | The allocator is called once per assembled message, then each segment is copied. The five-byte shift happens after the wrapper at rdma.c:1918–1922. Lines 188–189 are the separate expected-reply path. |
| K279 | `src/common/rdma.c:941–996` in `recv_poller`, including the first CQ poll at 947 and the empty loop at 963–965. `src/client/node_cache.c:1405–1500` in `efs_client_conn_await_reply` | A completion may only return a credit. The reply wait also enforces deadlines and probes. Eventfd writes and scheduler wake-ups need separate counts. The sender is outside scope. |
| K321 | `src/common/rdma_message.c:93,96–97,104` in `reserve` and `unreserve` | The global charge is released by `unreserve`, including the take path. The total must remain bounded across all connections. |
| K300 | `tests/posix/posix_suite.py`, `dir_many_files` and `names_crazy_dirs` | Preserve the case's 75 s budget and the default 30 s for the second case. A harness failure before a case runs supplies no deadline observation. |

## K646 · below the threshold on the requested lines

Across the eight windows and the four processes, 34 of 339,317 samples mapped to the named operations. That pooled count describes coverage only. The decision uses the largest individual share, **1 of 1,208 samples (0.083%)** on fcstor004 for single-thread open. The CPU threshold was 5% per process. No call-time saving at or above 5% was established. Incomplete call stacks can hide copies or allocations inside libc. This decision applies to the observed sites and loads. It is not a bound on all memory traffic.

The K646 notes refer to a different source revision. In the exact release tree `efs_rdma_send_buf` at `src/common/rdma.c:1765–1775` can reserve a registered pool slot. The GET handler uses it at `src/server/handler.c:654`, reads into that slot and calls `efs_rdma_send_commit` at lines 715–717. It falls back when no slot is available. `efs_rdma_send_held` also supports eligible registered payloads. The generic segmented path still copies. There is no unconditional NULL to remove from this release. The existing K594 test exercised both a held PUT and a direct GET reply. No buffer ownership or lifetime changed.

## CPU by process and call

`perf record -k 1 -e cpu-clock -c 1000000 -g -p PID` sampled just the foreground mount and the three private servers. Matched each host's monotonic samples to the workload intervals using its clock pair. Excluded the first and last 200 ms on each server to limit edge effects. The client window includes the full call loop. These are samples of CPU use, including kernel time. No cross-host latency is inferred.

“Send / alloc / receive / move” gives sample counts at the four K646 sites in the order shown in the column heading. The sum counts distinct sample stacks, divided by **all** samples in that process and window. Resolved offsets with `nm` and `addr2line -i` on the measured binaries, using the instruction before a saved return address. A sample can miss the call site if a library omitted its caller's frame. Zero means no attributed sample. The expected one-frame placement path is separate.

“Poller” counts every sample on the identified receive thread. “In poller stack” requires a visible `recv_poller` frame. “Wait stack” requires a visible `efs_client_conn_await_reply` frame. “Empty branch” is rdma.c:963–965. “Wake write stack” counts stacks with both `recv_poller` and a write frame. The latter measures work delivering notifications, including necessary ones. The columns overlap.


### fcstor004 · efs-fuse

| Call | Threads | CPU samples | Send / alloc / receive / move | Sum % | Poller % | In poller stack % | Wait stack % | Empty branch % | Wake write stack % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stat | 1 | 1715 | 0 / 0 / 0 / 0 | 0.00 | 37.14 | 8.86 | 35.04 | 1.98 | 3.56 |
| stat | 16 | 9543 | 0 / 0 / 1 / 0 | 0.01 | 28.00 | 8.43 | 24.45 | 1.25 | 5.32 |
| open | 1 | 1208 | 1 / 0 / 0 / 0 | 0.08 | 38.41 | 7.70 | 23.92 | 1.32 | 4.14 |
| open | 16 | 4180 | 0 / 0 / 1 / 0 | 0.02 | 59.76 | 20.10 | 11.72 | 2.99 | 12.42 |
| 64 KiB read | 1 | 2576 | 0 / 0 / 0 / 0 | 0.00 | 30.78 | 5.82 | 19.72 | 1.28 | 3.14 |
| 64 KiB read | 16 | 10309 | 1 / 0 / 3 / 0 | 0.04 | 21.74 | 6.53 | 17.51 | 1.03 | 4.07 |
| rename | 1 | 785 | 0 / 0 / 0 / 0 | 0.00 | 43.31 | 7.26 | 25.99 | 2.29 | 4.20 |
| rename | 16 | 693 | 0 / 0 / 0 / 0 | 0.00 | 43.00 | 8.95 | 24.82 | 2.31 | 5.19 |

### fcstor007 · efsd

| Call | Threads | CPU samples | Send / alloc / receive / move | Sum % | Poller % | In poller stack % | Wait stack % | Empty branch % | Wake write stack % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stat | 1 | 5444 | 1 / 0 / 0 / 0 | 0.02 | 29.98 | 19.20 | — | 2.52 | 13.89 |
| stat | 16 | 44018 | 3 / 0 / 1 / 0 | 0.01 | 10.19 | 5.07 | — | 0.42 | 3.36 |
| open | 1 | 4308 | 0 / 0 / 0 / 0 | 0.00 | 25.02 | 15.90 | — | 1.53 | 11.51 |
| open | 16 | 23306 | 4 / 0 / 0 / 0 | 0.02 | 16.33 | 8.75 | — | 0.75 | 5.93 |
| 64 KiB read | 1 | 7667 | 0 / 0 / 0 / 0 | 0.00 | 26.52 | 15.56 | — | 1.42 | 11.26 |
| 64 KiB read | 16 | 82442 | 4 / 0 / 0 / 1 | 0.01 | 4.63 | 2.34 | — | 0.22 | 1.55 |
| rename | 1 | 4903 | 0 / 0 / 0 / 0 | 0.00 | 24.90 | 13.28 | — | 1.31 | 7.89 |
| rename | 16 | 4687 | 0 / 0 / 0 / 0 | 0.00 | 21.87 | 11.16 | — | 1.32 | 6.02 |

### fcstor008 · efsd

| Call | Threads | CPU samples | Send / alloc / receive / move | Sum % | Poller % | In poller stack % | Wait stack % | Empty branch % | Wake write stack % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stat | 1 | 2824 | 1 / 0 / 0 / 0 | 0.04 | 36.72 | 22.34 | — | 4.00 | 13.70 |
| stat | 16 | 9596 | 2 / 0 / 0 / 0 | 0.02 | 31.26 | 15.27 | — | 2.15 | 9.21 |
| open | 1 | 2028 | 0 / 0 / 0 / 0 | 0.00 | 30.52 | 16.77 | — | 2.56 | 9.32 |
| open | 16 | 7327 | 1 / 0 / 0 / 0 | 0.01 | 28.18 | 13.57 | — | 1.75 | 7.41 |
| 64 KiB read | 1 | 3115 | 0 / 0 / 0 / 0 | 0.00 | 32.91 | 16.69 | — | 1.64 | 8.80 |
| 64 KiB read | 16 | 6950 | 1 / 0 / 0 / 0 | 0.01 | 33.08 | 16.59 | — | 1.77 | 9.19 |
| rename | 1 | 2477 | 0 / 0 / 0 / 0 | 0.00 | 26.12 | 14.78 | — | 2.10 | 8.03 |
| rename | 16 | 2836 | 1 / 0 / 0 / 0 | 0.04 | 19.36 | 11.00 | — | 1.02 | 5.85 |

### fcstor009 · efsd

| Call | Threads | CPU samples | Send / alloc / receive / move | Sum % | Poller % | In poller stack % | Wait stack % | Empty branch % | Wake write stack % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stat | 1 | 7008 | 1 / 0 / 0 / 0 | 0.01 | 25.04 | 14.44 | — | 2.07 | 9.50 |
| stat | 16 | 43565 | 2 / 0 / 0 / 0 | 0.00 | 10.23 | 4.50 | — | 0.44 | 2.98 |
| open | 1 | 3019 | 0 / 0 / 0 / 0 | 0.00 | 28.32 | 13.68 | — | 1.66 | 7.19 |
| open | 16 | 14879 | 2 / 0 / 0 / 0 | 0.01 | 19.25 | 8.81 | — | 1.03 | 5.10 |
| 64 KiB read | 1 | 6361 | 0 / 0 / 0 / 0 | 0.00 | 30.88 | 13.33 | — | 1.62 | 7.26 |
| 64 KiB read | 16 | 11042 | 2 / 0 / 0 / 0 | 0.02 | 27.51 | 11.56 | — | 1.35 | 6.81 |
| rename | 1 | 4303 | 0 / 0 / 0 / 0 | 0.00 | 25.28 | 11.64 | — | 1.77 | 5.95 |
| rename | 16 | 4203 | 0 / 0 / 0 / 0 | 0.00 | 22.10 | 10.04 | — | 1.14 | 5.88 |

## K279 · worker time and wake-ups

One m0 session, PID 3803966. The CPU stacks identified receive thread 3803970. Server poller threads were 1391881, 2464913 and 198251 on fcstor007, fcstor008 and fcstor009 respectively. The sample interval was one millisecond of CPU. Poller CPU below is the thread's sample count times that interval, divided by that window’s elapsed time for the percentage of one core. The wait column estimates CPU from visible wait stacks in the same way. It omits time asleep. The last three columns use the separate client context-switch capture.

| Operation | Threads | Caller thread-seconds in calls | Poller CPU s (% of one core) | Wait stack CPU s | Off-CPU s with visible wait stack | Visible wait resumptions | All paired resumptions per call |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| stat() | 1 | 6.993 | 0.637 (9.099%) | 0.601 | 0.000041 | 4 | 10.01 |
| stat() | 16 | 111.870 | 2.672 (38.161%) | 2.333 | 0.013806 | 2109 | 8.35 |
| open() | 1 | 6.952 | 0.464 (6.628%) | 0.289 | 0.000177 | 15 | 34.96 |
| open() | 16 | 111.186 | 2.498 (35.653%) | 0.490 | 0.031360 | 3821 | 28.23 |
| 64 KiB read | 1 | 6.965 | 0.793 (11.328%) | 0.508 | 0.000040 | 6 | 5.03 |
| 64 KiB read | 16 | 111.592 | 2.241 (32.007%) | 1.805 | 0.009006 | 1219 | 4.55 |
| rename() | 1 | 7.001 | 0.340 (4.856%) | 0.204 | 0.000045 | 4 | 38.61 |
| rename() | 16 | 112.566 | 0.298 (4.215%) | 0.172 | 0.000006 | 1 | 38.84 |

**The actual number of RDMA wake-ups per request and the fraction of worker wall time spent in the client wait remain unresolved.** The capture contains 3,127,319 context-switch samples, with four events reported out of order. The summary matched a sampled switch-out to a subsequent switch-in of the same TID within the same window, filtering events labelled PREEMPT. It counted visible wait stacks separately. The last column includes workers unrelated to a given call and normal scheduling. The off-CPU and visible-resumption columns miss waits where the stack stops at libc. They are partial observations, unsuitable as estimates of the full wait. The denominator is completed POSIX calls, not transport frames. Neither scheduler counts nor eventfd writes uniquely identify an RPC.

For example, during 16-thread open, the poller TID took 2,498 of 4,180 mount samples, but only 840 contained the poller frame. In that window the process tick count also implies about 13.18 CPU seconds, compared with 4.18 sampled seconds. CPU shares use the observed samples in each window, with no extrapolation from the missing stacks. The large discrepancy limits attribution. The most prominent directly identified empty loop was on fcstor008 during single-thread stat (113/2,824, 4.00%). Adding even the first poll attributed at line 947 in that cell gives 116/2,824, 4.11%. Some of that work may be necessary. The largest poller write-stack share was 756/5,444 (13.89%) on fcstor007 for that load. There is no count of unnecessary writes within it.

### Why K279 stops here

The receive thread publishes completions that can represent data, credits or errors. A consumer can find the ring ready, block after arming, or signal itself when a completion arrives as it arms. Removing a write safely requires preserving all three routes and the error path. The client must retain its deadline and liveness checks through credit-only and partial replies. The existing samples identify costly threads. They do not isolate a removable 5% of CPU or call time. Shortening the spin interval could replace CPU time with more kernel wake-ups.

A separate checkout to classify the saved profiles by TID and leaf was refused with HTTP 409 on each of the four hosts. Only those hosts have their respective local recordings. No host was contacted after refusal. If revisited, first partition the original switch records by poller TID and FUSE worker, then inspect the libc and provider frames missing their callers. An alternative would be a separately authorized instrumented comparison that distinguishes useful wakes, coalescing and self-signals. No experiment with the sender, changed wake-up order, timeout, retry count or added sleep was made. The client wait lives in `src/client/node_cache.c`, outside the edit list. No specific repair was established to put in a patch.

## K321 · workload did not establish the required connections

K321 NOTRUN. On fcstor004, `./efs-bench 172.16.223.61:24381 --time 9 --workers N`, once each with N = 1, 8 and 32 on stock RDMA, reported segmented setup failures and exited unsuccessfully. The final `BENCH_OK` labels accompanied zero bytes, zero successful chunks and 39,860,231 / 18,891,282 / 17,593,410 failed chunks respectively. No requested cohort was established. The counter share at 32 connections is unknown. No second workload was substituted. A search of docs/status/k found K419 (closed, declaration hypothesis) and K094 (forwarded proof deadline). Neither establishes the cause here. No new row opened.

The ordinary mounted workloads produced 27, 30 and 29 samples on the global charge lines on fcstor007, fcstor008 and fcstor009, and 6 on fcstor004. Those windows used different connection counts. They cannot decide the 32-connection question.

## K300 · seven concurrent mounts on fcstor004

Three consecutive full POSIX passes on one set of seven RDMA mounts, eight jobs per suite. Each mount had a different working directory. The initial metadata leaders were node 1 and node 3. The groups remained split in the seed's status at the start of each pass. No placement was forced. Each result file reached its completion marker with 223 passes, one unrelated skip and zero failures. The two target tests each produced 21 explicit PASS results. Query samples returned 0 or 75 in all three passes.

| Pass | Whole suite range, seconds | Queries | dir_many_files >75 s | names_crazy_dirs >30 s | Affected mounts |
| --- | ---: | ---: | ---: | ---: | --- |
| 1 | 27.6–29.1 | 161 | 0/7 | 0/7 | None |
| 2 | 57.0–57.4 | 322 | 0/7 | 0/7 | None |
| 3 | 55.6–56.7 | 315 | 0/7 | 0/7 | None |

Mounts m0, m3 and m6 used fcstor007 as seed, m1 and m4 used fcstor008, and m2 and m5 used fcstor009. All seven reported successful revocation and exited 0. All three efsd processes exited 0. The result is **not reproduced** on this topology. It does not rule out a stall under other leader placement or load.

## Proposed row notes for the tech lead

- **K646** — The release tag already has a direct GET slot. One stock RDMA window per operation and thread count showed at most 0.083% of samples at the four named sites in any process. No 1.0.5 change. Preserve the caveat about incomplete libc stacks.
- **K279** — Substantial receive-thread and client-wait CPU was observed. The largest attributed empty-branch share was 4.00%. Counts of avoidable wakes and reliable blocked-worker fractions remain open. No change to polling, reply handling or the sender.
- **K321** — The stock network benchmark failed its RDMA setup at 1, 8 and 32 workers. There is no 32-connection measurement. Keep the counter question open.
- **K300** — No timeout in 21 executions each of the two directory tests on seven fcstor004 RDMA mounts, with three separate servers and split leaders. No repair proposed.
- **K424** — Deferred at handoff because `v1.0.3-alpha` was absent. The three reader layouts were not measured.

## How to repeat the stock measurements

Use fresh `astra105-` names and the same four hosts under new exclusive tracker grants. Run everything in screen as the normal user through the prescribed ORCD wrapper. Use the same tag tree already present via `send-src.sh`. Check the tracker addresses, active device, private libfuse, `ss -ltn`, writable mounted slot 09 and mount root before launching. Do not reuse these stores. In a new private source directory run

```sh
git -C "$HOME/orcd/scratch/efs/efs-src.git" archive src/4cdd730c418f-tree Makefile include src tests scripts deps | tar -x
export EFS_GIT_ID=4cdd730c418f EFS_GIT_DESCRIBE=v1.0.2-alpha EFS_GIT_BRANCH=v1.0.2-alpha
export EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3"
make -j8 efsd efs-mgmt efs-fuse efs-bench
```

On each member, set `EP` to its own address and port from the physical run above and `RUN` to the new name. Use the first two efsd commands on the seed alone and the last on each joiner after the seed reports up.

```sh
export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_2
SEED=172.16.223.61:24381
export EFS_STORE_ROOT="/data1/09/$RUN"
mkdir "$EFS_STORE_ROOT"
./efsd --init-cluster "$EP" "$EFS_STORE_ROOT"
./efsd "$EP" "$EFS_STORE_ROOT" --quota 16G --writers 2 --discovery-port 0
./efsd --join "$SEED" --listen "$EP" "$EFS_STORE_ROOT" --quota 16G --writers 2 --discovery-port 0
```

Wait 60 seconds after all three report formation. Verify `./efs-mgmt raft-status "$SEED"` and `./efs-mgmt status "$SEED"`. Use the same RDMA variables on the client, a fresh log directory `R` under `/tmp/efs/logs/4cdd730c418f` and `TMPDIR="$R"`. Set `M=/tmp/efs/mounts/$RUN`. Start only m0 for the call windows. Start m1–m6 after profiling, using the seeds listed in K300. Keep each foreground mount's PID.

```sh
./efs-fuse "$ENDPOINT" "$M/m$i" -f -ofsname=none,subtype=efs-fuse
perf record -k 1 -e cpu-clock -c 1000000 -g -p "$PID" -o "$R/cpu.data"
perf record -k 1 -e context-switches -c 1 --switch-events -g -p "$FUSE_PID" -o "$R/cs.data"
```

Run each recorder as a separate child, one CPU recorder per daemon or mount m0 and one switch recorder for m0 only. End each recorder by SIGINT to its own PID. The recorder exit 130 accompanied a flushed file in each case. Profile the operations in the order stat, open, read, rename, each at 1 then 16. For K321 use the commands recorded above, with `ss -ntpH` filtered by the new benchmark PID and endpoints at three seconds. Exclude a window unless its worker connections and successful chunks are evident. Stop the client recorders before K321 and the server recorders after it.

For K300 start one command per mount concurrently for each pass j = 1, 2, 3. Query `python3 "$M/m$i/.efs/stats" --json` in a round-robin sweep with one second between sweeps until the seven suites finish. Check the per-test results and the completion marker, then run the next pass.

```sh
python3 tests/posix/posix_suite.py "$M/m$i" --suite all --jobs 8 --timeout-s 30 --tag "$RUN-$j-m$i" --results "$R/t$j-$i.tsv"
```

After the third pass use `./efs-fuse --stop "$M/m$i" && fusermount3 -u "$M/m$i"` on the seven owned mounts. Check all seven exits and revocations before SIGTERM to each owned daemon PID. Wait for all of them and release each host by name. Leave each run directory in place.

### Exact call loop

The inline command below ran after creating the 16 fixtures on m0. It records real-time boundaries to a fresh coordination directory `C` visible under the private build directory. File `offset` on each host contains a pair of local monotonic and real times recorded just before profiling. The surviving measurements and run paths are listed in [STATUS.md](STATUS.md).

```sh
python3 -c 'from pathlib import Path
import sys,os
for i in range(16):
    with (Path(sys.argv[1])/("timed%d"%i)).open("xb") as f:
        assert f.write(bytes([i+1])*8388608)==8388608
        f.flush(); os.fsync(f.fileno())' "$M/m0"
```

Start the recorders after fixture creation. Run the following as the client workload, with `FUSE_PID` set to the foreground m0 process.

```sh
python3 - "$R" "$C" "$M/m0" "$FUSE_PID" <<'PY'
import os,time,sys,threading,mmap,json,subprocess,concurrent.futures as cf
from pathlib import Path
R,C,M=map(Path,sys.argv[1:4])
pid=int(sys.argv[4])
now=time.monotonic
def cpu():
    p=Path('/proc/%d/stat'%pid).read_text().split()
    return (int(p[13])+int(p[14]))/os.sysconf('SC_CLK_TCK')
def mark(key,a,b):
    with (C/'spans').open('a') as f: print(key,a,b,file=f)
def worker(i):
    p=str(M/('timed%d'%i)); q=p+'b'
    read=op=='read'
    if read:
        fd=os.open(p,os.O_RDONLY|os.O_DIRECT)
        buf=mmap.mmap(-1,65536)
    count=total=0
    bar.wait(timeout=30)
    started=time.thread_time_ns()
    while now()<end[0]:
        t=time.monotonic_ns()
        if op=='stat':
            sz=os.stat(p).st_size
        elif op=='open':
            f=os.open(p,os.O_RDONLY)
        elif op=='rename':
            os.rename(p,q)
        else:
            n=os.preadv(fd,[buf],(count%128)*65536)
        total+=time.monotonic_ns()-t
        if op=='stat': assert sz==8388608
        elif op=='open': os.close(f)
        elif op=='rename': p,q=q,p
        elif read: assert n==65536 and buf[0]==i+1 and buf[-1]==i+1
        count+=1
    work=time.thread_time_ns()-started
    if read: os.close(fd);buf.close()
    return count,total,work
def start():
    startwall.append(time.time())
    wall.append(now())
    timecpu.append(cpu())
    end.append(wall[0]+7)
for op in ['stat','open','read','rename']:
    for th in [1,16]:
        key=op+str(th)
        startwall=[]; wall=[]; timecpu=[]; end=[]
        bar=threading.Barrier(th,action=start)
        try:
            with cf.ThreadPoolExecutor(max_workers=th) as pool:
                result=list(pool.map(worker,range(th)))
            sec=now()-wall[0]; finish=time.time()
            used=cpu()-timecpu[0]
            n,d,u=map(sum,zip(*result))
            assert min(x[0] for x in result)>0
            print('CALL',key,n,round(sec,6),round(d/n/1000,3),round(n/sec,3),round(u/n/1000,3),round(used*1e6/n,3),round(d*1e-9,5),flush=True)
            mark(key,startwall[0],finish)
            if op=='rename':
                for i,(num,_,_) in enumerate(result):
                    p=str(M/('timed%d'%i))
                    if num%2: os.rename(p+'b',p)
                    assert os.stat(p).st_size==8388608
        except Exception as e:
            print('CALLERROR',key,repr(e),flush=True)
PY
```

Decode the CPU and switch recordings with the measured binaries available. Keep each sample with its callers and use the same per-window boundaries as above.

```sh
perf script --no-inline -i "$R/cpu.data" -F tid,time,event,ip,sym,symoff,dso
perf script --no-inline --show-switch-events --ns -i "$R/cs.data" -F tid,time,event,ip,sym
```
