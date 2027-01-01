# One fresh owner read per PUT ticket batch

**PASS for one session proof per batch and verified writes. The 2 GB/s goal remains open.** On `astra/ior-write-path-20261231` at `8e1d213b45da`, the leader spent 57% less time inside `server_raft_host_submit` with TCP over IB and 64% less with RDMA. Median write throughput improved 21.1% on TCP and fell 20.7% on RDMA. The slow RDMA trials coincided with much longer fragment writes on fcstor008 and longer waits for client workers. Both warrant further investigation.

**Every IOR figure** uses exclusive members fcstor007, fcstor008 and fcstor005, with both leaders on fcstor007. Terms were stable within each transport. The mount on **shared fcstor003** had tracker reservations for K380 six-member TCP private reclaim journal loss and replay, plus round 2 consolidation builds, focused checks and private clusters with up to eight build jobs. The earlier profile used the same hosts, placement and shared reservations. Actual concurrent activity varied.

## IOR easy write

16 ranks, 8 GiB per repetition, 128 KiB logical chunks. All three writes on TCP over IB ran before all three on RDMA. Columns through the IOR median and the previous median use MiB/s. Wall time includes MPI launch and exit. The IOR column uses its own write-phase timer. GB/s and percentage changes use the wall median. The comparison is with the [previous profile](../ior-submit/results.md).

| Transport | Run 1 | Run 2 | Run 3 | Wall median | IOR median | GB/s | Prior median | Change |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| TCP over IB | 1348.122 | 1326.301 | 971.520 | **1326.301** | 1385.40 | 1.391 | 1095.355 | +21.1% |
| Native RDMA | 977.413 | 966.010 | 965.566 | **966.010** | 997.92 | 1.013 | 1217.594 | -20.7% |

## Why lower admission time did not translate to both transports

On the shared fcstor003 mount, the mean time spent in the admission RPC per ticket fell from 8.174 to 3.488 ms on TCP and from 7.146 to 2.628 ms on RDMA. The transport portion outside the handler averaged just 0.052 and 0.042 ms. That residual includes scheduling and software overhead. It measures admission traffic only.

The slowdown began in **TCP repetition 3**, before switching transports. The admission RPC got faster, yet mean fragment time doubled, the return to the ticket owner slowed, and batches got smaller. The same pattern continued in all three RDMA trials.

| Transport and run | Tickets per batch | Single calls | Admission RPC ms | Return ms | Fragment ms | Other matching commands at start/end |
|---|---:|---:|---:|---:|---:|---:|
| TCP over IB 1 | 11.81 | 139 | 3.719 | 2.870 | 2.842 | 6 / 6 |
| TCP over IB 2 | 12.02 | 238 | 3.835 | 2.754 | 2.793 | 6 / 10 |
| TCP over IB 3 | 7.60 | 2,608 | 2.911 | 5.799 | 5.924 | 10 / 10 |
| Native RDMA 1 | 7.03 | 5,299 | 2.497 | 6.011 | 6.083 | 11 / 11 |
| Native RDMA 2 | 7.02 | 5,393 | 2.546 | 6.015 | 6.127 | 11 / 11 |
| Native RDMA 3 | 7.49 | 4,132 | 2.843 | 5.858 | 5.985 | 11 / 7 |

Return measures the interval from the answer to resumption by the ticket owner, including wait for a worker. Fragment time covers the later data phase. The last column counts distinct matching command lines for other EFS, gate or IOR activity on fcstor003 before the write mount and after readback. It does not measure CPU interference. No trial was dropped.

On the member side, `efs_store_put` showed an especially large change on fcstor008, the same numbered NVMe slot used earlier. These are means in ms per 64 KiB fragment, pooled over each three-write leg with shared fcstor003. The clocks bracket the call including queueing or scheduling within it. They cannot isolate device service time or identify a hardware cause.

| Member | TCP prior | TCP new | RDMA prior | RDMA new |
|---|---:|---:|---:|---:|
| fcstor007 | 0.237 | 0.224 | 0.245 | 0.178 |
| fcstor008 | 0.204 | 1.632 | 0.200 | 5.058 |
| fcstor005 | 0.197 | 0.195 | 0.198 | 0.142 |

