# Three-member IOR suites

**PASS for all 24 timed phases.** The branch gained 35.6% on TCP easy writes and 29.8% on RDMA easy writes relative to the December 31 comparison. The two write medians are within 1 MiB/s of each other. Both are about 1.00 GB/s. That is half the 2 GB/s goal. This compares whole builds. Several client, protocol, and server changes separate them.

## End-to-end MiB/s

For every row, members fcstor007, fcstor008 and fcstor005 were exclusive with both leaders on fcstor007. The separate mount on **shared fcstor003** had K380 six-member TCP private reclaim journal loss and replay plus round 2 consolidation builds, checks and private clusters (up to eight build jobs). The historical mount on the same host shared with K380 and an eight-job build and unit tests. The suite saw one to six other matching command lines at current IOR boundaries, versus zero to one historically. This is evidence of concurrent activity, not a CPU usage measurement.

| Transport | Phase | Baseline median | Current runs 1 / 2 / 3 | Current median | Change |
|---|---|---:|---:|---:|---:|
| TCP Ethernet | easy write | 704.08 | 977.6 / 954.8 / 955.0 | 954.98 | +35.6% |
| TCP Ethernet | easy read | 2,504.05 | 2543.3 / 2504.4 / 2503.7 | 2,504.41 | +0.0% |
| TCP Ethernet | hard write | 39.53 | 44.1 / 39.7 / 72.3 | 44.07 | +11.5% |
| TCP Ethernet | hard read | 420.14 | 460.7 / 443.0 / 627.3 | 460.69 | +9.7% |
| RDMA | easy write | 735.60 | 966.0 / 954.7 / 933.0 | 954.71 | +29.8% |
| RDMA | easy read | 5,395.32 | 6216.6 / 5777.7 / 6725.2 | 6,216.58 | +15.2% |
| RDMA | hard write | 40.44 | 55.5 / 54.5 / 67.3 | 55.52 | +37.3% |
| RDMA | hard read | 933.90 | 826.4 / 1074.6 / 1000.0 | 999.96 | +7.1% |

These are medians of three fresh clusters per transport. The timer spans MPI launch to exit. [comparison.csv](comparison.csv) includes both clocks and every baseline and current repetition. [full.csv](full.csv) ties each timed phase to its cluster, terms, and process counts. The small TCP easy read change rounds to zero. Hard write spreads are large. No substitution or trimming was used.

The historical report is Git commit `60acfbdd40a673ecde27c464635bb1387abe206c` at `review-20261217/out/astra2-full-efs-three-20261231/matched-tcp-rdma/runs.csv`, source `d64164fe8b783178f4e4802340f034339c92d290`. TCP used Ethernet on both sides. TCP over InfiniBand is a separate targeted experiment.

## Verification

All 24 IOR commands reported their summaries and finished. All 24 direct warm-ups passed. We verified 288 before and after member status checks across the two groups and all workload phases, stable terms within each cluster, 36 initial and final health replies, full protection, 18 mounts and clean detachments, 18 orderly member exits and 1,372 IOR mount RDMA counter lines with zero post-setup TCP bytes or violations. Some member telemetry queues reported overflow. The reported rates come from the launcher and IOR logs. These timed reads use ordinary IOR reads. Full data verification is a separate step in the targeted runs.

## D48 / H6 reproduction

Use a fresh checkout or unpacked Git archive of `31dfb330cdfd6f22dc69998ff6130502fe5cba42` from `astra/ior-write-path-20261231`. This is the same product code as `8e1d213b45da`. In the measured build the checked archive of d64164fe8b78 received the exact Git diff, with changed source SHA-256s verified before the build. No timing patches were applied. These are the build commands on fcstor003.

~~~sh
export EFS_GIT_BRANCH=astra/ior-write-path-20261231 EFS_GIT_ID=31dfb330cdfd EFS_GIT_DESCRIBE=31dfb330cdfd
export EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3" TMPDIR="$PWD"
cc -O2 -std=gnu11 -Isrc/client scripts/soak/put_phase_read.c -o read-phase
timeout 450 make -j3 libefs.a
timeout 540 make -j3 efsd efs-fuse efs-mgmt efs-bench
./efs-bench --meta-fill check
sha256sum efsd efs-fuse efs-mgmt efs-bench read-phase scripts/evidence/ior/ior_scaling.py >binary.sha256
~~~

