# Matched IOR comparison on the merged 1.0.5.0 code

**PASS (comparison complete, every byte checked), 2 January 2027 UTC.** For the 1.0.5.0 release notes'
performance section. Base `7a1711b8fcea05ed47955c56dbe278e2334f2167` against candidate
`5b7c4a916bc1e65c0bca1541dd390b4140358b6f` (`devel`; only documents changed after it). It repeats
Astra's method for base against `15c3066e45ef` (branch `astra/ior-write-path-20261231`,
`review-20261217/out/astra2-full-efs-three-20261231/ior-confirm/`). Four suites in the order base,
candidate, base, candidate measure the whole build change; they cannot isolate single changes.

**Against [D269](../decisions/2027-01.md#d269-jan-2-2027-1050-is-tagged-after-the-ior-run-on-the-merged-version-passes-k693-goes-into-107),
the tag condition: PASS.** Every readback was right. In easy write, hard write and hard read, on both
transports, the slowest candidate run is faster than the fastest base run. The easy-read median is above
the base on both (+0.1%, +3.6%). The conditions held: drives over 3,000 MB/s before and after and
trimmed, the three server hosts held alone, no suite cut short. The run ended before this session read
D269; the criteria were set before any figure was known.

## Result

Throughput in MiB/s, MPI launch through exit. Suite columns are medians of three repetitions; the
six-column figures pool both suites of a build.

| Transport | Case | Base 1 | Candidate 1 | Base 2 | Candidate 2 | Base (6) | Candidate (6) | Change | Slowest candidate | Fastest base | Candidate slower anywhere? |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| RDMA | easy write | 759.73 | 1430.32 | 759.66 | 1442.92 | 759.69 | 1436.62 | +89.1% | 1347.84 | 763.16 | no |
| RDMA | easy read | 6716.88 | 6712.08 | 6459.74 | 6718.91 | 6707.63 | 6716.73 | +0.1% | 6207.33 | 6723.12 | yes |
| RDMA | hard write | 47.47 | 135.34 | 51.06 | 135.97 | 50.14 | 135.65 | +170.6% | 122.34 | 74.98 | no |
| RDMA | hard read | 890.34 | 2565.01 | 1054.26 | 2565.00 | 1044.73 | 2565.00 | +145.5% | 2564.82 | 1385.65 | no |
| TCP over IB | easy write | 722.61 | 1430.16 | 716.26 | 1393.67 | 717.88 | 1411.91 | +96.7% | 1274.24 | 722.63 | no |
| TCP over IB | easy read | 5568.59 | 5769.10 | 5566.76 | 5769.35 | 5567.68 | 5769.23 | +3.6% | 4903.65 | 5767.22 | yes |
| TCP over IB | hard write | 41.13 | 125.79 | 63.08 | 122.59 | 42.13 | 124.19 | +194.8% | 114.05 | 100.65 | no |
| TCP over IB | hard read | 468.20 | 2174.43 | 543.75 | 2095.58 | 533.81 | 2173.20 | +307.1% | 2095.35 | 903.94 | no |

The merged code keeps the gains. Easy write, hard write and hard read were faster in every candidate
repetition than in any base repetition, on both transports. Easy read is about unchanged.

| Transport | Case | Change here | Astra's change (candidate `15c3066e45ef`) |
|---|---|---:|---:|
| RDMA | easy write | +89.1% | +93.8% |
| RDMA | easy read | +0.1% | +4.1% |
| RDMA | hard write | +170.6% | +187.1% |
| RDMA | hard read | +145.5% | +174.7% |
| TCP over IB | easy write | +96.7% | +93.8% |
| TCP over IB | easy read | +3.6% | +1.8% |
| TCP over IB | hard write | +194.8% | +228.6% |
| TCP over IB | hard read | +307.1% | +314.0% |

Where it differs from Astra's run:

- **RDMA hard read** (+145.5% against +174.7%): the candidate is the same (2565.00 against 2564.94);
  the base median is higher, 1044.73 against 933.76 (Base 2 ran 1035 to 1074).
- **TCP hard write** (+194.8% against +228.6%): the base median is 5% higher (42.13 against 40.00) and
  the candidate 6% lower (124.19 against 131.45).
- **RDMA hard write** (+170.6% against +187.1%): the base median is higher, 50.14 against 47.57.
- **RDMA easy read** (+0.1% against +4.1%): the candidate is the same (6716.73 against 6714.33). Base
  repetitions ran at either about 6450 or about 6710, and here more of them ran at 6710.

Some single base repetitions ran much faster than their neighbours (hard write 75.0 and 100.7, hard
read 1385.6 and 903.9). The cause of the base spread was not established.

### Release-note lines

~~~text
easy write, RDMA: 759.69 -> 1436.62 MiB/s (+89.1 %), 3 members, 16 ranks, 128 KiB chunks
easy read, RDMA: 6707.63 -> 6716.73 MiB/s (+0.1 %), 3 members, 16 ranks, 128 KiB chunks
hard write, RDMA: 50.14 -> 135.65 MiB/s (+170.6 %), 3 members, 16 ranks, 128 KiB chunks
hard read, RDMA: 1044.73 -> 2565.00 MiB/s (+145.5 %), 3 members, 16 ranks, 128 KiB chunks
easy write, TCP over IB: 717.88 -> 1411.91 MiB/s (+96.7 %), 3 members, 16 ranks, 128 KiB chunks
easy read, TCP over IB: 5567.68 -> 5769.23 MiB/s (+3.6 %), 3 members, 16 ranks, 128 KiB chunks
hard write, TCP over IB: 42.13 -> 124.19 MiB/s (+194.8 %), 3 members, 16 ranks, 128 KiB chunks
hard read, TCP over IB: 533.81 -> 2173.20 MiB/s (+307.1 %), 3 members, 16 ranks, 128 KiB chunks
~~~

### Every repetition (MiB/s)

| Transport | Case | Base 1 | Candidate 1 | Base 2 | Candidate 2 |
|---|---|---|---|---|---|
| RDMA | easy write | 759.6, 759.7, 763.1 | 1524.0, 1430.3, 1347.8 | 759.7, 763.2, 749.2 | 1524.0, 1442.9, 1381.9 |
| RDMA | easy read | 6723.1, 6716.9, 6705.8 | 6727.1, 6712.1, 6207.3 | 6459.7, 6709.4, 6452.1 | 6723.4, 6714.5, 6718.9 |
| RDMA | hard write | 47.5, 75.0, 46.3 | 144.2, 122.3, 135.3 | 69.8, 49.2, 51.1 | 136.0, 142.7, 133.4 |
| RDMA | hard read | 814.3, 1385.6, 890.3 | 2565.0, 2564.9, 2565.3 | 1035.2, 1054.3, 1074.0 | 2565.0, 2564.8, 2565.0 |
| TCP over IB | easy write | 722.6, 722.6, 700.9 | 1455.7, 1430.2, 1284.3 | 719.5, 710.1, 716.3 | 1442.8, 1393.7, 1274.2 |
| TCP over IB | easy read | 5767.2, 3382.0, 5568.6 | 5980.3, 4903.7, 5769.1 | 5563.4, 5575.0, 5566.8 | 5769.4, 5769.4, 5761.4 |
| TCP over IB | hard write | 43.1, 41.1, 41.1 | 137.0, 125.8, 121.0 | 100.7, 63.1, 39.3 | 133.7, 114.0, 122.6 |
| TCP over IB | hard read | 453.4, 559.7, 468.2 | 2260.5, 2174.4, 2172.0 | 903.9, 543.8, 523.9 | 2095.6, 2095.3, 2260.8 |

### Direct efs-bench controls (MiB/s)

One transfer per cell, 128 MiB payload, 4 MiB I/O, the tool's own clock, before IOR in each leg.

| Transport | Workers | Operation | Base 1 | Candidate 1 | Base 2 | Candidate 2 |
|---|---:|---|---:|---:|---:|---:|
| RDMA | 1 | write | 304.93 | 353.48 | 301.66 | 366.78 |
| RDMA | 1 | read | 494.69 | 553.30 | 570.14 | 568.08 |
| RDMA | 8 | write | 284.66 | 349.34 | 285.82 | 330.30 |
| RDMA | 8 | read | 738.07 | 671.70 | 721.54 | 730.31 |
| TCP over IB | 1 | write | 383.80 | 557.66 | 391.93 | 541.11 |
| TCP over IB | 1 | read | 1065.93 | 1045.21 | 1109.92 | 1095.58 |
| TCP over IB | 8 | write | 405.00 | 612.28 | 405.17 | 662.83 |
| TCP over IB | 8 | read | 2128.70 | 1743.38 | 1950.26 | 2288.59 |

## Conditions

| Host | Role | Slot | RDMA endpoint | TCP over IB endpoint |
|---|---|---|---|---|
| fcstor007 | seed, leader of groups 0 and 2 in all legs | 09 | 10.1.223.61:26600 | 172.16.223.61:26600 |
| fcstor008 | member | 06 | 10.1.223.62:26601 | 172.16.223.62:26601 |
| fcstor005 | member | 06 | 10.1.223.59:26602 | 172.16.223.59:26602 |
| fcstor003 | one FUSE mount, 16 local MPI ranks | — | 10.1.223.57 | 172.16.223.57 |

Each suite ran RDMA (mlx5_2), then TCP on `ibs1f0`, with a fresh cluster per transport: 128 KiB
chunks, 2+1, 64 GiB quota per member, direct member I/O, default storage writers, buffered FUSE with
default limits, private libfuse 3.18.3, IOR 4.0.0 (`~/efs-tools/ior-4.0.0-ompi`) with Open MPI
5.0.10rc2, `/data1/NN` local XFS on KCD6XLUL7T68 NVMe. Easy: `-F -t 2m -b 512m`; hard:
`-t 47008 -b 47008 -s 4000`; 16 ranks, `-e`, remount before each read.

**Reservations on fcstor003.** The three members were held alone (performance). fcstor003 was shared:
the only other reservation, in all 36 tracker samples about a minute apart from 06:17:53 through the
end of the runs, was `astra-109`, K380 (six-member TCP private reclaim journal loss and replay,
cluster activity). Its actual CPU use is unknown. The driver saw no matching EFS, gate or IOR process
at any of its eight observation points in any leg (64 observations, all 0).

All four suites that were run are reported here; none was NOTRUN or repeated. Leaders are the member
leading each metadata group on RDMA and on TCP, checked before and after every phase.

| Suite | Build | First event UTC | Last event UTC | Group 0 leader | Group 2 leader |
|---|---|---|---|---|---|
| c01 | base | 06:22:09 | 06:31:18 | fcstor007 | fcstor007 |
| c02 | candidate | 06:32:41 | 06:36:53 | fcstor007 | fcstor007 |
| c03 | base | 06:38:07 | 06:46:03 | fcstor007 | fcstor007 |
| c04 | candidate | 06:46:38 | 06:50:52 | fcstor007 | fcstor007 |

**Drive checks**, one 10 GiB direct write per member, MB/s, before c01 and after c04. The nightly TRIM
had finished successfully between 03:07 and 03:10 UTC; none was run for this comparison.

| Host | Slot | Before | After | Last TRIM finished (UTC, 2 January) |
|---|---|---:|---:|---|
| fcstor007 | 09 | 4031.0 | 3892.0 | 03:07:26 |
| fcstor008 | 06 | 4040.5 | 4042.8 | 03:07:23 |
| fcstor005 | 06 | 4048.9 | 4026.5 | 03:09:30 |

**Checks.** All four suites: both legs completed, 96 IOR phases and 32 efs-bench transfers in total, 48
readback scans that compared every byte after a remount, three members up with full protection at the
end of each leg. Member and mount logs name the expected build and transport. All 7762 RDMA counter
records in the mount and efs-bench logs show `post_setup_tcp=0/0 violations=0`; each TCP easy write
sent 12.4 GiB over `ibs1f0`. Every member ended with an orderly shutdown.

## Builds

Both were built on fcstor008 with `make -j8` from `git archive` of the exact commit's tree, before the
first drive check, against the existing private libfuse 3.18.3 in `~/efs/libfuse/3.18.3` (not rebuilt). SHA-256:

~~~text
Base 7a1711b8fcea
c362ad9bebccb75c0655734b1423c60b01bbdbc00e9362bd1ee2584489c793a6  efsd
ffe2c2d8c2bb87a5f96071bf5bc524dd1fd07902cf18e4e2fe7021fd29495298  efs-fuse
a05b31d1a1aa56deb011caf9e6695739cdd7b86c09f16823ea6f93d23aa868d7  efs-mgmt
dd6bd243870eeb4109267aea3591af3373e7faa1eac0da68dc660d15acd64eea  efs-bench
b20df0c0312adb685ea396b2a5ce7e61ab7d25db40a31d6782ab1231701cbda0  scripts/evidence/ior/ior_scaling.py

Candidate 5b7c4a916bc1
c48205f498e3a295b1265fbf91f27e4d40ad8cf342035280ea20dc28cc572c87  efsd
7d5f983edc6445da8e24cae13b77f33192cb5f0e4f1c1c1a985192584fdb2f07  efs-fuse
a10de3216420743890ebd0ea61a15247945f5e0687b2c8c4b8398b5df8313de4  efs-mgmt
db57f05265af868b7042d7697b25ab56f7eb9f3e485b8308599b8a9668242e2f  efs-bench
b20df0c0312adb685ea396b2a5ce7e61ab7d25db40a31d6782ab1231701cbda0  scripts/evidence/ior/ior_scaling.py
~~~

## Differences from Astra's run

Ports 26600 to 26602 (not 26351 to 26353), store parent `/data1/NN/ior105-20270102`, mount point
`/tmp/efs/mounts/ior105`, run names `ior105-c0N-0102`. The unused `read-phase` helper was not built.
No pause between suites. The base binaries were built afresh, so their checksums differ from Astra's.
The drivers, settings, slot map and workloads are otherwise Astra's.

## Repeat

Scripts: [stage.py](../../../scripts/evidence/ior105/stage.py),
[build.sh](../../../scripts/evidence/ior105/build.sh), [drive.sh](../../../scripts/evidence/ior105/drive.sh),
[suites.sh](../../../scripts/evidence/ior105/suites.sh), [check.py](../../../scripts/evidence/ior105/check.py),
[table.py](../../../scripts/evidence/ior105/table.py). Needs the Astra branch locally, the shared ORCD socket and
tracker holds on the four hosts (three members `performance`, fcstor003 `cluster`), free ports 26600
to 26602, and an empty `/tmp/efs/mounts/ior105` (mode 700) on fcstor003.

1. `python3 scripts/evidence/ior105/stage.py OUT MMDD` on the Mac, from a checkout that has the branch.
   It edits the store, mount and run names shown above; change them for a second series.
2. Copy `OUT/runs/*` to `~/orcd/scratch/efs/`, and `build.sh` and `drive.sh` to `~/efs/ior105/`.
3. Send both commits with `send-src.sh`, then run `build.sh` in a screen on a held member.
4. Run `drive.sh before` in a screen on each member (3,000 MB/s or more on each).
5. Start a tracker sample on the Mac, once a minute, for the reservations statement:
   `while :; do date -u +%T; curl -s http://127.0.0.1:8765/api/held; echo; sleep 60; done >held.log`.
   Then run `scripts/evidence/ior105/suites.sh TRACKER_SESSION_ID` (it hardcodes the `0102` run names). It runs the four suites in order and stops at the first invalid one.
6. Run `drive.sh after`, release the holds, then
   `table.py c01/fcstor003 c02/fcstor003 c03/fcstor003 c04/fcstor003` on the four `events.jsonl`.
   `table.py --csv comparison.csv` on Astra's CSV reproduces Astra's table.

Cleanup: the screens end by themselves and the driver unmounts. Nothing was deleted.

Raw data stays on the hosts: `~/orcd/scratch/efs/ior105-c0{1,2,3,4}-0102/`,
`ior105-{base,cand}-build/`, `ior105-drive-{before,after}-fcstor00{5,7,8}/`, `ior105-direct.py`,
`~/efs/ior105/`, the empty mount directory `/tmp/efs/mounts/ior105` on fcstor003, and the member stores under `/data1/09/ior105-20270102/` (fcstor007) and
`/data1/06/ior105-20270102/` (fcstor008, fcstor005).

