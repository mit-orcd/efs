# K264 sustained physical read pairs

**PASS.** All 30 timed arms ran for 30.172–32.035 seconds each and delivered 7,705,171,329,024 bytes in total. The input and readback SHA-256 digests and sizes matched for all nine files. Rotation was slower in all 15 matched pairs. The historical aligned-start penalty was not reproduced on this pin and fixture.

| Shape | Aligned GiB/s, median (range) | Rotated GiB/s, median (range) | Paired rotation effect, median (range) |
| --- | ---: | ---: | ---: |
| 16 readers, one file | 9.993 (9.258–10.030) | 9.875 (8.169–9.889) | -1.54% (-11.76% to -1.04%) |
| 32 readers, one file | 7.010 (6.992–7.026) | 6.888 (6.877–6.894) | -1.76% (-1.91% to -1.60%) |
| 32 readers, eight files | 6.571 (6.564–6.592) | 6.509 (6.498–6.521) | -0.96% (-1.28% to -0.66%) |

## Exact arm durations and bytes

### 16 readers, one file

| Pair | First arm | Aligned seconds / bytes / passes | Rotated seconds / bytes / passes | Rotation effect |
| --- | --- | ---: | ---: | ---: |
| 1 | Aligned | 30.391 / 326,417,514,496 / 38 | 30.776 / 326,417,514,496 / 38 | -1.25% |
| 2 | Rotated | 30.310 / 326,417,514,496 / 38 | 30.785 / 326,417,514,496 / 38 | -1.54% |
| 3 | Aligned | 30.246 / 300,647,710,720 / 35 | 30.359 / 266,287,972,352 / 31 | -11.76% |
| 4 | Rotated | 30.634 / 326,417,514,496 / 38 | 30.411 / 300,647,710,720 / 35 | -7.22% |
| 5 | Aligned | 30.421 / 326,417,514,496 / 38 | 30.742 / 326,417,514,496 / 38 | -1.04% |

### 32 readers, one file

| Pair | First arm | Aligned seconds / bytes / passes | Rotated seconds / bytes / passes | Rotation effect |
| --- | --- | ---: | ---: | ---: |
| 1 | Aligned | 31.956 / 240,518,168,576 / 14 | 30.245 / 223,338,299,392 / 13 | -1.89% |
| 2 | Rotated | 31.976 / 240,518,168,576 / 14 | 30.197 / 223,338,299,392 / 13 | -1.67% |
| 3 | Aligned | 32.035 / 240,518,168,576 / 14 | 30.230 / 223,338,299,392 / 13 | -1.60% |
| 4 | Rotated | 31.882 / 240,518,168,576 / 14 | 30.181 / 223,338,299,392 / 13 | -1.91% |
| 5 | Aligned | 31.922 / 240,518,168,576 / 14 | 30.172 / 223,338,299,392 / 13 | -1.76% |

### 32 readers, eight files

| Pair | First arm | Aligned seconds / bytes / passes | Rotated seconds / bytes / passes | Rotation effect |
| --- | --- | ---: | ---: | ---: |
| 1 | Aligned | 31.689 / 223,338,299,392 / 13 | 31.899 / 223,338,299,392 / 13 | -0.66% |
| 2 | Rotated | 31.654 / 223,338,299,392 / 13 | 31.960 / 223,338,299,392 / 13 | -0.96% |
| 3 | Aligned | 31.555 / 223,338,299,392 / 13 | 31.924 / 223,338,299,392 / 13 | -1.16% |
| 4 | Rotated | 31.600 / 223,338,299,392 / 13 | 32.009 / 223,338,299,392 / 13 | -1.28% |
| 5 | Aligned | 31.659 / 223,338,299,392 / 13 | 31.954 / 223,338,299,392 / 13 | -0.92% |

## Fixture and interpretation

- Pinned devel `3c890f7ff58152897f4a8a98bee0f51a4eeea973`, exclusive physical fcstor003 client and fcstor007/008/011/012 members. Forced RDMA on `mlx5_2`, endpoints `172.16.223.61:24661`, `172.16.223.62:24661`, `172.16.223.65:24661` and `172.16.223.66:24661`. Six mounted NVMe slots and 60 GiB quota per member.
- Each 512 MiB lane used 1 MiB full records and two installed GNU `dd` 8.32 segments per pass. The 16-reader shape used the first 8 GiB of the shared 16 GiB file. The 32-reader shapes read all 16 GiB either from the shared file or from eight 2 GiB files with four disjoint lanes per file. Rotated starts were 17 MiB per lane modulo 512 MiB. Both arms cover the same byte ranges on each pass. Process startup and reopen costs are included in both arms. There was one fresh mount per arm and repeated passes on it, with member caches preserved. The mount sets FUSE direct I/O in `src/client/efs_fuse/open.c:1637–1651`; the workload did not add application O_DIRECT.
- Relative effect is rotated throughput divided by aligned throughput minus one, calculated within each pair. Disk-read counter snapshots were retained on ORCD and were not reduced after the wind-down instruction. The report uses the streamed exact byte counts and arm durations. The sustained dd results are separate from the prior short C-reader measurements, which used a different pin and workload. No candidate build was tested.
- **NOTRUN** 1/8-reader controls, random 128 KiB, split-chunk offsets, stage and CPU breakdown, concurrent resize/publication, and K265 host work. Tracker #727 contains the grant, launch and release records.

## Artifact locations

The build and K355 reuse binaries are in ORCD shared scratch at `/home/erbmi1/orcd/scratch/efs/k264-full-sol-read-3592db/fcstor003/src-3c890f7ff581`. Reuse is read-only after hold release.

| Binary or library | SHA-256 |
| --- | --- |
| efsd | 2b9f043c9207d5cae5e9025298d25fbb8ee2cd46c9e7337bb650dca30204ea22 |
| efs-fuse | 0fac20ca5ee9f4621aaf1b049356642ddbf9adfc1164b67ab0bcbdf832ba5e58 |
| efs-mgmt | 169555a448fc3e9cebb8994ec80bc43b055e672d10e0ff9c80c789c14c890750 |
| libfuse 3.18.3 | 3cfc8a93fedf09050a96f0d4137687365284c74bd828eb2031853aa64cb7923f |

The client mount is `/tmp/efs/mounts/k264-full-sol-read-3592db`. Local binaries are in `/tmp/efs/runs/k264-full-sol-read-3592db` on each participating host. Each member's stores are `/data1/02/k264-full-sol-read-3592db/store` through `/data1/07/k264-full-sol-read-3592db/store`. Member logs and PID files are in the `fcstor007`, `fcstor008`, `fcstor011`, and `fcstor012` sibling directories in the same ORCD scratch run.

The client workflow verified unmount and exited successfully. The four owned daemons stopped and their listeners were absent. Released all five exclusive grants and verified zero session holds. **K265 host work NOTRUN.**

Raw client evidence was retained under the stated scratch directory in `fcstor003/client.log`, `fcstor003/*.json`, the before/after per-member `fcstor003/*.txt` snapshots and the nine input/readback digest pairs `fcstor003/*-input.sha256` and `fcstor003/*-readback.sha256`. The wind-down ruling stopped further host reads for reporting. Individual fixture digest values and counter summaries remain in the retained originals.