The launcher checks binary.sha256 on every host. The phase reader is part of this shared manifest and is unused in the timed suite.

~~~
f40e54b7a7882eb6c5e3ee350d657a9c32ff7464379ae000e89cb235b5f760b9  efsd
4e404b3aaacc3442bbd0f5fdb5cb83d1218c62b9ee6dd53a8ac68507658e7a2a  efs-fuse
db04fc61b854e0ec77dd9d0d15c9d05d0c85991804aa4e4676709e0b22442490  efs-mgmt
67ea391853a60d7e6726279f8f93491dc7328ced3f24459f629067b9c508112a  efs-bench
dd67da908529a301d1816f1532c7724eb65f9f18f2d66acff41f51216f7b717c  read-phase
b20df0c0312adb685ea396b2a5ce7e61ab7d25db40a31d6782ab1231701cbda0  scripts/evidence/ior/ior_scaling.py
~~~

Reserve the four hosts through the tracker. Require active mlx5_2 port 1 on each, a 24-CPU client, an empty unmounted /tmp/efs/mounts/astra2-f3 on fcstor003, and free ports 26351 through 26353. Each server has an AMD EPYC 7402P, Linux 5.14.0-687.39.1.el9_8 and local 4 KiB XFS on NVMe. Use one fresh 64 GiB store at SLOT/astra2-f3-20261231/RUN/LEG per member per leg, only on the verified mounted and writable slot. The servers use normal 2+1 protection, 128 KiB chunks, 64 KiB data fragments, eight writers and direct I/O with a 4 KiB record. FUSE is buffered.

| Member | Endpoint | Slot | Device |
|---|---|---|---|
| fcstor007 | 10.1.223.61:26351 | /data1/04 | nvme7n1 |
| fcstor008 | 10.1.223.62:26352 | /data1/05 | nvme6n1 |
| fcstor005 | 10.1.223.59:26353 | /data1/06 | nvme2n1 |

Under ~/orcd/scratch/efs use fresh sibling build and run folders. The measured RUN is `astra2-f3-p25-f01-0101`, build RUN-build. In RUN, copy config.py and server.py from the adjacent ior-rpc-split evidence directory and full_driver.py from ior-storage as driver.py. Create one empty HOST directory and empty HOST.steps file for each host. Write settings.py, substituting the fresh names.

~~~python
legs=['128-tcp-1', '128-rdma-1', '128-rdma-2', '128-tcp-2', '128-tcp-3', '128-rdma-3']
settings={}
reps=3
mixed=0
name='astra2-f3-p25-f01-0101'
build='astra2-f3-p25-f01-0101-build'
~~~

In screens, from each member's HOST directory run `python3 -Bu ../server.py`. Wait for three ready markers. From fcstor003's directory run `python3 -Bu ../driver.py`. Capture run.out, run.err and run.exit for each. The launcher pins both leaders and settles for eight seconds. It runs the original direct 128 MiB write and read pair with 4 MiB I/O for one then eight workers. If other matching command lines are present it waits up to 120 seconds. Use IOR 4.0.0 with Open MPI 5.0.10rc2.2605121430 on fcstor003. The unchanged ior_scaling.py runs 16 local ranks, one mount and a 1,800-second deadline per phase.

~~~sh
# Each command uses mpirun -n 16 and the harness environment.
M=/tmp/efs/mounts/astra2-f3/ior0
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$M/easy/f" -w -k
# Remount before the read.
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$M/easy/f" -r -k
mpirun -n 16 ior -a POSIX -e -i 1 -t 47008 -b 47008 -s 4000 -o "$M/hard/f" -w -k
# Remount again.
mpirun -n 16 ior -a POSIX -e -i 1 -t 47008 -b 47008 -s 4000 -o "$M/hard/f" -r -k
~~~

The driver unmounts after each leg and signals the supervisors to terminate only their own members. Require all four supervisors to exit zero, check the orderly shutdown messages and release the reservations after the series. Leave the stores in place. Raw logs remain under RUN/HOST/LEG on scratch. SHA-256 of RUN/fcstor003/events.jsonl is `847cf1c5b991854a75fdbfb02d8234f06a4e088f02ad739f07a7cf913db45764`.
