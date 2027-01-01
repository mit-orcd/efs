# Where PUT ticket submission spends its time

**Repeated session-owner ReadIndex calls account for 6.050 of 8.001 ms on TCP over IB and 4.877 of 7.061 ms on native RDMA.** That is 75.6% and 69.1% of the time a ticket spends inside `server_raft_host_submit`. The delay occurs before proposing the admission entry. The leader's own apply callback averaged 0.145 and 0.144 ms. The six-run measurement and remount checks passed. Neither transport reached 2 GB/s.

**Every figure uses the same three exclusive members** fcstor007, fcstor008 and fcstor005, with both group leaders on fcstor007. The separate client on **shared fcstor003** also had reservations for K380 six-member TCP private reclaim journal loss/replay and consolidation round 2 builds, focused checks and private clusters, up to eight build jobs. The tracker recorded reservations. The actual overlap is unknown. Paired values list TCP first.

## How the cost accumulates

The batch belongs to one mount session. In `src/server/raft_host.c` at the tested revision, `server_raft_host_submit` routes it to `host_put_ticket_batch_submit` (lines 19839–19842 and 19120–19170). That loop removes duplicate lane shards, then calls `host_session_establish_admit` **serially for every distinct shard**. Each call checks the same session owner's state, epoch and the corresponding touched bit. The uncovered owner lookup takes `host_read_index` and reads the session row again (lines 18548–18639). Both groups were led locally. There were zero forwarded owner lookups.

| Count or mean, shared fcstor003 | TCP over IB | RDMA |
|---|---:|---:|
| Admission calls | 11,368 | 11,405 |
| Tickets | 196,608 | 196,608 |
| Distinct-shard checks and ReadIndex calls | 148,136 | 147,889 |
| Checks per call | 13.031 | 12.967 |
| µs per ReadIndex call | 384.06 | 307.47 |
| Mean ReadIndex sum per RPC, ms | 5.005 | 3.987 |
| Mean total submit per RPC, ms | 6.880 | 6.078 |
| Checks in the RPC seen by an average ticket | 15.650 | 15.757 |
| µs per check using ticket weights | 386.57 | 309.52 |
| Mean ReadIndex sum per ticket, ms | 6.050 | 4.877 |

The earlier 8 ms figure weights each RPC by its ticket count. A 32-ticket batch contributes the full wait to each of its 32 tickets. Larger batches usually span more shards, which explains the higher ticket-weighted mean. One ReadIndex call per shard does not imply one independent network round per shard. Concurrent requests can share a proof round.

## Inside submit

Exclusive elapsed intervals in ms per ticket, pooled across three repetitions on shared fcstor003. Each column adds to the total before rounding. The durations are taken on the leader. The last interval includes reply construction and cleanup inside the call.

| Interval | TCP over IB | RDMA |
|---|---:|---:|
| Entry, decode and routing | 0.006 | 0.005 |
| **Session-owner ReadIndex calls** | **6.050** | **4.877** |
| Other session work, including local lookups | 0.023 | 0.020 |
| Proposal setup through local log append | 0.074 | 0.086 |
| Append to first successful replication enqueue | 0.286 | 0.333 |
| Enqueue to first covering follower reply processed | 1.117 | 1.226 |
| Covering reply to commit | 0.024 | 0.027 |
| Commit to start of this entry's apply | 0.129 | 0.169 |
| Leader apply callback | 0.145 | 0.144 |
| Apply return to proposing thread's verdict | 0.099 | 0.125 |
| Final per-ticket checks and return | 0.050 | 0.048 |
| **Total submit** | **8.001** | **7.061** |

ReadIndex was 1.173 ms shorter with RDMA. All other submit work combined took 0.232 ms longer, leaving a net reduction of 0.940 ms. The enqueue-to-reply interval includes host queues, peer processing, replication traffic, follower persistence and leader scheduling. The first enqueue and the first covering reply may involve different peers. This interval alone cannot measure link latency.

