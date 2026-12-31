# Reproducing the IOR easy write investigation

**The 33 write trials used one FUSE mount at a time and one full EFS member per host.** The three exclusive members were fcstor007, fcstor008 and fcstor005. The mount ran separately on shared fcstor003. The tracker also listed a K380 six-member TCP journal loss and replay test and a build of up to eight jobs and unit tests of twelve EFS joins. All rates below share this caveat.

## Source and setup

This follows the D48 / H6 IOR easy workload with three physical members and tests the K13 PUT path. The base is `d64164fe8b783178f4e4802340f034339c92d290` on astra/meta-105. The three measurement builds used the same archive as the original paired benchmark on branch astra/tcp-rdma-20261231 at 60acfbdd40. The private test branch is `astra/ior-write-path-20261231`. The build generator edits disposable copies only. Its SHA-256 is `fe471bea4e896b27e36460fdeae668d23507b967518fafb9c1c85e4e855d7419`. The client used private libfuse 3.18.3, Open MPI 5.0.10rc2 and IOR 4.0.0. All builds were made on fcstor003. The client had 24 available hardware threads. IOR used buffered POSIX I/O through FUSE. The three members used local NVMe drives, with direct I/O enabled.

Use an empty directory on the build host for each geometry, new verified stores on local drives, distinct runs, tracker reservations, free ports and an owned empty FUSE directory. The three builds, including management tools, need to be run separately on their own stores. No existing cluster should be opened with these experiments.

```sh
# On the source host, in the EFS repository
git archive --format=tar.gz --mtime=@1798728089 --output=source.tar.gz 1a483d8e35749c6ada8392ac51a8e92aa4354950 Makefile src include deps scripts tests
# In the private ORCD scratch folder containing source.tar.gz and trial.py
echo '38db280bafe18b5c8f3925924c258315d9d8871ee3ba7942731845b1fbc27f5d  source.tar.gz' | sha256sum -c -
export EFS_GIT_BRANCH=astra/ior-write-path-20261231 EFS_FUSE_PREFIX=$HOME/efs/libfuse/3.18.3
for k in 128 1024 2048; do
  mkdir "$k" && cd "$k" || exit 1
  tar -xzf ../source.tar.gz
  python3 -B ../trial.py "$k" || exit 1
  export EFS_GIT_ID="d64164fe8b78-io-$k-fe471bea4e" EFS_GIT_DESCRIBE="d64164fe8b78-io-$k-fe471bea4e" TMPDIR=$PWD
  timeout 540 make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 efsd efs-fuse efs-mgmt || exit 1
  cc -O2 -std=gnu11 -Isrc/client scripts/soak/put_phase_read.c -o read-phase
  sha256sum efsd efs-fuse efs-mgmt read-phase scripts/evidence/ior/ior_scaling.py >binary.sha256
  cd ..
done
```

The archive command pins the timestamp of the measured source tree so its digest can be reproduced. The producer clock uses CLOCK_MONOTONIC. The client uses the existing PUT phase counters. The server adds timers around ticket status, pre-lock work plus waiting, floor checks, the guarded interval and the store call. The timer for the guarded interval starts just after the mutex is acquired and ends just before unlock. The counters are added after unlock, then printed at normal process exit. All samples use the same instrumentation.

The larger units change the compile-time data geometry for all processes. Metadata pages stay at 128 KiB. The client uses 32 MiB slabs throughout, allocates the three temporary byte-ownership bitmaps off stack when needed and reserves one parity buffer per worker. All clients have 64 PUT workers, a 256 MiB dirty-body hard limit and 512 MiB of drain headroom, up from the original 64 MiB to accommodate larger scratch allocations. Both a copy and its parity buffer for all 64 workers fit even at 2 MiB. The temporary bitmaps use separate heap allocations outside the normal pool accounting. These are experimental memory settings. The 128 KiB rows control for the instrumentation, buffer changes and higher drain budget.

## Checking the results offline

Run `python3 -B check.py` in this directory. It recomputes the medians and 2 GB/s verdicts from the CSV files. It also checks the three repetitions of each measurement, one fragment per member per upload, the time spent holding the session mutex, and IOR phase volume. The two CSV files contain per-write and per-member summaries. Each member record covers all three repetitions.

## Execution · d64164fe8b78

