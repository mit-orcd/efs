# Where PUT ticket admission time goes

**PASS for measurement and data checks. FAIL for 2.00 GB/s.** With 128 KiB chunks, the final candidate delivered 1.172 and 1.296 GB/s on TCP over IB and native RDMA, respectively. The matched control delivered 1.164 and 1.306 GB/s. The median changes of +0.7% and -0.8% do not establish a repeatable throughput gain.

**The server accounted for 99.14% of final TCP admission RPC time and 99.09% on RDMA.** The existing `server_raft_host_submit` call accounted for all but 0.369 and 0.335 µs of that server interval. The measurement stops at its boundary. It includes any downstream work, scheduling and waiting. These data cannot establish or rule out a bottleneck in metadata, consensus, persistence or internal transport.

**All rounds** used exclusive members fcstor007, fcstor008 and fcstor005. Group 0 and group 2 leaders stayed on fcstor007. The separate mount on **fcstor003 was shared**. The tracker also listed K380 six-member TCP private reclaim journal loss and replay. Its actual overlap is unknown. Paired figures list TCP first. These are instrumented three-run medians unless stated otherwise.

## IOR easy write, rounds 8 through 15

Each write transferred 8 GiB. Runs, median and IOR columns are MiB/s. The main rates use MPI launch to exit. IOR uses its own shorter phase clock. The GB/s column is decimal. All rows used shared fcstor003 with K380.

| Round | Build or setting | Path | Run 1 | Run 2 | Run 3 | Median | GB/s | IOR |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| r08 | Control | TCP | 1133.218 | 1095.113 | 1073.734 | 1095.113 | 1.148 | 1124.480 |
| r08 | Control | RDMA | 1245.487 | 1191.096 | 1141.176 | 1191.096 | 1.249 | 1236.000 |
| r09 | Client | TCP | 1141.166 | 1110.069 | 1053.024 | 1110.069 | 1.164 | 1144.710 |
| r09 | Client | RDMA | 1254.949 | 1255.084 | 1174.010 | 1254.949 | 1.316 | 1302.920 |
| r10 | Client + TCP | TCP | 1117.644 | 1133.279 | 1059.848 | 1117.644 | 1.172 | 1160.880 |
| r10 | Client + TCP | RDMA | 1245.483 | 1226.794 | 1181.734 | 1226.794 | 1.286 | 1269.070 |
| r11 | One sender | TCP | 977.383 | 983.313 | 943.602 | 977.383 | 1.025 | 1008.570 |
| r11 | One sender | RDMA | 1149.154 | 1133.252 | 1088.034 | 1133.252 | 1.188 | 1171.330 |
| r12 | Overlap at 32 | TCP | 1066.649 | 1080.776 | 1020.099 | 1066.649 | 1.119 | 1099.180 |
| r12 | Overlap at 32 | RDMA | 1226.727 | 1181.991 | 1157.254 | 1181.991 | 1.239 | 1222.180 |
| r13 | Overlap at 2 | TCP | 1141.177 | 1133.218 | 1052.978 | 1133.218 | 1.188 | 1174.300 |
| r13 | Overlap at 2 | RDMA | 1245.506 | 1245.395 | 1173.928 | 1245.395 | 1.306 | 1291.200 |
| r14 | Control + counters | TCP | 1110.100 | 1133.216 | 1088.031 | 1110.100 | 1.164 | 1146.100 |
| r14 | Control + counters | RDMA | 1245.522 | 1245.420 | 1255.058 | 1245.522 | 1.306 | 1296.950 |
| r15 | Both + counters | TCP | 1124.519 | 1117.647 | 1073.660 | 1117.647 | 1.172 | 1155.860 |
| r15 | Both + counters | RDMA | 1236.119 | 1236.070 | 1141.161 | 1236.070 | 1.296 | 1283.230 |

## Admission RPC split

Each row pools three writes. Client, transport, server and total RPC are **µs per ticket**, so an RPC containing 20 tickets contributes its full duration to each of those 20 tickets. Calls count each RPC once. Queue and return are trial medians in **ms**, both outside the RPC. All rows used shared fcstor003 with K380.

