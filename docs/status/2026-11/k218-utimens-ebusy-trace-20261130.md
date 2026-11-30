# K218: `utimens()` returns `EBUSY` on a healthy cluster, traced (Nov 30)

Facts for [K218](../k/K218.md): its rate cell on devel `524fd35d3`, and one failed call followed through the mount and
the members. No product change.

**Verdict: FAIL.** With every member running and nothing injected, `utimens()` returned -1 `EBUSY` in 32 of 32 rounds
(POSIX expects 0): 693 calls of about 5,450 over RDMA and 644 of about 5,820 over TCP in the unmodified rounds.

## In POSIX terms

Eight processes each call `utimens()` in a loop on their own file; the eight files are in one directory and share one
mount. About one call in eight returns -1 `EBUSY` after 1.0 s, and the file's times are not changed by it: the mount
sends no request for it. The other calls return 0. In the traced rounds the failures had one cause: older `utimens()`
calls of the same mount were still being answered busy and retried.

## The cell

The K205 piece's script as it stands (`scripts/evidence/k205/rates.py` at `ca401ff2f`, branch `claude/k205-utimens-a`,
SHA-256 `18b8c5de3124…`), cell `utimens x8`, 30 s a round: six members on one host, group 0 led by member 2, group 2 by
member 3, one mount through member 1, one new cluster per round.

| Transport | Build | Rounds with `EBUSY` | Calls that returned 0 | Calls that returned `EBUSY` (per round) | Share |
|---|---|---|---|---|---|
| RDMA | unmodified | 10 of 10 | about 4,755 | 693 (51 to 86) | 12.7% |
| TCP | unmodified | 10 of 10 | about 5,175 | 644 (44 to 84) | 11.1% |
| RDMA | with trace lines | 6 of 6 | about 2,721 | 450 (43 to 97) | 14.2% |
| TCP | with trace lines | 6 of 6 | about 2,937 | 413 (59 to 79) | 12.3% |

Calls that returned 0 are the script's calls per second times 30. In every round the mount logged one
`opid-admission: BUSY ... window=16` line per failed call (2,200 of 2,200). The first series was meant to be TCP: with
`EFS_TRANSPORT` unset the mount chose RDMA (`transport auto: rdma on mlx5_0`), so the cell was run again with
`EFS_TRANSPORT=tcp`.

## One failed call (TCP, traced round 1)

Times are in ms after one `utimens()`, on inode 16385, took the mount's operation id 40 (mount's monotonic clock). The
mount gives out no id more than 15 past the oldest unanswered one.

| ms | What happened |
|---|---|
| 0 | `SETATTR` with id 40 goes to member 2, which leads the group of the file's inode |
| 2 | Calls with ids 34 to 40 have each been answered busy once and are pausing before they resend |
| 3 to 10 | The one other process completes ids 41 to 49, about 1 ms each: the next id is 50, the oldest 34, so no further id is given out |
| 11 | Another `utimens()` starts to wait for an id |
| 53 to 754 | Id 40 is answered busy again at 53, 153, 354 and 754 (five times in all; the pause doubles, 50 to 800 ms). Ids 34, 35 and 37 return 0 at 154, 354 and 754. Each time the oldest moves up, and the ids that come free, 50 to 55, go to calls that began after the waiting one |
| **1011** | **The waiting call returns `EBUSY` to the application** after 1,000 ms. The oldest id is now 40 and the next 56: none free. The call never had an id and sent nothing |
| 1354, 1355 | Two more waiting calls return `EBUSY` the same way |
| 1555 | Id 40 gets its answer: that `utimens()` returns 0 |

Why member 2 was busy for id 40: the first two times, the transaction's `PREPARE` of the mount's operation-id record
was refused when applied (members 1, 2 and 3 log the refusal); the last three times, the record was held by another
transaction's intent and the member refused before starting. The trace line of a refused call carries no inode, so which
file it was for is not recorded.

## All traced failures

| | RDMA | TCP |
|---|---|---|
| Refused calls; each waited 1,000 to 1,099 ms for an id | 450 | 413 |
| The oldest unanswered id named when they gave up later returned 0 | 449 (1 line printed after that id had ended) | 413 |
| Window shown full (next id = oldest + 16) when refused | 448 | 413 |
| Busy replies to the mount, all from member 2 | 2,849 | 3,025 |
| of them: the operation-id record held by an intent, seen before the transaction | 1,273 | 1,197 |
| of them: the `PREPARE` of that record refused when applied (`EBUSY`) | 1,576 | 1,828 |
| Distinct ids so named; busy replies each; how long they ran | 90; 5 to 7, one 2; 1.55 to 3.16 s, one 0.15 s | 82; 5 or 6; 1.56 to 2.36 s |

