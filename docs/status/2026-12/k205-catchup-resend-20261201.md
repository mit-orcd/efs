# K205: an append `write()` no longer returns short after 30 s when the member holding the catch-up stops (Dec 1)

Item [K205](../k/K205.md). It follows the [size report half](k205-report-resend-20261201.md), whose last bullet named
`APPEND_CATCHUP` as still sent once. This page traces it and sends it again like the size report.

**Verdict: PASS for the forced orders, 3 of 3 plus both late-release orders on TCP (`intel1`); one no-quorum run (a short count, see below); RDMA, a second host, the gate hosts and `make test-all` NOTRUN.**

## What an application sees

Six members, two Raft groups. The file lies in a group-2 inode (`EFS_K205_EVEN_INODE=1`; a file whose inode shard is
odd is in group 0, whose leader runs the resolve, and nothing is forwarded). The member leading group 2 holds the
forwarded `APPEND_CATCHUP` (`EFS_K205_HOLD=1:52`) and is stopped. A 1 MiB `write()` with `O_APPEND` from an unaligned
buffer, then `fsync()`:

| | devel `55df57d87` | with the change (the commit of this page) |
| --- | --- | --- |
| `write()` | 1048528 of 1048576 after 30.03 s (3 of 3) | 1048576 after 6.8 to 7.1 s (3 of 3) |
| `fsync()` | 0 after 5 s more | 0 |

An unaligned buffer reaches the mount as two FUSE requests (1048528 and 48 bytes by the sizes seen). On devel the
mount logged one size report ending `EIO, outcome unknown after the bound` after 29.99 s (`report-sync-fail`, the
catch-up forward of that report waited 30.1 s) and `write()` returned the count of 1048528. **Which request carried the
failing report was not established** (the mount log names none), so this page does not say the first was acknowledged
and the second failed. A `write()` returning fewer bytes than asked after a failure is what POSIX allows of a
partial transfer; what the bytes below show is what it covers.

## What is in the file afterwards (devel, 3 of 3)

Size 9437136, the base plus exactly the 1048528 bytes `write()` returned, and those bytes are the first 1048528 of
the payload. The 48-byte tail is not stored, not at the read-back and not after the writer's mount unmounted (the
size and bytes are read again then). No acknowledged byte is missing. The harness line `unknown@8388608` is its
payload match against the full 1 MiB record failing on the shorter one; it is not a second record. An application that
retries the remaining 48 bytes gets them once. This run shows no failed part taking effect later (D53); it does not
exclude one from another timing.

## What changed

`host_cmd_resendable` names `APPEND_CATCHUP` (58 bytes, naming the writer). `host_remote_cmd_resend` then sends **one more
copy per cut**, not one resend, inside one shared 30 s budget (`for(;;)`, `raft-host.c` `host_remote_cmd_resend`): a copy is
cut when the receiver stops leading or is marked down, and the next goes to whoever leads then. Each cut logs
`forward-cut cmd=52 ... why=leader|mark`. A copy that was cut brings no verdict: anything but a verdict ends as
`EFS_ERR_IO`; with no cut the leader's `BUSY` is passed on as it was. No sleep, no new bound. In the passing runs there
was one cut (the first copy cut after 0.5 to 0.9 s, the second answered in 0 to 2 ms).

## Why a second or late copy is safe (by reading, and `late_catchup` in `tests/test_append_transaction.c`)

The set a copy can complete is the requester's rows that are `OPEN` and end at or below its `published`
(`catchup_row`, `src/meta/meta_apply/append.c`). The claim is that this set only shrinks while the copy is in flight:

* A row opened after the REPORT starts at `max(phys EOF, watermark)` (`append.c` reservation) and the apply refuses a
  plan that starts below `max(row.base_size, previous.watermark)`. The retirement of the barriers sets `base_size` to
  the frontier. So a new row ends above the end the REPORT published.
* A lane's `max_end` is raised only by `max` (`publish.c`) and reset to 0 only by an epoch fence
  (`lanes.c`, `attr.c` `epoch_lane_upd`): a truncate or a content-epoch move. A copy names the content epoch and the
  generation it was built at and answers `STALE` when either moved (`efs_meta_apply_append_catchup`), so a reset cannot
  be followed by a copy that completes a row.
* A K191 release rolls the watermark back to `off` only when no lane claims bytes past `off`
  (`lanes_reach_past`, `append_release`). The premise is that the copy's end is on the lane before the copy exists:
  `host_report_resolve` builds it only when every record of the file in the REPORT is published (verdict OK: all
  applied; verdict STALE: `host_report_file_held` says every ticket is published, else the file is skipped), each
  published record's `new_size` is `host_size_claim` of the same size record (`pack_publish_cmd`, `raft-host.c` 27746),
  which is also the copy's end (`host_resolve_caught_up`), and the publish apply takes `max` into the lane. An owed end
  (K194) is inside `host_size_claim`, so it is covered the same way. So a release of a row below the copy's end is
  refused and the offset is not reused. **At the apply the premise is what protects it:** `late_catchup` has the case
  with the lane left at 200 (abandon, reopen at 200, copy counted for 208) and the copy completes the new row. That
  exposure is not new with the resend (one delayed copy applies late in the same way) but a second copy lengthens it.
  What was not read: a path that lowers a lane's `max_end` between the REPORT and the copy within one epoch
  (only the epoch fences in `lanes.c` and `attr.c` do, by reading `max_end`).
