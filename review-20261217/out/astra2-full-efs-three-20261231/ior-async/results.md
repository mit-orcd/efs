# Asynchronous PUT ticket waits on three fcstor members

**Keep the bounded client change for further testing. The 2.00 GB/s target remains open.** The primary three-run series (r03) increased the median MPI launch-to-exit rate from 989 to 1,088 MiB/s on TCP over IB and from 1,067 to 1,236 MiB/s on RDMA. The final three-run check of the same client logic (r06) reached 1,125 and 1,209 MiB/s, up 13.8% and 13.3% from the synchronous control. Mount CPU per GiB fell by about a third. Workers could prepare other chunks while admission was in flight. Each ticket still waited longer, including more time inside the RPC.

**All rates and timings below** use exclusive members fcstor007, fcstor008 and fcstor005 with both leaders on fcstor007. The mount was separate on **shared fcstor003**, where the tracker also listed K380 TCP journal loss/replay and Part D quota, consolidation and TSan work. This was a small, instrumented comparison. The client host was shared, the order was reversed across some rounds and the trials ran sequentially within each transport. Treat small differences cautiously.

## What changed

This is the [1.1 ticket-wait experiment](../../a11-t1-ticket-brief.md) on `astra/ior-write-path-20261231`, following the [release review](../ior-transport/release-performance-review.md). The IOR workload and the mixed checks here cover a subset of T1. They do not qualify the change for release.

- **r01** used synchronous admission at `e5ef03ec0c`. All builds include the same storage session fix, RDMA polling change and server source.
- **r02b** used `b48baa606a`. In `e7a50e7570` the worker parks its immutable snapshot and continues other work. Four dispatchers share the existing queues with synchronous callers. The owner resumes a job once the reply arrives. A fragment can be sent only after approval. The correction at `b48baa606a` handles cancellation or refusal before reacquiring parity memory, so allocation pressure cannot mask the original error.
- **r03** is the primary retained build at `2cb8660ba5`. Commit `2560dc808d` checks queued progress and expired heads and reserves foreground flush capacity. At the global limit, a worker with pending admissions now drains a reply before attempting another blocking admission. The guarded rename picked up between trials is outside the timed IOR operations.
- **r04** tested a limit of two outstanding admissions per worker with `EFS_T1_BALANCE=1`. **r05** used the same binary with ordinary scheduling. The limit reduced time from reply to worker resume to 0.75/0.77 ms but both median write rates and mixed write rates trailed the control by small margins. The worst TCP writer fsync reached 302 ms. This switch only exists in the disposable probe.
- **r06** used `88d7679b86`, identical product sources to r03 with a corrected tracing test and a temporary per-key counter. **r07** used the same profiled binary and `EFS_T1_OVERLAP16=1` to start a second sender at sixteen queued tickets. Normal operation uses eight.

The ceiling is 128 parking reservations, twice the 64-worker pipeline. A full pool, a failed allocation or low stream headroom permits synchronous admission. Inline single jobs stay synchronous. Up to two senders per active group can each submit 32 tickets. The original deadlines apply. A dispatcher checks parked queue progress when selecting work and at preceding completions. A blocked sender can delay delivery of a timeout, and an already sent batch must resolve. A resumed job regenerates parity within the existing budget. No new timeout, storage policy or wire format is required.

## IOR easy writes

Rate in MiB/s for 8 GiB per run including MPI startup and exit. The IOR column uses IOR's own phase clock. GB/s is decimal. Changes compare with r01 on the same transport. Each row used the shared mount described above.