The two causes add up to the busy replies in both columns: no other busy answer and no other refused key kind was
logged for these attempts. Three further attempts (2 RDMA, 1 TCP) met `STALE` on the same record and were run again by
the member at once; two of those second runs were busy (counted above), one succeeded. Every `SETATTR` that got an id
returned 0.

## Why (from the trace, then the source)

1. One `utimens()` on a regular file is a metadata transaction. It also writes the record of the caller's operation id
   (`efs_meta_execute_mtime_identified`, key kind `EFS_KV_KIND_OPID`), and that record is one key per metadata shard,
   mount and session. The eight files are in one directory, all on shard 1 (inodes 4097, 8193, … 32769), so eight
   concurrent calls compete for one key; one goes through and the others are answered busy.
2. The mount resends a busy `SETATTR` with the same id after a pause that doubles: five busy replies already take
   1.5 s.
3. The mount issues no id more than 15 past the oldest one still unanswered (`opid_begin`, window 16). While old calls
   pause, newer ones use up those ids.
4. A call with no deadline waits 1 s for an id and then returns `EBUSY` (`opid_begin`; the trace shows `scoped=0`). A
   waiting call is not served in turn: in the traced case ids went to calls that began after it.

## Setup and reproduction

| Item | Value |
|---|---|
| Head | `524fd35d3`; `make -j20 all tests/faults/efsd` (the script starts the `EFS_FAULTS` build with no fault armed) |
| Binaries, unmodified | `tests/faults/efsd` `0c9a480b73a9…`, `efs-fuse` `2bdab65a32a7…` |
| Binaries, traced | `tests/faults/efsd` `961040cce928…`, `efs-fuse` `d648226dc6db…` |
| Host | fcstor010, 24 cores, 250 GB, kernel 5.14.0-687.39.1.el9_8, stores on `/tmp` (XFS), `--writers 2 --quota 8G`; no other run of mine at the same time; Nov 30 16:31 to 16:55 EST |
| Trace | [trace_patch.py](../../../scripts/evidence/k218/trace_patch.py) `2bbcf47d0534…` adds print lines to a copy of the tree (mount and members); it changes no decision |
| Scripts | [run_cell.sh](../../../scripts/evidence/k218/run_cell.sh) `2f1699050d05…`, [analyze.py](../../../scripts/evidence/k218/analyze.py) |

```
export EFS_EVIDENCE_PORTS=19400-19499 EFS_TRANSPORT=tcp
sh scripts/evidence/k218/run_cell.sh <built tree> <rates.py> <out>/plain 10
python3 scripts/evidence/k218/trace_patch.py <copy of the tree>   # then build the copy
sh scripts/evidence/k218/run_cell.sh <built copy> <rates.py> <out>/trace 6
python3 scripts/evidence/k218/analyze.py <out>/trace --example 1
```

About 7 minutes for ten rounds. Each round keeps the mount and member logs and deletes the stores. Raw logs:
`~/efs-artifacts/write-getattr-20261130/` on the Mac, hashes in `SHA256SUMS` there.

## Not measured

One process alone; files in directories on different metadata shards (the id window is per mount, the record per shard);
`chmod()`, `chown()` and `truncate()`, which take ids from the same window; two mounts; the K205 `utimens()` change on
`claude/k205-utimens-a`, whose script this is; any fix.

## Proposed K218 text (the coordinator edits the row)

Replace "Why the server answers busy: not traced" and Owed's first two items: "Traced on `524fd35d3` (Nov 30,
[page](../2026-11/k218-utimens-ebusy-trace-20261130.md)): `EBUSY` in 32 of 32 rounds, TCP and RDMA, 11 to 14% of calls
with eight processes. Member 2 (leader of the files' group) answers busy because every `utimens()` of one mount on one
shard writes the same operation-id record (held by another's intent, 1,197 of 3,025 TCP replies, or its `PREPARE`
refused, 1,828); the oldest call's retries with doubling pauses run past 1 s, and callers waiting for one of the 16 ids
give up. Owed: the fix and a mounted test."