| Round | Path | Calls | Client | Transport¹ | Server | RPC | Server % | Queue ms | Return ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| r08 | TCP | 11,381 | 16.935 | 144.316 | 8071.580 | 8232.831 | 98.04% | 2.334 | 1.465 |
| r08 | RDMA | 11,496 | 17.985 | 47.663 | 7268.116 | 7333.764 | 99.10% | 2.228 | 1.346 |
| r09 | TCP | 11,313 | 16.956 | 122.826 | 8107.806 | 8247.588 | 98.31% | 2.394 | 1.410 |
| r09 | RDMA | 11,496 | 22.347 | 49.133 | 7048.049 | 7119.529 | 99.00% | 2.095 | 1.325 |
| r10 | TCP | 11,421 | 15.980 | 149.362 | 8007.192 | 8172.534 | 97.98% | 2.365 | 1.432 |
| r10 | RDMA | 11,417 | 19.252 | 49.870 | 7131.575 | 7200.696 | 99.04% | 2.209 | 1.315 |
| r11 | TCP | 6,622 | 22.850 | 57.788 | 7452.880 | 7533.518 | 98.93% | 5.565 | 1.356 |
| r11 | RDMA | 6,789 | 28.655 | 52.147 | 6310.581 | 6391.383 | 98.74% | 4.589 | 1.222 |
| r12 | TCP | 6,768 | 16.762 | 119.280 | 8248.889 | 8384.931 | 98.38% | 3.064 | 1.537 |
| r12 | RDMA | 6,855 | 25.785 | 44.513 | 7254.757 | 7325.055 | 99.04% | 2.715 | 1.372 |
| r13 | TCP | 12,660 | 15.783 | 148.526 | 8083.429 | 8247.738 | 98.01% | 2.111 | 1.435 |
| r13 | RDMA | 12,497 | 21.894 | 51.457 | 7224.026 | 7297.378 | 98.99% | 1.956 | 1.341 |
| r14 | TCP | 11,297 | 20.546 | 145.422 | 8012.281 | 8178.249 | 97.97% | 2.387 | 1.440 |
| r14 | RDMA | 11,408 | 19.349 | 49.223 | 6914.018 | 6982.589 | 99.02% | 2.156 | 1.311 |
| r15 | TCP | 11,305 | 18.228 | 52.208 | 8079.622 | 8150.058 | 99.14% | 2.324 | 1.466 |
| r15 | RDMA | 11,316 | 18.815 | 48.050 | 7258.858 | 7325.723 | 99.09% | 2.163 | 1.306 |

¹ Transport is the time from immediately before the client send through receive completion, less the matched server interval. It includes transport stacks, framing, waits, scheduling and reply delivery. It cannot isolate fabric latency. Server starts when the complete frame is available in the handler and stops at reply handoff. The local client component is the rest of the admission RPC. It includes connection checkout, request construction and reply processing. Queueing precedes RPC dispatch. Return includes the delay until the ticket owner resumes. Dispatch and other small intervals are in [trials.csv](trials.csv).

For r15, TCP minus RDMA was +824.3 µs per ticket inside the RPC. The differences were -0.6 µs of local processing, +4.2 µs of transport residual and +820.8 µs inside the server. All member traffic changed transport too, so the difference cannot be assigned solely to the client link.

The join matched **166,041 direct RPCs covering 3,145,728 tickets** by mount UUID, epoch, first sequence, count and group. The target node was checked against the serving host. Sessions from mixed work and member-originated calls are counted separately. Checks reject missing rows, repeated attempts, losses, negative residuals, failed calls and disagreement with the per-group counts and timers. Each duration uses one monotonic clock. The client blocking wait contains server work and the server reply send may overlap receipt. Neither is added a second time. Timings describe ticket exposure. Concurrent waits cannot be summed into wall time.

## What changed on the branch

This extends the [asynchronous ticket trials](../ior-async/results.md) and the [T1 experiment](../../a11-t1-ticket-brief.md). The control already uses bounded asynchronous admission. The production server source was unchanged throughout. Probes were applied only to disposable builds.

- **r08 and r14** used `ac5d18d1d2`. The compatible `astra/meta-105` updates through `9d592d2f75` were the client victim cache (`e1e5e4310b` as `387c0db4f2`) and benchmark range (`9d592d2f75` as `ac5d18d1d2`). Cleanup apply and its associated experiment (`8d44c276a4` and `71afc7acea`) stayed out of scope.
- **r09** added `0e71479273`. The client marks just the selected tickets under one ledger lock per RPC and skips visibly busy workers before attempting an atomic claim. The claim still uses compare and exchange. Median dispatch fell from 13.53 and 12.51 to 11.00 and 10.20 µs. This is a small part of total admission.
- **r10 and r15** include `51bac8f2f7`. A complete buffered 32-byte TCP PUT fragment reply now needs one bounded nonblocking receive. Partial delivery still works. A bad length retires the connection. This changes the fragment phase, outside admission. The checks follow the [K596 transport investigation](../../../../docs/status/k/K596.md). Comparing r08 with r10 gave median changes of +2.1% and +3.0%. The matched r14 and r15 comparison uses identical extra instrumentation, reversed transport order and the original overlap threshold.
- **r11 to r13** used the same binary as r10. One sender per group filled batches but raised median queueing to 5.56 and 4.59 ms. Waiting for 32 queued tickets before allowing a second sender kept only 2.41 and 2.40 batch senders busy on average across the two groups. Starting at two tickets changed throughput by +1.4% and +1.5% with +10.8% and +9.5% more calls. These small rate changes are within the run spread. Keep the default of eight. All switches are confined to the measurement build.

