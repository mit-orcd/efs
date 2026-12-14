# test-long room: six budget rows lowered (Dec 13)

**VERIFY.** The budgeted gate falls from **1,748 to 1,710 s** of the 1,750 s bound (row sum 8,282 to 8,122 s);
`python3 tests/test_make_test_recipe.py` PASS. Only `tests/budgets.tsv` changed; no test and no bound.

- **Source:** devel `e49292253`. **Host:** fcstor005 (24 cores, stores `/data1/08`), libfuse 3.18.3.
- **Gate walls used:** four 8-job runs: this session's `scripts/make_test_summary.sh` on fcstor005 (1,108 commands, 4 FAIL,
  35 OVERBUDGET, 1,232 s) and fcstor004's K379 runs of the same day (devel base, and two of the branch `eb16b9b9adbb`).
- **Method:** each row whose budget was over 3x its largest gate wall was run from eight copies at once, three rounds
  (`TMPDIR` per copy, 144 runs, all PASS). New budget: 1.25 x the larger of the two maxima, rounded up to 5 s.

| test-long row | was | now | 8 copies max s | gate max s |
|---|---:|---:|---:|---:|
| `test_k201_twoends.py` | 115 | 45 | 33.2 | 13.7 |
| `test_k38_shared_chunk_pressure.py --clients 1 --writers 48` | 95 | 70 | 52.5 | 22.5 |
| `test_k191_late_reserve.py` | 50 | 20 | 12.7 | 11.8 |
| `test_k188_held_append.py open closed ...` | 35 | 15 | 8.1 | 6.9 |
| `test_k171_idle_kick.py` | 20 | 10 | 5.1 | 5.3 |
| `test_decoder_refusal.py` | 10 | 5 | 4.0 | 2.9 |

**Weaker than before:** several old figures came from slower or deliberately loaded hosts and are higher than today's: k38 on
fcstor006 (Dec 7) 75.5 s over RDMA and TCP, above the new 70; k191 on xorinox 39 s; k188 on nuc 27.6 s. A budget only orders the
pool and lists OVERBUDGET; it kills nothing below the 900 s default.

## The ten slowest, by where the time goes

One more run of each, five at a time, output stamped (fcstor005).

| entry (gate max s) | where the time goes |
|---|---|
| `k136_replica_digest` (244) | a 240 s load, sized by time |
| `k121_late_entry` (237) | six hold groups in turn, each waiting the product's 38 s answer to the held caller |
| `b6 slow` (223) | injected 8 s per operation and a COMMIT held past the client's 60 s deadline |
| `pump_logging` (130) | 10 s and 25 s loads under 40 ms injected fsync; the rest is not broken down |
| `e3_catchup 5` (129) | six stop/restart rounds of about 15 s (turnover, 4 s down, catch-up, 3 s tail) |
| `k22_snapshot_import` (128; 64 here) | 26 s load then a fixed 20 s + 6 s RSS baseline wait; 26 s driving the log past a snapshot |
| `d4_plateau` (127) | a 75 s load sized by time, then the drain |
| `b6 full` (117) | fault steps on a full member; not broken down |
| `mount_silent_member` (114) | the product's 30 s start wait, twice, plus 14 s and 3 s mounts |
| `posix_expiry --private` (111) | many expiry phases of 5 to 12 s each, waiting on deadlines |

**No test was changed.** The loads sized by time (`k136_replica_digest`, `pump_logging`, `d4_plateau`, `k136_utimens_lanes`) are
race or progress detectors: the same work as fixed counts takes the same time, and less work needs a red run on a broken build,
which was not done. `d4` belongs to the D127 fixed-count work. The product waits (38 s, 30 s, 60 s) are the rows' subject.

## Further room, not taken

Twelve rows under 3x are still 30 s or more above 1.25 x their gate maximum (810 budget seconds by that estimate, without the
eight-copy measurement it needs): `e3_catchup` 3, 4, 5, `b6 full`, `k33_growth`, `mount_silent_member`,
`k35_fsync_degraded`, `k109_stalled_member_unmount`, `d4_progress`, `k38` (above), `k33_interrupt`, `k136_utimens_lanes`.

## Seen in the fcstor005 gate (devel, not investigated)

`test_qualify_driver.py` (`mount_path('/data1/07/w')` assert), `test_k122_same_chunk.py` (longest call 1.05 s over its 1.00 s
bound), `test_k122_same_chunk.py multi8` (10.92 s over 8.00 s), `test_k38_shared_chunk_pressure.py` ("no client ran under
dcache pressure"). Raw logs are not kept.
