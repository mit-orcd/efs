# 1.0.4 release run (plan; nothing started)

Dec 30, 2026. Level 3 of the [test plan](../../testing/test-plan.md) on the final commit S (given by the tech lead),
as cut by D261 and D263: no speed comparison, and nothing that only re-checks a repair of an earlier release. No script
here removes anything. The parts as they stood before the cut: [the sorting](release-run-104-parts-20261230.md).
Nothing starts before S and the tech lead's word.
**Run, Dec 30:** [the result](release-run-104-20261230.md), PASS.

## What the release run is

| what | how | host | min | ports |
|---|---|---|---|---|
| static lines, `make docs-check` | the check of the commit | Mac | not measured | none |
| p3, thread checker list | `scripts/evidence/gate101/p3.sh S fcstor006` | fcstor006, at the start | 33 T | harness |
| p2, address checker list | `scripts/evidence/gate101/p2.sh S fcstor006` | fcstor006, after p3 | 17 P | harness |
| old-store cell, once | `scripts/evidence/upgrade104/part.sh S <host>` | fcstor004 or 005 once level 2's rows there have ended; else fcstor006 after p2 | 10 M | 18940-18942 |

With `GATE_RELEASE=S` and, on a host with numbered slots, `GATE_SLOT=05`. **Cited, not run again**, from level 2 on the
same commit S: the unit lists, one mounted run of each path 1.0.4 changed, and the four POSIX suites over TCP and over
RDMA (the level 2 session runs them).

**Minutes (planned):** about 50 (p3, then p2, the cell beside them on fcstor004 or 005), about 60 if the cell runs on
fcstor006 after p2. T and P were measured on fcstor006 (trial of 1.0.2, 1.0.1's part time).

**Hosts** (tech lead, Dec 30). fcstor006 is this run's; level 2's rows move off it. One list after the other there, so
their ports need no check; if the tracker gives a second mount host early, p2 may go there instead. Not node9900: the
address checker build does not run on node9900 or node9901, the thread checker list was not tried on node9900, and a
release result is not the first run of a list on a host. The tracker decides at the start.

## The run page's time table (K689)

The result page has one row per part with host, start, end, minutes and result, and for the two checker lists (p2, p3)
their 20 slowest entries. Each gate101 part writes `times.txt` (epoch, `start` or `end`, part, host) in its own run
directory; one file for all parts is not used, because appends from several hosts to one NFS file can be lost. From a
host, over the run's directories, with the tree of S:

```bash
python3 scripts/evidence/gate101/run_table.py ~/orcd/scratch/efs/gate101/<commit12>/*/*/
```

[run_table.py](../../../scripts/evidence/gate101/run_table.py) reads them; nothing runs again for it. A time that is not
there is "not recorded": so is everything that does not run through `common.sh` (the by-hand rows).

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

The host p2 uses, ports 18940 to 18942. About 10 min, planned: two builds and 66,000 creates at about 380 a
second. [part.sh](../../../scripts/evidence/upgrade104/part.sh) runs it as a gate part (hold, both trees from
`git archive`, a screen, kept logs); S must hold the script:

```bash
scripts/evidence/upgrade104/part.sh S <host>
```
