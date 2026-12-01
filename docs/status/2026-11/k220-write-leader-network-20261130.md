# K220: a non-root `write()` with the metadata leader stopped or killed, and its cost on a real network (Nov 30)

Facts for [K220](../k/K220.md), after the [loopback measurement](write-getattr-nonroot-20261130.md): since
`f1f866d84` every `write()` of a non-root caller first reads the file's attributes from the metadata member. Both
measurements on devel `ecd9cec9f` (the network one against `19229fbd3`, before the read). No product change.

**Verdict: FAIL** for K220's invariant that a `write()` "does not wait on the metadata leader". With the leader of the
file's group stopped, one non-root `write()` waited 6.05 to 6.06 s in 10 of 10 runs while a uid 0 writer that stayed
inside the client's data cache never waited more than 4 ms. **No `write()` returned an errno or a short count** in any
of 40 runs: the `EAGAIN` after 30 s that the earlier page gave by reading did not happen when a new leader could be
elected. On a 25 GbE network a non-root process's 4 KiB `write()` calls a second fall to **0.07 to 0.12** of
`19229fbd3`, and the rate including `fsync()` and `close()` to **0.14 to 0.50**; uid 0's 4 KiB figures stay within
0.93 to 1.10, and for 1 MiB writes no difference between the heads is established. **The network is not what makes
this larger than the loopback page's 0.13 and 0.14:** the same series with everything on one host gives 0.087 and
0.12.

## 1. The leader stopped (`SIGSTOP`) or killed (`SIGKILL`)

### In POSIX terms

A process writes 4 KiB at a time to an open file; one member of three, the metadata leader of that file's group, stops
or dies. Every `write()` returns 4096; `fsync()` and `close()` return 0; read back through a new mount, the file holds
exactly the acknowledged blocks (40 of 40 runs).

* **Non-root, leader stopped:** the `write()` under way at that moment waits **6.05 to 6.06 s**, although another member
  led the group after 0.5 to 1.0 s. The mount had sent that call's attribute read to the stopped member; it gives up on
  a silent connection after 6 s (`node-waiter-cut: node=2`) and then asks the new leader (`slow-ok type=47`, in 10 of
  10 runs).
* **Non-root, leader killed:** one `write()` waits **0.58 to 1.16 s**; the new leader appeared after 0.58 to 1.00 s.
* **uid 0, writer inside the cache** (the paced control): no `write()` over 4 ms, stopped or killed (10 of 10 runs; the
  longest anywhere in each run, 2.5 to 3.6 ms).
* **uid 0, writing as fast as it can:** one `write()` waits too: 6.07 to 7.02 s (stop), 0.52 to 0.96 s (kill). It was
  waiting for room in the client's data cache (`dcache-pressure` lines before and after the signal), which drains only
  when members take the data; the stopped or dead member is also a data member. This writer cannot show what the
  attribute read adds, so the paced control was run.

### Results

Times in seconds after the signal. "New leader" is the first time a running member reported itself leader of the group
(`efs-mgmt raft-status`, asked every 50 ms). 5 runs per row.

