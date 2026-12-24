# K170 · 16 writers on one TCP mount, 23 December 2026

Row: [K170](../k/K170.md). Helper scripts beside the driver: `scripts/evidence/k170/mix765.py` (the sibling file's
truncate calls), `scripts/evidence/k170/private765.py` (screens and members) and `scripts/evidence/k170/trace765.py`
(counts the calls in the traces).

**Candidate workload passed.** No ENOMEM or other errno appeared on
the measured data calls. Drop the unsubstantiated truncate ENOMEM
claim for this cell. The completed mixed run exercised 1,024 truncate()
and 1,024 ftruncate() calls. Both returned zero every time. This covers
a sibling file sharing the pressured mount, not a concurrent resize of
an IOR file.

## Evidence

Tracker #765. Stock devel `262873ed3507813c584e815276de40f998586aae`
matched launch head `e9c2c88b5` outside docs. The later mixed repeat used
the same build. Shared fcstor007, fcstor008 and fcstor009 each ran one
member on TCP 21765. Two independent FUSE mounts ran on fcstor003.
Only the first received writes.

Each IOR pass wrote 8 GiB (16 × 512 MiB) through a 384 MiB cache.
The writer logged 15,678 dcache-pressure lines with a 402,653,184-byte
limit across five passes. These are log counts, not distinct waits.
Both unmounts reported zero outstanding put tickets, settle rc 0 and
all six degraded counters zero. Neither printed separate cache totals.
The writer also logged staging growth above the 256 MB metadata target
with pinned data. No write-admission-fail or pressure-exhausted lines.

Host memory from sar at 13:20:02 EST 16 seconds before the first mixed write
was 15,239,428 KiB free and 192,664,244 KiB available. Four /proc/meminfo
samples inside the mixed2 write interval showed 16,613,176–16,901,868 KiB
free and 194,066,680–194,349,180 KiB available. No per-pass memory
sampling for the three earlier runs.

### Measured calls

Each row covers 4,096 write() calls returning 2,097,152 bytes,
16 fsync() and 48 close() calls returning zero on the IOR files.
Zero errno per kind. Times are maxima in milliseconds under strace
on a shared host. IOR's write and read checks ran with exit zero.

| Pass | Pressure lines | write | fsync | close | SHA-256 matches |
|---|---:|---:|---:|---:|---:|
| run1 | 3,100 | 751.543 | 74.903 | 0.248 | 16/16 |
| run2 | 2,966 | 842.924 | 75.370 | 2.525 | 16/16 |
| run3 | 3,073 | 947.549 | 199.281 | 1.132 | 16/16 |
| mixed | 3,380 | 893.920 | 232.685 | 5.571 | 16/16 |
| mixed2 | 3,159 | 1035.149 | 212.555 | 1.186 | 16/16 |

The first mixed sibling log stopped mid-cycle after 412 complete
resize pairs and a further pwrite(). No verdict on its missing tail.
The controller repeated the arm on fresh files with separate script input
and output. In mixed2, 274 truncate and 275 ftruncate calls began
between the first IOR write start and the final write return.
The driver checked both sizes after every pair.

| mixed2 sibling | Calls | Result | Errors | Longest ms |
|---|---:|---|---:|---:|
| open | 1 | fd 3 | 0 | 1.429 |
| pwrite | 1,024 | 65,536 bytes | 0 | 529.417 |
| truncate | 1,024 | 0, size 32,768 | 0 | 54.306 |
| ftruncate | 1,024 | 0, size 0 | 0 | 20.360 |
| fsync | 1 | 0 | 0 | 1.472 |
| close | 1 | 0 | 0 | 0.040 |

### Second mount

Each suffix below matched on both mounts in **all five passes**.
IOR used the same signature each time, so the digests also agreed
across passes. Both manifests for every pass are retained.

