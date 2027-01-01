# IOR easy writes after the storage session lock change

**The 128 KiB build reached 0.925 GB/s over TCP on InfiniBand and 1.007 GB/s on native RDMA.** All six writes passed the remount and readback checks. The 2 GB/s target was missed in every repetition on both clocks.

The three exclusive members were fcstor007, fcstor008 and fcstor005. The separate mount on fcstor003 shared that host with tracker reservations for a K380 six-member TCP journal loss and replay test and a build and unit tests of twelve EFS joins, up to eight jobs. This applies to every figure below. The client harness found 9–13 other matching process command lines at the start and end of write and verification pairs. These matches indicate possible contention. They do not quantify its effect.

## End-to-end write rate · d730dd5f61

All rate columns except GB/s are MiB/s. The end-to-end clock spans MPI launch through process completion. Decimal 2 GB/s is 1,907.35 MiB/s. Each repetition wrote 8 GiB. The fastest of the six repetitions reached 1.019 GB/s.

| Transport | Write 1 | Write 2 | Write 3 | Median | Median GB/s | Prior median | Change |
|---|---:|---:|---:|---:|---:|---:|---:|
| TCP over InfiniBand | 882.485 | 892.005 | 828.554 | 882.485 | 0.925 | 703.928 | +25.4% |
| Native RDMA | 971.586 | 960.115 | 927.317 | 960.115 | 1.007 | 763.084 | +25.8% |

IOR’s internal write medians were 905.21 and 997.51 MiB/s respectively. Each rate is in [writes.csv](writes.csv). The prior medians are the same two 128 KiB routes in the investigation recorded at `2e4698ec39`. The earlier controls used 512 MiB of drain headroom and moved temporary range bitmaps off the stack to accommodate larger geometries. This run restored the original client including the 64 MiB drain budget. Host load also varied. The percentages describe the two series and cannot isolate the effect of the lock change alone.

## Where the time went · d730dd5f61

| Measurement | TCP before | TCP after | RDMA before | RDMA after |
|---|---:|---:|---:|---:|
| Lock acquisition on fcstor007 (µs) | 4,678.88 | 2.84 | 4,679.99 | 2.79 |
| Store call on fcstor007 (µs) | 138.15 | 214.98 | 130.91 | 234.60 |
| Fragment exchange (ms) | 5.82 | 1.39 | 5.64 | 1.28 |
| Ticket admission (ms) | 4.68 | 6.90 | 4.18 | 6.00 |
| Whole upload (ms) | 10.84 | 8.31 | 9.88 | 7.25 |
| Active uploads (count) | 62.64 | 59.02 | 62.50 | 57.88 |

Member timings are means over the three writes. Acquisition includes setup and the wait for both locks on the new build. The old measurement covered setup and the single exclusive guard. Store includes any local writer queueing. Client rows show medians of per-run means. The admission and fragment intervals are sequential within an upload and overlap other uploads. Separately computed medians need not add up.

The old per-session mutex allowed only one guarded store per member at a time. The new build averaged **1.53 overlapping store calls on fcstor007 for TCP and 1.85 for RDMA**. Both other members also exceeded one. This is the sum of time spent in `efs_store_put` divided by IOR write time. It includes queued work and does not measure NVMe queue depth. See [members.csv](members.csv) for all three hosts.

With 64 workers and 128 KiB per upload, a full pipeline holds 8 MiB. Completing 2 GB/s requires a mean upload time of at most **4.19 ms** at that concurrency. Ticket admission alone took 6.90 ms on TCP and 6.00 ms on RDMA. This client interval includes generation lookup, ticket bookkeeping, session registration, waiting for a batch sender, and the admission RPC. It cannot separate client waiting from network or server time. A useful next measurement would time the queue and the batch RPC separately in `src/client/put_ticket_owner.c`. The current evidence cannot rule out a metadata or Raft contribution to that interval.

## Storage change and verification

The tested commit was `d730dd5f61234eceae3ea00497f04930670ca450` on `astra/ior-write-path-20261231`, based on `2e4698ec39`. It changes the K331 storage guard, retaining K340’s first-write ordering. No client, protocol, metadata database, Raft or chunk size source changed. This is a private branch measurement. It does not close K331 or include K261.