| Writer | Signal | Uid | Longest `write()` | New leader after | Calls of 0.1 s or more per run | Calls/s before the signal | Calls, 5 runs | Not 4096 | `fsync()` |
|---|---|---|---|---|---|---|---|---|---|
| paced | stop | non-root | 6.06 | 0.53 to 1.00 | 1 | 887 to 890 | 189,153 | 0 | 0 in 0.14 to 0.22 s |
| paced | stop | 0 | 0.003 | 0.58 to 0.90 | 0 | 933 to 936 | 238,301 | 0 | 0 in 0.13 to 0.18 s |
| paced | kill | non-root | 0.67 to 1.16 | 0.63 to 0.79 | 1 | 886 to 895 | 209,253 | 0 | 0 in 0.12 to 0.15 s |
| paced | kill | 0 | 0.003 to 0.004 | 0.53 to 0.95 | 0 | 934 to 936 | 238,472 | 0 | 0 in 0.11 to 0.12 s |
| unpaced | stop | non-root | 6.05 to 6.06 | 0.64 to 0.95 | 1 | 5,660 to 5,916 | 1,297,094 | 0 | 0 in 0.01 to 0.17 s |
| unpaced | stop | 0 | 6.07 to 7.02 | 0.58 to 0.74 | 2 to 3 | 52,191 to 54,746 | 9,446,120 | 0 | 0 in 0.50 to 1.57 s |
| unpaced | kill | non-root | 0.58 to 0.96 | 0.58 to 1.00 | 1 | 5,628 to 5,979 | 1,456,825 | 0 | 0 in 0.08 to 0.14 s |
| unpaced | kill | 0 | 0.52 to 0.96 | 0.53 to 0.89 | 1 to 3 | 50,738 to 56,684 | 10,590,841 | 0 | 0 in 0.96 to 1.85 s |

* After that one call, the non-root writer went on with one member stopped or dead and no further call of 0.1 s or more.
* uid 0 unpaced with the member stopped: each of the 5 runs had one more call of 0.4 to 1.9 s about 45 s after the
  signal, right after the member was resumed; one run also had a 1.4 s call at 7.0 s. Its rate while one member was
  down was about four fifths of the rate before (read from the per-second counts, not tabulated).
* `fsync()` was called after the stopped member had been resumed; in the kill runs the member stayed dead.

### Setup

Host fcstor010 (24 cores, 250 GB, kernel 5.14.0-687.39.1.el9_8, stores on `/tmp`, XFS). Three members on loopback,
TCP (every member and mount log names it), `--writers 2 --quota 32G`; the file's group (0) led by member 2, which is
stopped or killed; group 2 led by member 3; the mount goes through member 1. One new cluster per run. One process
`write()`s 4096 bytes sequentially from a page-aligned buffer; the paced writer pauses 1 ms after each call. The signal
comes 3 s after the first `write()`; the loop runs 45 s more, then (stop) `SIGCONT`, 3 s, `fsync()`, `close()`, read
back. Non-root is uid 246111; uid 0 is the whole run under `unshare -Urm`. Nov 30, 17:37 to 18:00 EST (unpaced),
18:01 to 18:20 (paced).

### Reproduce

```
export EFS_EVIDENCE_PORTS=19400-19499
sh scripts/evidence/k220/run_leader.sh <tree> <out>/leader 5
EFS_K220_PACE_MS=1 sh scripts/evidence/k220/run_leader.sh <tree> <out>/paced 5
python3 scripts/evidence/k220/summarize_leader.py <out>/leader
python3 scripts/evidence/k220/summarize_leader.py <out>/paced
```

About 20 minutes each. `EFS_RUN_RM` removes a good run's stores (default `rm -rf`); a failed run keeps them.

Binaries (SHA-256): `efsd` `f02764d3820a…`, `efs-fuse` `7133f41e43fa…`, `efs-mgmt` `84713dd1ee49…`, 10 compiler
warnings. Scripts: [leader_write.py](../../../scripts/evidence/k220/leader_write.py) `e867b7f0137f…` (the unpaced series
ran it before the pause option was added), [run_leader.sh](../../../scripts/evidence/k220/run_leader.sh) `44600ddb7401…`,
[summarize_leader.py](../../../scripts/evidence/k220/summarize_leader.py) `ea274de58390…`. The paced series also ran the
kill cells (the table has them).

## 2. The cost on a real network

Members on fcstor010, the client on fcstor013, one 25 GbE link between them; `19229fbd3` (no attribute read) against
`ecd9cec9f`. **28 of 28 runs over TCP and 28 of 28 over RDMA completed**; every `write()` returned its full count, and
the size and last block of every file were as written.

### In POSIX terms

