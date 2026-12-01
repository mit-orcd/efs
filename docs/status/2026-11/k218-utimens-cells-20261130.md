# K218: `utimens()` `EBUSY` on devel `d60ecf587`, and the other calls that take an operation id (Nov 30)

Facts before the fix of [K218](../k/K218.md). No product change. Cause: [the trace](k218-utimens-ebusy-trace-20261130.md).

**Verdict: FAIL.** With every member running, `utimens()` from eight processes on eight files through one mount returned
-1 `EBUSY` in 10 of 10 rounds, 730 of about 5,450 calls (13.4%; POSIX expects 0). The mount logged 730
`opid-admission: BUSY` lines, one per failed call. `chmod()`, `chown()`, `truncate()` and `O_APPEND` `write()` from
eight processes, one round each: no failed call.

## Results

Head of every number here: `d60ecf587`.

Unmodified `utimens` x8 rounds (head `d60ecf587`): 62 to 81 `EBUSY` each, 13.5 to 17.9 successful calls per second.

Head `d60ecf587`, one 30 s round per further cell, mount with `EFS_OPID_TRACE_VERBOSE=1`:

| Cell | Failed | Successful calls per second | Ids taken |
|---|---|---|---|
| `utimens` x1 | 0 | 743 | 22,310 |
| `chmod` x8 | 0 | 10,228 | 306,890 |
| `chown` x8 (own uid and gid) | 0 | 8,832 | 265,014 |
| `truncate` x8 (4096/8192) | 0 | 7,848 | 235,478 |
| `append` x8 (4 KiB) | 0 | 400 | 12,055 |
| `utimens` x8, one file | 0 | 714 | 21,451 |
| `utimens` x8, one file, two mounts of one member | 0 | 773 | not counted |
| 4 `utimens` + 4 append | 0 | 52 + 61 | 3,430 |
| 4 `utimens` + 4 `chmod` | 0 | 44 + 43 | 2,642 |
| 4 `utimens` + 4 `truncate` | 0 | 33 + 75 | 3,275 |

Short rounds (head `d60ecf587`), `utimens` x8 with 3 s of calls: `EBUSY` in 10 of 10 (6, 11, 7, 1, 10, 4, 15, 6, 6, 6), whole run
11.4 to 12.8 s.

## Setup

fcstor008, 24 cores, TCP, six members on one host (group 0 led by member 2, group 2 by member 3), one mount through
member 1, `--quota 8G --writers 2`, stores under `/tmp`, a new cluster per round. Source `d60ecf587`, built from the
base archive `6ede10a1e` plus `git diff --binary` (2,867 source files checked against the commit's blobs: no
difference), `make -j20 all tests/faults/efsd` with `EFS_FUSE_PREFIX` on libfuse 3.16.2 (the host's 3.10 does not
build); the fault build starts with no fault armed. SHA-256: `tests/faults/efsd` `5a02ec4ed2b4…`, `efs-fuse`
`d2110779f167…`, `rates.py` `18b8c5de3124…`, `run_cell.sh` `585cc2608284…`, `ops.py` `35178355fd7c…` (the ten mixed
and single cells above ran `12a9a8a5ee2c…`, which lacks only the two-mount cell).

## Reproduce

[run_cell.sh](../../../scripts/evidence/k218/run_cell.sh), [ops.py](../../../scripts/evidence/k218/ops.py) (the cells
of [rates.py](../../../scripts/evidence/k205/rates.py) and more). Linux, FUSE.

```
export EFS_K205_PORTS=19800-19899 EFS_EVIDENCE_PORTS=19800-19899 EFS_TRANSPORT=tcp
sh scripts/evidence/k218/run_cell.sh <tree> <tree>/scripts/evidence/k205/rates.py <out>/plain 10
export EFS_OPID_TRACE_VERBOSE=1
sh scripts/evidence/k218/run_cell.sh <tree> <tree>/scripts/evidence/k218/ops.py <out>/chmod 1 chmod:8
python3 <tree>/scripts/evidence/k205/rates.py <tree> 3 utimens:8      # a short round
```

Other cells: `utimens:1`, `chown:8`, `truncate:8`, `append:8`, `utimens-one:8`, `utimens-one-2m:8`,
`mix-utimens-append:8`, `mix-utimens-chmod:8`, `mix-utimens-truncate:8`. An output directory name must not contain `:`
(the mount reads such a path as a member address). About 7 minutes for the ten rounds, 45 s a further cell. Raw logs:
ORCD shared home `~/efs-artifacts/k218-20261130/`, hashes in `SHA256SUMS` there (`rounds-logs.tar.gz`
`6129d115ebbe…`).

## Limits

Another session's unit harness ran on the host during part of the single cells (load under 4 on 24 cores). One round
per cell except the first. Not measured: RDMA, two mounts on different files.

**Not run, owed:** the mount's admission during a leader change, where one operation can take over 1 s with all 16
operation ids in use.
