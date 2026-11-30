# A new test cluster no longer loses a join retry; holding the join HELLO in the server was measured and not merged

Verdict: **PARTIAL**. Merged from this work: the test harness change only (ruling of Nov 30).
**The `test_k96_status_slots_live` row is not fixed.** Item: that row, over on `fstor007` in most gates; the proposal in
[gate-small-items](gate-small-items-20261129.md). No `tests/budgets.tsv` row, timeout or sleep changed; no product code
changed.

## Change (from devel `d6f4aee8e`)

- `tests/k33_daemons.py`: a new store starts only after its seed has logged `raft-host: up` (a restart, a seed that is
  down on purpose or is itself joining, an address and discovery do not wait). Since wave 171 daemons start faster than
  a seed listens; a joiner that asks too early gets no answer and asks again a second later.
- `tests/test_k33_setup.py`: which starts wait. It fails on devel's harness (Mac, 1 run).

## Measured: `01811d546` against devel `d6f4aee8e`

`fcstor007` (24 cores), Python 3.9, private user, network and mount namespaces, TCP. Product source identical in the
two trees.

Cluster start (`join-series.sh`, host otherwise idle, arms alternated, 62 of 62 runs passed), start of the test to
leaders placed, seconds:

| Driver (runs per arm) | Devel, median (mean) | This change, median (mean) |
|---|---|---|
| K96 test (15) | 3.17 (3.29) | 2.71 (2.68) |
| K131 rename driver (8) | 3.45 (3.35) | 2.50 (2.59) |
| K131 unlink driver (8) | 3.25 (3.30) | 2.40 (2.41) |
| all 31 | mean 3.30 | **mean 2.59** |
| runs in which a joiner asked too early and retried | 31 of 31 | 0 of 31 |

Whole suite: four gates (`gate-sampled.sh`, 967 commands, 8 jobs), alternated devel, change, devel, change; seconds
from `harness-seconds.py` and the sum of `timings.tsv`.

| Measure | Devel 1, 2 (mean) | This change 1, 2 (mean) | Difference of means |
|---|---|---|---|
| summed seconds of all commands | 5657.0, 5634.9 (5646.0) | 5487.5, 5532.8 (5510.2) | **-135.8 (-2.4 %)** |
| of which the 175 harness tests | 4415.9, 4395.8 (4405.9) | 4237.6, 4284.6 (4261.1) | -144.8 |
| gate wall time | 1171, 1165 (1168) | 1139, 1144 (1141.5) | -26.5 |
| failed commands | 18, 18 | 18, **19** | |
| over budget | 12, 11 | 13, 11 | |
| NOTRUN | 4, 4 | 4, 4 | |
| `test_k96_status_slots_live` (10 s) | 7.7, **13.3** | **10.2**, 9.3 | not decided by 2 runs |

- The 18 failing commands are the same names in all four (namespace-only, as in earlier gates). The fourth NOTRUN is
  the permission case of `test_k207_otrunc_writer`, which cannot run as namespace root.
- **The extra failure:** `test_posix_phase_trace`, second gate of the change (an assertion on the events its observer
  received, 186 expected), cause not established. It does not use the harness; run alone it passed 20 of 20 times on
  each tree.
- **Unit tests slower in both gates of the change** (their sources are identical): `test_append_transaction` 5.9 and
  5.1 s of 5 (devel 3.1, 3.8), `test_txn_retire` 12.2 and 12.3 s of 10 (devel 10.3, 10.2: over on devel too),
  `faults/test_follower_bound --stalled-compactor` 4.2 and 3.2 s of 5 (devel 0.2, 0.3), `test_query_delta` with
  `EFS_QUERY_DELTA_DIRS=1` 5.3 and 4.2 s of 5 (devel 2.7, 1.9). Run alone, alternated, 5 times per tree, medians:
  `append_transaction` 2.8 and 2.8 s, `txn_retire` 10.1 and 10.2, `query_delta` 1.8 and 1.9, `follower_bound` 0.2 and
  0.2. For `test_query_delta`, the one of the four that the gate script times, the extra time is waiting, not work: user
  plus system CPU 1.4 to 1.5 s in all four gates, wall 2.7 and 1.9 s on devel against 5.3 and 4.2, and over those
  windows `md0`'s mean write latency was 0.4 and 0.7 ms against 4.7 and 6.2 (utilisation 51 and 60 % against 81 and 82;
  2 or 3 samples each). What loaded the disk is not determined. For the other three, by inference the same: the shorter
  harness tests change what runs beside them. No row was changed.
- Over budget, change against devel: it adds `append_transaction` (both gates) and `query_delta` (one);
  `test_k131_rename_open` and `test_pack_compact_progress`, over in devel's first gate only, are under in both of the
  change's.
- Raw: ORCD shared home, `~/efs-artifacts/join-event-20261130/harness-01811d546.tar.gz`, SHA256
  `34fc993086d149df9991176ac6e006e89d68394004e00775f324cc558420b523` (logs, series, four gate directories; no stores or
  binaries).
- NOTRUN: the gate hosts, sanitizer lists (no C file differs), live scripts that use the harness but are in no suite.

## Why the product change is not merged

