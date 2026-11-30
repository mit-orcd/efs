# Merge gate, second branch: near-limit tests and small items (2026-11-29)

Purpose: the follow-ups of the [gate room work](gate-budget-20261129.md). Release gate: every merge into devel.
Branch from devel `21e63d19a`. No `tests/budgets.tsv` row, timeout or sleep changed.

## `test_k96_status_slots_live` and cluster formation

Verdict: formation faster, **PASS** (measured on fcstor007); under its 10 s row on fstor007 under gate load:
**NOTRUN**, and not guaranteed by this saving.

Where the test's time goes, devel, fcstor007, private namespaces, 3 runs per case, medians:

| Beside | Wall, s | The copy round, s | Written to `md0` while it ran, MB |
|---|---|---|---|
| nothing | 6.28 | 2.3 | 806 |
| nothing, durability calls no-ops | 6.00 | 1.8 | 658 |
| nothing, stores on a private tmpfs | 5.06 | 0.6 | 2 |
| 16 busy loops | 6.90 | 2.5 | 818 |
| 7 loops writing, syncing, renaming 64 KiB files | 8.44 | 3.7 | (includes the loops) |
| 2 loops writing and syncing 1 MiB blocks | 18.02 | 12.0 | (includes the loops) |

- The round is disk writes of the payload: the members keep 576 MB (180 MB of fragment files each, 7 MB `kv/wal`,
  3 MB `raft.log` on the member looked at). With the calls counted (3 runs, summed over members): `raft.log`
  `fdatasync` 7,102 to 8,230 calls of 720 to 801 us, `kv/wal` 2,828 to 3,178 of 1.3 to 1.4 ms, `fsync` 3,401 to
  4,437 of 0.7 ms.
- **The payload stays.** Smaller copies let the unfixed tree pass ([Task EA](k96-test-rounds-20261108.md)), and a
  1 MiB fixture was left out of a later merge (`3f6fe1067`).
- Outside the round: formation 2.3 s, leader placement about 0.8 s, stop 0.6 to 0.8 s, remove 0.2 s.

**Formation waited on two timers.** The joiners are started with the seed and ask before it listens, so they ask
again 1 s later. The seed proposes formation once the joined set has been quiet for 1 s (product design, kept), and
a joiner learned the proposal only at its next ask, again 1 s apart: the two raced, and `wait_members` read 1.3, 2.3
or 3.3 s.

| Change | Where |
|---|---|
| A new store is started only after its seed logged `raft-host: up` (a readiness wait on the log; restarts, joiners as targets and members with an armed exit fault unchanged) | `tests/k33_daemons.py` |
| A joiner asks every 100 ms while the cluster is forming, every second otherwise as before | `src/server/efsd.c` `join_as_new` |

The K96 test, 6 runs per arm, medians (minimum to maximum), seconds:

| Arm | `wait_members` | Start to both leaders placed | Whole test |
|---|---|---|---|
| devel | 2.35 (2.34 to 2.36) | 3.62 (3.40 to 3.73) | 6.88 (6.76 to 7.03) |
| harness wait only | 2.32 (1.32 to 2.32) | 2.93 (2.74 to 3.74) | 6.12 (6.02 to 6.95) |
| joiner re-ask only | 2.45 (2.44 to 2.45) | 3.50 (2.99 to 3.82) | 6.71 (6.40 to 7.00) |
| **both** | **1.42 (1.42 to 1.42)** | **2.33 (2.03 to 2.52)** | **5.45 (5.30 to 5.82)** |

Outside tests, a cluster formed by hand also learns its proposal within 0.1 s instead of up to 1 s. Cost: a joiner
that waits for more nodes asks ten times a second until the cluster forms. 125 test files import the harness; see the
gates below.

Reproduce, with `W/tree` built (`make -j24 test-bins`, `make efsd efs-bench efs-mgmt`) and `replay.py`, `nofsync.c`,
`synccount.c` in `W`:

```bash
bash scripts/evidence/gate-budget/cmd-wait.sh W "alone count nofsync tmpfs files:7 stream:2 cpu:16" 3 /usr/bin/python3 -u tests/test_k96_status_slots_live.py
```

Each harness step's time: `scripts/evidence/gate-budget/k33-phases.py tests/test_k96_status_slots_live.py`, run from
the tree inside `unshare -rnm` with `lo` up. The four arms are `efsd` and `k33_daemons.py` of devel and of this branch
in the four combinations (`efsd` `4035b1a8` devel, `9fdb673d` with the re-ask).

## The K131 test's drivers and a port range

Verdict: **PASS** (fcstor007, one run per arm, private namespaces). `test_k131_rename_open.py` starts two drivers
as child processes; `gate_ports.py` replaced the harness's port picker only in its own process, so their six `efsd`
listeners used ephemeral ports.

The range now lives in `tests/k33_daemons.py`: with `EFS_EVIDENCE_PORTS=LOW-HIGH` set, `free_port` picks only from
it, in the test and in every driver that inherits the environment. Unset, the kernel picks as before. `gate_ports.py`
only sets the variable (default 18900 to 18999) and runs the script. Evidence scripts that replace `free_port`
themselves are unchanged.

| Arm | `efsd` processes | Distinct listening ports | Outside 18500 to 18599 | Test |
|---|---|---|---|---|
| unset | 6 | 6 (36407 to 51583) | 6 | PASS, 20.4 s |
| `EFS_EVIDENCE_PORTS=18500-18599` | 6 | 5 (18500 to 18504) | 0 | PASS, 19.2 s |

The second driver may reuse a port the first one released. Limit: one test at a time per range (two processes can
pick the same port), so a parallel gate cannot share one range.

Reproduce from a built tree, listing the listeners with `ss -Hltnp` while it runs:

```bash
EFS_EVIDENCE_PORTS=18500-18599 python3 tests/test_k131_rename_open.py
```
