# 1.0.2 release run, part 4 (Q3T): result and the K587 check

**Verdict: NOTRUN (the release run has not been made).** Release gate Q3T; row K587.
Plan and ruling: [gate plan](gate102-plan-20261228.md#ruling-fable-dec-28). `____` marks what the day fills in.

## Run

| | |
|---|---|
| Source commit | `____` |
| Host, activity | `____`, performance, held alone |
| Topology, transport, I/O | `qualify.py` `loopback-3`, three members, TCP, as the matrix sets each gate |
| Binaries | built in the run from the commit (`build.log`); build id `____` |
| Run directory `D` | `~/orcd/scratch/efs/gate101/____/p4/____` |
| Store `S` | `____` |
| Start, minutes | `____` (1.0.1's part: 80) |

```bash
bash scripts/evidence/gate101/p4.sh COMMIT HOST
```

## Result

| `COUNT` line of part 4 | Value |
|---|---|
| gates PASS / FAIL / NOTRUN | `____` |
| `posix.tsv` | `____` |
| `posix2.tsv` | `____` |

Part 4 result: `PASS`, or `FAIL allowed under K587`, or `FAIL` (a red): `____`

A PASS needs nothing below; delete nothing, write "not needed" in the tables.

## The seven conditions, only after a FAIL

| # | Condition | Held? |
|---|---|---|
| C1 | it is the only FAIL of the whole gate, and TCP only | `____` |
| C2 | the file state was read at once, before anything was removed, and is kept below | `____` |
| C3 | the steps of `gc-reclamation` behind the suite ran separately on the same head and passed; else Q3T is NOTRUN | `____` |
| C4 | the gate was not run again for a green, and the result is printed `FAIL allowed under K587`, never PASS | `____` |
| C5 | only the failing file's own `close()` returned `EIO`, for a file just created with nothing confirmed in it (rows 2 to 7 below) | `____` |
| C6 | the table below is checked line by line, with the output it was read from | `____` |
| C7 | the release summary says in one sentence whether it showed | `____` |

Step for C3 (`gc-put-barrier`, a cluster of its own, about 2 min and the build):

```bash
bash scripts/evidence/gate101/p4b.sh COMMIT HOST
```

Its RESULT line: `____` (run directory `____`)

## Check table

"Confirmed" means `fsync()` or `close()` returned 0, not that `write()` returned. The `FAIL` and `STATE` lines are in the
file `NN-gc-reclamation.log` under `D/q3t/o`; the mount logs stay on the store, under
`S/q3t/w/live/<runid>/gc-reclamation/p1/gc-*/`.

| # | Check | Read from | Found | Held? |
|---|---|---|---|---|
| 1 | the only FAIL of the gate; TCP | part 4's `COUNT` lines, `posix.tsv`, `posix2.tsv` | `____` | `____` |
| 2 | the failing call is that file's own `close()`, `EIO` | `STATE ... FAILING` line | `____` | `____` |
| 3 | nothing confirmed in it: the `flush-meta` line has `off=0 len=0` | `peer-fuse.log` | `____` | `____` |
| 4 | the failing file is empty on both mounts, or absent (`errno=ENOENT`) on both | `STATE ... FAILING` line | `____` | `____` |
| 5 | every other file holds everything it was given, on both mounts | the other `STATE` lines | `____` | `____` |
| 6 | no confirmed byte is missing on either mount, in any file | the `STATE` lines | `____` | `____` |
| 7 | no other call failed | `FAIL` lines, `fuse.log`, `peer-fuse.log` | `____` | `____` |

A single "no" is a red, whatever the log says.

The `FAIL` line, the `STATE` lines, the `flush-meta` line and the `report-sync-fail` line, as printed:

```text
____
```

## Sentence for the release summary

"The K587 failure (`close()` of a new, empty file returned `EIO` in the two-mount POSIX suite) `did / did not` show in the
1.0.2 release run."

## Limits and cleanup

One run, one host, TCP; it says nothing about the rate of K587. The script removes nothing: the run directory and the store
stay until the owner orders their removal.