| Round | Transport | Run 1 | Run 2 | Run 3 | Median | GB/s | IOR median | Change |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| r01 | TCP | 989.204 | 1001.604 | 922.354 | 989.204 | 1.0373 | 1018.48 | +0.0% |
| r01 | RDMA | 1081.291 | 1066.628 | 1020.483 | 1066.628 | 1.1184 | 1097.43 | +0.0% |
| r02b | RDMA | 1245.621 | 1226.957 | 1141.113 | 1226.957 | 1.2866 | 1279.03 | +15.0% |
| r02b | TCP | 1125.457 | 1087.972 | 1066.734 | 1087.972 | 1.1408 | 1126.73 | +10.0% |
| r03 | TCP | 1087.971 | 1102.607 | 1039.594 | 1087.971 | 1.1408 | 1123.42 | +10.0% |
| r03 | RDMA | 1245.550 | 1236.160 | 1141.320 | 1236.160 | 1.2962 | 1293.56 | +15.9% |
| r04 | RDMA | 1226.649 | 1200.162 | 1117.581 | 1200.162 | 1.2585 | 1256.04 | +12.5% |
| r04 | TCP | 1133.414 | 1102.541 | 1080.721 | 1102.541 | 1.1561 | 1142.25 | +11.5% |
| r05 | TCP | 1133.226 | 1110.279 | 1026.575 | 1110.279 | 1.1642 | 1145.27 | +12.2% |
| r05 | RDMA | 1226.787 | 1217.633 | 1133.493 | 1217.633 | 1.2768 | 1260.83 | +14.2% |
| r06 | RDMA | 1245.464 | 1208.588 | 1165.705 | 1208.588 | 1.2673 | 1252.37 | +13.3% |
| r06 | TCP | 1125.416 | 1141.196 | 1073.761 | 1125.416 | 1.1801 | 1161.19 | +13.8% |
| r07 | TCP | 1140.430 | 1117.231 | 1013.775 | 1117.231 | 1.1715 | 1168.23 | +12.9% |
| r07 | RDMA | 1255.005 | 1245.469 | 1149.216 | 1245.469 | 1.3060 | 1291.54 | +16.8% |

**Data verification PASS. Exact PUT count FAIL on r05 RDMA repetition 1.** The primary six runs each recorded 65,536 successful PUTs, 32,768 per group. The flagged r05 write had 65,537 bodies, attempts and admitted tickets with one extra in group 2. It had no failed attempts, pauses or extra admission attempts. All 16 files and the 8 GiB independent IOR check passed after remount. The figure is retained above as a diagnostic. The original counters lack the inode and chunk history needed to establish the cause.

The r06 repeat added the inode, chunk index, snapshot order and partial range to a temporary client counter. All six writes in that round recorded 65,536 distinct keys with no repeated key or partial range. This bounds what was observed in the repeat and leaves the earlier extra upload unexplained.

The six r07 writes also had exactly one PUT per key. As a check that the counter could detect repeated writes, every r06 and r07 mixed trial recorded all 11,265 keys and 20–27 repeated uploads, including the deliberate hot-file overwrites. None repeated a key with the same snapshot order. Those mixed writes include partial chunks, unlike the IOR runs in which this probe was active.

## Where time went

Entries are medians of trial means, in milliseconds per ticket. The exchange runs inside the RPC and includes network, scheduling and peer service. The admission total includes dispatch, preparation and any other residual cost. Fragment time follows admission. Batch size excludes single calls. Active senders are the sum of batch RPC elapsed times divided by IOR phase time. The CPU column measures mount process seconds per GiB. The shared mount caveat applies throughout.

| Round | Transport | Queue | RPC | Exchange | Reply to worker | Admission | Fragments | Tickets/batch | Active senders | CPU/GiB |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| r01 | TCP | 1.315 | 4.125 | 4.091 | 0.282 | 5.746 | 1.570 | 9.866 | 3.212 | 5.885 |
| r01 | RDMA | 1.273 | 3.876 | 3.833 | 0.237 | 5.408 | 1.341 | 9.947 | 3.223 | 5.344 |
| r02b | RDMA | 2.417 | 7.883 | 7.843 | 4.138 | 14.483 | 1.787 | 19.067 | 3.720 | 5.020 |
| r02b | TCP | 2.824 | 9.291 | 9.260 | 4.582 | 16.743 | 2.023 | 19.294 | 3.787 | 5.595 |
| r03 | TCP | 2.432 | 8.292 | 8.277 | 1.438 | 12.217 | 1.894 | 17.529 | 3.710 | 3.987 |
| r03 | RDMA | 2.162 | 7.046 | 7.010 | 1.333 | 10.551 | 1.726 | 17.499 | 3.650 | 3.525 |
| r04 | RDMA | 1.966 | 6.663 | 6.645 | 0.770 | 9.366 | 1.742 | 16.728 | 3.511 | 3.243 |
| r04 | TCP | 2.187 | 7.696 | 7.682 | 0.750 | 10.686 | 1.976 | 17.162 | 3.499 | 3.833 |
| r05 | TCP | 2.351 | 8.218 | 8.199 | 1.467 | 12.040 | 1.903 | 17.475 | 3.691 | 3.975 |
| r05 | RDMA | 2.216 | 7.265 | 7.238 | 1.352 | 10.848 | 1.797 | 17.496 | 3.652 | 3.506 |
| r06 | RDMA | 2.176 | 7.223 | 7.197 | 1.374 | 10.823 | 1.759 | 17.359 | 3.626 | 3.576 |
| r06 | TCP | 2.348 | 8.023 | 8.008 | 1.410 | 11.835 | 1.885 | 17.535 | 3.712 | 3.969 |
| r07 | TCP | 2.324 | 7.809 | 7.791 | 1.485 | 11.646 | 1.860 | 19.995 | 3.531 | 3.913 |
| r07 | RDMA | 2.105 | 6.956 | 6.929 | 1.439 | 10.424 | 1.692 | 19.872 | 3.452 | 3.499 |

