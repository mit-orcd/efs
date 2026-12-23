# K265 landing: read rate, devel against the fix (Dec 23)

Verdict: the gain holds at 32 readers. **The "1 reader not worse than the rounds' range" condition is not met strictly**
(median 0.8 % lower, all three rounds below devel's three). For a ruling.

- Trees: devel 01879b30ac39 (the base used, not today's devel) and claude/fix-k265-steal-order 69f4ed7ac9d8. Built on
  fcstor003 (gcc -O3 -march=native, AMD EPYC 7402P). An earlier build made elsewhere died with SIGILL on the members
  (nothing measured).
- Cluster: client fcstor003, one efsd each on fcstor007, 008, 011, 012, six stores (/data1/02 to 07), quota 60G, RDMA
  mlx5_2. Members run devel's efsd for both arms. 16 GiB file, sequential 1 MiB pread(), 15 s an arm, fresh mount each
  arm, three rounds, order alternating. All hosts held alone.
- Script: scripts/evidence/k265/landing.sh with scripts/evidence/k265/lanes3.c (build, start, client, stop).
- Raw: fcstor003 ~/orcd/scratch/efs/69f4ed7ac9d8-k265s/speed/arms.jsonl, sha256 ebef751c121c305a...

Median of three (range), GiB/s; CPU is client efs-fuse seconds per GiB; disk is member bytes read per byte delivered.

| readers | devel | fix | change | CPU devel / fix | disk devel / fix |
|---|---|---|---|---|---|
| 32 | 7.32 (7.31-7.33) | 9.09 (9.08-9.19) | +24 % | 2.29 / 1.98 | 1.29 / 1.03 |
| 16 | 10.85 (10.17-10.87) | 11.07 (11.04-11.07) | +2 % | 1.69 / 1.66 | 1.02 / 1.00 |
| 8 | 10.52 (10.47-10.52) | 10.55 (10.51-10.58) | +0.3 % | 1.49 / 1.48 | 1.00 / 1.00 |
| 1 | 2.42 (2.41-2.45) | 2.40 (2.40-2.40) | -0.8 % | 1.23 / 1.23 | 1.00 / 1.00 |

Not measured here: random pread(), small reads, abandoned read-ahead (the trial's cells, [K265](../k/K265.md)).
Stores /data1/02 to 07/k265s-1223b (and the failed k265s-1223) are left on the members.
