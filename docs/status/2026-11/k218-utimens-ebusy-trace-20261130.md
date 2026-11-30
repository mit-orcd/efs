# K218: `utimens()` returns `EBUSY` on a healthy cluster, traced (Nov 30)

Facts for [K218](../k/K218.md): its rate cell on devel `524fd35d3` and on devel `c87f9eeff` (wave 182, which changes
the `utimens()` transaction), and failed calls followed through the mount and the members. No product change.

**Verdict: FAIL.** With every member running and nothing injected, `utimens()` returned -1 `EBUSY` in 48 of 48 rounds
(POSIX expects 0). Unmodified build on `c87f9eeff`, TCP: 598 calls of about 5,750 (10.4%). On `524fd35d3`: 693 of about
5,450 over RDMA, 644 of about 5,820 over TCP.

## In POSIX terms

Eight processes each call `utimens()` in a loop on their own file; the eight files are in one directory and share one
mount. One call in seven to ten returns -1 `EBUSY` after 1.0 s, and the file's times are not changed by it: the mount
sends no request for it. The other calls return 0. In the traced rounds the failures had one cause: older `utimens()`
calls of the same mount were still being answered busy and retried.

## The cell

The script that first showed it, [rates.py](../../../scripts/evidence/k205/rates.py) (SHA-256 `18b8c5de3124…`; on
devel since wave 182, the same bytes as at `ca401ff2f` used for `524fd35d3`), cell `utimens x8`, 30 s a round: six
members on one host, group 0 led by member 2, group 2 by member 3, one mount through member 1, one new cluster per round.

| Head | Transport | Build | Rounds with `EBUSY` | Calls that returned 0 | Calls that returned `EBUSY` (per round) | Share |
|---|---|---|---|---|---|---|
| `c87f9eeff` | TCP | unmodified | 10 of 10 | about 5,151 | 598 (40 to 66) | 10.4% |
| `c87f9eeff` | TCP | with trace lines | 6 of 6 | about 3,273 | 361 (37 to 76) | 9.9% |
| `524fd35d3` | RDMA | unmodified | 10 of 10 | about 4,755 | 693 (51 to 86) | 12.7% |
| `524fd35d3` | TCP | unmodified | 10 of 10 | about 5,175 | 644 (44 to 84) | 11.1% |
| `524fd35d3` | RDMA | with trace lines | 6 of 6 | about 2,721 | 450 (43 to 97) | 14.2% |
| `524fd35d3` | TCP | with trace lines | 6 of 6 | about 2,937 | 413 (59 to 79) | 12.3% |

Calls that returned 0 are the script's calls per second times 30. In every round the mount logged one
`opid-admission: BUSY ... window=16` line per failed call (3,159 of 3,159). The per-round counts of the two heads
overlap and the heads were not run in turn, so no difference between them is shown. The first series on `524fd35d3` was
meant to be TCP: with `EFS_TRANSPORT` unset the mount chose RDMA (`transport auto: rdma on mlx5_0`), so the cell was
run again with `EFS_TRANSPORT=tcp`. `c87f9eeff` was run over TCP only.

## One failed call (`524fd35d3`, TCP, traced round 1)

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

On `c87f9eeff` (TCP, traced round 1) the first refused call has the same shape: when it gave up after 1,000 ms the
oldest unanswered id was 38 and the next 54. Id 38 was answered busy by member 2 five times (the `PREPARE` of the
operation-id record refused three times, the record held by an intent twice), with pauses of about 50, 100, 200, 400 and
800 ms, and returned 0 after 1,555 ms.

## All traced failures

| | `c87f9eeff` TCP | `524fd35d3` RDMA | `524fd35d3` TCP |
|---|---|---|---|
| Refused calls; each waited 1,000 to 1,099 ms for an id | 361 | 450 | 413 |
| The oldest unanswered id named when they gave up later returned 0 | 361 | 449 (1 line printed after that id had ended) | 413 |
| Window shown full (next id = oldest + 16) when refused | 361 | 448 | 413 |
| Busy replies to the mount, all from member 2 | 3,272 | 2,849 | 3,025 |
| of them: the operation-id record held by an intent, seen before the transaction | 1,241 | 1,273 | 1,197 |
| of them: the `PREPARE` of that record refused when applied (`EBUSY`) | 2,031 | 1,576 | 1,828 |
| Distinct ids so named; busy replies each | 75; 5 or 6 | 90; 5 to 7, one 2 | 82; 5 or 6 |
| How long those ids ran | 1.55 to 2.36 s | 1.55 to 3.16 s, one 0.15 s | 1.56 to 2.36 s |