## What would be required for 2 GB/s

At 128 KiB, 2 GB/s needs 15,259 logical chunks per second. For two groups each with two batch senders, the optimistic rate at the measured batch mix is `4 × 131072 × batched tickets / summed handler ns` in decimal GB/s. This counts each batch once and assumes continuous occupancy, zero other costs and unchanged service times. It excludes singles. The table gives medians of trial estimates on shared fcstor003 with K380. Observed and required times are ms per batch. Busy is summed batch RPC time divided by IOR phase time.

| Round | Path | Tickets/batch | Busy | Observed ms | Required ms | Model GB/s |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| r14 | TCP | 17.569 | 3.719 | 6.840 | 4.606 | 1.342 |
| r14 | RDMA | 17.497 | 3.620 | 6.031 | 4.587 | 1.521 |
| r15 | TCP | 17.516 | 3.698 | 6.900 | 4.592 | 1.324 |
| r15 | RDMA | 17.598 | 3.634 | 6.140 | 4.613 | 1.503 |

Across r08 to r10, the 3,221 and 3,569 calls with exactly 32 tickets averaged 10.747 and 9.201 ms inside submit alone. At full occupancy the budget for a 32-ticket batch is 8.389 ms. The model depends on load. For example r12's RDMA model exceeds 2 GB/s at four busy senders, but r12 sustained only 2.40 and averaged larger batches because it deferred the second sender. It would be unsafe to combine the bigger batches of one experiment with the higher concurrency of another as a performance prediction.

## Long transport waits

Across all eight rounds, 22 TCP and 0 RDMA calls had at least 100 ms of transport residual. The slowest residuals were 213.55 and 10.30 ms. In r08 to r10, 12 long TCP calls in groups of four accounted for 85.25 µs per ticket across those rounds.

In r14 and r15 the client sampled Linux `TCP_INFO.tcpi_total_retrans` on both sides of 22,602 TCP exchanges. The counter never advanced, including during the four long calls in r14. No r15 TCP residual exceeded 3 ms. These counters cover client transmission only. A reused socket may still have outstanding traffic, and the measurement cannot exclude loss on the reply path. See [tails.csv](tails.csv) for each repetition.

## Mixed work

The last two rounds each included three runs per transport on shared fcstor003 with K380. Six writers used 64 KiB, 128 KiB and 1 MiB transfers with fsync every 8 MiB. Three readers, one file copy and a synchronized overwrite/read pair ran concurrently. Each trial checked 12 files after remount. The read inputs were prepared before timing and may be cached. Copy counts towards both read and write totals. Rates are median MiB/s. Fsync p95 is the median of three trial p95 values, max is the worst sample in ms.

| Round | Path | Write | Read | Copy | Fsync p95 | Fsync max |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| r14 | TCP | 614.628 | 351.803 | 87.609 | 109.619 | 292.579 |
| r14 | RDMA | 688.056 | 393.832 | 98.075 | 103.566 | 216.531 |
| r15 | TCP | 631.304 | 361.348 | 89.985 | 101.176 | 137.620 |
| r15 | RDMA | 686.014 | 392.663 | 97.784 | 115.687 | 163.145 |

Against r14, the final mixed write medians changed by +2.7% and -0.3%. The median p95 writer fsync fell by 8.4 ms on TCP and rose by 12.1 ms on RDMA. Three runs are insufficient to establish a latency improvement or regression.

## Checks and limits

