# 1.0.4 release run (plan; nothing started)

Dec 30, 2026. Level 3 of the [test plan](../../testing/test-plan.md) on the final commit S (given by the tech lead):
the alpha set over TCP and RDMA, the [by-hand cells](byhand-cells-104-20261230.md) and one old-store cell. No speed
comparison (D260). No script here removes anything.
Each part against the test process (D261): [the sorting](release-run-104-parts-20261230.md).

## One list for level 2 and the release run

The group's level 2 and the release run are one list ([test plan](../../testing/test-plan.md): no test twice).
**Level 2**, on the joined head: the units, `test-long`, the sanitizers and the by-hand rows. The release run cites
those results when `src`, `include`, `tests`, `scripts` and `Makefile` are the same trees at S; it runs what level 2 did
not, and the POSIX suites on S in any case (inside part 4, TCP, and part 5, RDMA). Nothing from 1.0.3 is cited: `src`
differs. Parts 10b and 10c are left out (D210). The guard of 1.0.2 has no replacement (D260: no speed comparison).

Minutes: **M** = measured in the [1.0.3 run](gate103-run-20261229.md), **P**, **T** = from the
[1.0.2 start list](release-run-start-list-20261229.md) (1.0.1's part time; a trial there), **planned** = no measurement.
Commands are `scripts/evidence/gate101/<part> S <host>` with `GATE_RELEASE=S`, `GATE_SLOT=05` as the start list shows.
Ports: each part's own, unchanged (parts 4 and 5: `qualify.py`'s 18700 and 18740, on a host held alone, as in 1.0.3).
Old-store cell: 18940 to 18942.

## The run page's time table (K689)

The result page has one row per part with host, start, end, minutes and result, and for the two checker lists (p2, p3)
their 20 slowest entries. Each gate101 part writes `times.txt` (epoch, `start` or `end`, part, host) in its own run
directory; one file for all parts is not used, because appends from several hosts to one NFS file can be lost. From a
host, over the run's directories, with the tree of S:

```bash
python3 scripts/evidence/gate101/run_table.py ~/orcd/scratch/efs/gate101/<commit12>/*/*/
```

[run_table.py](../../../scripts/evidence/gate101/run_table.py) reads them; nothing runs again for it. A time that is not
there is "not recorded": so is everything that does not run through `common.sh` (p7 e, p8, p9, the by-hand rows).

## Level 2 parts

| host | parts in order | min | ports | alone |
|---|---|---|---|---|
| fstor007 | p1 (27 M), p1b (33 T), p1c (2 M) | 62 | harness | no |
| fcstor006 | p2 (17 P), p3 (33 T) | 50 | harness | no |

## By-hand rows (level 2)

Rows of [the list](byhand-cells-104-20261230.md), each once, on the joined head. Every host builds its own tree of the
build named; more than one host may use one build. Minutes are not measured (the list gives about 2 min each for 60, 61).

| host | build | rows | transport |
|---|---|---|---|
| fstor007 | A | 1 to 12, 33, 34, 35 | TCP |
| fcstor004 | B | 13, 14, 60, 61 | TCP, RDMA (`mlx5_2`) |
| fcstor005 | C | 15 to 32 | TCP, RDMA (`mlx5_2`), function cells |
| node9900 | C, D | 36 (D); 38, 39, 41 to 43, 46, 47, 59 (C) | TCP |
| fcstor003 | C | 48 to 54, 56 to 58 | RDMA (`mlx5_2`) |

Row 35 (K664, lagging member) is `python3 scripts/evidence/k664/dirty_group_cell.py`, from `claude/104-server`
(`1cea12439d` when read): build A, TCP, exit 0 with four PASS lines (reads on the importing member, calls on it, dirty
group, lagging member); 1 FAIL; 2 or a printed NOTRUN is no pass. Minutes not measured. **The joined head is not called
ready until this row is on the list and has run.** Ports: each test's own.

**Struck** (the list page itself is not edited):

| row | why |
|---|---|
| 37 | part 10a runs the same `test_k106_halt_fsync_live.py` on a plain build, five times |
| 40 | `make test-long` holds `test_k106_accept_starved.py handover` |
| 45 | `make test-long` holds `test_k109_stalled_member_unmount.py` |
| 44, 55 | recorded end is FAIL: such a run shows nothing |

**Kept against the ruling's list, after the check:**

- 38 (`K106_META=1`): no gate part and no make list sets it.
- 39 (`K106_TRUNC=1`): part 6c runs it, but on an `EFS_FAULTS=1` build, not a plain one.
- 59: the row runs every kind of `test_k106_inflight_live.py`; `make test-long` runs three (`commit`, `report`,
  `reportrewrite`).

