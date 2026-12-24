# Where the time of the two K542 tests goes (Dec 24)

[K542](../k/K542.md). Measurement only: no budget, test or product change.
Verdict: **NOTRUN** as a gate; both tests passed in every run quoted.

## `tests/test_e3_catchup.py 5`

One run on node9901 (no other hold), commit `a949ef6e5e43` (devel plus the
wrapper), `tests/faults/efsd`, loopback TCP, stores in `/data1/efs/runs/k542-a949ef`.
6 rounds, 21,393 acknowledged files, **213 s**. The same run on fcstor004
(`1a08d4d76e05`, shared host): 98 s with 3,842 files.

```
make -j16 tests/faults/efsd efs-mgmt efs-fuse
EFS_STORE_ROOT=<run dir> EFS_MOUNT_ROOT=<mount dir> TMPDIR=<run dir>/tmp python3 scripts/evidence/k542/phases.py 5
```

| What | Line | Seconds (node9901) | fcstor004 | Kind |
|---|---|---:|---:|---|
| Read back every acknowledged file: survivor mount and returned mount each round, then all again | `:232-233`, `:264` | 152.0 (of it 53.3 the last pass; 18.0 recomputing the expected bytes, `:137`) | 38.4 | test's own check; product does the reads, 64,179 of them, about 2.4 ms each |
| Writers go on with the member down, 4 s per round | `:176` | 24 | 24 | fixed interval of the test |
| Writers go on with the member back, 3 s per round | `:220` | 18 | 18 | fixed interval of the test |
| Wait for `raft-host: up` after the restart | `:185` | 4.4 | 2.6 | product (and the formation waits) |
| Form the cluster | `:243` | 4.3 | 4.3 | product |
| Stop the victim, 6 times | `:167` | 2.9 | 4.4 | product |
| New leader after the stop, 4 rounds | `:174` | 2.5 | 1.7 | product |
| Mount and unmount, 13 each | `:158`, `:187`, `:262` | 2.7 | 2.8 | product |
| First 5 files of a round | `:162` | 1.2 | 1.2 | product |
| Returned member applies up to the leaders | `:213` | 1.1 | 0.1 | product |
| Replica digests equal | `:226` | 1.0 | 0.9 | test check |

No time-out of the test expired. The rounds write while they wait, so there is
no separate writing time.

**Reading.** The test reads each file three times, and the number of files is
whatever three writers manage during the round. A host that writes faster gets a
longer test: node9901 made 5.6 times fcstor004's files. The waits for the
product are about 20 s of 213.

## `tests/test_w159_apply_wait.py`

From the four kept runs of the timing reruns (node9901, held alone,
`~/orcd/scratch/efs/timing-031308/w159-*.out`, builds 1.0 and devel `6d6aa00c1f`).
Wall 61, 104, 62, 100 s.

| What | Line | Seconds, leaders apart (2 runs) | Seconds, one member leads both (2 runs) | Kind |
|---|---|---:|---:|---|
| 128 creates from 16 threads | `:81-84` | 37.6, 38.8 | 80.6, 76.1 | product, on the test's 20 ms per `fsync`, one at a time for all three members (`tests/live/w159_slow_fsync.c`) |
| 128 unlinks | `:89-93` | 9.4, 9.9 | 10.5, 10.4 | product, same |
| Wait for the counters' next line | `:102` | 6 | 6 | fixed interval of the test |
| Compile the preload, form, mount, stop | `:46`, `:62-67`, `:121` | about 8 | about 7 | setup |

Placement is from each run's member logs (`became leader term=1`): 4 of 4 runs
fit. It is [K256](../k/K256.md)'s effect. Why one member leading both costs twice
the fsyncs per create was not counted here.

## Budgets as the file has them

`tests/budgets.tsv` sets **165 s** for `test_e3_catchup.py 5` and **70 s** for
`test_w159_apply_wait.py`. The 129.1 s and 56.8 s in the K542 row are the
earlier measured maxima written in the reason column. Against the budgets:
e3 is 1.3 to 1.5 times over, w159 within budget with the leaders apart and 1.4
to 1.5 times over with one leader. [K448](../k/K448.md)'s cause (the host's
sync rate) does not explain these two: w159 sets its own sync time.
