# K462: speed and drive spread, devel beside the mix (Dec 22)

[K462](../k/K462.md). Verdict: PASS. New files of one directory use every drive; no arm is slower than devel beyond the range of the rounds. The first read of files devel placed is measured below. Those extra looks matter only until release 1.1's new layout refuses 1.0 stores ([D166](../decisions.md), step C2).

## Setup

- Source: devel e4d047aa5 (`base`) and claude/fix-k462 815c23c6e (`head`), `make all efs-fuse` on fcstor006.
- Host fcstor003 (ORCD, physical), held alone. Three members and the mount on this one host, TCP on its 10.1 address, 4 or 14 drives per member (`/data1/01` to `/data1/14`, stores under `k462s/`), `--writers 2 --quota 200G`.
- Command: `scripts/evidence/k462/speed.py BINDIR k462s IP` (BINDIR holds `base/` and `head/`). Five pairs per drive count, order alternating, a fresh cluster per cell. `K462_ONLY=hundred` reruns the 100-file cell for ten pairs at 14 drives.
- Cells: 100 files of 4 KiB in one directory, one worker; 10,000 files of 4 KiB in one directory, 16 threads, then read after a remount; one 4 GiB file written and read sequentially; 8,000 random 128 KiB reads of it, 8 threads.
- Old store: devel writes the 10,000 files and the 4 GiB file; after a restart devel reads them, after another the branch does (order alternating).

## Rates, median (range)

| Cell | 4 drives, devel | 4 drives, branch | 14 drives, devel | 14 drives, branch |
|---|---|---|---|---|
| 100 files: drives used | 1 | 4 | 7 | 14 |
| 100 files: write, GiB/s | 0.000281 (0.000269..0.000288) | 0.000276 (0.000271..0.000286) | 0.000282 (0.000272..0.000298) | 0.000271 (0.000269..0.000282) |
| 100 files, ten more pairs | | | 0.000277 (0.000271..0.000287) | 0.000278 (0.000272..0.000292) |
| 10,000 files: create and write, files/s | 163 (150..166) | 161 (152..166) | 161 (150..167) | 163 (150..166) |
| 10,000 files: read, files/s | 2370 (2310..2540) | 2330 (2170..2510) | 2700 (2550..2820) | 2650 (2530..2710) |
| 4 GiB: write, MB/s | 457 (450..515) | 452 (449..512) | 468 (458..520) | 469 (460..511) |
| 4 GiB: read, MB/s | 1660 (1650..1780) | 1670 (1620..1760) | 1680 (1630..1780) | 1690 (1670..1760) |
| Random 128 KiB reads/s | 3440 (3320..3520) | 3340 (3200..3510) | 3370 (3350..3480) | 3370 (3300..3440) |
| Old store, first read, small files/s | 2570 (2210..2630) | 2570 (2450..2680) | 2680 (2550..2790) | 2580 (2540..2700) |
| Old store, first read, 4 GiB MB/s | 1770 (1630..1800) | 1790 (1690..1830) | 1830 (1800..1850) | 1790 (1710..1800) |
| Old store, first random reads/s | 3420 (3310..3590) | 3490 (3270..3550) | 3450 (3310..3460) | 3370 (3270..3450) |

Old files: the largest first-read cost is 3.8% (small files, 14 drives). Extra looks per GET of an old fragment, mean: 1 drive 0; 6 drives 2.2 (one directory's files) to 3.0 (one file's chunks); 14 drives 6.1 to 7.0. A read() of a chunk does two GETs. The second read takes none until the location cache entry is evicted or `efsd` restarts.

## Spread, per drive

Bytes from `/proc/diskstats`, round by round (devel's busy drives are the odd ones for one directory and the even ones for another, so an average over rounds hides them). "Used" counts drives with at least half the mean.

| Cell | 4 drives, devel | 4 drives, branch | 14 drives, devel | 14 drives, branch |
|---|---|---|---|---|
| 100 files: fragment files per drive, one round | 0/0/300/0 | 72/81/75/72 | 43/0/43/0/50/0/43/0/37/0/44/0/40/0 | 24/22/21/18/22/15/25/19/24/21/15/20/34/20 |
| 10,000 files read: used; busiest over mean | 4; 1.23..1.41 | 4; 1.03..1.28 | 10; 1.45..1.65 | 14; 1.06..1.27 |
| 4 GiB read and random reads: used; busiest over mean | 4; 1.00..1.01 | 4; 1.00 | 14; 1.02..1.05 | 14; 1.01..1.02 |

Bytes written per drive do not show the fragment spread: the first drive also holds the metadata member and takes about six times the mean in both arms.

## Limits

One host, so members share its drives, CPU and loopback. The small-file write rate is bounded elsewhere (about 160 files/s in every arm), so this run shows the spread, not a write speed-up. Raw rows are on fcstor003 under `/tmp/efs/logs/k462s`.