## Release parts

| lane | host | parts in order | min | ports | alone |
|---|---|---|---|---|---|
| Mac | - | static lines, `make docs-check`, `test_cluster_stop.py`, `check_rows.py` | not measured | none | - |
| A | fstor007 | p8c (10 T), p6a p6c p6d p6e (28 P), pcells k14c5 (8 M), p7 d (32 T) | 78 | harness | no |
| B | fcstor006 | p1 (25 P, `G` once on an fcstor host, as the test plan asks), p7 g (90 planned), p10a (35 T), p7k121 (20 planned) | 170 | harness | p1 |
| C | fcstor003 | p5 (90 M), a13 again (1 M), p7 a (27 P), p7 b (5 T), p7 c (22 T), old-store cell (10 M) | 156 | p5: 18700, 18740; cell: 18940-18942 | p5, p7 a, p7 b |
| D | node9900 | p7 f (32 T), p7k122 (1 T) | 35 | harness | yes |
| X | fcstor004 | p6b (105 P; 158 once on a shared host) | 105 | harness | yes |
| Y | fcstor005 | p4 (85 M), p4b (1 T) | 86 | p4: 18700, 18740 | p4 |
| after C | fcstor003 + 008, 009, 011 | p8 (15 T), p9 (6 T), p8b on 008 (2 T) | 23 | harness | no |
| last | VM efs4 | p7 e | 4 | harness | - |

Lanes A to D, X and Y start together; p8, p9 and p8b when C has ended. About 3 h of wall time (lane C 156 + 23 min,
then p7 e 4 min), planned, without repeats and without the level 2 parts and rows, whose results are cited. Part 5's a13 card line is expected red on an fcstor host, as in 1.0.3; a13 then
runs once more alone with `P5_GATES=a13-node-addition`. Parts 8, 8c and 9 open and take over stores of 1.0.1.

Not planned: `pcells.sh ot`, `k549/release.sh`, the member-fault `cells.sh` and `gates.sh`, the wire cells. By their
titles none is the only mounted run of a path 1.0.4 changes; they were not read line by line.

## Old-store cell: 1.0.4 opens a store written by 1.0.3

**For:** it checks the statement "1.0.4 opens the stores of 1.0.3". **Bar:** every entry of the manifest equal, the
later changes hold over a remount, exit 0. A red is a finding that goes to the tech lead with its log lines and then to
Mike, with "a 1.0.3 store is not carried over" in the notes as the alternative. It is no reason for a repair by this work
and it blocks no other part.

**Tried once, Dec 30: passed** (a trial, not the release result). `part.sh ed63fed421b1 fcstor005`, `GATE_SLOT=05`:
1.0.3 (`cb0b11071875`; `efsd` `cb69ca6fe65590c2`, `efs-fuse` `cd87d71479d6c842`) wrote, `ed63fed421b1` (claude/104 at
`3c37ada496` for the code; `301e70ec8009b814`, `3601c2cdc37b8462`) opened: 66,209 entries equal, the later changes held
over a remount, exit 0, 10 min (08:20 to 08:30). Three members and one mount on fcstor005, TCP, fresh store under
`/data1/05/gp104up-ed63fe-081946` (left there). Log: `~/orcd/scratch/efs/gate101/ed63fed421b1/p104up/081946/`.
It does not cover K664 or whatever else joins after `3c37ada496`; the release run runs the cell again on S.

Basis: the rule line of D253 on devel's decisions page ("1.0.4 opens the stores of 1.0.3").
[cell.py](../../../scripts/evidence/upgrade104/cell.py): three members and one mount on one host, TCP. 1.0.3 writes
small, large, sparse and appended files, a hard link, a symbolic link, an xattr, a set mode and times, and a directory
of 66,000 names (past the 65,536 where a directory is spread; D253 names its time stamps). Mount and members stop in
order; 1.0.4 starts on the same stores; names, bytes, targets, xattrs, sizes, link counts, modes, `mtime` and `ctime`
must be equal; then a create, `rename()`, `unlink()` and append must hold over a remount.

Lane C on fcstor003, slot 05, ports 18940 to 18942. About 10 min, planned: two builds and 66,000 creates at about 380 a
second. [part.sh](../../../scripts/evidence/upgrade104/part.sh) runs it as a gate part (hold, both trees from
`git archive`, a screen, kept logs); S must hold the script:

```bash
scripts/evidence/upgrade104/part.sh S fcstor003
```