As on loopback, an application sees only time. A non-root process sends exactly one attribute read per `write()` and
waits for the answer before `write()` takes a byte; uid 0 and the earlier head send none. With one process a 4 KiB
`write()` went from 17 to 198 us over TCP and from 17 to 232 us over RDMA (from the median rates); with eight, from 44
to 356 us and from 43 to 385 us in each.

* **`write()` calls alone, 4 KiB, non-root:** 0.088 (one process) and 0.12 (eight) of the earlier rate over TCP, 0.074
  and 0.11 over RDMA.
* **Counting `fsync()` and `close()`** (bytes stored; the figure nearer to an ior write phase that syncs): **0.16 and
  0.49 over TCP, 0.14 and 0.50 over RDMA.** The two ratios differ because the earlier client's 4 KiB `write()` mostly
  fills its cache: while those calls ran, the network carried 0.2 to 0.6 bytes per byte written, of the 1.5 or more that 2+1 coding has
  to send.
* **Against one host:** the same series on loopback gives 0.087 and 0.12 for the calls, 0.18 and 0.54 to `close()`
  (see the control below).
* **uid 0:** 0.99 to 1.05 of the earlier rate for 4 KiB calls (0.93 to 1.10 to `close()`).
* **1 MiB:** no difference between the heads is established. Non-root with one process made 0.91 (TCP) and 0.94 (RDMA)
  of the earlier calls a second (0.99 and 1.05 to `close()`), with eight 0.99 and 1.02; uid 0, which sends no attribute
  read, moved between 0.92 and 1.12. Both heads store about 135 to 155 MB/s here whoever writes (to `close()`); what
  bounds that was not measured, so these cells do not show what the read would cost on a faster data path. The rates
  also drifted with time: in the first ten runs of each network series 1 MiB with one process made 173 to 217 calls/s,
  in every later run, on either head's cluster, 119 to 165 (the control drifted the same way). The tops of several 1 MiB
  ranges below come from those early runs.
* **RDMA against TCP:** non-root 4 KiB calls/s were lower over RDMA than over TCP in every run, and the attribute
  read's mean wait longer. The cause was not looked for.

### Rates

Median of 5 runs (lowest to highest); "to `close()`" is bytes over the `write()` phase plus `fsync()` and `close()`; MB
is 10^6 bytes.

| TCP: write, processes | Writer | `19229fbd3` calls/s | `ecd9cec9f` calls/s | after/before | MB/s, before → after | MB/s to `close()`, before → after | after/before to `close()` |
|---|---|---|---|---|---|---|---|
| 4 KiB, 1 | non-root | 57,210 (56,974 to 63,213) | 5,039 (4,892 to 5,348) | 0.088 | 234 → 20.6 | 126 → 19.8 | 0.16 |
| 4 KiB, 1 | uid 0 | 58,227 (57,026 to 62,514) | 61,309 (59,495 to 62,923) | 1.05 | 238 → 251 | 112 → 123 | 1.10 |
| 4 KiB, 8 | non-root | 182,200 (171,055 to 186,115) | 22,482 (22,103 to 24,282) | 0.12 | 746 → 92.1 | 170 → 82.8 | 0.49 |
| 4 KiB, 8 | uid 0 | 185,565 (180,556 to 192,259) | 183,453 (169,469 to 193,708) | 0.99 | 760 → 751 | 161 → 149 | 0.93 |
| 1 MiB, 1 | non-root | 156 (143 to 198) | 142 (126 to 145) | 0.91 | 163 → 149 | 150 → 148 | 0.99 |
| 1 MiB, 1 | uid 0 | 146 (140 to 200) | 164 (153 to 164) | 1.12 | 153 → 172 | 147 → 151 | 1.03 |
| 1 MiB, 8 | non-root | 138 (135 to 165) | 136 (129 to 149) | 0.99 | 145 → 143 | 144 → 141 | 0.98 |
| 1 MiB, 8 | uid 0 | 145 (131 to 146) | 133 (122 to 134) | 0.92 | 152 → 139 | 138 → 138 | 1.00 |