During RDMA writes the fcstor008 store averaged 40.53 concurrent calls, computed as cumulative call seconds divided by IOR phase seconds. The two other members averaged 1.43 and 1.14. fcstor008 spent 0.037 ms per fragment on storage guard setup and lock wait, far below its 5.058 ms in the store call. The three fragments run concurrently. Their times cannot be added to the client phase or to one another.

The retained member logs did not attribute the slow calls to an error. The most useful follow-up is to time queueing, write and sync inside `efs_store_put` on each member and collect simultaneous device statistics, keeping the same placement and reversing the transport order. This series used a shared mount, fewer internal probes than the prior run and no randomized order. It cannot isolate how much of the change in end-to-end speed came from the code.

## What changed

The [earlier profile](../ior-submit/results.md) traced most of the admission latency to repeated owner ReadIndex calls. The K32 decoder already requires every ticket in a batch to have the same UUID and epoch. The server now resolves the lane leader before admission and sends the session owner a single bounded GET containing the distinct lane shards. A local leader takes one fresh ReadIndex and reads one session row. A remote owner receives the entire list in one question. The new internal GET form uses the previously invalid `UINT32_MAX` selector, a count and one 32-bit identifier per shard. It checks the owner, count, length and shard bounds before the read. A request can include at most 32 shards.

The owner replies with epoch, state and an all-registered flag. The flag stays clear if any touched bit is missing. Both batch ADMIT and SETTLE use the single-ticket verdict rules. An ACTIVE record must have the right epoch and registration on every requested shard. FENCING returns BUSY at the same epoch and STALE at any other epoch. Unrecognized states fail with PROTO. Owner errors propagate through the existing local and forwarded paths.

A fence starting after this read must include all registered shards in its frozen set. Every lane still enforces its ordered rejection floor, and the server still checks every ticket after apply. A proposal with an unknown outcome still requires a fresh result proof. Nothing is cached across calls. The change is in the server request path in `src/server/raft_host.c`. Consensus, log, read-proof implementation, database, on-disk records and client ticket encodings are unchanged.

## Admission evidence

Each row pools three writes. Both leaders were on fcstor007 and the client was shared fcstor003. Batches have at least two tickets. Each single admission also needs one owner read. Shard checks count the touched bits actually examined, deduplicated within each batch. The final column is the count for each of the two per-ticket checks, session acceptance and ticket state.

| Transport | Batches | Singles | Owner ReadIndex | Session rows | Shard checks | Checks per type |
|---|---:|---:|---:|---:|---:|---:|
| TCP over IB | 19,245 | 2,985 | 22,230 | 22,230 | 167,234 | 196,608 |
| Native RDMA | 25,327 | 14,824 | 40,151 | 40,151 | 178,073 | 196,608 |

The analyzer joins client, handler and submit records by mount UUID, epoch, first sequence, ticket count and group. It requires a positive unique log index within each group, one owner call, one fresh ReadIndex, one row and the expected number of touched-bit checks on **each** successful admission. It also checks the exact count of final session and ticket-state lookups. Timers use monotonic clocks on the same host, with no subtraction of timestamps across machines.

### Time per ticket

Ticket-weighted means in ms, except where a percentile is specified. Every ticket experiences its batch's full wait. Previous columns use `7193bdc1b44b`. New columns use `8e1d213b45da`. The same members and shared mount were used. ReadIndex is part of owner admission. The previous proposal duration sums the intervals from proposal entry through the proposing thread's verdict. The previous observer included internal Raft timing. The new observer records the duration of that entire call from the server.

| Interval | TCP previous | TCP new | RDMA previous | RDMA new |
|---|---:|---:|---:|---:|
| Decode, routing and setup | 0.006 | 0.004 | 0.005 | 0.003 |
| Owner admission | 6.073 | 0.786 | 4.897 | 0.460 |
| ↳ ReadIndex within admission | 6.050 | 0.783 | 4.877 | 0.458 |
| Proposal through return | 1.873 | 2.599 | 2.110 | 2.091 |
| Final ticket and floor checks | 0.050 | 0.034 | 0.048 | 0.021 |
| Finish | 0.000 | 0.000 | 0.000 | 0.000 |
| **Total submit** | 8.001 | 3.423 | 7.061 | 2.574 |
| Submit p95 | 16.681 | 7.227 | 15.153 | 5.632 |
| Submit p99 | 24.418 | 10.686 | 22.748 | 8.539 |