The synchronous case averaged about 59–60 PUT bodies in flight. r03 averaged 127. Admission took longer per ticket, but larger batches and overlap sustained more useful work. Between r02b and r03, time after the reply fell by about 69% on TCP and 68% on RDMA. Median failed parking reservations fell from roughly 26,000 to roughly 3,000 per write. Reservations may include unsuccessful attempts to obtain a cache entry, so those counts are not a fraction of delivered PUTs.

The r03 exchange accounted for almost all RPC time. Connection selection cost only a few microseconds per ticket. Member setup plus session lock wait averaged about 3 µs per fragment across IOR and mixed operations. These observations do not localize the delay within the exchange or exclude a remote bottleneck.

At 128 KiB, 2 GB/s needs 15,259 chunks/s. For each r03 write, multiplying batch tickets by four senders and 131,072 bytes, then dividing by total batch RPC seconds, gives an illustrative fully busy rate. The medians are 1.27 GB/s on TCP and 1.49 GB/s on RDMA. Those estimates assume unchanged batch sizes and service times. The r06 repeat gives 1.31 and 1.45 GB/s. The estimates describe these runs only.

In r05, batches of 2–8 tickets took 578 µs of sender time per ticket on TCP and 566 µs on RDMA. Batches of 25–32 took 346 and 304 µs respectively. That is an observational comparison. Larger batches can form when senders are already busy.

In the same-binary comparison (r06 to r07), raising the second-sender threshold from eight to sixteen increased the mean batch from roughly 17.5 to 20 tickets, while average sender occupancy fell from 3.71 to 3.53 on TCP and 3.63 to 3.45 on RDMA. The median IOR rate moved by −0.7% on TCP and +3.1% on RDMA. Mixed writes moved by −1.5% and +1.5%. Each difference is small relative to the IOR run spread. Neither this threshold nor the two-ticket worker limit was adopted. With seven of the fifteen rounds used, the next useful measurement is to separate client send and receive from peer service for the same request, before changing scheduling again.

## Concurrent reads, writes and copies

Six writers each produced 128 MiB using 64 KiB, 128 KiB and 1 MiB blocks, two writers per size. The writers synced every 8 MiB for 96 fsyncs per trial. Three readers ran alongside a 64 KiB copy and a pair of descriptors alternating 16 synchronized 128 KiB overwrites and checks. Prewritten source data could be cached. Read and write totals were 514 and 898 MiB per trial, including the copy and hot file. Read and write rates share one elapsed interval. Copy uses its own completion time and counts the copied bytes once. All 12 retained files were checked page by page after remount.

Rates are MiB/s on shared fcstor003. Writer fsync p95 is the median of trial p95s. Max is the single worst writer fsync in milliseconds.

| Round | Transport | Trials | Write | Read | Copy | Fsync p95 | Max | Write change |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| r01 | TCP | 2 | 580.9 | 332.5 | 82.8 | 115.8 | 207.2 | +0.0% |
| r01 | RDMA | 2 | 658.0 | 376.6 | 93.8 | 111.3 | 145.9 | +0.0% |
| r02b | RDMA | 2 | 679.4 | 388.9 | 96.8 | 123.0 | 207.9 | +3.3% |
| r02b | TCP | 2 | 622.9 | 356.6 | 88.8 | 106.2 | 157.1 | +7.2% |
| r03 | TCP | 3 | 588.7 | 337.0 | 83.9 | 111.0 | 158.9 | +1.4% |
| r03 | RDMA | 3 | 706.1 | 404.1 | 100.6 | 91.1 | 198.2 | +7.3% |
| r04 | RDMA | 3 | 675.0 | 386.4 | 96.2 | 101.3 | 190.6 | +2.6% |
| r04 | TCP | 3 | 622.8 | 356.5 | 88.8 | 106.3 | 301.5 | +7.2% |
| r05 | TCP | 3 | 633.1 | 362.4 | 90.2 | 106.6 | 173.9 | +9.0% |
| r05 | RDMA | 3 | 685.6 | 392.5 | 97.7 | 93.3 | 163.1 | +4.2% |
| r06 | RDMA | 3 | 683.0 | 391.0 | 97.4 | 111.0 | 221.8 | +3.8% |
| r06 | TCP | 3 | 632.5 | 362.0 | 90.2 | 109.9 | 146.9 | +8.9% |
| r07 | TCP | 3 | 622.8 | 356.5 | 88.8 | 111.8 | 164.9 | +7.2% |
| r07 | RDMA | 3 | 693.6 | 397.0 | 98.9 | 103.6 | 196.8 | +5.4% |