Use [trial.py](trial.py) only on the disposable archive above. The workload uses the IOR easy write and read commands from `scripts/evidence/ior/ior_scaling.py`. Use one run of the commands below per repetition. Validate the identity of the build on each host with `sha256sum -c binary.sha256`. After detaching the write mount, open the retained PUT map and run `$B/read-phase FD PID` with its inherited numeric file descriptor and the original mount PID. Keep the member logs until the exit summaries are available. Record the network controls by subtracting each device’s `/sys/class/net/DEVICE/statistics/tx_bytes` before mpirun from its value after mpirun.

Each configuration used new stores with a 64 GiB quota per member, normal 2+1 protection and direct storage I/O. All hosts used mlx5_2 for native RDMA, with TCP for setup. The endpoints in host order were 10.1.223.61:26331, 10.1.223.62:26332, 10.1.223.59:26333. TCP over IPoIB used 172.16.223.61, .62 and .59 at those same ports. Each cluster initialized and joined once, then took three consecutive measurements in separate export directories with fresh mounts. Both groups were moved to node 1 on fcstor007 if needed. The controller required agreement on leadership, terms and voters, waited eight seconds, then checked all three endpoints before and after the write and readback. All 396 endpoint replies around the 33 writes and 33 checks agreed on leader placement and on terms within each cluster. The CSV timestamps give the order. The three principal builds used only the following differences from the base tree.

| Files | Purpose |
|---|---|
| `include/efs/common.h` | Set the default data chunk size for the 1 and 2 MiB builds. |
| `src/client/bufpool.c` and `src/client/write.c` | Keep slab bytes constant and move the three temporary range copies off stack. |
| `src/server/put_fence.c` and `src/server/put_upload.c` | Time the existing store path without changing its ordering. |

The following commands show the underlying operations. Use separate screens for the running daemons, FUSE and the IOR job. For a misplaced leader, run `$B/efs-mgmt raft-step-down "$CURRENT" "$GROUP" 1` on the current leader endpoint, where GROUP is 0 or 2, and verify the new placement with `$B/efs-mgmt raft-status "$ENDPOINT"` on all members before continuing.

```sh
# Use the matching B build, EFS_TRANSPORT=tcp or rdma and EFS_RDMA_DEV=mlx5_2.
# EFS_STORE_ROOT is a fresh private child of the verified local slot.
# W is empty for the normal eight writers, or "--writers 0" for inline.
$B/efsd --discovery-port 0 --quota 64G $W --init-cluster "$SEED" "$EFS_STORE_ROOT"
$B/efsd --discovery-port 0 --quota 64G $W "$SEED" "$EFS_STORE_ROOT"
# On each of the other two members
$B/efsd --discovery-port 0 --quota 64G $W --join "$SEED" --listen "$LOCAL" "$EFS_STORE_ROOT"
# Client, with run-specific P on the export, a fresh MAP per write and SIG 271829, 271830 or 271831
export EFS_DCACHE_DRAIN_BYTES=536870912 EFS_BUF_BUDGET_TRACE=1
EFS_PUT_PHASE_PATH="$MAP" $B/efs-fuse "$SEED" "$M" -f
# Separate client process
mkdir -p "$P/ior0/easy"
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/ior0/easy/f" -w -k -G "$SIG"
fusermount3 -u "$M"
# Remount with the same transport, without the PUT map. Run read and reread checks.
$B/efs-fuse "$SEED" "$M" -f
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/ior0/easy/f" -r -k -G "$SIG" -R
fusermount3 -u "$M"
```

After the third remount check for a configuration, send SIGTERM to its three supervised member processes, wait for orderly exit and check that each listener is gone. Release the reservations when the final supervisors have exited.

Each MPI invocation had a 240-second deadline. The harness required a zero exit, IOR summary, byte total, finish line and no harness complaints. Each fresh mount found 16 files of 512 MiB each. The controller separately compared a SHA-256 digest of 64 KiB from the start, middle and end of each file across unmount and remount. The digest samples 3 MiB per trial. The IOR reread is a consistency check. Neither test covers crash recovery or small random updates. All measurements keep fsync enabled. The `foreign_start` and `foreign_end` columns count process command lines matching the IOR harness filter at the start and end of a write and verification pair. Counts ranged from 0 to 6 in the initial series and 4 to 8 in the network series. These counts do not measure activity or attribute traffic. PMIx warned about unavailable optional compression.

