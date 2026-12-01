# K205 piece B, second half: `fsync()` no longer returns `EIO` when the member holding the size report stops (Dec 1)

Item [K205](../k/K205.md). It follows the
[reservation half](k205-append-once-20261201.md), which left the size report
(`REPORT_PUBLISH`) of an `O_APPEND` `write()` waiting 30 s on a stopped member.

**Verdict: PASS for the forced orders on TCP; RDMA, the gate hosts and `make test-all` NOTRUN.**

## What an application sees

Six members, two Raft groups. The member that leads the other group holds the forwarded size report and is stopped;
it is resumed after the call has returned. Both calls are one process on one mount.

| calls | devel `73b759e8a` | with the change |
| --- | --- | --- |
| 1 MiB `write()` with `O_APPEND` from an unaligned buffer, then `fsync()` | `write()` 1048576; `fsync()` -1 `EIO` after 30.1 s | `fsync()` 0 |
| 4 KiB `pwrite()` into chunks 0, 1 and 3, then `fsync()` | `write()` 12288; `fsync()` -1 `EIO` after 30.0 s | `fsync()` 0 |

POSIX allows `fsync()` to fail when the data cannot be made durable. Here two of the group's three members were up the
whole time and a new leader was elected in under a second.

`fsync()` still takes 6.6 to 7.3 s while the member stays stopped. That is the data path: the fragment `PUT` to the
stopped member is waited for before the chunk is marked degraded (`fsync-split flush_ms` is the whole call, then
`2 of 3 durable; marked degraded`). Not changed here.

## What changed

* `host_report_resendable`: a member that forwards a size report, and sees the receiver stop leading, sends the same
  frame to the new leader, as it already does for the other commands that may go in twice. Every record must be
  ticketed and none may be one that settles a deleted file's ticket: the second apply of such a record answers `STALE`
  where the first answered `OK`.
* `host_report_submit`: a report of more than one record holds this member's log write while it proposes. The batches
  the member leads now go in first, then the log is written and the hold released, then the batches it forwards.
  Before, a forwarded batch that came back to this member (it became the leader) waited for a commit that needed this
  member's own log: the wait ended only at its 400 ms bound, and the report answered `BUSY`, outcome unknown. The
  number of log writes is unchanged; the order against the forward differs. Rates were not measured.

A first version of the second change (commit `ae952f879`) gave as its reason that any new leader may need this
member's log. That is wrong: a follower writes its log while a report holds it, and the build without that change
passed the three-record case 3 of 3. `c97326bd7` replaces it.

No format change.

## Why a second copy of a report is safe

A second apply of a record writes nothing. By case (`tests/test_k122_late_report.c`, `report_copy` and the eight K122
orders, each now ending with a second apply and a comparison of every row):

| first apply | second apply | rows |
| --- | --- | --- |
| published | `OK`, the ticket is already published | unchanged |
| published, ticket settled since | `STALE` | unchanged |
| refused: the chunk moved (ticket stays admitted) | `STALE`; after the owner's retry published the object, `OK` | unchanged |
| refused: a later image is there (ticket rejected) | `STALE` | unchanged |
| refused: the other group's lane has no stamp yet | `BUSY` | unchanged |
| refused: below a truncate, chunk row absent | `STALE` (content epoch) | unchanged |
| a deleted file's ticket settled | `STALE` where the first answered `OK`: not sent twice | |

The two conditions set for this change:

1. **An old copy never wins the compare after a lost compare left the ticket admitted.** The compare is against the
   generation the writer read. A chunk's generation does not return to an earlier value; the one value that can be
   met again, no chunk row after a truncate, is refused by the lane's content epoch. An unconditional image has no
   compare: a later image rejects its ticket (K122).
2. **Whether a `STALE` answer to the resend can reach the caller as an errno.** By reading `src/client/write.c`: the
   report loop answers `STALE` by taking the map again and replaying, never with an errno. A forward that was cut and
   got no verdict returns `EIO` to the member, and the mount then asks for the report's recorded outcome; `fsync()`
   fails only if that stays unknown. No forced run reached either: every resend answered `OK`.

## Results

Host `intel1` (x86-64, 8 CPUs, gcc 14.3.1, Rocky), six `efsd` on loopback TCP, two mounts, buffered I/O, ports 18700
to 18799. Trees are `git archive` of a commit with the two trace patches applied; the binaries carry no build ID.

@@RESULTS@@

In every release order the held first copy, released after the call had returned, changed nothing: released at once or
once the member had caught up as a follower it answers `NOT_PRIMARY`; released when the member leads again it is
appended, and its apply answers `STALE` (the ticket was settled).

@@CHECKS@@

## Not covered

* The order "the first copy committed, then the resend" is covered by the apply test only (`published`, second apply
  `OK`); no mounted run forces it.
* RDMA, gate hosts, `make test-all`, rates.
* A failed log write at the early release is covered by the slice test, not by a run.
* A batch led by this member when the order is chosen that loses its leadership before it is proposed is forwarded
  under the hold, as before.
* Lane-bootstrap `PREPARE` and `APPEND_CATCHUP` are still not sent again.

## Reproduce

On a Linux host with FUSE, in a copy of the tree:

```sh
python3 scripts/evidence/k205/trace_forward.py . && python3 scripts/evidence/k205/trace_report_copy.py .
make -j8 all tests/faults/efsd
ORDERS="at-once follower leader" CASE=stopped-append sh scripts/evidence/k205/run_report_copy.sh "$PWD" /tmp/k205-report 18700-18799 tcp 3
ORDERS="at-once follower leader" CASE=stopped-scatter sh scripts/evidence/k205/run_report_copy.sh "$PWD" /tmp/k205-scatter 18700-18799 tcp 3
```

The out directory must not exist. For the devel rows copy `forced_prepare.py` and `run_report_copy.sh` from this
commit into the devel tree. The build "without the ordering" is the tree with `if (pass && away) {` in
`host_report_submit` changed to `if (pass && away && 0) {`. Remove the trees and out directories afterwards.

Unit checks: `make tests/test_k122_late_report && ./tests/test_k122_late_report`, `python3
tests/test_txn_batch_apply.py`, `python3 tests/test_report_log_coverage.py`, and in a disposable built tree `python3
scripts/evidence/k205/mutants_report.py`.

Raw logs are outside Git under `/Users/mike/efs-artifacts/k205-20261129/report/` with `SHA256SUMS`.
