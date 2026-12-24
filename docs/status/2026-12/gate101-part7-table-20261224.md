# 1.0.1 gate part 7: commands, floors, hosts

Dec 24, 2026. **A proposal for fable and the tech lead; `p7.sh` is not changed yet and nothing was run.** Read on devel
`facdf1e063`. This table becomes `scripts/evidence/gate101/part7-rows.tsv`; `p7.sh` will run exactly what a line says. Each floor will be written there as a pattern and a minimum count.

A line passes only when the cell's own count reaches the floor **and** nothing failed. Exit 0 alone does not pass. A line
whose count is below the floor is NOTRUN, and one NOTRUN means part 7 does not pass.

## Must land first

| Branch and commit | File | For |
|---|---|---|
| `claude/k473-on-join` `63a6e99879` | `scripts/evidence/k473/k473_load.c` | K485, K482: the loader `mounted_loops.py` calls; no k473 file is on devel |
| `claude/k475-live-cell` `2a70ad3a6e` | `tests/live/k475_silent_live.py` | K475: devel's copy stops at its emptied-server arm |
| `claude/fix-k454` `84b459f06a` | `scripts/evidence/k454/create_rate.py` | K503: the create rate |

K387's `gate.sh` and K484's test are already on devel.

## Lines

Trees, as each script's header asks: **plain** = `make -j16 all efsd efs-fuse efs-mgmt tests/faults/efsd` (the product
client; the fault server is what most harnesses start); **fault** = the same with `EFS_FAULTS=1` (client hooks; only
K501, K500, K249, K252); **copy** = a copy of a tree that the line may change. `{D}` is the line's own store directory on
the data volume. Every command runs from its tree's root with `EFS_STORE_ROOT={D} TMPDIR={D}/t`, and on a fcstor host
`EFS_MOUNT_ROOT` set to the run's mount root. Minutes leave out the builds (about 2.5 min a tree).

The freeze page's host plan runs parts 7 and 9 after the first parts are done, so the hosts below are free by then.

### p7a: fcstor005, alone on the host (it measures time), about 35 min

| Row | Command | Floor, and what passes | min |
|---|---|---|---|
| K503 rate | `python3 scripts/evidence/k454/create_rate.py TREE 10000`, fault trees of the head and of 1.0 (`d6c2a095ec2a`), five alternating rounds. **No script alternates the trees or compares the medians: that wrapper is to be written** | 10 RATE lines for each layout. Pass: head's median at least 0.95 of 1.0's (my proposal). K503's page found the rate bounded by something both trees share, so a pass shows no loss of rate and nothing about a create's cost below that bound | 25 |
| K503 memory | `sh scripts/evidence/k503/compare.sh FIXDIR BASEDIR` (BASE `abca27290`, as measured; it builds both trees) | `SAME-BYTES` and the `k503` lines of both. It shows export memory and equal output, not rate or time | 3 |
| K503 compaction | `sh scripts/evidence/k503/merge_time.sh FIXDIR BASEDIR {D}/w` (FIX head, BASE 1.0) | 5 rounds, 2 shapes, both trees: 20 TIME lines. Pass: head's median compaction and export time at most 1.1 of 1.0's (my proposal) | 5 |

### p7b: fstor007, one line at a time, about 25 min

| Row | Command | Floor, and what passes | min |
|---|---|---|---|
| K465 load pairs | `bash scripts/evidence/k465/pair_load.sh HEAD BASE 5` (BASE = 1.0) | 5 of 5 pairs with 12 mounts and 96 of 96 files read back. Pass: no failed call, no member down, `open()` p99 not higher on the head | 14 |
| K465+K518 | `python3 scripts/evidence/k518/test_k518_frozen_cell.py`, five runs, fault tree | each run: "M started while node 3 was frozen" with M > 0 and "opid-admission BUSY lines" above 0; "waited >1 s and succeeded" above 0 in at least 3 runs. Pass: no strict failure, longest call at most 26.0 s. (Without FUSE the script exits 0, so the line is read) | 4 |
| K500 | `python3 scripts/evidence/k500/forced_print.py .` then fault build and `python3 scripts/evidence/k500/forced.py`, copy; twice | 2 of 2 print "REPORT sent from the held flush; … still held=True". Pass: all B bytes "present" after the REPORT and at the end, `A fsync errno=[0]`, no "LOST" | 5 |

### p7c: fcstor004, about 30 min