* What I did not read: every path that writes a lane record (only `publish.c`, `lanes.c`, `attr.c` write `max_end`;
  a recovery or rebuild tool that rewrites lanes was not searched).

`late_catchup` applies a late copy, counted for the first row, after: (b) the same requester opened another append
(retired and completed first; and the other order, both rows already open: `BUSY`, nothing changes); (c) another
client's append (refused `FOREIGN_OPEN` while the requester's row is open; after the first copy and the retirement it
starts at 208 and stays `OPEN`); (d) a shrinking truncate (`STALE`); (f) the identical copy twice, before and after the
retirement; and a K191 release attempt with the lane at 208 (becomes a hole, the next row starts at 208). Each asserts
rows, frontier, nopen, watermark and the inode size unchanged by the late copy. Without the lane at 208, case (b) still
passes, because the retirement raises `base_size`. Mutants in `append.c`, each refused by `late_catchup`: drop the epoch
`STALE` check (d), drop `cur.nopen>limit` (the other order of b), drop the owner's uuid test in `catchup_row` (c, with a
copy counted past the other client's end). Dropping the owner's epoch test in `catchup_row` is refused too (a copy of the same client's next session). The two
asserts in `caught_up` (identical second copy before and after retirement) are apply-contract cases and pass on devel
too; they are not regression tests for the change. The classification test in `tests/test_host_read_deadline.py` and its
refused mutant are the proof of the change; its loop asserts with cmd 52 bytes run the generic loop only.

The caller's re-read of the append state after the proposal (`host_resolve_caught_up`, after the proposal) follows
`host_propose_wait_idx_impl`: a member that hosts the group waits for the local apply of the returned index
(`host_wait_verdict`); one that does not has no local rows (`NOT_FOUND` answers OK there). By reading.

Released after the cut (`EFS_K205_LATE=leader` and `=1`, the held copy released once member 3 leads group 2 again, and
once it has applied): PASS, size and `size_after_unmount` 9437184 both, one cut each.

## What the application sees when the leader cannot be reached (no quorum)

Two runs, `EFS_K205_NO_QUORUM=1`: members 3 and 4 stopped, so group 2 has one member and no leader (`leader=-1`). This is
not the sequential case the lead named (a second leader that also stops): **NOTRUN**.

| | `write()` | `fsync()` | `close()` | file after the members resumed |
| --- | --- | --- | --- | --- |
| unaligned 1 MiB (two requests) | 1048528 after 10.5 s (short) | `EIO` after 30 s | `EIO` | base + 1048528 bytes, the head of the payload; unchanged after unmount |
| aligned 1 MiB (one request) | 1048576 after 0.03 s | `EIO` after 12.1 s | `EIO` | base + 1048576 bytes, the payload |

Both are `EIO`, never `EBUSY` (`report-resolve` ends `outcome=unknown ... -> EIO, outcome unknown after the bound`,
`src/client/inode_rpc.c`; the transient result of the host, `BUSY`, is retried by the client inside its bound and an
unresolved one is `EFS_ERR_IO`). The host logged one cut `why=mark leader=-1`, and the loop ended on it. **A short count
occurs for the unaligned write, and the bytes the call reports are stored, size and content, before and after the
failure**: the catch-up fails after the REPORT applied, so the failure reaches the application at `fsync()`/`close()` or
as the second request's error. No quorum, in one line: `write()` returns the count that is stored, nothing beyond it is stored, `fsync()` and
`close()` return `EIO`, never `EBUSY`. (Not a whole-call `EIO`: `write()` returns before the report is durable.) Which request of the split call failed was not
established. The harness verdict is FAIL in these runs by design. Raw:
`/Users/mike/efs-artifacts/k205-20261129/catchup-fix2/nq.tgz` (sha256
`2fa87ae0251602cdb4a27a3fece50e0533519a0dfa8b7d5e98e3244ef98f1bc2`; the aligned run is `nqa.tgz` there, listed in `SHA256SUMS`).

## Reproduce

On a Linux host with FUSE, in a copy of the tree (build `make all tests/faults/efsd`):

```sh
python3 scripts/evidence/k205/trace_forward.py .
EFS_K205_UNALIGNED=1 EFS_K205_EVEN_INODE=1 CASES=stopped-append ROUND= HOLDS=stopped-append/1:52 \
  sh scripts/evidence/k205/run_stopped_calls.sh "$PWD" "$HOME/out" 18700-18799 tcp 0
```

No quorum: add `EFS_K205_NO_QUORUM=1` (the harness verdict is FAIL there, by design: a short count). Expected: `PASS`, `write` 1048576. On devel the same run is `FAIL` with `write` 1048528 after about 30 s. Units:
`tests/test_append_transaction`, `python3 tests/test_host_read_deadline.py`, `python3 tests/test_append_catchup_host.py`.
Cleanup: the trees under `~/efs-k205` on `intel1` are removed after the run. Raw runs: `/Users/mike/efs-artifacts/k205-20261129/catchup-fix/runs.tgz`, sha256
`fcc8271a574bc1fcac39caf5b1feeaf9cd8e7c9ee4c98c81b1236881158dce53` (`intel1`, gcc 14.3.1, built 2026-12-01).