### Equal-size batches

Per-call means for full 32-ticket requests, grouped by distinct lane shards. Both series used shared fcstor003. Counts show how much data supports each mean. Different traffic levels and batch composition limit the comparison.

| Transport | Shards | Prior calls | New calls | Prior ReadIndex ms | New ReadIndex ms | Prior submit ms | New submit ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| TCP over IB | ≤18 | 102 | 11 | 7.439 | 1.478 | 9.428 | 5.485 |
| TCP over IB | 19–20 | 309 | 47 | 7.808 | 1.230 | 9.947 | 5.502 |
| TCP over IB | 21–22 | 453 | 65 | 8.616 | 1.145 | 10.710 | 4.980 |
| TCP over IB | ≥23 | 185 | 29 | 10.213 | 1.161 | 12.340 | 5.757 |
| Native RDMA | ≤18 | 95 | 2 | 5.481 | 0.047 | 7.616 | 5.528 |
| Native RDMA | 19–20 | 387 | 4 | 6.350 | 1.161 | 8.717 | 4.636 |
| Native RDMA | 21–22 | 448 | 4 | 7.051 | 0.973 | 9.362 | 6.228 |
| Native RDMA | ≥23 | 207 | 8 | 7.800 | 2.417 | 10.321 | 8.365 |

## Validation

- **PASS** for all 48 GiB written and all 48 GiB checked with IOR `-R` after separate remounts. File counts, lengths, data patterns and sample digests agreed. Each write produced 65,536 logical PUTs with 2+1 protection. All three members reported full protection, zero degraded chunks and segments and 12 GiB used per 64 GiB store at the end of each leg.
- **PASS** for all 393,216 admissions by ticket, including exactly 44,572 multi-ticket batches and 17,809 singles. No failed, duplicate, missing, retried or excluded admission exchanges. A general telemetry counter on fcstor007 reported one overflow on TCP. The dedicated admission records, phase counts, member PUT counts and return codes reconciled independently.
- **PASS** for the 13 focused Linux tests below before adding observers. The test recipe and 15 code graph checks also passed. The extended K32 fixture covers 32 shards, the last registration missing, a failed ReadIndex, an unavailable owner, an unknown proposal result, stale and mixed epochs, an in-progress fence, and a local fence after the owner proof but before apply. Both batch operations use the real ticket/session code over an in-memory database. A stub carries the remote query into the real GET decoder. Additional local runs using a Darwin in-memory library subset passed ASan/UBSan and TSan. Five deliberately faulty variants failed their expected checks.
- **PASS** for a separate split-leader check on the same three members and shared fcstor003. With group 0 on fcstor007 and group 2 on fcstor008, each transport wrote 96 MiB and verified every byte after remount. The lane leader made exactly one remote owner request for each of five TCP and eleven RDMA multi-shard batches. A separate 233 TCP and 235 RDMA admissions, including singles, went through a lane follower. The initial analyzer double-counted these relayed handlers. The replay now joins both handler records to one client request, checks the index and result, and requires zero owner or result checks on the forwarding member. The leader observes the number of remote questions, while the exact owner-side read count is covered by the production GET decoder test. No split-leader samples enter the IOR tables.
- **NOTRUN** for a full regression suite, a live revoke race or a release qualification. Performance here comes from a diagnostic build.

[Individual trials](trials.csv) · [Admission timings and checks](submit.csv) · [Grouped by batch size and shard count](buckets.csv) · [By group](by_group.csv) · [Member timers](members.csv) · [Overview](overview.csv) · [Transport tail checks](tails.csv) · [Build identities](builds.csv)

## Reproduction and retained paths

