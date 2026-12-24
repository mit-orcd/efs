# 1.0.1: known reds and NOTRUN before the gate (Dec 23)

Read from the pages of today's gates, nothing run. For the [freeze page](alpha-1.0.1-freeze-20261223.md)'s rule that every
red and NOTRUN is named before the gate starts.

## Look at these first

1. **One `pwrite()` `EIO` in a K508 fix arm, no row yet.** Given a reason (stopped and full member, no quorum); K508's
   session owns the answer.
2. **`test_telemetry` abort: unexplained.** Carried by [K447](../k/K447.md) only as a "watch" note on a row whose state is FIXED.
3. **Still open:** K485 step 1's gate is not closed (member cells still running); K508's ASan list (not run yet) and the
   rest of its TSan list. **`k201_ordered_size` is red under ASan on `devel` (LeakSanitizer), no row yet.**
4. **No page shows a `test-long` run** for any of the six: it is part 1 of the release gate (`make test-all`).
   `test_k211_turn_content.py` ([K388](../k/K388.md)) and the `k249` / `k252` fault-build cases therefore have no figure
   from today.

## Pages read

| Gate | Branch and page (on that branch) | Head / base |
| --- | --- | --- |
| K465 with K518 | `claude/pair-k465-k518` `cf361f65e`, `k465-k518-pair-gate-20261223.md` | `fa77264fb9` / `9c38d50927` |
| K398 | `claude/k398-landing` `49473f11c`, `k398-protocol-27-20261223.md` | `aaf671b7ba` / K498 head |
| K497 | `claude/k497-landing` `25aa0bb04`, `k497-landing-gate-20261223.md` | `f000422713` / `f3ef950d96` |
| K508 | `claude/k508-landing` `1ade1d678`, `k508-fix-20261223.md` | `6fe944d8547f` / K500 head `f3572ed8a7`, `devel` |
| K485 step 1 | `claude/k485-step1-landing` `ac2fd847f`; figures from its session's message, logs not re-read by it | `ac2fd847f` / `a1141b92d` |
| K387 | `claude/trial-k387-k484-k500` `4e2c194e1`, `k387-landing-gate-20261223.md`; counts from its session, filled page on `claude/k387-landing` `723c57229` | `434bd8121c` / `9f247620a` |

K508's landing runs after its page, as its session reports them (partial): `make -i test` on fstor007, head `52e5b313d455` or
`e312ca305972` (same `src` as `1ade1d678670`) and base `8dd3392ac70b`, no ignored or aborted line on either; member cells
(frozen, frozen with truncate, stalled, one killed) on node9900, head `e312ca305972` beside `db71a4976b49`, three rounds,
24 of 24 rc 0.

## Reds

Red / runs. "None" in the row column means no K row carries it.

| Test | List | Host | Head | Base | Reason | Row |
| --- | --- | --- | --- | --- | --- | --- |
| `test_member_view` ("member 2 moved", line 92; "mount refuses a table the record contradicts", line 346) | make -i test (K497) | fcstor006 | 1 of 1; alone 0 of 20; both sanitizers pass | 0 of 1; alone 0 of 20 | shown by forcing it: the test's "another endpoint", `ports[2] + 1000`, was another member's port; test only | none; repaired by `9d8ef17df5`, lands with K497, no known red after that |
| `test_node_probe_exchange.py short_read` | make -i test (K387) | fstor007 | 1 of 1 (plain build); alone 0 of 340; with a 100 ms delay 5 of 5 | 0 of 1; alone 0 of 340; delayed 5 of 5 | product race: a silent member answers between the two looks | [K525](../k/K525.md) |
| `k36_recovery` ("node 3 did not refuse one"), test as it was | TSan (K387) | fstor007 | 4 of 19 | 0 of 19 | a reset dial marks a restarting member full; `fsync()` returns 0 with two copies of three | [K524](../k/K524.md), named limit |
| `k36_recovery`, test as changed on the landing branch (waits for the restarted member) | TSan (K387) | fstor007 | 0 of 20 | 0 of 5 | the same, waited out by the test | [K524](../k/K524.md) |
| `k106_accept_starved` (green; listed because it must be ten of ten) | TSan (K387) | fstor007 | 0 of 10 | not run | known red until K387 is in | [K106](../k/K106.md) |
| `k106_accept_starved` (`fsync()` `EIO` after 33 s) | TSan (K508), `TMPDIR` on NFS | fstor007 | 1 of 4 | 1 of 3 (K500 head) | the same | [K387](../k/K387.md) |
| `k106_accept_starved` | TSan (K508), `TMPDIR` on data volume | fstor007 | 1 of 3 | 0 of 3 (K500 head) | the same | [K387](../k/K387.md) |
| `k106_accept_starved` (`fsync()` `EIO` after 32.8 and 37.8 s) | TSan (K497 and K474 sessions) | not said | not run | 1 of 10, `devel` `fc7ac42ce0` | member at its accept limit; the freeze wants 10 of 10 with K387 in | [K387](../k/K387.md) |
| `d4_progress` (2 reports, a data race at `raft_host.c:16290`, `query_page_capture`, among them) | TSan (K508, full list, still running) | fcstor003 (head), fstor007 (base) | 1 of 1, head `e312ca305972` | running | server data race, not K508's (client only) | [K513](../k/K513.md) |
| `k201_ordered_size` (LeakSanitizer) | ASan (K485 step 1) | not said | head passes | 1 of 1 | a leak on `devel` | **none** |
| `test_telemetry` abort | make -i test (K398) | fcstor005 | 0 of 1 | 1 of 1 | unexplained, seen once before (`test_telemetry.c:183`) | [K447](../k/K447.md), watch note on a FIXED row |
| `tsan_tsd_destructor` (counted as failed) | TSan (K387, K398) | fstor007, fcstor005 | 1 of 1 each | 1 of 1 (K398) | toolchain cannot show its case; a NOTRUN | named on the freeze page |
| K508 fix arm, try 4: first `pwrite()` `EIO` before `SIGTERM` | mounted arm (K508) | efs4 | 1 try; the arm stopped there | 0 of 40 (`devel` and K500) | stopped member plus full member: no quorum, four attempts; before the discard the fix changes | **none** |