**Within ReadIndex**, sleeping until the requested round was first observed took 2.700 and 2.239 ms. From that observation until an eligible proof was observed took 3.164 and 2.451 ms. After observing proof, the waits for the applied index took 0.007 and 0.013 ms. Time from observing eligibility through wake-up took 0.127 and 0.125 ms. Initiation, locking and other bookkeeping account for the remaining 0.052 and 0.049 ms. These are observations by the waiter and the wake scanner under the existing wait lock. A transition between scans is charged to the earlier state until observed. Publication and scheduling delays are included.

**Persistence overlaps replication.** The leader log's covering `fdatasync` averaged 0.431 and 0.434 ms, with 0.295 and 0.281 ms overlapping the enqueue-to-reply interval. It had finished by the first covering reply in 91.3% and 91.9% of calls. All leader applies started after both commit and local sync completion. The leader's metadata dispatch took 0.107 and 0.106 ms inside apply, with about 0.036 and 0.037 ms in KV apply end. This is the cost of the admission's own callback. Work on other entries can still delay proof, replication or apply.

## Holding batch size fixed

For full 32-ticket requests on shared fcstor003, time rose with distinct shards even though payload size was fixed. The following are **per-call** means. This is an observed relationship under load.

| Distinct shards | TCP calls | TCP ReadIndex ms | TCP submit ms | RDMA calls | RDMA ReadIndex ms | RDMA submit ms |
|---|---:|---:|---:|---:|---:|---:|
| 18 or fewer | 102 | 7.439 | 9.428 | 95 | 5.481 | 7.616 |
| 19–20 | 309 | 7.808 | 9.947 | 387 | 6.350 | 8.717 |
| 21–22 | 453 | 8.616 | 10.710 | 448 | 7.051 | 9.362 |
| 23 or more | 185 | 10.213 | 12.340 | 207 | 7.800 | 10.321 |

Across all full batches the mean submit times were 10.648 and 9.171 ms. Four continuously busy senders each admitting 32 × 128 KiB must finish a batch every 8.389 ms per sender to sustain 2 decimal GB/s. TCP ReadIndex alone averaged 8.545 ms for those calls. RDMA ReadIndex averaged 6.817 ms. This calculation assumes continuous occupancy and unchanged service times.

**The first experiment worth testing** is whether a single fresh owner proof and one coherent session row can cover every distinct shard in a batch. Such a change would have to preserve every touched-bit check, epoch and fencing rules, leadership and read validity, per-ticket admission, and durable apply. The probes did not change proof sharing or bypass any check. The effect on throughput is untested.

## IOR easy write

8 GiB per repetition with 128 KiB logical chunks. TCP ran first. The shared mount was fcstor003 with the two reservations described above. Columns through IOR median are MiB/s. Primary throughput includes MPI launch and exit. IOR's internal phase clock is separate.

| Transport | Run 1 | Run 2 | Run 3 | Median | IOR median | GB/s |
|---|---:|---:|---:|---:|---:|---:|
| TCP over IB | 1133.214 | 1095.355 | 1073.474 | 1095.355 | 1134.97 | 1.149 |
| Native RDMA | 1226.987 | 1191.221 | 1217.594 | 1217.594 | 1269.68 | 1.277 |

In the [previous outer profile](../ior-rpc-split/results.md), r15 delivered 1117.647 and 1236.070 MiB/s and measured submit at 8.079 and 7.259 ms per ticket. That shared client listed K380 alone. The new medians are 2.0% and 1.5% lower. Three sequential trials, instrumentation overhead and different shared reservations limit the comparison. The runs cannot isolate observer overhead.

The full admission RPC averaged 8.174 and 7.146 ms per ticket. The local client contributed 0.021 and 0.026 ms and the round-trip residual outside server processing contributed 0.151 and 0.059 ms. Queueing before dispatch and worker resumption fall outside the RPC. Four TCP residuals above 100 ms occurred in repetition 2. The client retransmission counter advanced in one of them. This does not establish the cause of the episode.