The primary r03 trial improved median writer fsync p95 on both transports, but the worst observed RDMA writer fsync rose from 146 to 198 ms. The r03 median clean write unmount took about 68 ms on TCP and 218 ms on RDMA, close to r01. In r06 the worst RDMA writer fsync reached 222 ms and the median clean detach rose to 117 ms on TCP and 268 ms on RDMA. The r06 diagnostic sorts 65,536 records during process exit. The detach timer includes that work and a host process wait. The series cannot isolate any change in uninstrumented detach cost or establish a consistent tail improvement. The baseline has only two mixed observations per transport.

## Tests, failures and scope

**42 IOR writes and 38 mixed trials passed independent readback** across seven rounds. Each IOR repetition wrote 8 GiB for 336 GiB in total. Every trial had a separate verification mount. The driver checked file counts, sizes, signatures, checksums of sampled data and IOR read verification. The timed phases recorded stable leader identities and terms. The RDMA client counters showed zero post-setup TCP violations. No PUT remained outstanding at unmount and no asynchronous parking reservation remained at exit. All 42 member stops were orderly. The final mount was detached and all four tracker holds were returned. The r05 count exception above is separate from data verification.

- Client tests cover reverse replies, an expired FIFO head, a stalled admission, single-ticket refusal, cancellation, pressure and full-stream fallback, a saturated pool, shutdown with outstanding work, snapshot ownership, rolling flush and retry budgets. Local ThreadSanitizer and AddressSanitizer with UndefinedBehaviorSanitizer runs passed for ticket waits, the PUT pool, retries and owned writes. The test recipe and budget check passed for 1,408 commands. That checks wiring and budgets only.
- The first r02 build encountered an NFS temporary-directory cleanup error before cluster startup. r02b retried only ENOTEMPTY during test cleanup. The supplemental Linux tracing test in r04 initially failed to compile the generated PUT wrapper. The wrapper omitted the new parked-job argument, and its standalone test needed a forward declaration. Both were corrected in `88d7679b86`. The 16 Linux tracing cases passed in a fresh source tree. All 13 supplemental Linux checks also passed together before the r06 build. That wrapper is absent from the measured binaries.
- `astra/meta-105` was checked between rounds. The bounded RDMA registry and polling change `6b0c33aad5` was taken as `e5ef03ec0c` and the guarded client rename `8d69a3adb7` as `8b9ea68025`. The snapshot change `f007b56f57` was excluded. The later unlink cache expansion `e1e5e4310b` is unrelated to PUTs and was deferred. No source changes to the metadata database, Raft or its host were made.
- Full `make test`, a disk failure and recovery campaign, cross-mount recall, dirty unmount, and the historical one-, two- and four-writer dd matrix remain unrun. The mixed visibility check uses a second descriptor on the same mount. There is no release or no-regression claim.

On Linux, the real pool, ticket wait, owned-write and fold-observation checks ran before the profile probes were applied. Supplemental coverage included the tracing controls, pool submission, quorum refusal, phase counters, guarded rename, namespace size, directory staging, ticket owner and compaction, admission EIO, tiny ticket rounds, superseded PUTs and the entry-count test linked against libefs.a. Five further local passes of the wait, pool, retry, ownership and rolling flush tests passed. The local stress checks exercise simulated refusal and scheduling edges. They cannot establish recovery behavior on disk.

The member telemetry log on fcstor007 reported a cumulative overflow of one in the r03 RDMA leg. That telemetry stream is incomplete. The dedicated PUT counters and the client phase records reconciled independently. No measured rates use that telemetry stream.