- **PASS** for 48 timed writes and 48 separate remount reads with IOR `-R`, exact rank-file sizes, matching samples and a deterministic header. All writes issued exactly 65,536 PUTs. All 12 mixed runs passed full remount comparison. No outstanding tickets, failed phases, degraded acknowledgements or post-setup TCP traffic on the RDMA mounts were reported. Both leadership terms were stable across the phases of each leg. All mounts detached and all 48 member processes stopped normally. The tracker confirmed release of all four holds. Replaying the evidence reproduced every exported CSV byte for byte.
- **PASS** for the focused recipe and budget check, 15 local regression commands, ten superseded-write pressure cases and five focused tests each under ASan/UBSan and TSan. Tests cover filtered cancellations, single fallback, saturated claims, reverse replies, malformed lengths, split delivery and the next frame. The remote build logs list the subset run before instrumentation. `python3 -B check_trace.py` tests the join, weighting and rejection of malformed data.
- **Limitations.** General member telemetry reported overflow on r09 RDMA fcstor008 (1), r10 RDMA fcstor005 (1). The separate admission and fragment records reconciled. The shared client, sequential runs, changing store occupancy, measurement overhead and three samples limit rate comparisons. The initial round 11 launcher exited before any measurement because the previous directory did not exist yet. The corrected launcher waited for the preceding shutdown. No measured repetition was discarded.
- **NOTRUN** for the full test suite, full T1 qualification, an uninstrumented production comparison and any analysis inside the metadata engine or Raft. These results cover the measurement series only.

For r08–r13, storage setup and lock wait averaged 2.65–3.13 µs by member and leg. The store call took 197.49–250.36 µs and the separate fragment ticket status check took 479.66–1346.38 µs. These are later, parallel operations. They cannot be added to the admission RPC. The remaining client queue and owner resumption delays deserve attention, but any further change needs a matching improvement in sustained throughput before a default policy change.

See [paths.md](paths.md) for retained stores and reported usage. The evidence ZIP SHA-256 is `2ea731c71ae6ce9d28059dd8a64d850f443a7dbab36e8e915dd177adbbd36eb8`.

## How to reproduce

These are physical Linux hosts. The members were exclusive and ran one daemon each on local NVMe. The separate client on fcstor003 was shared throughout. The tracker listed K380 six-member TCP private reclaim journal loss/replay. The tracker descriptions indicate reservations. Their actual overlap and CPU use are unknown.

| Role | Host | TCP over IB | Native RDMA setup | Store slot |
|---|---|---|---|---|
| Seed and both leaders | fcstor007 | 172.16.223.61 | 10.1.223.61 | /data1/04 on nvme7n1 |
| Member | fcstor008 | 172.16.223.62 | 10.1.223.62 | /data1/05 on nvme6n1 |
| Member | fcstor005 | 172.16.223.59 | 10.1.223.59 | /data1/06 on nvme2n1 |
| FUSE and MPI | fcstor003 | 172.16.223.57 | 10.1.223.57 | Separate shared mount host |

Use the tracker before touching hosts. Require port 1 of mlx5_2 ACTIVE on all four and the 172.16.223 route on ibs1f0. Ports are 26351, 26352, 26353 in member order. TCP uses IPoIB. RDMA uses TCP setup via ens10f0np0 and native mlx5_2 payloads. Use Protocol 35 throughout, 128 KiB logical chunks, two data fragments and one parity fragment of 64 KiB each, the default eight member writers, 64 GiB quota per member, member direct I/O, buffered FUSE and the unchanged 256 MiB hard buffer limit with 64 MiB drain reserve and 32 MiB slab.

[builds.csv](builds.csv) gives the source, binary SHA-256 values, probe, run and build names, transport order, client settings and event log hash. Each measured build used a verified source archive at `d64164fe8b78` plus the exact Git difference to the named commit, with changed files SHA-256 checked before adding probes. To rebuild from the repository, use an empty private directory `D`, a revision `REV` from that table, and the corresponding probe. The probes edit disposable sources only. The repeated build names mean the same binaries were reused.

~~~sh
set -eu
E=review-20261217/out/astra2-full-efs-three-20261231
P="$E/ior-rpc-split"
git archive "$REV" Makefile src include deps scripts tests | tar -x -C "$D"
cp "$E/ior-session-lock/instrument.py" "$D/"
# Set ROUND to the label in builds.csv
set -- "$P/wire.py" "$P/client_probe.py" "$P/server_probe.py"
case "$ROUND" in
  r08) ;;
  r09|r10|r11|r12|r13) set -- "$@" "$P/threshold.py" ;;
  r14|r15) set -- "$@" "$P/tcpinfo.py" ;;
  *) exit 1 ;;
