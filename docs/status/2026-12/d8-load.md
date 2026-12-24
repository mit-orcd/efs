# D8 IOR load at three, six and nine members

The campaign stopped during the three-member repeat when the first arm’s archived timestamps showed a synchronization failure. The four write launch times spanned 22.960 s and the four read launch times spanned 21.728 s. The write launcher windows overlapped for 58.305 s. The first reader had already exited 7.279 s before the last reader started. A four-mount simultaneous read result and a scaling comparison are NOTRUN.

## Configuration

Stock build 89c55a73d17ebae23c13c6f7a76d553185191f9f with private libfuse 3.18.3, reused from /home/erbmi1/efs/src/89c55a73d17e-astra. Both attempts used TCP on three members, fcstor003, fcstor004 and fcstor006, with one XFS drive each at /data1/13. The devices were nvme12n1, nvme5n1 and nvme13n1 respectively. The four fixed clients were fcstor003–006, with one mount and 16 core-bound ranks each. Tracker grants were shared.

Fable #5761 and Astra #5763 approved IOR 4.0.0 POSIX file-per-process, 1 MiB transfers, one segment, 1,536 MiB per rank and 24 GiB per mount per phase. Each client had distinct file paths. The first arm wrote with fsync and read those files immediately with cache state uncontrolled. The rank and binding proof ran inside each client screen before mounting, and socket records tie the TCP transport to each owned FUSE PID.

The controller published a common wall-clock target through shared scratch after the clients reported ready. In the first arm fcstor003 started within 22 ms of each target. The other clients started 18.9–23.0 s late. Chrony reported normal leap status and sub-millisecond system offsets at the pre-arm checks. The cause of the delayed starts remains unverified.

## First arm timing and counters

These figures describe the observed windows with staggered starts. The aggregate diagnostic is IOR-reported phase bytes divided by the interval from earliest MPI launch to latest MPI exit. IOR phase time excludes launcher overhead. All four IOR read phases were under the 30 s threshold. CPU is user plus system process CPU seconds, sampled at launcher boundaries for FUSE and at the nearest roughly 0.5 s samples for members. Drive busy uses all activity on each device over its sampled interval.

| Phase | Observed 96 GiB window (s) | Observed MiB/s | Four-client overlap (s) |
| --- | ---: | ---: | ---: |
| write | 131.767 | 746.04 | 58.305 |
| read | 42.341 | 2321.72 | 0.000 |

| Client | Write / read IOR time (s) | Write / read FUSE CPU (s) |
| --- | --- | --- |
| fcstor003 | 80.970 / 14.240 | 197.49 / 69.21 |
| fcstor004 | 108.600 / 18.900 | 234.26 / 73.74 |
| fcstor005 | 109.150 / 21.470 | 241.36 / 80.48 |
| fcstor006 | 108.530 / 18.860 | 233.23 / 72.12 |

| Member | Write / read CPU (s) | Write / read drive busy |
| --- | --- | --- |
| fcstor003 | 300.14 / 217.50 | 54.3% / 82.4% |
| fcstor004 | 256.08 / 77.27 | 47.9% / 68.9% |
| fcstor006 | 227.41 / 72.06 | 45.9% / 68.3% |

## Stop and retained evidence

The unrelated K527 hold on fcstor003 ended during the first arm. The controller used the one authorized changed-hold repeat before the first archive was parsed. The repeat was interrupted when that archive revealed the launch skew. An abort marker blocked a subsequent phase and the controller used the owned mount stop path with its original TMPDIR.

The four repeat clients recorded exit 1 at the abort gate after write completion and all four logged an ordinary clean drain and unmount. The three owned members in each attempt terminated normally. The ten shared grants were released and the tracker showed zero sol-load holds. Across both attempts the largest retained allocation on any member was 103.52 GiB. The lowest measured post-stop free space was 95.56%.

The repeat completed 96 GiB of fsync writes before the abort gate. Its observed write window was 130.143 s at 755.35 MiB/s. Starts spanned 22.774 s and the four launcher windows overlapped for 61.958 s. The repeat read was NOTRUN.

| Client | Repeat write IOR time (s) | Repeat write FUSE CPU (s) |
| --- | ---: | ---: |
| fcstor003 | 84.470 | 209.39 |
| fcstor004 | 94.820 | 214.09 |
| fcstor005 | 95.800 | 225.27 |
| fcstor006 | 107.120 | 247.40 |

| Member | Repeat write CPU (s) | Repeat write drive busy |
| --- | ---: | ---: |
| fcstor003 | 291.37 | 52.2% |
| fcstor004 | 275.88 | 48.1% |
| fcstor006 | 231.56 | 55.9% |

