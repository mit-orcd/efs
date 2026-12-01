# Merge gate, second branch: near-limit tests and small items (2026-11-29)

Purpose: the follow-ups of the [gate room work](gate-budget-20261129.md). Release gate: every merge into devel.
Branch from devel `21e63d19a`; devel `48893f6a4` and `442c86344` merged on Nov 30. No `tests/budgets.tsv` row, timeout or sleep
changed. **`test_k96_status_slots_live` is not fixed here**: the two cluster-formation changes of `a7332e225` were
taken out after review (below).

## `test_k96_status_slots_live` and cluster formation

Verdict: **not fixed**. A cluster start can lose about a second less, but only with a product change that this branch
does not make ([proposal](#proposal-the-seed-tells-a-waiting-joiner-when-its-proposal-is-fixed)). Under its 10 s row
on fstor007 under gate load: **NOTRUN**.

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

**Formation waits on two timers.** The joiners are started with the seed and ask before it listens, so they ask
again 1 s later. The seed proposes formation once the joined set has been quiet for 1 s (product design, kept), and
a joiner learns the proposal only at its next ask, again 1 s apart: the two race, and `wait_members` reads 1.3, 2.3
or 3.3 s.

Two changes were tried in `a7332e225` and are **taken out**:

- The poll: a joiner asked every 100 ms while its cluster was forming (`src/server/efsd.c` `join_as_new`). It lowers
  a retry interval in the product's join path and polls ten times a second for as long as formation is pending,
  indefinitely if it stalls: a timing change (review, Nov 30).
- The harness wait: `tests/k33_daemons.py` started a new store only after its seed had logged `raft-host: up`. Alone
  it does not pay.

fcstor007, private namespaces, arms alternated, no other load, medians (minimum to maximum), seconds. Devel is
`48893f6a4`; the third arm is the two changes together.

| Driver (runs) | Measure | Devel | Harness wait only | Wait and poll |
|---|---|---|---|---|
| K96 test (15) | start to leaders placed | 3.19 (2.88 to 4.01) | 2.91 (2.22 to 3.72) | 2.51 (2.01 to 3.13) |
| K96 test | whole | 6.59 (6.19 to 7.31) | 6.29 (5.42 to 7.24) | 5.63 (5.23 to 6.42) |
| K96 test | `wait_members` | 2.34 (2.33 to 2.35) | 2.32 (1.32 to 2.33) | 1.42 (1.42 to 1.43) |
| K131 rename driver (8) | start to leaders placed | 3.42 (2.56 to 4.36) | 3.42 (3.01 to 3.52) | 2.37 (2.12 to 2.92) |
| K131 rename driver | whole | 11.91 (11.13 to 15.60) | 11.99 (11.68 to 14.62) | 10.84 (10.62 to 11.14) |
| K131 unlink driver (8) | start to leaders placed | 3.37 (2.96 to 4.16) | 3.51 (3.02 to 3.82) | 2.52 (2.11 to 2.62) |
| K131 unlink driver | whole | 9.38 (8.79 to 12.33) | 9.44 (8.84 to 12.39) | 8.56 (8.05 to 11.40) |

The wait alone changes nothing on two of the three drivers and 0.3 s of the median on the third, with overlapping
ranges. In an earlier series of 6 runs the poll alone did not save the second either (K96 whole 6.71 against 6.88).

### Proposal: the seed tells a waiting joiner when its proposal is fixed

Not built.

- Today the seed answers a joiner's HELLO at once, "pending" (`server_member_hello_join`, `raft_host.c`), persists
  its proposal after the quiet second (`host_seed_propose`), and the joiner learns it at its next HELLO.
- Event form: the seed holds a pending joiner's HELLO and answers it when the proposal is persisted, and no later
  than a bound inside the joiner's receive timeout. No new message and no faster polling. The other form, the seed
  connecting to the joiner, needs more: a joiner binds its endpoint before its first HELLO but, by reading, serves
  nothing on it while joining.
- To study first: what a held reply costs the seed (a connection and a handler per waiting joiner), the candidate
  freshness window (`HOST_CAND_FRESH_US` counts HELLO arrivals), the joiner's receive timeout and its stop signal.
- It also needs the harness wait above: a joiner that asks before the seed listens still loses its 1 s retry, and an
  answer cannot be held by a seed that is not there.
- Saving per cluster start: **about 0.7 to 1.05 s** (median start to leaders placed, the three drivers above). The
  poll arm stands in for the event; an event could save up to 0.1 s more (estimate).
- Saving per gate: **about 12 s of wall time** (estimate). In whole gates on fcstor007 the 166 tests that use the
  harness took 4,009, 4,006 and 4,027 s of pool time with both changes (`a7332e225`, 3 runs) and 4,085 and 4,083 s
  without them (devel `21e63d19a` and `586f0011d`); in the serial phases 107 to 109 s against 110 to 111 s. About 70 s
  of pool time at 8 jobs is 9 s, plus 3 s. The gates themselves took 1,114 to 1,116 s with the changes and 1,129 and
  1,131 s without. Computed by
  [`harness-seconds.py`](../../../scripts/evidence/gate-budget/harness-seconds.py)
  `TREE devel=DIR NAME=DIR ...` over the gates' `timings.tsv` and `summary.txt`.

What ran: devel `48893f6a4` (`efsd` `7f6fce07`); the branch tree with `efsd.c` back to devel and the wait still in,
on base `21e63d19a`, which does not differ under `src` (`f16166bf`); and that tree with `src/server/efsd.c` of
`a7332e225` (`ef3bdab6`). To reproduce: three built trees of `48893f6a4`; give the second `tests/k33_daemons.py` of
`a7332e225` (`git show a7332e225:tests/k33_daemons.py`), the third that file and `src/server/efsd.c` of `a7332e225`
(`git show a7332e225:src/server/efsd.c`), then `make efsd tests/faults/efsd`. Per run, from each tree in turn, with
`K` this branch's `scripts/evidence/gate-budget/k33-phases.py` (the rename driver also takes
`K131_MODES=rdonly,wronly,trunc,creat K126_ROUNDS=500`):

```bash
setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child \
  sh -c 'ip link set lo up && python3 -u K tests/test_k96_status_slots_live.py; exit $?'
setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child \
  sh -c 'ip link set lo up && python3 -u K scripts/evidence/k126/rename_open.py; exit $?'
setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child \
  sh -c 'ip link set lo up && python3 -u K scripts/evidence/k131/unlink_open.py; exit $?'
```

The table of where the time goes: `W/tree` built (`make -j24 test-bins`, `make efsd efs-bench efs-mgmt`), `replay.py`,
`nofsync.c` and `synccount.c` in `W`:

```bash
bash scripts/evidence/gate-budget/cmd-wait.sh W "alone count nofsync tmpfs files:7 stream:2 cpu:16" 3 /usr/bin/python3 -u tests/test_k96_status_slots_live.py
```

## The K131 test's drivers and a port range

Verdict: **PASS** (fcstor007, one run per arm, private namespaces). `test_k131_rename_open.py` starts two drivers
as child processes; `gate_ports.py` replaced the harness's port picker only in its own process, so their six `efsd`
listeners used ephemeral ports.

The range now lives in `tests/k33_daemons.py`: with `EFS_EVIDENCE_PORTS=LOW-HIGH` set, `free_port` picks only from
it, in the test and in every driver that inherits the environment. Unset, the kernel picks as before. `gate_ports.py`
only sets the variable (default 18900 to 18999) and runs the script. Evidence scripts that replace `free_port`
themselves are unchanged. Run again on `586f0011d`: PASS, 6 `efsd` processes, 5 distinct listening ports, none outside
the range. On `8c8e59501` (devel `442c86344` merged, which brought `EFS_EVIDENCE_REUSE` into the picker), 1 run each:
PASS directly with the range (6 `efsd` processes, ports 18500 to 18504) and through `gate_ports.py` with
`EFS_EVIDENCE_REUSE=1` (6 processes, ports 18500 to 18502), none outside (`efsd` `3a73b689`; logs in `range.tar.gz`
beside `raw.tar.gz`, SHA256 `be33dc5e555cb5154d73465ee096165dd564da0a44d11a49c3cacb48c65465da`). By reading, not run:
with `REUSE`, a child driver can take a port its parent holds and does not yet listen on, one more reason for one
test per range. Since review: a bind error other than "address in use" is raised as it is, and a low port
of 0 is refused (checked on the Mac: `0-5` refused, a busy port skipped, a used-up range and a foreign address
reported).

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

## `test_k131_rename_open`: what would remove waits

Verdict: **no change to this test**; the candidates below are measured or estimated and **not applied**; which wait
stretches the test on fstor007: **NOTRUN**. All fcstor007, private namespaces. The two tables below were measured on
the trees of `a7332e225`, with the formation changes since taken out; they describe the loop after the cluster has
formed.

### Syncs and Raft entries in the rename loop

3 runs per setting, medians; entries are the commit index of both groups from leader placement to stop; syncs are
summed over all processes ([`k131-syncs.sh`](../../../scripts/evidence/gate-budget/k131-syncs.sh)).

| Setting | Loop, s | Opens on mount B | Entries | `raft.log` syncs | `kv/wal` syncs |
|---|---|---|---|---|---|
| one round, no opener | 0.0 | 0 | 40 | 186 | 157 |
| 500 replaces, no opener | 2.4 | 0 | 8,544 | 25,622 | 24,959 |
| 1,000 replaces (`f` and `g`), no opener | 5.0 | 0 | 17,041 | 51,099 | 49,965 |
| 500, read-only opener | 2.6 | 1,075 | 10,692 | 31,171 | 29,278 |
| 500, write-only opener | 3.1 | 3,502 | 17,544 | 49,986 | 46,519 |
| 500, `O_CREAT` opener | 3.0 | 3,319 | 16,907 | 48,230 | 44,790 |
| 1,000, truncating opener | 5.9 | 4,417 | 32,105 | 90,989 | 82,177 |
| the test: 1,000, four openers | 6.7 | 19,097 | 43,276 | 115,290 | 100,163 |

- **17.0 entries per replace** (create, 4 KiB write, close, rename over), both writer rows. Which commands they are:
  NOTRUN.
- **Entries per open and close**, against the writer row of the same run: read-only 2.0, `O_CREAT` 2.5, write-only 2.6,
  truncating 3.4, and 1.4 in the test, where openers of one file share a mount's open. By reading, the first open of a
  file on a mount commits a lease OPEN and the last close its release (`efs_open_acquire_fileid_run` in
  `src/client/efs_fuse/open.c`; the request is built in `src/client/inode_rpc.c`). Reads commit too.
- The openers add 26,235 of the 43,276 entries but 1.7 s of the 6.7 s alone: the loop is mostly mount A's own chain.
- Syncs: about one `raft.log` and one `kv/wal` `fdatasync` per entry per member without openers (64 to 65 us each
  here), 0.9 and 0.8 in the test. Whether an operation waits for both in turn is NOTRUN; under disk load the loop was
  as long as one member's `raft.log` syncs alone ([room page](gate-budget-20261129.md#what-test_k131_rename_openpy-waits-for)).

### Candidates

| What | Removes | Measured or estimated | State |
|---|---|---|---|
| Test: one cluster for both drivers | A formation, two mounts and a stop | A one-round run of the rename driver, which is that overhead, takes 4.3 s (3.9 to 4.3, 3 runs, with process start): about 4 s of 19.5. Estimate | Not built |
| Test: unlink driver's 200 sleeps of 20 ms replaced by "each opener has completed one open" | Fixed sleeps | Table below | **Not applied: it covers less** |
| Product: the formation event [above](#proposal-the-seed-tells-a-waiting-joiner-when-its-proposal-is-fixed) | One lost retry per driver start | About 0.85 to 1.05 s per driver (the poll arm standing in) | Proposal |
| Product: fewer entries per replace, or a cheaper open lease | Syncs under disk load | Not studied; the lease request is in `inode_rpc.c` | Proposal |

Not proposed, because they hide the wait: a larger row or more slots, fewer rounds, throttled openers, stores on tmpfs.

The sleep replacement, 5 runs per cell, all rc 0 and no bad errno, medians (minimum to maximum); wall includes the
driver's own cluster:

| Beside | Driver | Wall, s | Raced rounds of 200 | Opens |
|---|---|---|---|---|
| nothing | as committed | 8.90 (7.99 to 11.43) | 127 (114 to 129) | 9,048 |
| nothing | replaced | 5.84 (5.60 to 8.39) | 71 (46 to 79) | 2,738 |
| 16 busy loops | as committed | 8.68 (8.66 to 9.07) | 122 (105 to 128) | 6,521 |
| 16 busy loops | replaced | 6.30 (5.86 to 9.58) | 100 (95 to 110) | 2,733 |
| 7 write and sync loops | as committed | 9.82 (9.31 to 12.67) | 104 (98 to 106) | 3,446 |
| 7 write and sync loops | replaced | 7.20 (6.89 to 10.78) | 149 (141 to 156) | 1,861 |

The replaced driver is `unlink_open.py` with an event per opener, set after its first completed open, and
`for e in looping.values(): e.wait(10)` in place of `time.sleep(0.02)`.

Reproduce (`W` as for `cmd-wait.sh`, with `k33-phases.py` and `cmd-wait.sh` in it):

```bash
bash scripts/evidence/gate-budget/k131-syncs.sh W 3
```

## Small items

| Item | Change | Check |
|---|---|---|
| `chunk_get_worker` counted read holes in two plain `static` variables shared by the GET workers | `src/client/read.c`: relaxed atomics, and a compare-and-swap so one worker prints the line of each second | [Checks](#checks) |
| `tests/test_pub_stage.c` failed LeakSanitizer: three cases never freed their store | Three `efs_kv_mem_free` calls | [Checks](#checks) |
| `scripts/refit_test_budgets.py` added the whole exclusive phase in series, 68 s above the recipe check ([room page](gate-budget-20261129.md)) | It reads `LANE` and `BESIDE` from the runner as the recipe check does; kept, since its own test and the calibration pages use it | `tests/test_refit_test_budgets.py` PASS (new lane case); on today's recipe with declared budgets both models give 1643 s (pool 1389, exclusive 254) |

No sanitizer list changed: `tests/sanitizer_check.sh` is as on devel. The test this counter keeps off the TSan list,
`test_k190_size_past`, is on the unmerged branch `claude/k190-size-past-refused`. Adding it to the list is that
branch's change and was not done or run here.

## `test_report_stepdown`: where its time goes

Verdict: cause of the long tail found, **PASS**; nothing changed; the run on intel2 (71.2 s against its 65 s row):
**NOTRUN**. fcstor007, private namespaces, 3 runs, seconds:

| Run | Cluster formed | Fixed step-down schedule | Final check of the file (`verify`) | Whole test |
|---|---|---|---|---|
| 1 | 1.5 | 28.1 | 13.7 | 45.0 |
| 2 | 1.7 | 28.1 | 16.2 | 48.5 |
| 3 | 1.9 | 28.1 | 14.5 | 46.2 |

The schedule is seven waits of `GAP_S` by design (one leader change per bound). In four further runs `verify` spends
12.3 to 14.7 s reading the file 4 KiB at a time (`scan`), and a whole-file read of the same 10.6 to 11.4 MB takes
0.15 to 0.27 s.

### Product finding: small reads of a file written by appends

2 runs, the same mount unless named; the appended file is the test's (four writers, 4 KiB `O_APPEND` records), the
plain file has the same size and was written by one `write()`. Seconds to read the whole file with the given `read()`
size:

| File | 4 KiB | 32 KiB | 128 KiB | 1 MiB |
|---|---|---|---|---|
| appended | 13.6, 14.1 | 1.72, 1.79 | 0.45, 0.46 | 0.157, 0.153 |
| plain | 0.18, 0.18 | 0.024, 0.023 | 0.008, 0.007 | 0.007, 0.008 |
| appended, second mount, first and repeated 4 KiB read | 13.8, 14.5 and 13.8, 14.4 | | | |
| plain, second mount, first and repeated 4 KiB read | 0.17, 0.20 and 0.11, 0.15 | | | |

A `read()` of the appended file costs about 4.6 to 5.7 ms at any size up to one chunk (61 to 72 us for 4 KiB of the
plain file), and a repeat gains nothing. File sizes: 12.07 and 10.45 MB. By reading, not measured: every open sets
`direct_io`, so each `read()` reaches the client, and on a read-cache hit `chunk_get_worker` paints every span of the
chunk's mapping again (`overlay_chunk_deltas_ce`), one fetch per span; the zero-copy path skips chunks that have
spans. Whether each read repaints spans or refetches the chunk: NOTRUN.

| Option | Effect | Cost |
|---|---|---|
| Test: `scan` reads in large blocks | About 13 s of the 45 to 48 on fcstor007 (estimate) | The harness is shared with the append tests; the test stops reading an appended file in small pieces |
| Product: a cache hit does not repaint spans its image already holds | The test's tail and every small reader of an appended file | A read-consistency change (an image stored by the writer still needs the repaint); needs a design and a review |

Ruling (coordinator, Nov 30): row K212, OPEN; whether it blocks alpha is put to the user. The test is not changed. The
product option is its own task, not started.
Measured since, with a design: [K212 page](k212-append-read-20261130.md).

Reproduce: in a copy of `tests/test_report_stepdown.py`, before `ok, summary = verify(`, time `path.open('rb',
buffering=0)` read loops of the four sizes on `path` and on a file made by `write_bytes` of the same size, then the
same through `Mount(c, 2, 'mnt2')`.

## Stale live tests (list only, nothing changed)

fcstor007, private namespaces with `/data1` and `/data2` hidden, one run each, test files as on devel.

| Failed here | What failed |
|---|---|
| `client_report_many_inodes.c` | No longer compiles: too few arguments to `efs_client_put_fragments_parallel` (the other 30 C files in `tests/live` pass `gcc -fsyntax-only`) |
| `get_pair_deadline.py` | Its slice of `read.c` no longer compiles (`get_pair_start` undeclared) |
| `io_stats_smoke.py` | Disk counter assertion (known on devel since `595b1266d`) |
| `ticket_put_cluster.py` | `EADDRINUSE`: it binds the ports its own cluster holds |
| `publication_pending.py` | `efsd` refuses `--node-id` (removed, K33) |
| `query_publication.py` | The same; it also sets `EFS_COMMANDS_SERVER` (removed, D42) |
| `checkpoint_sync_fault.py` | The same options and variables (also `EFS_RAFT_BATCH_NOOP`); its default work directory is under `/data1` |

Stale by reading, not run: each starts `efsd` with `--node-id` (several also with `--direct-io`), which `efsd` refuses,
or expects it in a running daemon's command line: `rdma_snapshot_lag.py`, `rdma_degraded_read.py`,
`rdma_async_commit.py`, `rdma_four_node_qualification.sh`, `w154_rebuild_on_return.py`, `gc_retained_table.py`,
`gate_k28_five_node.sh`, `server_shutdown.py`, `raft_read_freshness.py` (two unit tests read its source),
`reclaim_crash.py`, `replay_close_cleanup.py`, `private_intel_queue_pause.py`, `orcd_qvote/experiment.py`,
`orcd_qvote/finalize.py`, `orcd_raft_kv/runner.py`. `gate_rounds.py` runs `tests/test_put_hint.py`, retired under
W154, and two of the files above.

Ruling (coordinator, Nov 30): those that no longer compile or are refused are to be deleted, or repaired where a plan,
the recipe, a budget row or a row's reproducer names them, on a branch of their own. Not started. The coordinator parks the two
intermittents seen in the gates above as known errors.

Passed: `a11_revoke_timing.py 20`, `e2_peer_stop_loop.py --runs 1 --members 3`, `member_stop_loop.py --stops 1`. Every
other file in `tests/live`: not examined by a run.

## Whole gate on the merged head `586f0011d`

Verdict: the same failures and the same tests over budget as devel's run, **PASS** as a comparison; the gate's own
status is FAIL in this namespace, devel's too; the acceptance gate on the gate hosts: **NOTRUN**; sanitizer lists on
this head: **NOTRUN** (its product code is that of `a7332e225` with `efsd.c` as on devel).

fcstor007, as the runs below (`efsd` `df1c9826`, `efs-fuse` `ba0e692b`), 1 run: **957 commands, FAIL 18, over budget
10, NOTRUN 3, 1131 s**. Compared with the devel run below (`21e63d19a`); devel's later commits up to `48893f6a4`
change nothing under `src`.

Rows near their limit in this run, seconds of budget (devel's run in brackets): `test_k96_status_slots_live` **9.8 of
10** (9.0), `test_k131_rename_open` **28.2 of 30** (25.3), `test_pack_compact_progress` **29.4 of 30** (28.9). None of
the three is fixed on this branch. `test_k122_same_chunk` and `test_posix_phase_trace` passed.

Logs and result files of this run and of the formation timings: `raw2.tar.gz` beside `raw.tar.gz` (below), SHA256
`d18af45dec2c891d467e27931176eccedfca499c5bb681d44e51491f59791d02`.

## Whole gates and sanitizer lists on `a7332e225`

These runs had the two formation changes that have since been taken out.

Verdict: three branch gates against one devel gate; no failure that is absent on devel appeared in more than one of
them, **PASS** as a comparison. Every run's own gate status is FAIL in this namespace, devel's too; the acceptance
gate on the gate hosts: **NOTRUN**.

fcstor007 (24 cores, `md0` mirror, gcc 11.5), tree `a7332e225` against devel `21e63d19a`, each tree unpacked from the
`6ede10a1e` base plus `git diff --binary` without `graphify-out` (`efsd` `fae190a6` branch, `e69aec69` devel;
`efs-fuse` `2e388d84`, `43821348`). One run at a time, in the order branch, devel, branch, branch;
[`gate-sampled.sh`](../../../scripts/evidence/gate-budget/gate-sampled.sh) (`make test-all`, 8 jobs, private
namespaces, tests as namespace root). Devel then moved to `72f5ef6cd` with no change under `src`, `tests` or
`Makefile`.

| Run | FAIL of 957 | Over budget | NOTRUN | Wall, s |
|---|---|---|---|---|
| devel | 18 | 10 | 3 | 1129 |
| branch 1 | 19: the 18 and `test_posix_phase_trace` | 10, the same | 3 | 1114 |
| branch 2 | 18, the same | 10, the same | 3 | 1114 |
| branch 3 | 19: the 18 and `test_k122_same_chunk` (whole) | 11: the 10 and `test_pack_compact_progress`, 30.6 of 30 s | 3 | 1116 |

- The 18 on both trees: `test_rdma_xprt`, `test_rdma_segmented` (7 modes), `test_declaration_gate`,
  `test_soak_deep_phase_only`, `test_gate_rounds_cancel`, `test_runtime_exe_identity`, `test_qualify_driver`,
  `test_valgrind_verdict`, `posix_expiry.py --private`, `test_server_processes`, `test_w125_harness`,
  `test_bench_profile`. NOTRUN: the cluster stop scripts, RDMA Memcheck, the RDMA hardware runs.
- ASan list on the branch: **PASS**, 105 run, 0 failed. TSan list: **PASS**, 93 run, 0 failed. Devel's lists: NOTRUN.

Tests this branch touches or watches, seconds (budget); branch runs 1 to 3, then devel:

| Test | Branch | Devel |
|---|---|---|
| `test_k96_status_slots_live` (10) | 8.1, 6.9, 7.1 | 9.0 |
| `test_k131_rename_open` (30) | 23.1, 24.7, 24.1 | 25.3 |
| `test_report_stepdown` (65) | 44.6, 47.2, 47.5 | 46.4 |
| `test_pack_compact_progress` (30) | 29.1, 29.2, 30.6 | 28.9 |

`test_pack_compact_progress` does not use the cluster harness and ran within 1.1 s of its row on devel.

### The two failures only a branch gate had

| Test | Failed as | Repeated, branch and devel |
|---|---|---|
| `test_k122_same_chunk` (whole) | longest write and `fsync` 1.82 s, bound 1.00 s; content and replica checks passed | 10 batches of 4 branch and 4 devel runs at once: 40 of 40 PASS on each; longest call median 0.22 and 0.20 s, 90th percentile 0.31 and 0.27, maximum 0.36 and 0.42 |
| `test_posix_phase_trace` | the collected trace events differ from the expected 186 (a Python test of the POSIX suite's tracer; the branch changes none of its files) | 50 alternating runs each, one at a time: 50 of 50 PASS on each |

In the failed `test_k122_same_chunk` run, one `fsync` on each mount spent 1.69 and 1.70 s in its flush, ending 0.05 s
apart, and neither mount logged a `report-stale` round from 40.28 to 42.23 s on the log's clock (both had been
logging them): not the retry chain that explained earlier slow calls on this test
([page](k122-late-report-20261111.md)). The members' logs show no leader change then (placement was 1.5 s earlier).

The stall coincides with the worst disk sample of that gate. In the 2 s `iostat` sample stamped 04:23:41Z, `md0`
write await was 26.5 ms (the maximum of 558 samples; median 0.20, 99th percentile 2.95) at 99.9 percent utilisation:
one mirror member (`sda`) answered in 13.5 ms (its maximum too), the other in 0.35 ms. The next sample shows a burst
of 184 MB/s with a queue of 44. **Coincidence, not proof:** how 26 ms writes add up to 1.7 s was not traced. The test
starts its cluster through the changed harness; neither repeat recreated a gate's load, and passing repeats do not
prove the branch has no part.

Repeat both from built trees `W/head` and `W/dev` (`one` runs a test in private namespaces with `lo` up and a private
`TMPDIR`):

```bash
cd W && one() { mkdir -p tmp/$3; (cd $1 && TMPDIR=$PWD/../tmp/$3 exec setpriv --pdeathsig KILL unshare -rnmpf --mount-proc --propagation slave --kill-child sh -c 'ip link set lo up && timeout 120 python3 "$@"; exit $?' sh $2) > $3.log 2>&1; echo "$1 $2 rc=$? $(grep -ho 'longest call [0-9.]*s' $3.log)"; }
for b in $(seq 10); do for i in 1 2 3 4; do one head tests/test_k122_same_chunk.py k$b$i-h & one dev tests/test_k122_same_chunk.py k$b$i-d & done; wait; done
for i in $(seq 50); do for t in head dev; do one $t tests/test_posix_phase_trace.py p$i-$t; done; done
```

Raw output (logs and result files only; trees, stores and build output removed): ORCD shared home,
`~/efs-artifacts/gate-small-20261129/raw.tar.gz`, SHA256
`d16caf9e4759b8a60c3d8a34e080f2551d497926dd3e0165693341ba2b2b6cbd` (578 files, list in `FILES.txt`; each gate's disk samples are its `iostat.txt`).

## Checks

fcstor007 (gcc 11.5, Python 3.9.25), private namespaces:

| Check | Result |
|---|---|
| `test_get_integrity`, `test_host_outbox`, `test_k185_read`, `test_get_pool_budget`, `test_refit_test_budgets` | PASS, 1 run each |
| `test_pub_stage` built with ASan and LeakSanitizer, devel test file | FAIL: 1,078,995 bytes leaked in 37,056 allocations |
| The same, this branch | PASS |
| The same on `8c8e59501`, with the test case devel added since | PASS |
| TSan of the read-hole path with two workers | NOTRUN: no test on devel reaches it |
