# K265 landing: read rate, devel against the fix (Dec 23)

Verdict: the gain holds at 32 readers, and **one reader is not slower** by the ten-round rule at the end. In the three
rounds below, one reader was 0.8 % lower, outside devel's range; the ten rounds decided it.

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

## One reader: ten rounds (rule written Dec 23, before the run)

Only the 1-reader cell is repeated: ten alternating rounds of both builds (devel 01879b30ac39 and 69f4ed7ac9d8), client
fcstor003, members fcstor007, 008, 011, 012, all held alone, fresh stores (k265s-1223c), same 16 GiB file and command.

**Rule:** the fix is slower if its median is below devel's median by more than the spread of those ten rounds. Spread is
max - min of a build's ten rounds; the larger of the two is used (both are printed).

Also printed for both builds: fragment GETs for each GiB delivered (members' get_chunk ops over the arm). Equal counts
mean the difference is not in what is asked for.

Command: `OUTNAME=speed1 READERS=1 ROUNDS=10 landing.sh client k265s-1223c 01879b30ac39 69f4ed7ac9d8 SEED "MEMBERS"`
(scripts/evidence/k265/landing.sh).

### Result (run Dec 23): not slower

| 1 reader, ten rounds | devel 01879b30ac39 | fix 69f4ed7ac9d8 |
|---|---|---|
| GiB/s median | 2.429 | 2.411 |
| GiB/s min to max (spread) | 2.377 to 2.660 (0.283) | 2.338 to 2.680 (0.342) |
| client CPU s per GiB, median | 1.226 | 1.228 |
| fragment GETs per GiB, median (range) | 16372.5 (16371.6-16374.9) | 16371.5 (16369.3-16373.9) |
| disk bytes per byte | 0.999 | 0.999 |

The fix's median is 0.017 GiB/s (0.7 %) below devel's, far inside either spread. The GET counts are equal (they differ
by 0.006 %), so the two builds ask the members for the same thing.

Raw: fcstor003 ~/orcd/scratch/efs/69f4ed7ac9d8-k265s/speed1/arms.jsonl, sha256 ec543491998d2616... All holds released.
Stores /data1/02 to 07/k265s-1223b and k265s-1223c are left on fcstor007, 008, 011, 012; the failed run's k265s-1223 on
fcstor007 was deleted before this run.

### Added after the run (tech lead)

- **Spread is devel's** (highest minus lowest of its ten rounds, 0.283 GiB/s). The rule above, written before the run,
  took the larger of the two (0.342). The median difference (0.017) is inside both, so the verdict is the same.
- **Pairs:** the fix was slower in **6 of 10** (rounds 2, 3, 5, 6, 7, 8). Nine or ten of ten would go to the tech lead.
- **Another session's commands on fcstor003 at about 13:21Z** (reported by the tech lead: all failed at once, nothing
  built). That minute is in the three-round run, not the ten (13:34 to 13:41Z). Its members started at 13:21:15Z; arms
  carry no time stamps, but counting back from the last arm (13:28:39Z) puts that minute in the setup (mkfs, writing the
  16 GiB file) and at most the first 32-reader pair (round 1). That pair (7.31, 9.08) is level with rounds 2 and 3.

## Rebased; random and mixed cells (rule written Dec 23, before the run)

The fix is rebased on devel f25fe1cf6 (claude/fix-k265-rebased, no conflict; code commits 6a9401d91 test, 2647a0740 fix).
**Checked with git:** between the speed base 01879b30ac39 and f25fe1cf6, src/client/read.c changed by one commit,
a0a741ca8 (K449: a read() waits for a silent member's verdict, 11 lines added, 3 removed, in the fragment decode path).
The sequential runs above were made without it on either side; no new sequential speed run.

Cells, devel f25fe1cf6 against the rebased fix (scripts/evidence/k265/cells.sh, load program K401's
scripts/evidence/k401/cells.c from claude/k401-random-prefetch with a block size for its random mode):
random pread() cold over the 16 GiB file, 128 KiB and 4 KiB, 8 and 32 readers; random re-reads of a hot file of 64 MiB
(half the read cache of about 1,024 bodies of 128 KiB), same sizes and readers; and on one mount 16 sequential 1 MiB
readers beside 16 random 128 KiB readers of the hot file. 15 s an arm, fresh mount, client held alone.

**Rule:** three alternating rounds; a cell that is slower beyond devel's spread gets ten; slower = median below devel's
by more than devel's spread (highest minus lowest). In the mixed cell each of the two rates is judged.

Beside each rate: fragment GETs per GiB, and read-cache lookups counted by a temporary patch in both builds
(scripts/evidence/k265/count_cache.py): a read's own look (hit, miss) and a fetch job's look (hit, miss).

## Lists on the rebased fix (Dec 23)

Head aea9087462ac (claude/fix-k265-rebased) against base de97431ac70a, node9900, run dir
/data1/efs/runs/k265r2-aea9087462ac, gate logs in ~/orcd/scratch/efs/aea9087462ac-k265r/gate.
- **make -i test**, two rounds each, alternating: 0 ignored failures in all four, no abort, no make error.
- **Order unit:** red on the old order (the expected assert), green with the fix. test_get_integrity rc=0 on
  aea9087462ac and on f25fe1cf6424.
- **TSan:** k263_read_pair and k264_rdcache PASS.
- **ASan:** client_memory PASS (fcstor007, tree 909a0cd24c54-k265c, /data1/07/k265r-asan). k264's ASan was NOTRUN on node9900 (no
  runtime) and passes on fcstor010: tests/test_rdcache_steal.py with EFS_TEST_SANITIZE=1, rc=0, no report
  (/data1/01/k265r-asan010). The sanitizer list has no ASan entry for it (EFS_SAN_ONLY=k264_rdcache selects nothing).
- **Units that take source from read.c and have no sanitizer entry** (found by text match): delta_reprobe_gate and
  test_ fence_read, fragment_attempt, get_integrity, get_pair_budget, get_pair_readiness, get_pool_budget,
  get_pool_startup, k185_read, k236_shared_read_growth, node_probe_exchange, pressure_signals, put_window_chunk,
  read_admission, read_failure_admission, read_recorded_nodes.

**Hosts (tech lead, Dec 23):** client node9900 or one of fcstor003 to 006, members fcstor007, 008, 010, 011, ten
alternating pairs a cell, fresh stores /data1/02-07/k265c-1223. Path: RDMA over InfiniBand (IPoIB addresses
172.16.223.x for the rendezvous), device mlx5_2 on fcstor, mlx5_0 on node9900.
