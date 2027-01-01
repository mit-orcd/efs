# Reproducing the slot 09 slowdown and client trials

## Matched runs

Follow the [three-member replay procedure](../ior-resume/methods.md) for each revision. Start with fresh tracker reservations for performance on fcstor007, fcstor008, fcstor005 and a separate mount on fcstor003. Record any shared activity. Verify mlx5_2 port 1 active on all four, the port range free, routes to all peers, correct writable XFS mounts with at least 128 GiB free on each numbered slot and a free, empty FUSE mount point. Use the normal unprivileged ORCD user and shared scratch for builds and logs. Only the fresh run directories under `/data1/09/astra2-f3-20261231` may hold stores. Do not walk, retire, clean or reuse other stores.

All four suites use the same **a02** production recipe. Use the opening, default, 512 MiB and closing order in results.md. The measured runs reused each build for two suites. Choose a different unused prefix per revision. In a repository on shared scratch, let `E` point at this report directory. Set `REV` to a full commit from results.md and run the following on fcstor003.

~~~sh
cd "$HOME/orcd/scratch/efs"
TAG=a02
RUN="$PREFIX-$TAG"
python3 -B "$E/../ior-resume/stage.py" "$TAG" "$PREFIX" --stage --rev "$REV"
cp "$E/device.py" "$RUN/device.py"
~~~

For the opening suite leave the staged driver unchanged. For the two default repeats (a04 and a06) add the pre-unmount RSS sample. For a05 append `--tuned` to the configure command. That flag changes only the mount process, setting EFS_DCACHE_BYTES=268435456 and EFS_DCACHE_HARD_BYTES=536870912 and logging the hard limit once at startup. The direct efs-bench control keeps its normal environment.

~~~sh
python3 -B "$E/configure.py" "$E/../ior-resume/full_driver.py" "$RUN/observed.py"
cp "$RUN/observed.py" "$RUN/driver.py"
~~~

Use the added sampler in every arm. It adds process counters and read sectors, discards and temperature when available. A temperature field left empty means unavailable. Each sample reads only the device that backs the store and the owned daemon. Confirm `sha256sum -c binary.sha256` inside the build directory. Deploy the three supervised servers, then the driver, and check completion per the linked procedure. One active cluster at a time. No drop-caches, discard, firmware, mount flag, device setting or privilege changes. The original builds used git content checked against the revision, libfuse 3.18.3, make -j3, no PUT diagnostics. IOR SHA-256 was `5b4858343216942033a053921b2a9c8ffb011433bac55771f3666cfdb442c9e7`.

The driver runs RDMA first on mlx5_2 and TCP over IB second on ibs1f0. Node 1 on fcstor007 leads groups 0 and 2. Reject changed leadership or terms at benchmark boundaries, failed mounts, missing counters, fallback traffic, data mismatches or incomplete shutdown. The seed uses port 26351, followed by 26352 on fcstor008 and 26353 on fcstor005. All members use 64 GiB quotas, default eight writers, 2+1 erasure coding and direct fragment I/O. The separate client mounts on `/tmp/efs/mounts/astra2-f3`. IOR issues POSIX calls without its O_DIRECT flag. EFS sets FOPEN_DIRECT_IO on these files, bypassing the kernel file cache.

Each of three iterations per transport uses Open MPI 5.0.10rc2, IOR 4.0.0, 16 ranks, one iteration per invocation, POSIX, -e, -k and a signature of 271828 plus the repetition number. Run write and read separately with a new mount before each read. Easy uses -F -t 2m -b 512m, 8 GiB total. Hard uses a shared file, -t 47008 -b 47008 -s 4000, 3,008,512,000 bytes. The deadline is 1,800 seconds per IOR phase. Verify every byte against its expected rank and signature after the timed reads. Keep direct 1- and 8-worker benchmarks and one mixed run per transport in full comparisons. Primary rates use total bytes divided by harness elapsed time including process launch. IOR phase rates are also retained. Throughput comparisons use medians of three wall rates with equal weight.

## Device and queue controls

Before testing, run `bash devinfo.sh` and `bash io-policy.sh` on each reserved member. For the separate local write control, stop all test members and unmount first. Use the fresh allowed name ending in b for a replay, on each member. The name ending in a was used originally. Each test needs its own empty scratch directory. The test itself exclusively creates the local directory on the verified mount. If the name already exists, choose a new run suffix in the script and command together.

