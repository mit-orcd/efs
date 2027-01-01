# Replaying the 128 KiB storage profiles

Use [full.md](full.md) for the D48 / H6 workload's four-phase history, topology, Linux, mount, quota, preflight, build prerequisites and full-suite commands. The targeted profiles use the same product commit `31dfb330cdfd6f22dc69998ff6130502fe5cba42` and private disposable builds. No patches to Raft or the metadata database are needed. The patches here are experiments, outside the build. The effective binary hashes are in [builds.csv](builds.csv). The uninstrumented confirmation uses the exact binaries in [full.md](full.md).

For all trials fcstor007, fcstor008 and fcstor005 are exclusive. The shared fcstor003 mount carried K380 six-member TCP private reclaim journal loss and replay (K). Early measurements also shared with consolidation round 2 builds, checks and private clusters up to eight jobs (C). The last tracker sample before a write determines its labels. The first sample without C was at 03:06:32 UTC on January 1, 2027. The other workers' exact start and stop times are unknown.

## Build

Reserve these hosts through the tracker first. Use only fresh RUN names, active mlx5_2 on all four and an empty, unmounted, writable /tmp/efs/mounts/astra2-f3 on fcstor003. Require free ports 26351–26353, the 10.1.223.61/62/59 Ethernet route on ens10f0np0, and the 172.16.223.61/62/59 IPoIB route on ibs1f0. The launcher verifies the selected route at each leg. The current IOR 4.0.0 build is under ~/efs-tools/ior-4.0.0-ompi/bin. Require Open MPI 5.0.10rc2.2605121430 at /usr/mpi/gcc/openmpi-5.0.10rc2.2605121430. Use ~/orcd/scratch/efs as the parent for code, binaries, runs and results. Keep all backing stores exclusively on the designated writable XFS mounts.

In a checkout containing this evidence set E to this directory's absolute path. Export the measured tree using `git archive 31dfb330cdfd6f22dc69998ff6130502fe5cba42`. Unpack an independent copy into each fresh PREFIX-VARIANT-build on scratch. Choose a short new prefix beginning with astra2-f3-. First build f01 per full.md. For each other variant below, run in that variant's unpacked directory on fcstor003. Use one build at a time, with no timed jobs running. The lab used the same checked phase reader and pre-build Git delta as the uninstrumented suite.

~~~sh
set -eu
export EFS_GIT_BRANCH=astra/ior-write-path-20261231 EFS_GIT_ID=31dfb330cdfd EFS_GIT_DESCRIBE=31dfb330cdfd
export TMPDIR="$PWD" EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3"
cc -O2 -std=gnu11 -Isrc/client scripts/soak/put_phase_read.c -o read-phase
case "$VARIANT" in
  q01) set -- ;;
  ready|balance|align|w192|w256) set -- "$VARIANT" ;;
  combine) set -- balance ready align ;;
  *) exit 2 ;;
esac
for edit in "$@"; do
    patch -p1 --batch --fuzz=0 < "$E/experiments/$edit.patch"
done
timeout 450 make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 libefs.a
for edit in "$@"; do
    case "$edit" in
      balance)
        timeout 180 make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 tests/test_writer_routing tests/test_k393_clock_writer
        timeout 120 ./tests/test_writer_routing
        timeout 120 ./tests/test_k393_clock_writer
        tests=test_k457_eio_unit ;;
      ready|w192|w256) tests="test_put_pool_budget test_k171_ticket_wait test_k531_superseded_puts" ;;
      align) tests="test_rdma_handler_alignment test_node_left_refused" ;;
    esac
    for t in $tests; do timeout 180 python3 -B "tests/$t.py"; done
done
python3 -B "$E/../ior-session-lock/instrument.py"
python3 -B "$E/store_probe.py"
timeout 540 make -j3 EFS_PUT_PHASE_DIAGNOSTICS=1 efsd efs-fuse efs-mgmt efs-bench
./efs-bench --meta-fill check
sha256sum efsd efs-fuse efs-mgmt efs-bench read-phase scripts/evidence/ior/ior_scaling.py >binary.sha256
~~~

The lab retried temporary test directory removal on NFS ENOTEMPTY for up to six seconds. It used the original contextual candidate diffs. Their digests in builds.csv identify the patches in the raw evidence. The zero-context diffs in experiments/ reproduce the same edited files on the stated source. Linux tests precede the timing edits and must pass without NOTRUN. No profile code enters a normal build.

## Run