1. After the existing ticket status check, take a mutex selected by inode, chunk, fragment index and object generation. Ticketed PUTs use export 1. Retries of the same physical fragment wait outside the session lock, then check both durable floors. The 4,096 mutex stripes can occasionally serialize unrelated slots.
2. Take a shared session lock for the floor checks and through root selection and writer completion. On glibc use the nonrecursive writer-preference policy. Other platforms use their native rwlock scheduling.
3. Keep session fencing, stream sealing, recovery cleanup and certificate cache updates exclusive. They wait for all active stores. The delayed-write retirement check and the durability barriers remain in place.

**Storage checks PASS.** The Linux build passed all 13 invocations below. The new concurrency test also passed 50 consecutive local repetitions and separate ThreadSanitizer and AddressSanitizer/UBSan runs. Four local negative controls made the test fail as expected when the shared lock was reverted to exclusive, a busy slot was refused instead of waited for, a wrong shard was checked, or a stream seal used a read lock. Full-suite, live stop-during-PUT, slow-drive and forced concurrent multi-root retry tests were NOTRUN.

**IOR verification PASS.** Each run used a new write mount and a separate verification mount. Each found 16 files of 512 MiB, completed the IOR read and reread, and matched a SHA-256 digest of 64 KiB at the start, middle and end of each file before and after remount. The independent digest samples 3 MiB per run. The first file’s initial eight 64-bit words matched the run signature. Each run recorded 65,536 PUTs with one attempt apiece, no retry pauses, and zero degraded acknowledgements or outstanding tickets at unmount. Each member recorded 196,608 completed fragment stores per transport with zero store errors. All 72 leadership checks on the three endpoints around writes and verification agreed, with both groups on node 1, fcstor007. TCP used `ibs1f0`. RDMA used `mlx5_2` with zero post-setup TCP transfers or violations on the mount. One cumulative telemetry overflow was reported on fcstor005 for RDMA. The throughput clocks, PUT snapshots and independently printed member totals were complete.

## Reproduction · d730dd5f61

This is the D48 / H6 IOR easy workload through one buffered FUSE mount, with 16 file-per-rank writers, 2 MiB transfers and fsync. The server uses the original 128 KiB data chunks, 64 KiB fragments, 2+1 protection, eight writer threads, direct NVMe I/O and 64 GiB per member. Each transport starts with a fresh cluster. Use the original 256 MiB dirty-body limit and 64 MiB drain allowance. The client has 24 available hardware threads, libfuse 3.18.3, Open MPI 5.0.10rc2 and IOR 4.0.0. The MPI deadline is 240 seconds per invocation. Use fresh directories on reserved hosts, an empty owned mount directory, verified mounted writable NVMe slots and free ports.

On the source host, archive `d730dd5f61` with `git archive --format=tar.gz --output=source.tar.gz d730dd5f61 Makefile src include deps scripts tests`. Copy the archive and [instrument.py](instrument.py) to a new private scratch directory. The measured build used the verified `d64164fe8b78` source archive with the 12-file patch `git diff 2e4698ec39 d730dd5f61` (SHA-256 `291dac0ed098625ca1037f77efc0f7b2801594989b4f791eb7dd04fdbb6eb867`). The patched sources matched all 12 files of the commit by SHA-256. Only the disposable server build adds elapsed-time counters via instrument.py (SHA-256 `752d4b8e21ca7163e3a7cb205a770b7f562d3a98e5d1b7078960ac1c6cf569ed`). The client uses the existing optional phase counters.

```sh
set -eu
tar -xzf source.tar.gz
export EFS_GIT_BRANCH=astra/ior-write-path-20261231 EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
export EFS_GIT_ID=d64164fe8b78-lock-291dac0ed098 EFS_GIT_DESCRIBE=d64164fe8b78-lock-291dac0ed098 TMPDIR=$PWD
tests="tests/test_put_seq_floor tests/test_put_storage_fence tests/test_put_stream_sweep tests/test_put_upload_server tests/test_put_orphan_server tests/test_k340_first_write tests/test_k490_member_mark"
timeout 540 make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 efsd efs-fuse efs-mgmt $tests tests/test_ba_upload_retire
for t in $tests; do timeout 40 "$t"; done
for m in put rebuild local-rebuild; do timeout 40 tests/test_ba_upload_retire "$m"; done
for p in tests/test_recovery_seal_race.py tests/test_recovery_stream_sweep.py tests/test_rebuild_local_authority.py; do timeout 60 python3 -B "$p"; done
python3 -B instrument.py
timeout 150 make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 efsd
cc -O2 -std=gnu11 -Isrc/client scripts/soak/put_phase_read.c -o read-phase
```