| File suffix | SHA-256 on second mount |
|---|---|
| .00000000 | `0cf293997b44c347f51ec96986b20e636d5f4744c3662dabc8eae3207339ec98` |
| .00000001 | `e76005e1dd3f40461cad59cb34ca4e4802dd66cdf2e7889d5c8e8afa4c4d104f` |
| .00000002 | `ecf0278fe4d0de355d1dbdb547e01af7ce43ec04ac80a4b1a4749c6d1d109441` |
| .00000003 | `4d59b7710b9609deea8b3d533a5cc67571f454bc6e919b7307afb2406f3ad984` |
| .00000004 | `3e71a69c156d27a94d324ad49909de51164f411357ce492184f4d0cced30fafd` |
| .00000005 | `6b2238ca7b19627a7a2957b59aa11a90f186ebdfe863f3323d29e1ed30946f5c` |
| .00000006 | `b955c8ab43dbcc84d69951cb3590392810eae6d47cf8d666f6e48b13202a9be5` |
| .00000007 | `fdf62d6c109cafe1953cccbfe7c31c3b9f09ec35613e800420dd35ccb4434edf` |
| .00000008 | `09b501e730a4d0d1db5d60f2e53ea967b694c4e29b6c64fb595ea21760db720c` |
| .00000009 | `1f6dc277885d5f91c793505013a9a18be7506c0a5d62db4b6578b708d836bd9a` |
| .00000010 | `cb47fe865f3a8f7b784ff725630299750a5659ba15447a272de414a16d7d1fb6` |
| .00000011 | `d7e31354201aa63327d9605792147015a513ac5179f57a4927305b3e77f07e42` |
| .00000012 | `03dfa50b366ca396dcc503854372a6c64a673712f2933cc372fca0167a6ff108` |
| .00000013 | `c62d21369a7edda3a3c091c3bb5ca96f3dcc22908b8c4cc00d3b82be18fb21f0` |
| .00000014 | `af698a6c0440486b93963491d631dfca306af76b475e3a1e1e20e043cf0aa6bf` |
| .00000015 | `b0fdd408df39e86a217cc62f3f4202dbd2ab569ea807fd64ba46a4b465767f01` |

## Reproduction and retention

Pre-existing IOR 4.0.0 under ~/efs-tools/ior-4.0.0-ompi/bin and
Open MPI under /usr/mpi/gcc/openmpi-5.0.10rc2.2605121430/bin.
No install. The effective IOR invocation, omitting per-rank strace,
was

```sh
mpiexec --bind-to none --oversubscribe -n 16 "$ior" -a POSIX -F -e -i 1 -t 2m -b 512m -o "$a/$tag" -w -W -r -R -G 765 -k
```

After tracker grants, use a fresh copy of [the configuration](../../../scripts/evidence/k170/cluster765.json)
with unused paths and port. The [driver](../../../scripts/evidence/k170/distinct765.py)
uses the corrected mixed harness. The initial help probe printed usage
and exited 1 before formation. The driver now handles this status.

```sh
d=scripts/evidence/k170
python3 -Bu "$d/distinct765.py" "$cfg" setup
python3 -Bu "$d/distinct765.py" "$cfg" run1 run2 run3 mixed2
# On the client in the private trace directory, in a logged screen
python3 trace765.py run1 run2 run3 mixed2
# On the coordinator after checking results
python3 -Bu "$d/distinct765.py" "$cfg" stop
```

Both mounts stopped normally before all three servers exited zero.
All four holds released. Evidence retained.

- Coordinator workspace `outputs/k170-765-a/`, including manifests, timings, mount logs and command output.
- Each server `/data1/11/k170-765-a`.
- Client `/tmp/efs/mounts/k170-765-a`.
- All four hosts `/tmp/efs/logs/262873ed3507-astra765/k170-765-a`, including client rank traces on fcstor003.
- Build `/home/erbmi1/orcd/scratch/efs/262873ed3507-astra765`.

## First mixed arm and error checks

**ENOMEM: 0** in the captured caller returns and both mount logs.
Neither mount logged write-admission-fail or pressure-exhausted.
The ordinary passes had 48 successful fsync and 144 successful close
returns across 48 IOR files.

On the first mixed arm, the last recorded call was pwrite() at
18:20:43.919151 UTC, returning 65,536 bytes in 2.351 ms. The longest
completed truncate() was 46.565 ms and ftruncate() 22.688 ms.
The mount log was silent between a successful fsync at 18:20:34.780
and pressure at 18:23:56.516. The sibling file later measured 32,768
bytes, mtime 18:20:43.926. That is consistent with the next truncate
taking effect. The log records completions only. It cannot establish
which call was in progress, a signal, or a 30-second wait.

The combined screen job 465b3dd2fbf4 returned 0. Its log ends in the same second
as IOR finished (last resize record just after the IOR footer).
It did not capture an independent sibling exit status. The original
shell read the script from stdin shared with mpiexec. A lost wait
line followed by screen exit is a possible explanation, unproven.
The repeat used a separate script with stdin closed to input, a separate
unbuffered sibling log and an explicit wait under bash -e. The wait
succeeded, the final close returned 0 and the job exited 0.
