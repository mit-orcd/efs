# 1.0.4 release run (plan; nothing started)

Dec 30, 2026. Level 3 of the [test plan](../../testing/test-plan.md) on the final commit S (given by the tech lead):
the alpha set over TCP and RDMA, the [by-hand cells](byhand-cells-104-20261230.md), one
[speed comparison](speed-104-vs-103-plan-20261230.md), and one old-store cell. No script here removes anything.

## What is not cited, and what runs once

`src/server`, `src/meta`, `include/efs/protocol.h` and `src/client` differ from 1.0.3, so no earlier release's result is
cited: every gate101 part runs except 10b and 10c (D210). The four POSIX suites run once, inside part 4 (TCP) and part 5
(RDMA); there is no separate POSIX run. The guard of 1.0.2 is replaced by the speed comparison.

## Parts

Minutes: **M** = measured in the [1.0.3 run](gate103-run-20261229.md), **P**, **T** = from the
[1.0.2 start list](release-run-start-list-20261229.md) (1.0.1's part time; a trial there), **planned** = no measurement.
Commands are `scripts/evidence/gate101/<part> S <host>` with `GATE_RELEASE=S`, `GATE_SLOT=05` as the start list shows.
Ports: parts 4 and 5 now pass `qualify.py` `--private-port-base 18900 --port-base 18940` (1.0.3: 18700 and 18740). These two
scripts are changed, so by the test plan each owes one trial before the run unless the tech lead waives it for a
port-only change. Comparison: 18900. Old-store cell: 18940 to 18942. Every other part uses its harness's own ports.

| lane | host | parts in order | min | ports | alone |
|---|---|---|---|---|---|
| Mac | - | static lines, `make docs-check`, `test_cluster_stop.py`, `check_rows.py` | not measured | none | - |
| A | fstor007 | p1 (27 M), p1b (33 T), p1c (2 M), p8c (10 T), p6a p6c p6d p6e (28 P), pcells k14c5 (8 M), p7 d (32 T) | 140 | harness | no |
| B | fcstor006 | p1 (25 P, `G` once on an fcstor host), p7 g (90 planned), p3 (33 T), p2 (17 P), p10a (35 T), p7k121 (20 planned) | 220 | harness | p1 |
| C | fcstor003 | p5 (90 M), a13 again (1 M), p7 a (27 P), p7 b (5 T), p7 c (22 T), old-store cell (10 planned) | 156 | p5: 18900, 18940; cell: 18940-18942 | p5, p7 a, p7 b |
| D | node9900 | p7 f (32 T), p7k122 (1 T) | 35 | harness | yes |
| X | fcstor004, 005 + 007 to 009 | the speed comparison, with its smoke pair | 250 planned | 18900 | all five |
| Y, after X | fcstor004 | p6b (105 P; 158 once on a shared host) | 105 | harness | yes |
| Y, after X | fcstor005 | p4 (85 M), p4b (1 T) | 86 | p4: 18900, 18940 | p4 |
| Y, after X | fcstor003 + 008, 009, 011 | p8 (15 T), p9 (6 T), p8b on 008 (2 T) | 23 | harness | no |
| last | VM efs4 | p7 e | 4 | harness | - |

Part 5's a13 card line is expected red on an fcstor host, as in 1.0.3 (the line is unchanged); a13 then runs once more
alone with `P5_GATES=a13-node-addition`. Parts 8, 8c and 9 open and take over stores of 1.0.1, not of 1.0.3.

Lanes A, B, C, D and X start together. Y starts when X has ended (and p8 when C has ended): X holds fcstor004, 005,
007, 008 and 009. About 6 h of wall time (X 250 + p6b 105 min), by-hand cells not counted, without repeats.

`pcells.sh ot`, `k549/release.sh`, the member-fault `cells.sh` and `gates.sh` and the wire cells of the 1.0.2 list are
**not** planned: the tech lead says whether any is wanted.

## By-hand cells

61 rows of [the list](byhand-cells-104-20261230.md), each once on S. Row 35 (K664 lagging member) has no script yet.
Builds A, B, C, D each in their own tree, so one host per build keeps them apart:

| host | rows | transport | min |
|---|---|---|---|
| fcstor005, after X and p4 | build A: 1 to 12, 33, 34 | TCP | not measured |
| fcstor006, after lane B | build C: 15 to 32, 37 to 59 | TCP and RDMA (`mlx5_2`) | not measured |
| fcstor003, after lane C | builds B and D: 13, 14, 36, 60, 61 | TCP and RDMA (`mlx5_2`, as the rows name it) | about 4 for 60 and 61 (the list); the rest not measured |

Ports: each test's own.

**Overlaps with gate parts, for the tech lead to strike or keep** (same test on S twice): rows 37 to 39 (and 48 to 50
over RDMA only in the list) against p6c and p10a (`test_k106_halt_fsync_live.py`, TCP); rows 40, 41 against p2 and p3
(there as sanitizer builds, so not the same cell); row 45 against p6d and `make test-long`; row 59 against
`make test-long` (p6b).

## Old-store cell: 1.0.4 opens a store written by 1.0.3

Basis: the rule line of D253 on devel's decisions page ("1.0.4 opens the stores of 1.0.3").
[cell.py](../../../scripts/evidence/upgrade104/cell.py): three members and one mount on one host, TCP. 1.0.3 writes
small, large, sparse and appended files, a hard link, a symbolic link, an xattr, a set mode and times, and a directory
of 66,000 names (past the 65,536 where a directory is spread; D253 names its time stamps). Mount and members stop in
order; 1.0.4 starts on the same stores; names, bytes, targets, xattrs, sizes, link counts, modes, `mtime` and `ctime`
must be equal; then a create, `rename()`, `unlink()` and append must hold over a remount.

Lane C on fcstor003, slot 05, ports 18940 to 18942. About 10 min, planned: two builds and 66,000 creates at about 380 a
second. [part.sh](../../../scripts/evidence/upgrade104/part.sh) runs it as a gate part (hold, both trees from
`git archive`, a screen, kept logs); S must hold the script. It has not run:

```bash
scripts/evidence/upgrade104/part.sh S fcstor003
```