## Checks and data

- **PASS** for 48 GiB written and 48 GiB verified after separate remounts. All 16 files per trial had the expected sizes, IOR `-R` completed, samples matched and every write issued 65,536 PUTs. Both leaders and terms were stable throughout each leg. All members reported full protection, zero degraded chunks and segments, and 12 GiB used per 64 GiB store. No post-setup TCP data were reported on RDMA mounts.
- **PASS** for 22,773 direct admissions and 393,216 tickets. Session UUID, epoch, first sequence, count and group match the outer client/server traces. Group, term and index match every leader proposal to a WAL record and an apply on all three members. The exclusive intervals sum exactly to the handler's submit timer. No duplicate, missing, failed or retried calls were admitted to the analysis. No unrelated calls were excluded.
- **PASS** for the focused Linux build checks on ticket waits, TCP frame handling and pool budgets. Local synthetic instrumentation and read-proof tests ran with ASan/UBSan and TSan using platform shims. The Linux-only K408 clock case was skipped locally. The two evidence replay paths reproduced every CSV byte for byte.
- **NOTRUN** for the full EFS regression suite, any functional optimization, its safety qualification and an uninstrumented control. The performance target remains open.

[Per-trial IOR and RPC data](trials.csv) · [Internal timing and percentiles](submit.csv) · [Grouping by ticket and shard counts](buckets.csv) · [Raft groups](by_group.csv) · [Member totals](members.csv) · [Transport outliers](tails.csv) · [Build identities](builds.csv)

In `submit.csv`, `rep=all` pools the three writes. `weights=ticket` reproduces the time experienced by tickets. `weights=call` counts each RPC once. Counts, `reads_per_rpc` and `avg_read_us` are raw ratios in both views. `weighted_checks_per_rpc` and `weighted_read_us` use the selected weights. `PATH` and `THREAD` in `inside.py` are two alternative partitions. The second follows the submitting thread, with 1,824 TCP and 2,092 RDMA nested holds taking a combined release path. The KV breakdown is nested within the apply callback. Each follower duration uses that member's own monotonic clock. Sums over waiting tickets do not equal device utilization or total wall time.

## Reproduction and retained paths

This extends [T1 ticket waiting](../../a11-t1-ticket-brief.md) on `astra/ior-write-path-20261231`. The tested source was `7193bdc1b44bf7eb333511427bebf13cb9fc5285`. It includes `astra/meta-105` measurement report and standalone script `8b3465d29c`. That script was not applied. The later `astra/meta-105` change `e4c5a7cb81` alters when the metadata store builds Bloom filters and was left out of this instrumentation-only work. The production source, headers, dependencies and Makefile matched r15. The observer scripts add clocks, counters, in-memory fields and records to a private archive only. They do not change scheduling decisions, storage or wire formats, deadlines, consensus or metadata behavior.

The lab used a checksum-verified archive at `d64164fe8b78` with the exact Git delta to the tested revision. The instrumented hashes were checked against a local reconstruction before running. To recreate the build from the repository, set `D` to a fresh private directory on the lab scratch volume and use the following commands.

~~~sh
set -eu
E="$PWD/review-20261217/out/astra2-full-efs-three-20261231"
REV=7193bdc1b44bf7eb333511427bebf13cb9fc5285
git archive "$REV" Makefile src include deps scripts tests | tar -xf - -C "$D"
python3 -B "$E/ior-submit/compose_run.py" "$D"
cd "$D"
export EFS_GIT_BRANCH=astra/ior-write-path-20261231
export EFS_GIT_ID=7193bdc1b44b EFS_GIT_DESCRIBE=7193bdc1b44b
export EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3" TMPDIR="$D"
for t in test_k171_ticket_wait test_put_tcp_frame test_put_pool_budget; do
    timeout 180 python3 -B "tests/$t.py"