On the original volumes use slots 04, 05 and 06 in member order. Alternate slot 09 maps to nvme3n1, nvme8n1 and nvme3n1 on those separate hosts. Validate each volume and the parent directory before use. Only create the owned run tree under /data1/NN/astra2-f3-20261231. Keep at least 128 GiB free on each store mount. Use one new 64 GiB store per member per leg. Each leg has one binary set on all hosts, three fresh write mounts, three distinct 8 GiB filesets, and a remount for each verification. Both leaders stay on fcstor007. RDMA uses Ethernet setup and native mlx5_2 data. TCP uses IPoIB. No durability setting changes.

From the scratch parent, for each tag in order, run `python3 -B "$E/stage.py" "$TAG" "$PREFIX"`. Run each tag to completion before the next. In screens start the member supervisors and then the client using the [full-suite launch procedure](full.md). A replay uses new names and sequential launches. The original ran each name under astra2-f3-p25-TAG-0101, with builds astra2-f3-p25-VARIANT-0101-build. Some supervisors were prepared early and explicitly waited for the preceding capture. The driver runs RDMA first and IPoIB second in every pair.

| Tag | Paired rounds | Variable |
|---|---:|---|
| q01 | 6 | Default 8, fcstor008 at 16 then 32, all inline, all 16, default 8 again |
| q02 | 4 | fcstor008 at 4, reset to 8 and move 008 to 09, move 005 too, restore original slots |
| q03 | 6 | Slot 09 on all three. Default, ready, balance, align, combine, default |
| q04 | 4 | Slot 09 on all three. Default, w192, w256, default. Add one mixed check per leg |
| p05 | 2 | Uninstrumented f01 build, original slots then 09 on all three |

ref9 is a closing label for the default of eight writers. alt857 and alt758 both place all three stores on slot 09. ready releases the reservation on client worker resumption. balance selects the shortest observed busy writer line when no slot is free. align aligns TCP PUT data for direct I/O. combine uses these three edits. w192 and w256 each raise the original reservation and admission-slot bounds together, with no other edits. The production bound is 128, and all builds have 64 client workers.

IOR uses a 240-second limit per invocation. For each repetition i from 1 to 3, run the following with the selected build and environment established by driver.py. The production driver omits diagnostics. Remount between commands and detach afterward.

~~~sh
P=/tmp/efs/mounts/astra2-f3/r$i/ior0/easy
SIG=$((271828+i))
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/f" -w -k -G "$SIG"
# After remount
mpirun -n 16 ior -a POSIX -F -e -i 1 -t 2m -b 512m -o "$P/f" -r -k -G "$SIG" -R
~~~

Require all 16 sizes, the IOR summary, a clean full read check, the expected signature header, matching sampled hashes across remount, zero outstanding tickets and zero degraded acknowledgements. Require stable leaders and terms across all phase boundaries, full final protection, zero RDMA violations or post-setup TCP, and zero process exits. The mixed check uses ../ior-rpc-split/mixed.py. It runs six 128 MiB writers at 64 KiB, 128 KiB and 1 MiB, three concurrent readers, a copy, and a synchronized overwrite/read pair on another file. Each run has 128 fsyncs and checks all 12 files after remount.

## Measure and retire

The probe adds a bounded per-process collector to the disposable server. It links the submitting thread and slot worker through the synchronous writer job, times the system calls with CLOCK_MONOTONIC and samples write and open CPU via CLOCK_THREAD_CPUTIME_ID. It emits aggregates by session and 100 ms windows at shutdown. Queue time includes slot selection, waiting for a free slot and scheduler wakeup. Service includes open, data writes, finish, foreground durability enrollment and any throttling. Return covers the interval from worker completion to efs_store_put return. Background barriers are linked by root and sequence, counted separately, and can overlap many fragments. Device samples cover each session between bracketing 100 ms observations of /sys/dev/block/MAJOR:MINOR/stat. They include all IO on the volume.

Keep logs in RUN/HOST/LEG and RUN/fcstor003/events.jsonl. Save member.log or selected launch, shutdown and PUT_NS lines prefixed per log by `@ HOST/LEG/member.log` in RUN/member-checks.txt. Check q01 through q03 with `python3 -B "$E/store_summary.py" --easy RUN`. Omit --easy for q04 so the mixed sessions are included. Use --tsv to see full distributions. Match write sessions by UUID and epoch to rN/write.mount.log. Require every measured PUT and barrier, no drops, errors or unmatched sequences, additive timing splits, all 64 KiB fragment payloads with one extra 4 KiB page each, and consistent client and server counts. Attribute any extra bodies separately from logical bytes. IOR rates use only the fixed 8 GiB workload.

The supervisors stop only the processes they started. Verify the mount is detached, each member logged orderly shutdown, and all four supervisors wrote done and exited zero. Leave stores and logs in place. Return all four tracker holds at the end. The raw material is under the scratch run names above. The hashes in artifacts.csv identify the retained event logs and member checks. Raw traces and EFS data are excluded from Git.