| RDMA: write, processes | Writer | `19229fbd3` calls/s | `ecd9cec9f` calls/s | after/before | MB/s, before → after | MB/s to `close()`, before → after | after/before to `close()` |
|---|---|---|---|---|---|---|---|
| 4 KiB, 1 | non-root | 58,438 (56,485 to 62,561) | 4,306 (3,982 to 4,505) | 0.074 | 239 → 17.6 | 117 → 16.1 | 0.14 |
| 4 KiB, 1 | uid 0 | 57,308 (56,866 to 61,584) | 58,804 (56,249 to 62,382) | 1.03 | 235 → 241 | 115 → 117 | 1.01 |
| 4 KiB, 8 | non-root | 187,546 (165,791 to 193,929) | 20,802 (19,847 to 21,695) | 0.11 | 768 → 85.2 | 157 → 78.7 | 0.50 |
| 4 KiB, 8 | uid 0 | 184,338 (175,044 to 187,544) | 183,824 (163,301 to 185,942) | 1.00 | 755 → 753 | 143 → 142 | 0.99 |
| 1 MiB, 1 | non-root | 156 (135 to 190) | 148 (119 to 160) | 0.94 | 164 → 155 | 147 → 153 | 1.05 |
| 1 MiB, 1 | uid 0 | 153 (139 to 173) | 152 (143 to 158) | 0.99 | 160 → 159 | 145 → 150 | 1.04 |
| 1 MiB, 8 | non-root | 133 (130 to 168) | 135 (126 to 148) | 1.02 | 140 → 142 | 138 → 139 | 1.01 |
| 1 MiB, 8 | uid 0 | 134 (124 to 138) | 134 (129 to 136) | 1.00 | 141 → 141 | 139 → 135 | 0.97 |

### Control: the same series with everything on one host

The lower ratios here than on the loopback page could come from the network, from the newer head or from keeping one
cluster for a whole series. So the series was repeated with the same binaries, schedule and long-lived clusters, TCP
over `127.0.0.1`, client and members on fcstor010 (where they share the CPUs): **28 of 28 runs**, 19:01 to 19:17.

| Non-root, `ecd9cec9f` | TCP, 25 GbE | RDMA, 25 GbE | One host, same series | One host, new cluster per round ([loopback page](write-getattr-nonroot-20261130.md), `524fd35d3`) |
|---|---|---|---|---|
| 4 KiB, 1: calls/s | 5,039 | 4,306 | 5,321 (5,212 to 5,564) | 7,274 |
| 4 KiB, 1: after/before, calls; to `close()` | 0.088; 0.16 | 0.074; 0.14 | 0.087; 0.18 | 0.13; 0.22 |
| 4 KiB, 8: calls/s | 22,482 | 20,802 | 20,675 (20,462 to 23,324) | 24,627 |
| 4 KiB, 8: after/before, calls; to `close()` | 0.12; 0.49 | 0.11; 0.50 | 0.12; 0.54 | 0.14; 0.56 |