done
python3 -B instrument.py
python3 -B probe.py
sha256sum -c "$E/ior-submit/observed.sha256"
make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 efsd efs-fuse efs-mgmt efs-bench
./efs-bench --meta-fill check
cc -O2 -std=gnu11 -Isrc/client scripts/soak/put_phase_read.c -o read-phase
sha256sum efsd efs-fuse efs-mgmt efs-bench read-phase scripts/evidence/ior/ior_scaling.py >binary.sha256
~~~

On the lab hosts the phase reader was reused after a hash check. The same [configuration](../ior-rpc-split/config.py), [member launcher](../ior-rpc-split/server.py) and [client driver](../ior-rpc-split/driver.py) as r15 reproduce the workload. Use tracker reservations, a normal login account and screens. Confirm active mlx5_2 port 1 on all hosts, the correct empty mount, local writable volume slots and unused ports first. Use a new run and two freshly formatted clusters, one for each transport. The following are the measured paths. Use fresh names for a repeat.

| Member | Port | IPoIB on ibs1f0 | RDMA setup on ens10f0np0 | Local NVMe slot |
|---|---:|---|---|---|
| fcstor007, seed and both leaders | 26351 | 172.16.223.61 | 10.1.223.61 | /data1/04 on nvme7n1 |
| fcstor008 | 26352 | 172.16.223.62 | 10.1.223.62 | /data1/05 on nvme6n1 |
| fcstor005 | 26353 | 172.16.223.59 | 10.1.223.59 | /data1/06 on nvme2n1 |

Use `~/orcd/scratch/efs/` as parent for the build and run. The measured run is `astra2-f3-t1-inside-20261231`, with `-build` appended for the build directory. The existing series label was retained across UTC midnight. Raw observations remain under `RUN/HOST/LEG/`. Backing stores remain only under `SLOT/astra2-f3-20261231/RUN/LEG`. The mount on shared fcstor003 was `/tmp/efs/mounts/astra2-f3`.

In the run directory, put the three launcher files above, one empty directory per host and an empty `HOST.steps` per host. Set `settings.py` as follows.

~~~python
legs = ['128-tcp-ib', '128-rdma-pool']
settings = {}
reps = 3
mixed = 0
name = 'FRESH_RUN_DIRECTORY_NAME'
build = 'FRESH_BUILD_DIRECTORY_NAME'
~~~

From each host's directory run `python3 -Bu ../server.py` on the three members, then `python3 -Bu ../driver.py` on fcstor003, redirecting output to `run.out` and `run.err` and saving the exit status in `run.exit`. Require ready members before starting the client. The launchers set `EFS_STORE_ROOT` for each member and verify transport, binary hashes and stable terms. Protocol 35, normal full members, 2+1 protection, 64 KiB fragments, 128 KiB chunks, eight member writers, direct store I/O and one buffered FUSE mount were used. The driver checks the 24-CPU client allocation. The buffer budget is 256 MiB with 64 MiB drain reserve and 32 MiB slab.

IOR 4.0.0 and Open MPI 5.0.10rc2.2605121430 ran 16 local ranks. Every phase had a 240-second deadline. For repetition `i` use `P=$MOUNT/r$i/ior0/easy` and `SIG=$((271828+i))`. Detach and remount before verification.

~~~sh
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/f" -w -k -G "$SIG"
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/f" -r -k -G "$SIG" -R
~~~

After each leg the driver checked full protection, detached the mount and requested orderly daemon shutdown. All 12 mount exits and six daemon exits were clean, ports closed and all tracker holds were returned. No stored data were removed.

For offline verification extract the separate `evidence.zip` into a fresh directory and run `python3 -B inside.py` there. The raw traces, phase snapshots, status files, build and run checks, exact probes and dependencies are included. Tables appear under `tables/`. The repository analyzer also accepts `python3 -B inside.py PATH_TO_ROUND OUTPUT_DIR` using the extracted `rounds/inside` directory. Raw records stay outside Git.

Evidence ZIP SHA-256 is `34e57ef279f81421b6654c8a4ba2ff33f7eca667d935bc6915b9e241fa3dc543`.