## How to reproduce

These are physical Linux hosts. The members were exclusive and ran one daemon each on local NVMe. The separate client on fcstor003 was shared throughout. The tracker listed K380 six-member TCP private reclaim journal loss/replay and Part D consolidation units, mounted quota and TSan tests. The tracker descriptions indicate reservations. Their actual overlap and CPU use are unknown.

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
# Choose one for PROBE
# r01       $E/ior-admission/probe.py
# r02b r03  $E/ior-async/wire.py
# r04 r05   $E/ior-async/profile-fair.py
# r06 r07   $E/ior-async/keys.py
git archive "$REV" Makefile src include deps scripts tests | tar -x -C "$D"
cp "$E/ior-session-lock/instrument.py" "$D/"
cp "$PROBE" "$D/probe.py"
cd "$D"
export EFS_GIT_BRANCH=astra/ior-write-path-20261231
export EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3"
export EFS_GIT_ID="$(printf %.12s "$REV")" EFS_GIT_DESCRIBE="$(printf %.12s "$REV")"
python3 -B instrument.py
python3 -B probe.py
make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 efsd efs-fuse efs-mgmt
cc -O2 -std=gnu11 -Isrc/client scripts/soak/put_phase_read.c -o read-phase
sha256sum efsd efs-fuse efs-mgmt read-phase scripts/evidence/ior/ior_scaling.py >binary.sha256
~~~

The [server](server.py), [driver](driver.py) and [configuration](config.py) scripts record the exact launches, leader checks and teardown. Use the lab account and the shared scratch parent `~/orcd/scratch/efs/` for a new build and a new private run directory per round. In the run directory put those three scripts, [mixed.py](mixed.py), empty host directories named as above, empty `HOST.steps` files and `settings.py`. For example, for round 3 use the following with fresh names.

~~~python
legs = ['128-tcp-ib', '128-rdma-pool']
settings = {}
reps = 3
mixed = 3
name = 'FRESH_RUN_DIRECTORY_NAME'
build = 'FRESH_BUILD_DIRECTORY_NAME'
~~~

Start `python3 -Bu ../server.py` in the corresponding host directory on each member, with a clean environment, then `python3 -Bu ../driver.py` on the client from its host directory. Use fresh stores under `SLOT/astra2-f3-20261231/RUN/LEG`. The mount must be empty and owned by the test account at `/tmp/efs/mounts/astra2-f3`. Capture script stdout and stderr as `run.out` and `run.err` in each host directory and save the final exit code in `run.exit`. The server exports `EFS_STORE_ROOT`, `EFS_TRANSPORT` and `EFS_RDMA_DEV=mlx5_2`. Run `efsd --discovery-port 0 --quota 64G` first with `--init-cluster SEED STORE` on fcstor007, then `SEED STORE` there and `--join SEED --listen ENDPOINT STORE` on both peers. The driver checks both leaders before and after each phase and waits eight seconds after pinning. It uses `efs-fuse SEED MOUNT -f` with budget tracing, the matching transport and a phase map during writes.

IOR 4.0.0 with Open MPI 5.0.10rc2.2605121430, 16 local ranks on one mount, 2 MiB transfers, one 512 MiB file per rank and fsync enabled. Each command has a 240-second deadline. PMIx warned about an unavailable compression library. Startup time is included in the wall figures. For repetition `i` use a new `P=$MOUNT/r$i/ior0/easy` and `SIG=$((271828+i))`. Detach normally and remount before the second command.

~~~sh
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/f" -w -k -G "$SIG"
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/f" -r -k -G "$SIG" -R
~~~

After the IOR series, use `python3 -B mixed.py run "$MOUNT/mixed-$i"`, detach, remount and use `python3 -B mixed.py verify "$MOUNT/mixed-$i"`. Each mixed trial also gets a fresh mount. Unmount using `fusermount3 -u`, check exit status, wait for all three orderly member stops and closed ports, then release the tracker holds after the last leg. Do not reuse or remove existing stores. Retained logs are in the named scratch run directories. The [per-write records](writes.csv), [admission totals](admission.csv), [group counts](groups.csv), [member totals](members.csv), [batch sizes](batch_sizes.csv), [mixed trials](mixed.csv) and [medians](overview.csv) contain the comparisons. The member timers span both tests on each transport. The repository groups batch sizes into four bands per trial. Each band reports calls and tickets separately.
