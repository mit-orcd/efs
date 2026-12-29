# 1.0.2 release run: start list (nothing started)

**Final commit S: to be given by the tech lead (not `c4f53b9097`). `src` tree `12a7e36afed0`, `include` tree `9861815ff7cc`.**

Row check: 0 stops of 35 at `1429b232e6`. This page is not part of the final commit.

## Common to every gate101 row
export CLAUDE_CODE_HOST_SESSION_ID=local_21044b2a GATE_SLOT=05 GATE_RELEASE=S ; scripts under scripts/evidence/gate101/
Before: trees of the final commit src 12a7e36afed0, include 9861815ff7cc (S must have exactly these). Scratch: 60 GB of 195, 778k files of 1,125k.

## Table (min: T = tonight's trial, P = 1.0.1's part time, H = tracker hold, planned = no measurement)
| Host | # | Cell, command | Runs it | Min | Alone |
|---|---|---|---|---|---|
| Mac | 0 | static lines, make docs-check, test_cluster_stop.py | me | not measured | - |
| fcstor004 | 1 | p6b.sh S | me | 105 P (158 once, shared) | yes |
| fcstor004 | 2 | p1.sh S fcstor004 | me | 25 P | no |
| fcstor004 | 3 | member faults: cells.sh S RUN ADDR | local_6578a1e7 | 63 H | no |
| fcstor004 | 4 | pcells.sh ot S fcstor004 (sigkill-8k x2, k54; not tried) | me | 15 planned | no |
| fcstor005 | 1 | p4.sh S fcstor005 | me | 80 P | yes |
| fcstor005 | 2 | p4b.sh S fcstor005 | me | 1 T | no |
| fcstor005 | 3 | p7.sh a S fcstor005 | me | 27 P | yes |
| fcstor005 | 4 | p7.sh b S fcstor005 | me | 5 T | yes |
| fcstor005 | 5 | p7.sh c S fcstor005 | me | 22 T | no |
| fcstor003 | 1 | p5.sh S fcstor003 (red on a13's card line alone expected) | me | 89 T | yes |
| fcstor003+008,009,011 | 2 | CELL_MOUNT=fcstor003 p8.sh S | me | 15 T | no |
| fcstor003+008,009,011 | 3 | TAKEOVER_MOUNT=fcstor003 p9.sh S | me | 6 T | no |
| fcstor003+008,009,011 | 4 | k549/release.sh typed, then hosts: SESSION S fcstor003 fcstor008 fcstor009 fcstor011 (its own session id: it drops that session's holds) | local_55d4e71a | 25 | no |
| fcstor003 | 5 | member faults: gates.sh S SHA12 RUN "tcp rdma" ... | local_6578a1e7 | not recorded | no |
| fcstor008 | with 2-4 | p8b.sh S | me | 2 T | no |
| fcstor006 | 1 | p7.sh g S fcstor006 FIRST (never run as a part: try and result in one) | me | 90 planned | no |
| fcstor006 | 2 | p3.sh S fcstor006 | me | 33 T | no |
| fcstor006 | 3 | p2.sh S fcstor006 | me | 17 P | no |
| fcstor006 | 4 | p10a.sh S fcstor006 | me | 35 T | no |
| fstor007 | 1 | p1.sh S fstor007 (AVX-512) | me | 22 P | no |
| fstor007 | 2 | p1b.sh S fstor007 | me | 33 T | no |
| fstor007 | 3 | p1c.sh S fstor007 | me | 3 T | no |
| fstor007 | 4 | p8c.sh S fstor007 | me | 10 T | no |
| fstor007 | 5 | p6a.sh S fstor007; p6c.sh S fstor007; GATE_HOST=fstor007 p6d.sh S; GATE_HOST=fstor007 p6e.sh S | me | 28 P | no |
| fstor007 | 6 | pcells.sh k14c5 S fstor007 (not tried) | me | 45 planned (1.0.1: 36 H) | no |
| fstor007 | 7 | p7.sh d S fstor007 (tried on fcstor004 only) | me | 32 T | no |
| node9900 | 1 | guard, 10 pairs, no A/A (10 more for a cell above its bar) | local_c60d43e8 | about 150, its owner's plan (more with the extra pairs) | yes |
| node9900 | 2 | p7.sh f S node9900 | me | 32 T | yes |
| node9900 | 3 | p7k122.sh S node9900 (over its bound: 50 pairs follow, time not recorded) | me | 1 T | yes |
| 003, 005, 006 | after ~140 min | wire cells: WIRE_MEMBERS on 003,005,006, mounts 006,005 | local_de4255d0 | 2 x 28 H | no |
| Mac, VM efs4 | last | GATE_RELEASE=S p7.sh e S (K508, `ssh efs4`; no answer = NOTRUN) | me | 4 | - |

Not run: the probes. fcstor012 and fcstor007 unused.
Cited, not run: K121 storm step, a13, K401 rate step (trees hold on S).

## Wall time
About 3 h 35 min, plan 4 h. Chains: fcstor004 208, fcstor006 175, fstor007 173, fcstor003 136 + gates.sh, fcstor005 135,
node9900 about 183. 7e after them (4). No allowance for a repeat, the guard's extra pairs or K122's pairs.
pcells.sh (k14, c5, sigkill, k54) and 7g have never run as parts.

## Units that count as "did not run"

A unit did not run when its cell gave no verdict because a script failed: build of its tree, a missing file or command, a
port in use, a mount or store directory that could not be made, a hold refused. It is NOTRUN with that reason, the script
is repaired outside `src` and `include`, and only those units run again. A unit whose cell ran and judged red is a product
red: it is judged, never rerun.

| Part | Units (13 and 7) | How one unit runs again |
|---|---|---|
| `p7.sh g` | each line: `k594-tcp`, `k594-rdma`, `k595-tcp`, `k595-rdma`, `k598-tcp`, `k598-rdma`, `k602-tcp`, `k602-rdma`, `k603-tcp`, `k603-rdma`, `k401-remote-tcp`, `k510-mounted`, `k122-cleanup` | `P7_LINES="name name" p7.sh g COMMIT fcstor006` (built in; the other lines print NOTRUN, so the part's result is read line by line with the first run's) |
| `pcells.sh k14c5` | `k14tcp`, `k14rdma`, `c5` | no selector: the repair adds it |
| `pcells.sh ot` | `sigkill-1`, `sigkill-2`, `k54`, `k54-down2` | the same |

A repair in a gate script is used from the worktree and COMMIT stays S. A repair of a file the host reads from the tested
tree (`part7-rows.tsv`, a cell script, a test) needs a commit that differs from S outside `src` and `include`, and those
units run at that commit.

## Start commands: the six first parts together

In the gate worktree, `S` the 40 digits:

```bash
cd /Users/mike/git/efs/.claude/worktrees/test-k205-k426-68d9c6 && git merge --no-edit $S && git diff --quiet $S HEAD -- src include scripts tests Makefile && test "$(git rev-parse $S:src | cut -c1-12) $(git rev-parse $S:include | cut -c1-12)" = "12a7e36afed0 9861815ff7cc" && echo ready
```

Only after `ready`; the source goes to the hosts once first, so the five parts do not send it at the same time:

```bash
export CLAUDE_CODE_HOST_SESSION_ID=local_21044b2a GATE_SLOT=05 GATE_RELEASE=$S && /usr/bin/python3 scripts/evidence/gate101/check_rows.py --release $S --repo . && bash /Users/mike/git/efs/.claude/coord-scripts/send-src.sh $S
```

```bash
G=scripts/evidence/gate101; L=$(mktemp -d /private/tmp/release102.XXXXXX); for c in "p6b.sh $S" "p4.sh $S fcstor005" "p5.sh $S fcstor003" "p7.sh g $S fcstor006" "p1.sh $S fstor007"; do set -- ${=c}; bash $G/"$@" > $L/$1-$2.log 2>&1 & done; wait; tail -n2 $L/*.log
```

(`zsh`; `p6b.sh` is fixed to fcstor004.)

The sixth, the guard on node9900, is `local_c60d43e8`'s: held alone first, a NEW run name (its old trees would be reused),
ten pairs by default, TCP and the fsync cells over RDMA:

```bash
bash /Users/mike/git/efs/.claude/coord-scripts/send-src.sh $S
```

and on node9900, in a screen, with `REF` the `src/...-tree` name that prints:

```bash
T=$HOME/orcd/scratch/efs/src/g102r-c60d; X="$T/script/scripts/evidence/guard102/run.sh g102r-c60d REF REF"; mkdir -p $T/script && git -C ~/orcd/scratch/efs/efs-src.git archive REF | tar -x -C $T/script && JOBS=48 $X build && DEV=mlx5_0 $X series final
```

## Older commits named in the run's scripts

None names an earlier 1.0.2 candidate as the tested commit. `156e831bb7bd` is 1.0.1, the old side, on purpose
(`old101.sh`, `p7.sh`, `p8c.sh`, `compat101/gate.sh`, `compat101/cell.py:13`, `k549/release.sh:16`, `guard102/run.sh`).
Unused: `compat101/cell.py:13` default `CELL_NEW` `a3cb44c19` (`gate.sh:59` sets it), `compat101/build.sh:9`
`d6c2a095ec2a` (nothing calls it), `k102-take-over/cell.py:4` a comment naming `24adeffd6e5c`.