NOTRUN includes the remaining TCP arms, the optional TCP/RDMA pair, shared-file IOR, cache-controlled reads, metadata benchmarks and verification restarts.

| Attempt | Member stores on fcstor003, fcstor004 and fcstor006 | Shared scratch | Mount paths on fcstor003–006 |
| --- | --- | --- | --- |
| d8-811-r1-a1-n3 | /data1/13/d8-811-r1-a1-n3 | /home/erbmi1/orcd/scratch/efs/d8-811/p19320 | /tmp/efs/mounts/d8-811-p19320 |
| d8-811-r1-a2-n3 | /data1/13/d8-811-r1-a2-n3 | /home/erbmi1/orcd/scratch/efs/d8-811/p19329 | /tmp/efs/mounts/d8-811-p19329 |

The client TMPDIRs under each scratch arm are ufcstor003, ufcstor004, ufcstor005 and ufcstor006. The member TMPDIRs are tfcstor003, tfcstor004 and tfcstor006. The first arm used ports 19320–19322 and the repeat used 19329–19331.

Local original logs, stop records, cluster status, hold snapshots and derived measurements are under /Users/mike/Documents/Codex/2026-12-23/efs-discovery-d8-2/work. The SHA256 manifest for this evidence is /Users/mike/Documents/Codex/2026-12-23/efs-discovery-d8-2/work/d8-evidence.sha256.

| File | SHA256 |
| --- | --- |
| d8-811-r1-a1-n3/remote.tar | 34a807eac4f8625cff5f699b485d899695f892dba6ecad5bc9083cbc1b31b9d4 |
| d8-811-r1-a2-n3/remote.tar | 74913a73a29d6edadff09889ee0e07b40bfffb5befce8ebd61134eb66ee431ea |

## Scheduled-start validation and tracker block

Fable #5770 and Astra #5771 authorized a fresh campaign with locally scheduled starts. The storage-free gate passed all three trials with the four fixed clients, fcstor003–006. Every screen waited on its own wall clock and then ran a hostname check with 16 distinct core-bound MPI ranks.

| Trial | Four-client start spread (s) |
| ---: | ---: |
| 1 | 0.014879 |
| 2 | 0.014039 |
| 3 | 0.011483 |

The first trial launched successfully. The local rank-log parser failed during collection, and the existing logs were recovered and validated without repeating the launch. The four dry grants were released after the gate. The dry trials created no mounts or member stores.

The tracker refused the scheduled TCP campaign’s shared grant for fcstor011 with HTTP 409. The host had an exclusive performance grant for the K531 trial cost check. The eight grants already obtained for the new campaign were released, leaving zero sol-load grants. The campaign made no host contact and started no fresh IOR arm. Fresh TCP measurements, arm clock brackets, common-window rates and the conditional transport pair are NOTRUN.

The following screen directories remain on ORCD. Within each directory, u is the exact TMPDIR and s is the screen socket directory.

| Trial | fcstor003 | fcstor004 | fcstor005 | fcstor006 |
| ---: | --- | --- | --- | --- |
| 1 | /home/erbmi1/orcd/scratch/efs/d8-811-sched/dry1-fcstor003 | /home/erbmi1/orcd/scratch/efs/d8-811-sched/dry1-fcstor004 | /home/erbmi1/orcd/scratch/efs/d8-811-sched/dry1-fcstor005 | /home/erbmi1/orcd/scratch/efs/d8-811-sched/dry1-fcstor006 |
| 2 | /home/erbmi1/orcd/scratch/efs/d8-811-sched/dry2-fcstor003 | /home/erbmi1/orcd/scratch/efs/d8-811-sched/dry2-fcstor004 | /home/erbmi1/orcd/scratch/efs/d8-811-sched/dry2-fcstor005 | /home/erbmi1/orcd/scratch/efs/d8-811-sched/dry2-fcstor006 |
| 3 | /home/erbmi1/orcd/scratch/efs/d8-811-sched/dry3-fcstor003 | /home/erbmi1/orcd/scratch/efs/d8-811-sched/dry3-fcstor004 | /home/erbmi1/orcd/scratch/efs/d8-811-sched/dry3-fcstor005 | /home/erbmi1/orcd/scratch/efs/d8-811-sched/dry3-fcstor006 |

Raw dry rank logs, timings, grant and release receipts, and the final tracker snapshot are under /Users/mike/Documents/Codex/2026-12-23/efs-discovery-d8-2/work. The SHA256 manifest is /Users/mike/Documents/Codex/2026-12-23/efs-discovery-d8-2/work/sched-gate-evidence.sha256.
