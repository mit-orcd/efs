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

## This head

Measurements on `fcstor007`: NOTRUN yet.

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

The commits are on no kept branch. The product change as patches (source, tests, scripts including `join-stop.py` and
`join-hold-check.py`, which only work with it), on the ORCD shared home in `~/efs-artifacts/join-event-20261130/`:

| Patch | Applies to | SHA256 |
|---|---|---|
| `join-product-80bfc0eec.diff.gz` | devel `de6538f3d` | `1d26e289225c2f7fdad872ff075f18c4194ae14dafd6ed904dc54a04b1a86e3b` |
| `join-product-45399f8ba.diff.gz` | devel `93a80104b` | `daafeec60933c32fc3be4dc2826dcee7a7ae8bdd4158a654cf27160a2fed66c4` |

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

For the product table add a `wait` tree (devel's binaries with the new harness), apply the patch to `head`, and run
with `ARMS="dev wait head"`.