Every write mount logged a single session UUID. All 66 mount logs showed zero outstanding tickets at exit, no degraded acknowledgements and no requests of 30 seconds or more. The sums in each member’s exit report matched the client PUT count for that configuration. All final status checks reported three members up, full protection and zero degraded chunks or segments. Native RDMA mounts showed zero post-setup TCP transfers and zero violations.

## Retained paths and checks · d64164fe8b78

Members fcstor007, fcstor008 and fcstor005 used `/data1/04`, `/data1/05` and `/data1/06`, respectively. Append `/astra2-f3-20261231/io-easy/CASE` for the primary series or `/astra2-f3-20261231/io-ib/CASE` for the network controls. The table uses the final efs-mgmt status byte counts. Each export retains `/r1/ior0/easy`, `/r2/ior0/easy` and `/r3/ior0/easy`.

| Case | fcstor007 bytes | fcstor008 bytes | fcstor005 bytes |
|---|---:|---:|---:|
| 1024-rdma-pool | 12,884,901,888 | 12,884,901,888 | 12,884,901,888 |
| 1024-tcp-pool | 12,884,901,888 | 12,884,901,888 | 12,884,901,888 |
| 128-rdma-inline | 12,884,901,888 | 12,884,901,888 | 12,884,901,888 |
| 128-rdma-pool | 12,884,901,888 | 12,884,901,888 | 12,884,901,888 |
| 128-tcp-inline | 12,884,901,888 | 12,884,901,888 | 12,884,901,888 |
| 128-tcp-pool | 12,884,901,888 | 12,884,901,888 | 12,884,901,888 |
| 2048-rdma-pool | 15,089,008,640 | 15,089,008,640 | 15,089,008,640 |
| 2048-tcp-pool | 15,769,534,464 | 15,769,534,464 | 15,769,534,464 |
| 1024-tcp-ether | 12,884,901,888 | 12,884,901,888 | 12,884,901,888 |
| 1024-tcp-ib | 12,884,901,888 | 12,884,901,888 | 12,884,901,888 |
| 128-tcp-ib | 12,884,901,888 | 12,884,901,888 | 12,884,901,888 |

All 66 mounts at `/tmp/efs/mounts/astra2-f3` detached. Every member exited normally after SIGTERM from its own supervisor, which checked the listener was gone. All four tracker reservations were returned. No store was deleted.

Shared evidence is in `/home/erbmi1/orcd/scratch/efs/` under `astra2-f3-io-20261231` and `astra2-f3-ioib-20261231`. Each contains per-host directories, server logs, controller output, client phase snapshots, IOR output, mount logs, status checks and the events file on fcstor003. The builds are under `astra2-f3-io-build-20261231`. Initial event log SHA-256 `d5c55c1711a75dc89fb8d2615d7e8be234eaaff826371d283e896acb544b4204`. Network event log SHA-256 `d24f405847c8c889b587f6e0ded0f45ecb72d693a7c375bed34c40c69593d9fb`.

## Binary identity

The IOR SHA-256 was `5b4858343216942033a053921b2a9c8ffb011433bac55771f3666cfdb442c9e7`. The IOR harness SHA-256 was `b20df0c0312adb685ea396b2a5ce7e61ab7d25db40a31d6782ab1231701cbda0`. The following SHA-256 values are grouped by data chunk size in KiB.

```text
128 42a8526f54f4bdfa360f6fc2c60625739ebebbaf74adb87543ba667d4dfb807b  efsd
128 e9e7c921bc87a0703073aa29ebf404e27238db7322aba9bc25ca205c1cb23276  efs-fuse
128 d9d577801692d8de0f70bb7cb832d084a7f1d92d46f4961e987feee93ba52cbd  efs-mgmt
1024 15e89ecc4932907e1edaa49c4d6e531103bef1e9e95e3ec51b079d6b4251e090  efsd
1024 2a786d462677a82bab8e45756b79398d225974e5cdf42cbd6b628261223665cd  efs-fuse
1024 9f095f0e0d2cd6a526495b60bfdbd9ce43ca69d382566f2946aba41d645cad9e  efs-mgmt
2048 d7634a3e17d98fdfffa6cf430d324eba69d269f6480e18d9e328243aae2cdc69  efsd
2048 6602f002065643fe727fdbebc8be6f7035a40af9753114c6b099759e0d99614a  efs-fuse
2048 49378a6f6eecce0e5dd5570d43596f262942a2c071dea94c646e170fb59f61e4  efs-mgmt
```