~~~sh
name=astra2-f3-slot09-20270101b
host=$(hostname -s | cut -d- -f1)
base="$HOME/orcd/scratch/efs/$name"
mkdir -p "$base"
mkdir "$base/$host"
cd "$base/$host"
python3 -B "$E/localio.py" "$name" >local.jsonl
~~~

The script tests only new ordinary files. It times aligned O_DIRECT writes, including file creation on the one-file-per-fragment cases, then closes and rereads the content directly. It never overwrites the raw device. These tests do not establish durable filesystem throughput. They exclude EFS, the network and the IOR client. Compare rates with the device counters, including background host activity. Whole-device block time includes queueing. It is not a NAND measurement.

For the writer controls use the production a02 binaries, [pair driver](../ior-resume/pair_driver.py) and [member supervisor](../ior-resume/server.py) with one new cluster per transport per setting. The p03 legs are `128-rdma-alt857-prod2` then `128-tcp-alt857-prod2-ib` and leave writers unset. For p04 substitute all4, all2 and all8 for alt857, in that order, and set the corresponding --writers value for all members. Always use one build across client and members, three repeats, zero mixed runs in these controls. The client driver unmounts before the member supervisors request orderly shutdown. Confirm every exit and mount state before returning holds. Retain stores at release.

## Analysis

Run `../ior-resume/extract.py` once on each complete series folder and `../ior-resume/compare.py` on its two CSVs. Run `phases.py` on series folders for the device and traffic breakdown. Use `verify.py` and `measure.py` on p03 and p04 for the writer controls and `screen.py` on the shorter comparisons. Inputs are series folders containing settings, host assignments and a collected evidence subdirectory. The [previous procedure](../ior-resume/methods.md) describes the collection layout. Use the arm order and memory limits in [screening.md](screening.md) to replay tuning. [screen_driver.py](screen_driver.py) runs one repetition of all four IOR phases, skips direct and mixed controls and records pre-unmount peak RSS. Its settings name both transport legs for each arm, using ref1 for the defaults, ref2 for 768/1024 MiB, ref3 for 1536/2048 MiB, ref4 for 3072/4096 MiB, ref5 for 256/512 MiB and ref6 for 64/128 MiB. Each leg maps to the build named in identities.csv. The final comparison needs only committed sources. Unselected experiments are diagnostic, with their candidate.patch files retained in shared scratch under the named build directories. Run `onset.py` on the previous r05, a02, p01 and p02 evidence directories and `recovery.py` with the preflight, direct-control output and the p02 and p03 evidence directories to estimate idle time. Device windows include complete samples strictly within each phase, at about 100 ms intervals. Short read windows lose proportionally more edge data than write windows. Network totals are interface counters, so they also include unrelated traffic on the shared mount.


## Build and verification records

[identities.csv](identities.csv) lists revision, binary, driver, member launcher, event and manifest SHA-256 identities. The shared scratch root is `~/orcd/scratch/efs`. The remote column names the run under that root. Each host has its own subdirectory. The build column names the sibling build directory. The local test ran under `astra2-f3-slot09-20270101a`. Earlier run IDs r05, a02, p01 and p02 use the same `astra2-f3-rsm-<id>-0101` naming. Keep these raw captures outside Git. The corresponding local controller capture hashes are listed below.

| Input | SHA-256 |
|---|---|
| Member preflight | `b9b77f2827fc956bc48fa7f77bfff4f6d0e457f50b953c6df02287182c5c2051` |
| PCIe and cgroup inspection | `ba46ea8f2890d338a412c2aac1adccb8e032a3e3b13c5e730333b2d8ea1cfa72` |
| Direct XFS matrix | `63084cf2c057f641ef35798589a763427a81f57a321333b3aa46192019abe94f` |

The following focused Python checks ran against the selected Linux revision. Use `--test test_NAME` for each in the staging command, or run them individually from a production build with libefs.a. No daemon fixture is needed for these tests. The integrity test uses real TCP framing over socket pairs and local RDMA endpoints.

~~~sh
for test in pressure_cohort client_memory k171_reclaim_count k274_lazy_load \
  put_pool_budget get_pool_budget get_pool_startup k401_prefetch k401_stale_image \
  read_refs_window k262_rw_span k473_read_path get_pair_readiness get_integrity \
  u1_owned_write k257_rolling_flush k474_bound_unit k185_read k170_open_flush \
  k490_truncate_unread flush_foreign_put_fail write_acceptance_gate rdcache_steal \
  k559_read_retry make_test_recipe
do
  timeout 180 python3 -B "tests/test_$test.py" || exit 1
done
~~~