`make -i test` on `claude/final-join-pair` `cfae126f87`: 904 commands, no ignored line, exit 0 (K497's session).

Repaired before the pair's gate head, listed so nobody meets them as new: the first head run `4d3fba833e` failed 27
`test_node_waiter_cut` commands, 10 TSan entries and the K518 lock unit (test-only stub repairs and `9667f165bc`).

## NOTRUN

| Test or arm | List | Host | Head / base | Reason | Row |
| --- | --- | --- | --- | --- | --- |
| `test_cluster_stop.py` | make -i test | pair, K387 | both | no cluster scripts | freeze page |
| `test_rdma_memcheck.py` | make -i test | pair, K387 | both | no cluster scripts, no valgrind header | freeze page |
| `test_sparse_metadata.py` | make -i test (K387) | fstor007 | base only | no huge page | none (host) |
| cluster stop/remount scripts | make -i test (K497) | fcstor006 | both | no `~/git/cluster` (`EFS_CLUSTER_SCRIPTS`) | freeze page |
| RDMA Memcheck gate | make -i test (K497) | fcstor006 | both | no `valgrind/memcheck.h` | freeze page |
| `test_qualify_rdma_live`, hardware runs (the test passes) | make -i test (K497) | fcstor006 | both | needs RDMA hardware runs, not made there | none (host) |
| `efs-build.sh` step (`SKIP`) | make -i test (K497) | fcstor006 | both | tree unpacked without `.git` | none (tree) |
| 12 x 8 load pairs | load (pair) | fstor007 or node9900, RDMA | both | no RDMA host free on its own | [K465](../k/K465.md) |
| `killexit` first round | cells (pair) | fcstor004 | base only | its tree lacked the script; two later rounds ran | [K465](../k/K465.md) |
| `seed_cell.py`, `mkdir_cell.py` original arms | cells (K497) | fcstor | both | with K498 the emptied server exits | [K497](../k/K497.md) |
| `K106_TRUNC=1` | member cells (K497) | fcstor003 | both | not in that head (`ae5a02d6d`) | [K510](../k/K510.md) |
| late join, live RDMA half | K398 | | head | needs RDMA hardware; release gate | [K398](../k/K398.md) |
| `test_k236_cross_mount.py --concurrent-shared-writes` | release gate (K398) | node9900 | head | `ptrace_scope=2` | none (host) |
| `test-long` | all six | | | not run on these heads | release gate |
| `stays_up.py` (devel fault build, plain, 1.0) | cell (K508) | efs4 | all | the state was not reached | [K508](../k/K508.md) |
| cluster scripts, `memcheck.h` | make -i test (K485 step 1) | fstor007 | both, no failure on either | as for K497 | freeze page |
| a THP line (exact text not re-read) | make -i test (K485 step 1) | fstor007 | head | not said | |
| member cells: round 1 trunc, killed2, killed3 | member cells (K485 step 1) | fstor007 | head | the cell scripts were wrong; round 2 of the three rc 0 | [K485](../k/K485.md) |
| ASan list | K508 landing | | | not run yet (follows TSan) | [K508](../k/K508.md) |
| `tsan_tsd_destructor` | TSan (K508) | fcstor003 | head; base not run | toolchain cannot show its case | freeze page |
| RDMA, network faults, POSIX suites | K497, K387 | | both | the 1.0.1 gate's | freeze page |