| Row | Command | Floor, and what passes | min |
|---|---|---|---|
| K488 | `K106_META=1 K106_QUOTA=16G python3 tests/test_k106_halt_fsync_live.py`, plain | one "K106 halt fsync: N ops" line with N > 0. Pass: 0 errors. One run is weak (red was 1 of 9); nine runs cost about 6 min more | 1 |
| K501 | `python3 tests/test_k501_mounted.py --tries 10`, and again with `--alone`, fault | 10 of 10 "try" lines each (a line is printed only after the member held the REPORT, which is asserted; its True/False says whether the second call waited). Pass: "0 of 10 tries with wrong bytes", twice | 3 |
| K485, K482 | `gcc -O2 -pthread -o {D}/k473_load scripts/evidence/k473/k473_load.c && python3 scripts/evidence/k485/mounted_loops.py . gate {D}/k473_load scripts/evidence/k485`, plain | 4 own-cut, 6 two-mount and 18 "of 200 reads" lines, 4 `k473_load` lines, `LOOPS_DONE`. Pass: every PASS, "0 of 200 reads wrong" 18 times, `serve_cond rc=0`, loader `"zeros":0` in all three classes with `reads` above 0 (the script exits 0 with wrong reads) | 5 |
| K497 seed | `python3 -u scripts/evidence/k497/seed_cell.py`, plain | both ARM seed lines and 16 "file n step: ok" lines in them. Pass: "K497 seed cell PASS" | 4 |
| K497 mkdir | `python3 -u scripts/evidence/k497/mkdir_cell.py`, plain | 6 "mkdir n: ok" lines. Pass: "K497 mkdir cell PASS" | 3 |
| K387 | group K387C's command: `make -j16 all tests/faults/efsd && sh scripts/evidence/k387/gate.sh {D}/k387`, copy (it rebuilds in place) | "reached, twelve: N" with N > 0 and "reached, restart: n of 12" with n > 0. Pass: "K387 gate: PASS" | 6 |
| K484 | `python3 tests/test_k484_mount_full.py`, plain | 6 case lines. Pass: "0 of 6 cases failed" (without FUSE it exits 0) | 2 |

### p7d: fcstor006, about 30 min

| Row | Command | Floor, and what passes | min |
|---|---|---|---|
| K475 | `python3 tests/live/k475_silent_live.py`, plain (idle arm 600 s) | 12 arms printed. Pass: "K475 live: 12/12 arms passed" | 15 |
| K470 | `python3 scripts/evidence/k470/busy_patch.py`, then `make -j16 all tests/faults/efsd` and `python3 scripts/evidence/k470/mounted_busy.py`, copy | the two `open()` calls under BUSY answer and "lines: 1 plain, 1 create". Pass: "K470 mounted: PASS" | 3 |
| K520 unlock | `python3 -u scripts/evidence/k520/stuck.py wait`, three runs, plain. **This replaces `waiters.py`, which the tech lead named:** its holder is on mount `h`; the red was a holder on `w` with 16 waiting on `w`, which `stuck.py` does | 3 of 3 print an `unlock` line with 16 waiters up. Pass: `"unlock": "done 0"` three times and a waiter takes the lock | 3 |
| K249 | `python3 tests/test_k249_close_slot_put.py`, fault | each of close and fsync: at least 2 of 3 iterations reached. Pass: "slot flush: PASS" | 2 |
| K252 | `python3 tests/test_k252_mounted.py`, fault | 8 case lines. Pass: "K252 mounted: PASS" | 3 |
| K474 | `python3 -u tests/test_k474_base_lost.py`, plain | every arm prints "N of M rounds lost" with M > 0. Pass: 0 of M, "K474 mounted PASS" | 1 |
| K491 | `python3 tests/test_k491_discard_gap.py && python3 tests/test_k403_discard_unit.py`, plain | "of 10 cases". Pass: "0 of 10 cases drop a write() that returned" | 1 |
| K511 | `python3 tests/test_k485_unreported_base.py && python3 tests/test_k38_stale_span_replay.py`, plain | both print PASS lines. Pass: both exit 0 | 1 |
| K494, K498 | `python3 tests/test_k494_empty_roots.py && python3 tests/test_k498_init_once.py`, plain | K494's PASS line; K498 without NOTRUN | 2 |
| K514, K502 | `python3 tests/test_k500_stuck_whole.py && python3 tests/test_k122_report_loop.py && python3 tests/test_node_waiter_cut.py full_flush`, plain | each prints its result. Pass: three exit 0 | 1 |

### K508: efs4, its own line (p7e), from the Mac

`K508_ROOM=stop K508_AFTER=0 python3 scripts/evidence/k508/plain_full_disk.py . {D} 192.168.2.17 0.3 0.3 0.3 1 1 1 2 2 5 5`,
then `K508_ROOM=delete` with a new `{D}`. Floor: reached above 0 in each form. Pass: `wrong=0`; exit 77 is NOTRUN.
About 6 min. efs4 is not reached through the ORCD helper, so `p7e` is its own script run from the Mac, like `p8.sh`.

### Not in the table

- K473 comes in when it lands. K531 and K527 wait on Mike. K489 went to 1.2. `check_rows.py` stops on an OPEN line, so
  none of these has one.
- **K108, K113:** K106's and K109's groups do not cover them; neither imports a snapshot. Part 6b does:
  `test_k22_snapshot_import.py` is K113's reproducer and asserts K108's memory bound. No line of their own. K108's other
  owed items (four-hour stall at production size, a kill before the snapshot record, the audit of writers) have no cell
  anywhere.

## Changes outside part 7

`collect_results.py` groups `p7a` to `p7e` under p7 already, but it does not notice a letter that never ran: p7 would
read passed with only `p7a`. It needs `p7a` to `p7e` expected. `common.sh` needs no change for `p7a` to `p7d`. Both belong to
`local_36d91ad6`.

## Not checked

- No command was run. Minutes are from rows and pages, or guessed; the floors are from reading the scripts.
- That 1.0's tree runs `create_rate.py` and compiles `merge_time.c`. If not, the base is devel before K503, and the
  line says so.