It made a seed that heard enough stores to propose hold each joining HELLO (at most 1.5 s) and answer it when the
formation proposal was persisted, instead of "pending" at once. Measured: it added about **0.14 s** to the harness
change's about 0.8 s per cluster start, and cost a new timed wait in the server and a joiner that, told to stop while
held, exits after **1.26 s** where devel's exits at once. Ruling: not worth it for a seventh of a second in tests.

All against devel `de6538f3d` on `fcstor007` (24 cores, Python 3.9, private namespaces), head `80bfc0eec`. `wait` is
devel's binaries with the new harness, so `head` against `wait` is the product change.

Start to leaders placed, host otherwise idle, arms alternated, 93 of 93 runs passed; medians, seconds.

| Driver (runs per arm) | Devel | Harness only | Both |
|---|---|---|---|
| K96 test (15) | 3.37 | 2.71 | 2.70 |
| K131 rename driver (8) | 3.75 | 2.89 | 2.40 |
| K131 unlink driver (8) | 3.34 | 2.40 | 2.50 |
| all 31, mean | 3.47 | 2.69 | 2.55 |
| runs in which a joiner asked too early and retried (of 31) | 31 | 0 | 0 |

The K96 test, 15 runs per arm, beside a gate of devel (load average 18 to 42):

| Measure | Devel | Harness only | Both |
|---|---|---|---|
| placed, median | 3.16 | 2.73 | 2.51 |
| whole, median | 9.53 | 9.62 | 8.60 |
| whole runs over 10 s (of 15) | 6 | 6 | 1 |
| runs with a joiner retry (of 15) | 14 | 0 | 0 |

- Gates of the product heads, 966 or 965 commands: the same 18 namespace-only failures as devel in every one; K96
  11.3, 11.4 (`80bfc0eec`) and 11.2 s (`45399f8ba`, the same change on devel `4e655404b`) of 10, devel 10.9.
- `45399f8ba`: 15 join, K204, K209 and K96 tests PASS (1 run each); an unanswered hold kept a live joiner and dropped a
  killed one, 5 of 5 each (patched copy). Stop while held: seed 0.16 to 0.31 s (devel 0.11), joiner 1.26 s 10 of 10.
- `80bfc0eec`: ASan list 107 of 107, TSan list 95 of 95, four join tests under TSan daemons with 0 reports.
- In the K96 test inside a gate the joiners were answered 1.05 s after the last arrived and the first writer request came
  2.4 s after the start; its 24 writers took about 8 of 10.5 s. What stretches the writers is not measured.
- `k34_stop_put` took 38.3 s of 15 once (a gate of `80bfc0eec`), cause not established; not reproduced in 57 repeats on
  that tree.

The branch with these commits (`claude/join-event-20261130`, head `563f907cf`, 10 commits) is deleted. They are kept as
a Git bundle outside Git, `/Users/mike/efs-artifacts/bundles/join-event-20261130-563f907cf.bundle`, SHA256
`a420316ad9eb5e3e09fdae08dc09a8be21f836edd95d9a3f7d85ca5781631b78`. The product change is also kept as patches on the
ORCD shared home, in `~/efs-artifacts/join-event-20261130/`:

| Patch | Applies to | Holds | SHA256 |
|---|---|---|---|
| `join-product-80bfc0eec.diff.gz` | devel `de6538f3d` | source and tests of the series, gates and sanitizer lists above | `1d26e289225c2f7fdad872ff075f18c4194ae14dafd6ed904dc54a04b1a86e3b` |
| `join-product-45399f8ba.diff.gz` | devel `93a80104b` | source and tests of `45399f8ba`, with `join-stop.py` and `join-hold-check.py` (they only work with this change) | `daafeec60933c32fc3be4dc2826dcee7a7ae8bdd4158a654cf27160a2fed66c4` |

Raw logs there (no stores or binaries): `base-de6538f3d.tar.gz`
`d36ae2694e6b261bcd315c8075726515a94c158c3e4360442b5a70588f43995a`; `head-45399f8ba.tar.gz`
`6917fc610a8df3019d588559a2e876cbdfe7bdc17104b29289e45ade866f657c`; `head-45399f8ba-stop-and-hold.txt`
`d853b452f4f8ecbbb9c754c14dc8112fca2b5878f02d5758330099c83701aff9`.

## Reproduce

On a Linux host, two trees under `W`, each built with
`make -j24 efsd efs-fuse efs-mgmt efs-bench tests/faults/efsd`: `dev` (devel) and `head` (this change).

```bash
bash scripts/evidence/gate-budget/join-series.sh W
```

Each gate is one run of one tree:

```bash
bash scripts/evidence/gate-budget/gate-sampled.sh G TREE
```

The suite's seconds and the failure and over-budget sets, one gate directory per name and one of them named `devel`:

```bash
/usr/bin/python3 scripts/evidence/gate-budget/harness-seconds.py TREE devel=G1/gate head1=G2/gate
```

For the product table: `dev` at a patch's base, `head` with that patch applied to the base, `wait` a copy of `dev` with
this change's `tests/k33_daemons.py`; run this change's script with `ARMS="dev wait head"`.