esac
python3 -B - "$@" >"$D/probe.py" <<'PROBE'
from pathlib import Path
import sys
sys.stdout.write('\n\n'.join(Path(p).read_text() for p in sys.argv[1:]))
PROBE
cd "$D"
export EFS_GIT_BRANCH=astra/ior-write-path-20261231
export EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3"
export EFS_GIT_ID="$(printf %.12s "$REV")" EFS_GIT_DESCRIBE="$(printf %.12s "$REV")"
python3 -B instrument.py
python3 -B probe.py
make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 efsd efs-fuse efs-mgmt efs-bench
cc -O2 -std=gnu11 -Isrc/client scripts/soak/put_phase_read.c -o read-phase
sha256sum efsd efs-fuse efs-mgmt efs-bench read-phase scripts/evidence/ior/ior_scaling.py >binary.sha256
~~~

The [server](server.py), [driver](driver.py) and [configuration](config.py) scripts record the exact launches, leader checks and teardown. Use the lab account and the shared scratch parent `~/orcd/scratch/efs/` for a new build and a new private run directory per round. In the run directory put those three scripts, [mixed.py](mixed.py), empty host directories named as above, empty `HOST.steps` files and `settings.py`. For example, for round 15 use the following with fresh names.

~~~python
legs = ['128-tcp-ib', '128-rdma-pool']
settings = {}
reps = 3
mixed = 3
name = 'FRESH_RUN_DIRECTORY_NAME'
build = 'FRESH_BUILD_DIRECTORY_NAME'
~~~

Start `python3 -Bu ../server.py` in the corresponding host directory on each member, with a clean environment, then `python3 -Bu ../driver.py` on the client from its host directory. Use fresh stores under `SLOT/astra2-f3-20261231/RUN/LEG`. The mount must be empty and owned by the test account at `/tmp/efs/mounts/astra2-f3`. Capture script stdout and stderr as `run.out` and `run.err` in each host directory and save the final exit code in `run.exit`. The server exports `EFS_STORE_ROOT`, `EFS_TRANSPORT` and `EFS_RDMA_DEV=mlx5_2`. Run `efsd --discovery-port 0 --quota 64G` first with `--init-cluster SEED STORE` on fcstor007, then `SEED STORE` there and `--join SEED --listen ENDPOINT STORE` on both peers. The driver checks both leaders before and after each phase and waits eight seconds after pinning. It uses `efs-fuse SEED MOUNT -f` with budget tracing, `EFS_T1_CLIENT_TRACE` on IOR writes, the matching transport and a phase map during writes.

IOR 4.0.0 with Open MPI 5.0.10rc2.2605121430, 16 local ranks on one mount, 2 MiB transfers, one 512 MiB file per rank and fsync enabled. Each command has a 240-second deadline. PMIx warned about an unavailable compression library. Startup time is included in the wall figures. For repetition `i` use a new `P=$MOUNT/r$i/ior0/easy` and `SIG=$((271828+i))`. Detach normally and remount before the second command.

~~~sh
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/f" -w -k -G "$SIG"
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/f" -r -k -G "$SIG" -R
~~~

In r14 and r15, after all three IOR writes and checks of each transport, use `python3 -B mixed.py run "$MOUNT/mixed-$i"`, detach, remount and use `python3 -B mixed.py verify "$MOUNT/mixed-$i"`. Each mixed trial also gets a fresh mount. Unmount using `fusermount3 -u`, check exit status, wait for all three orderly member stops and closed ports, then release the tracker holds after the last leg. Do not reuse or remove existing stores. Retained logs are in the named scratch run directories.

Use `legs` and `settings` from [builds.csv](builds.csv) in the order listed. Set `mixed = 0` for r08 through r13. The disposable threshold switch changes the second sender only. The TCP counter patch in r14 and r15 samples client sockets outside the transfer timer. Its overhead is included in local RPC time. The build script uses a verified copy of the phase reader, with the rebuild command shown above.

## Rechecking the evidence

Unpack the accompanying `evidence.zip` into a new directory, enter it and run `python3 -B recheck.py` with assertions enabled. This rebuilds the per-round summaries and the combined CSVs in `tables/`. The archive includes raw admission traces, run logs, phase snapshots, status checks, build logs, checksums, member exit records and selected member log lines. Full member logs and backing stores remain on the hosts. The ZIP is distributed separately from the Git commit.

The generated [trial table](trials.csv) includes both wall and IOR clocks, CPU per GiB, each component, batch and single counts, RPC-weighted means, per-ticket percentiles, throughput of the read verification and the shared reservation. [Transport tails](tails.csv) counts calls once. [Member timers](members.csv) cover the whole transport leg, including the mixed checks in r14 and r15. [Mixed trials](mixed.csv) are separate from the admission sample. Additional tables in the replay include group totals, excluded sessions, admission totals and five bands of batch sizes.