The two causes add up to the busy replies in all three columns: no other busy answer and no other refused key kind was
logged for these attempts. On `524fd35d3` three further attempts (2 RDMA, 1 TCP) met `STALE` on the same record and were
run again by the member at once; two of those second runs were busy (counted above), one succeeded. On `c87f9eeff` no
`STALE` was logged, and no refusal by the check wave 182 adds to some `PREPARE`s; whether the record's `PREPARE` goes
through that check was not traced. Every `SETATTR` that got an id returned 0.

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

| Item | `c87f9eeff` | `524fd35d3` |
|---|---|---|
| Build | `make -j20 all tests/faults/efsd` (the script starts the `EFS_FAULTS` build with no fault armed) | the same |
| Unmodified: `tests/faults/efsd`, `efs-fuse` | `13b0f4cf933b…`, `3cb0a3d94cc1…` | `0c9a480b73a9…`, `2bdab65a32a7…` |
| Traced: `tests/faults/efsd`, `efs-fuse` | `225cf8cc6307…`, `c2ab58af8245…` | `961040cce928…`, `d648226dc6db…` |
| Trace script | [trace_patch.py](../../../scripts/evidence/k218/trace_patch.py) `d684dbc3c863…` | the same file at commit `049ab6e61`, `2bbcf47d0534…` |
| Run on Nov 30 (EST) | 17:04 to 17:15 | 16:31 to 16:55 |

Host: fcstor010, 24 cores, 250 GB, kernel 5.14.0-687.39.1.el9_8, stores on `/tmp` (XFS), `--writers 2 --quota 8G`; no
other run of mine at the same time. The trace script adds print lines to a copy of the tree (mount and members); it
changes no decision. [run_cell.sh](../../../scripts/evidence/k218/run_cell.sh) `2f1699050d05…`,
[analyze.py](../../../scripts/evidence/k218/analyze.py).

```
export EFS_EVIDENCE_PORTS=19400-19499 EFS_TRANSPORT=tcp
sh scripts/evidence/k218/run_cell.sh <built tree> scripts/evidence/k205/rates.py <out>/plain 10
python3 scripts/evidence/k218/trace_patch.py <copy of the tree>   # then build the copy
sh scripts/evidence/k218/run_cell.sh <built copy> scripts/evidence/k205/rates.py <out>/trace 6
python3 scripts/evidence/k218/analyze.py <out>/trace --example 1
```

About 7 minutes for ten rounds. Each round keeps the mount and member logs and deletes the stores. Raw logs:
`~/efs-artifacts/write-getattr-20261130/` on the Mac, hashes in `SHA256SUMS` there.

## Not measured

One process alone; files in directories on different metadata shards (the id window is per mount, the record per shard);
`chmod()`, `chown()` and `truncate()`, which take ids from the same window; two mounts; RDMA on `c87f9eeff`; any fix.

## Proposed K218 text (the coordinator edits the row)

- Kind: "the server answers busy on the mount's own operation-id record; the mount's window of 16 operation ids then
  refuses other calls".
- Cause: "Traced on `524fd35d3` and `c87f9eeff` ([page](../2026-11/k218-utimens-ebusy-trace-20261130.md)): every
  `utimens()` of one mount on one shard writes the same operation-id record, so concurrent calls are answered busy by the
  leader (record held by another transaction's intent, or its `PREPARE` refused at apply; 1,241 and 2,031 of 3,272 on
  `c87f9eeff`). The mount resends with doubling pauses (1.5 s and more), issues no id more than 15 past the oldest
  unanswered one, and a call without a deadline returns `EBUSY` after waiting 1 s, having sent nothing."
- Reproducer: "`scripts/evidence/k218/run_cell.sh` with `scripts/evidence/k205/rates.py`, cell `utimens x8`."
- Owed: "The fix, with a mounted test."
- Finding on devel: "OPEN, blocks alpha: yes (Nov 30): on `c87f9eeff` over TCP, `EBUSY` in 10 of 10 rounds, 598 of about
  5,750 calls (10.4%)."