This extends the [T1 ticket series](../../a11-t1-ticket-brief.md) and K32. The server change is `8e1d213b45daab4f69b3fe766df140d7bb1df27c`. Production sources outside the host request handler match `7193bdc1b44b`. The upstream change `astra/meta-105` at `e4c5a7cb81` changes metadata-store Bloom filter behavior and was excluded. The diagnostic scripts touch client, handler and storage timing code and the submission call sites in a disposable archive. The measured Raft, read-proof, metadata engine and KV sources match the tested commit byte for byte.

The lab used a checksum-verified archive at `d64164fe8b78` with the exact Git delta to the tested revision. The instrumented hashes were checked against a local reconstruction before running. To recreate the build from the repository, set `D` to a fresh private directory on the lab scratch volume and use the following commands.

~~~sh
set -eu
E="$PWD/review-20261217/out/astra2-full-efs-three-20261231"
REV=8e1d213b45daab4f69b3fe766df140d7bb1df27c
git archive "$REV" Makefile src include deps scripts tests | tar -xf - -C "$D"
python3 -B "$E/ior-one-read/compose_run.py" "$D"
cd "$D"
export EFS_GIT_BRANCH=astra/ior-write-path-20261231
export EFS_GIT_ID=8e1d213b45da EFS_GIT_DESCRIBE=8e1d213b45da
export EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3" TMPDIR="$D"
make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 libefs.a
for t in test_put_ticket_batch test_session_read_proof test_namespace_authority test_session_admission test_ticket_operation_route test_k168_hint_writers test_ticket_status_pair test_put_ticket_compact test_k32_entry_count test_k171_ticket_wait test_put_tcp_frame test_put_pool_budget test_mkdir_admission_apply; do
    timeout 180 python3 -B "tests/$t.py"
done
python3 -B instrument.py
python3 -B probe.py
sha256sum -c "$E/ior-one-read/observed.sha256"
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

Use `~/orcd/scratch/efs/` as parent for the build and run. The measured run is `astra2-f3-t1-one-20261231`, with `-build` appended for the build directory. The existing series label was retained across UTC midnight. Raw observations remain under `RUN/HOST/LEG/`. Backing stores remain only under `SLOT/astra2-f3-20261231/RUN/LEG`. The mount on shared fcstor003 was `/tmp/efs/mounts/astra2-f3`.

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

### Separate check with a remote session owner

Repeat with two more fresh stores per host, reuse the same build, and set `reps = 1`. Generate the new driver with `python3 -B "$E/ior-one-read/cross.py" "$E/ior-rpc-split/driver.py" "$RUN/driver.py"` before launch. This check uses `astra2-f3-t1-xp-20261231` as its run name. Group 0 stays on fcstor007 and group 2 moves to fcstor008. The driver creates six 16 MiB files using three concurrent writers, calls fsync on each file, detaches and remounts. It compares every byte against deterministic content before checking end of file. The trace must show multi-shard admissions with both local and remote session owners. This check does not run IOR or enter the performance results.

After each leg verify the client has detached, wait for the three orderly member exits, check the listeners are closed, and return the tracker holds when all checks are complete. Keep the run data in place. All holds were released after clean shutdown and unmount checks. The initial separate test (`astra2-f3-t1-one-cross-20261231`) stopped before either write. Its FUSE control socket path was 109 bytes, over the 107-byte limit. Its members shut down cleanly. Use a short scratch label as in `xp` so the resolved client control socket fits. The failed setup is excluded from all performance figures.

### Replay

Extract `evidence.zip` into a new directory and run `python3 -B inside.py` and `python3 -B check_cross.py` with assertions enabled. The first regenerates the tables under `tables/` and the second checks the separate split-leader run. The corresponding repository scripts accept explicit paths to the extracted `rounds/one` and `rounds/xp` directories. The first accepts a second argument for the output directory. The archive includes the two observer scripts as applied, member summaries, phase snapshots, raw admission records, status samples and IOR output. Raw captures are excluded from Git.

Evidence ZIP SHA-256 is `e902f112eab90adb48b0bda207af17f8522af332cf9767194f8d0863b5adf03f`.