Mean wait for the attribute read in us, the two count runs (on the long-lived clusters: the head's first and third run):

| Write, processes | TCP, 25 GbE | RDMA, 25 GbE | One host, same series | Loopback page |
|---|---|---|---|---|
| 4 KiB, 1 | 127, 173 | 156, 196 | 108, 157 | 114, 119 |
| 4 KiB, 8 | 244, 276 | 280, 308 | 253, 249 | 249, 253 |
| 1 MiB, 1 | 1,532, 1,410 | 1,519, 1,585 | 1,657, 1,729 | 1,461, 1,237 |
| 1 MiB, 8 | 1,831, 1,903 | 1,724, 2,004 | 2,090, 1,998 | 1,986, 2,373 |

* On each long-lived cluster the new head's attribute read **slowed after its first run**. Count runs have profiling on
  and are compared here only with each other: from the cluster's first run to its third, 4 KiB calls/s with one process
  went from 7,706 to 5,563 (one host), 6,696 to 5,146 (TCP) and 5,619 to 4,567 (RDMA), and the mean wait rose as in the
  table. The five rate runs that followed on each cluster did not fall much further.
* A **new** cluster on `ecd9cec9f` (one count run, one host) made 7,337 calls/s with a 114 us wait, as short as the
  loopback page's count runs on `524fd35d3` (114 and 119 us).
* So most of the distance from the loopback page goes with a cluster that has served earlier runs, not with the wire or
  the newer head. Why the read is slower on such a cluster was not looked for.
* The attribute read's one-process wait over TCP was 16 to 19 us above the one-host control's (the layouts also differ
  in what shares the CPUs). A slower or longer network than this one was not run.

### Setup

| Item | Value |
|---|---|
| Binaries (SHA-256), same on both hosts | `19229fbd3`: `efsd` `e0347b2dbe7c…`, `efs-fuse` `036a2c877ef8…`, `efs-mgmt` `4a02796f4df7…`; `ecd9cec9f`: `f02764d3820a…`, `7133f41e43fa…`, `84713dd1ee49…`; 9 and 10 compiler warnings |
| Hosts | fcstor010 (members) and fcstor013 (client), each 24 cores, 250 GB, kernel 5.14.0-687.39.1.el9_8, private copy of the shared libfuse |
| Network | `ens10f0np0`, 25 GbE; RDMA is RoCE on the same port (`mlx5_0`); the hosts' 200 Gb InfiniBand port was not used; `ping` mean round trip 0.023 to 0.030 ms before and after each series |
| Transport check | every member log and every mount log names the transport asked for; the client's counters show the traffic on the network device with TCP and on the RDMA port with RDMA, nothing on the other |
| Cluster | 3 members on fcstor010, `--writers 2 --quota 32G`, stores on `/tmp` (XFS), group 0 led by member 1, group 2 by member 2, checked before and after every run, mount through member 1. **One cluster per head and transport, kept for the whole series** (both clusters up at once), unlike the loopback page, which made one cluster per head, writer and round |
| Writers | non-root: uid 246111. uid 0: the **client only** under `unshare -Urm`; the members run as the normal user |
| Workload | as on the loopback page (4 KiB x 25,000 or x 5,000, 1 MiB x 1,024 or x 192, 1 and 8 processes, a new file per process, no unaligned cell) |
| Series | count x 2 then rate x 5, head order alternating; Nov 30 EST, TCP 18:22 to 18:38, RDMA 18:39 to 18:55 |
| Discarded | a first TCP series stopped at its second run because the harness reused a directory name on the long-lived cluster; fixed, restarted from the beginning, its results deleted |
| Scripts (SHA-256) | [write_rate.py](../../../scripts/evidence/write-getattr/write_rate.py) `73729ac0b38c…`, [run_write.sh](../../../scripts/evidence/write-getattr/run_write.sh) `8da73b8a1ee6…`, [net_members.py](../../../scripts/evidence/k220/net_members.py) `fa9d2d7019c0…`, [summarize.py](../../../scripts/evidence/write-getattr/summarize.py) (gained the to-`close()` ratio after the runs) |

### Reproduce

On the members' host, once per head, each with its own port range and work directory:

```
EFS_TRANSPORT=<tcp|rdma> EFS_RDMA_DEV=mlx5_0 EFS_EVIDENCE_PORTS=<lo-hi> \
  python3 scripts/evidence/k220/net_members.py <built tree> <address> <work dir> 5400
```

On the client host (`<ep>` is `endpoint` in each work directory's `ready.json`); then create `<work dir>/stop`:

```
export EFS_EVIDENCE_PORTS=19700-19799 EFS_TRANSPORT=<tcp|rdma> EFS_RDMA_DEV=mlx5_0 EFS_WR_NETDEV=ens10f0np0
export EFS_WR_BEFORE_AT=<ep> EFS_WR_AFTER_AT=<ep> EFS_WR_CELLS=4k:1,4k:8,1m:1,1m:8
sh scripts/evidence/write-getattr/run_write.sh <tree 19229fbd3> <tree ecd9cec9f> <out>/count count 2
sh scripts/evidence/write-getattr/run_write.sh <tree 19229fbd3> <tree ecd9cec9f> <out>/rate rate 5
python3 scripts/evidence/write-getattr/summarize.py <out>
```

About 16 minutes per transport. The control is the same with `<address>` `127.0.0.1`, everything on one host, member port
ranges 19400-19429 and 19430-19459, client `EFS_EVIDENCE_PORTS=19460-19499`, `EFS_TRANSPORT=tcp`, `EFS_RDMA_DEV` and
`EFS_WR_NETDEV` unset. Without `EFS_WR_BEFORE_AT`/`EFS_WR_AFTER_AT` the scripts still make their own cluster per round,
as the loopback page uses them (checked on `19229fbd3` and `ecd9cec9f`: one count round, 4 of 4 runs).

## 3. Rows that cover this

* [K220](../k/K220.md): the per-write attribute read. These results answer its two open measurements.
* [K106](../k/K106.md) class: a request already sent to a stopped member waits for the mount to cut the connection
  (6 s here). K220 puts every non-root `write()` on that path; without the read, `write()` did not wait
  ([halted-member page](k106-k202-k205-halted-member-calls-20261130.md), `19229fbd3` and `4e655404b`: `write()`
  0.001 s with the file's leader stopped) and the paced uid 0 writer here does not.
* [K205](../k/K205.md) asks that with one member stopped `write()` return the full count and no `EIO`, `EAGAIN` or
  short count: it did in every run here. K205's own cases (`O_APPEND`, a held size report) were not run.
* [K171](../k/K171.md): not met; no `close()` failed.

For what the network series and its control showed besides the rate (searched the K rows, decisions, known errors and the
[POSIX limits page](../../using/alpha-1.0-posix.md)):

* The attribute read slower on a cluster that has served earlier runs: **no row found**. Nearest:
  [K27](../k/K027.md) (closed) keeps an observation that ior easy write was lower on an aged, growing cluster than on a
  fresh one; that is not this read.
* A longer wait for the attribute read over RDMA than over TCP: **no row found**.
* 1 MiB `write()` calls slower after about ten runs, on both heads: **no row found** for it. The nearest record is the
  unexplained fall of rewrite throughput in [section 4 of the K133 investigation](k133-store-growth-20261113.md#4-the-throughput-fall)
  and its follow-ups ([quiet-host attribution](throughput-decay-attribution-limit-20261113.md), cause inconclusive),
  another workload; whether it is the same thing is not established.

## Not measured

No leader electable (two of three members stopped), where by reading the read waits its 30 s deadline and `write()`
returns `EAGAIN`; the leader also being the mount's first member; six or more members, so that the metadata leader holds
none of a file's data; `O_APPEND`, `O_SYNC`, `O_DIRECT`; RDMA for section 1; a network partition instead of a signal;
members on separate hosts; several client hosts; ior itself; writes beyond 1.5 GiB.

Measured head `ecd9cec9f`. Devel has since taken waves 184 and 185 (K171, K204): the client's write, write-back and
publication code changed; the two files that make the read (`namespace.c`, `inode_rpc.c`) did not. Not re-run.

## Evidence

`~/efs-artifacts/k220-20261130/` on the Mac, hashes in `SHA256SUMS` there. `fcstor010/`: section 1's two series (every
run's `result.json`, member and mount logs, and `calls.bin`, every call's start, duration and return), the network
series' member logs, the build logs and the loopback control. `fcstor013/`: the network series' client results and logs.
Stores were deleted.