Set B to the built tree. Use separate screens for the members, mount and MPI process. In member order 007, 008, 005 the endpoints were 172.16.223.61:26341, 172.16.223.62:26342, 172.16.223.59:26343 for TCP. For native RDMA the setup addresses were 10.1.223.61:26341, 10.1.223.62:26342, 10.1.223.59:26343. Set SEED to the first endpoint and LOCAL to the respective joining endpoint. Export EFS_STORE_ROOT to a fresh run child on each member. After formation, move any misplaced group to node 1 with `$B/efs-mgmt raft-step-down "$CURRENT" "$GROUP" 1`. Require two matching views, wait eight seconds, and check `$B/efs-mgmt raft-status "$ENDPOINT"` on all members before and after every write and read.

```sh
# All processes, first tcp and then rdma
export EFS_TRANSPORT="$TRANSPORT" EFS_RDMA_DEV=mlx5_2
# Seed only
$B/efsd --discovery-port 0 --quota 64G --init-cluster "$SEED" "$EFS_STORE_ROOT"
$B/efsd --discovery-port 0 --quota 64G "$SEED" "$EFS_STORE_ROOT"
# Each joiner
$B/efsd --discovery-port 0 --quota 64G --join "$SEED" --listen "$LOCAL" "$EFS_STORE_ROOT"
# Client, for each REP in 1 2 3, with a new MAP and M the owned mount point
EFS_BUF_BUDGET_TRACE=1 EFS_PUT_PHASE_PATH="$MAP" $B/efs-fuse "$SEED" "$M" -f
# Separate client process
P="$M/r$REP/ior0/easy"
mkdir -p "$P"
SIG=$((271828+REP))
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/f" -w -k -G "$SIG"
fusermount3 -u "$M"
# Read the phase map with the original mount PID and an inherited read-only descriptor.
$B/read-phase 3 "$PID" 3<"$MAP"
# Fresh mount, then run the verification command in the separate client process
EFS_BUF_BUDGET_TRACE=1 $B/efs-fuse "$SEED" "$M" -f
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/f" -r -k -G "$SIG" -R
fusermount3 -u "$M"
```

After each set of three checks, verify full protection, send SIGTERM to the owned members, wait for orderly shutdown and check that the listeners are gone. All 12 mounts detached, all six member processes exited cleanly and all four reservations were returned. No stores were removed.

## Build identity and retained evidence

```text
b0ac2f8366c6efc86e37dab28e18b1b1ba87a8601d9fcd13d31decd21ea99072  efsd
5b782719e701a1bf4d35a2880f1e3256e727b616691cd39c7c1e343ff8c8b321  efs-fuse
efaabfe405d2ecc19a74fe1640c4d2a36b371dcaeba0de0d88a3469c7a8a0058  efs-mgmt
dd67da908529a301d1816f1532c7724eb65f9f18f2d66acff41f51216f7b717c  read-phase
b20df0c0312adb685ea396b2a5ce7e61ab7d25db40a31d6782ab1231701cbda0  scripts/evidence/ior/ior_scaling.py
```

The client mounted at `/tmp/efs/mounts/astra2-f3`. Members fcstor007, fcstor008 and fcstor005 used `/data1/04`, `/data1/05` and `/data1/06` respectively. Append `/astra2-f3-20261231/io-lock/128-tcp-ib` or `/astra2-f3-20261231/io-lock/128-rdma-pool`. Each retained 12,884,901,888 bytes per member per transport. Exports retain files under `/r1/ior0/easy`, `/r2/ior0/easy` and `/r3/ior0/easy`. The build and raw evidence are in `/home/erbmi1/orcd/scratch/efs/astra2-f3-lock-build-20261231` and `/home/erbmi1/orcd/scratch/efs/astra2-f3-lock-20261231`. Client events SHA-256 `907b2a3ab976c5e053662e96188c7767c233199fb09b8503e330b547d6834219`.
