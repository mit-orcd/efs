# K205 piece B, second half: `fsync()` no longer returns `EIO` when the member holding the size report stops (Dec 1)

Item [K205](../k/K205.md). It follows the
[reservation half](k205-append-once-20261201.md), which left the size report
(`REPORT_PUBLISH`) of an `O_APPEND` `write()` waiting 30 s on a stopped member.

**Verdict: PASS for the forced orders on TCP and RDMA; the gate hosts and `make test-all` NOTRUN.**

## What an application sees

Six members, two Raft groups. The member that leads the other group holds the forwarded size report and is stopped;
it is resumed after the call has returned. Both calls are one process on one mount.

| calls | devel `73b759e8a` | with the change |
| --- | --- | --- |
| 1 MiB `write()` with `O_APPEND` from an unaligned buffer, then `fsync()` | `write()` 1048576; `fsync()` -1 `EIO` after 30.1 s | `fsync()` 0 |
| 4 KiB `pwrite()` into chunks 0, 1 and 3, then `fsync()` | `write()` 12288; `fsync()` -1 `EIO` after 30.0 s | `fsync()` 0 |

POSIX allows `fsync()` to fail when the data cannot be made durable. Here two of the group's three members were up the
whole time and a new leader was elected in under a second.

`fsync()` still takes 6.6 to 7.3 s (TCP; 6.63 to 6.87 s on RDMA) while the member stays stopped. It waits for that
member's reply to the data `COMMIT` before it marks the chunk degraded: `commit_group_wait`
(`src/client/data_commit.c`, under `stripe_prove`) waits for every `COMMIT`, ended here by `node-waiter-cut` (then
`2 of 3 durable; marked degraded`). Seen with `pstack` of `efs-fuse` 1.5 and 3 s into the call, one run of the combined
tree below. An earlier version of this page named the fragment `PUT`; that was wrong. Not changed here.

## What changed

* `host_report_resendable`: a member that forwards a size report, and sees the receiver stop leading, sends the same
  frame to the new leader, as it already does for the other commands that may go in twice. Every record must be
  ticketed. A record that settles a deleted file's ticket (`REJECT_GONE`) qualifies since Dec 2 (see "Deleted file's
  ticket", below).
* `host_report_submit`: a report of more than one record holds this member's log write while it proposes. The batches
  the member leads now go in first, then the log is written and the hold released, then the batches it forwards.
  Before, a forwarded batch that came back to this member (it became the leader) waited for a commit that needed this
  member's own log: the wait ended only at its 400 ms bound, and the report answered `BUSY`, outcome unknown. The
  number of log writes is unchanged; the order against the forward differs. Rates were not measured.
  This second change alters no measured `fsync()` result: without it, with the first change, `fsync()` returned 0 in
  8 of 8 runs in the same time. What it removes is the 400 ms `BUSY` and the mount's retry (3 of those 8 runs).

A first version of the second change (commit `ae952f879`) gave as its reason that any new leader may need this
member's log. That is wrong: a follower writes its log while a report holds it, and `ae952f879` built without that
change passed the two-record case (the three-record case's predecessor) 3 of 3. `c97326bd7` replaces it.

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
| a deleted file's ticket settled (`REJECT_GONE`) | `OK` for the second copy too (ticket already `REJECTED`) | was `STALE`; the report was not sent twice |

The two conditions set for this change:

1. **An old copy never wins the compare after a lost compare left the ticket admitted.** The compare is against the
   generation the writer read. A chunk's generation does not return to an earlier value; the one value that can be
   met again, no chunk row after a truncate, is refused by the lane's content epoch. An unconditional image has no
   compare: a later image rejects its ticket (K122).
2. **Whether a `STALE` answer to the resend can reach the caller as an errno.** By reading `src/client/write.c`: the
   report loop answers `STALE` by taking the map again and replaying, never with an errno. A forward that was cut and
   got no verdict returns `EIO` to the member, and the mount then asks for the report's recorded outcome; `fsync()`
   fails only if that stays unknown. This is by reading only. On `c97326bd7` and on the merged head no run produced a
   `STALE` or a failed resend, and the one mounted order in which a resend meets its own committed copy was not forced.

What the `STALE` replay does to an `O_APPEND` `write()`, by reading `stale_repull_replay`: a record the pulled chunk
row shows as applied leaves the report; any other is handed to the replay of that chunk. By search, the reservation
request has one caller, `append_reserve_offset` in `efs_fuse/append.c` on the `write()` path, and `write.c`, which holds
the replay, does not call it; so no second offset is expected. The per-chunk replay worker and the later claim of a
reservation's end (K188) were not traced, and these runs did not exercise a replay.

## Results

Each run: six `efsd` on one host, two mounts, buffered I/O, one `fsync()` caller, the member holding the forwarded
report stopped until the call returned. Trees carry the two trace patches; the binaries carry no build ID. "Without
the ordering" is `c97326bd7` with `if (pass && away) {` made `if (pass && away && 0) {`. Release orders: the held copy
released at once, once the member caught up as a follower, and once it leads the group again.

### TCP: `intel1` (x86-64, 8 CPUs, gcc 14.3.1, Rocky 10.2, kernel 6.12.0-211.67.1.el10_2), ports 18700 to 18799

| tree | case | release orders | runs | `fsync()` |
| --- | --- | --- | --- | --- |
| `c97326bd7` | three records | all three | 9 | 0 in 9, 6.55 to 7.32 s |
| `c97326bd7` | append | all three | 9 | 0 in 9, 6.74 to 7.16 s |
| devel `73b759e8a` | three records | at once | 3 | -1 `EIO` in 3, 30.002 to 30.003 s |
| devel `73b759e8a` | append | all three | 9 | -1 `EIO` in 9, 30.12 to 30.14 s |
| devel `73b759e8a` | two records | at once | 3 | -1 `EIO` in 3, 30.0 s |
| `c97326bd7` without the ordering | three records | at once | 8 | 0 in 8, 6.56 to 7.23 s |
| `ae952f879` (superseded) | two records and append | all three | 18 | 0 in 18 |
| `ae952f879` without its ordering change | two records | at once | 3 | 0 in 3, 6.6 to 7.3 s |

The forwarded frames were 457 bytes (two records) in the three-record case and 239 bytes (one record) in the append.

* On `c97326bd7` the resend came to the forwarder itself (it had become the leader) in 9 of 18 runs: three records 6
  of 9, append 3 of 9. Each applied 1 to 3 ms after its append; no report receipt was negative and the mount resolved
  no report. Resends to another leader answered `OK`.
* Without the ordering, 3 of 8 resends came to the forwarder itself: each applied 401 ms after its append, the report
  answered `BUSY` (-13), outcome unknown, and the mount retried.

### RDMA: `fcstor006` (24 CPUs, gcc 11.5.0, `mlx5_0`, Ethernet link layer), ports 18400 to 18499

| tree | case | release orders | runs | `fsync()` |
| --- | --- | --- | --- | --- |
| `c97326bd7` | three records | at once, leader (3 each) | 6 | 0 in 6 |
| `c97326bd7` | append | at once | 3 | 0 in 3 |
| devel `73b759e8a` | three records | at once | 3 | -1 `EIO` in 3, 30.004 to 30.007 s |
| devel `73b759e8a` | append | at once | 3 | -1 `EIO` in 3, 30.047 to 30.052 s |

The nine runs on `c97326bd7` took 6.63 to 6.87 s. The resend came to the forwarder itself in 5 of 9 (0 to 1 ms from
append to apply); no report receipt was negative and the mount resolved no report. The follower release order was not
run on RDMA.

### The held first copy

In no run did the held copy, released after the call had returned, change anything:

| released | answer |
| --- | --- |
| at once, or as a caught-up follower | `NOT_PRIMARY` |
| at once, three records: two RDMA runs and one TCP run on the merged head | `BUSY`: the resumed member still believed it led, appended in its old term, was overtaken, and the entry never applied (the one apply of the frame is the resent copy) |
| when the member leads again | appended; the apply answers `STALE` (the ticket was settled) |

### Binaries (sha256, `efsd` / `efs-fuse` / `efs-mgmt`)

```
TCP devel 73b759e8a
95edc7ef21455b03425c8d9e5725a50a002cb44a5fb381b549cfb3b73b738c72
54b00248658a402a289815050107c7a92dc5237e89832cac499833d688274977
98498a4c45a649fda699a88202f7c358ad901f0d08c1bdfd2dce3ca0e31b35b9
TCP c97326bd7
2477212eaf2deb2b35c59cf7b434d69202e8b581bc170da47a497aca45d3a6c8
eb1ebb243aa31211193320d99104c5b76da80f35b68189c5d5ba197062eb04ef
9b971ec8df17b3112e05aef58d348b48f2e607b2178e942a3f7901cf21e1c035
TCP c97326bd7 without the ordering (efsd)
b2e7116f3042170ad3f84fa5a8e4863d454e8872ddee2e94ba1e1d56bde0b49f
RDMA c97326bd7
274026cd50e74df2ba9fa6dc23bb8a904e89a69b623835ca0b036b9a9655c784
7174a9825fd1957551d04a99de7181e5c92536301b06023507214e5cbec70880
b915fd9ece8bc3fd64bd29ecfbacb475ba7e2f389f3a310ed106df37fbe5ee45
RDMA devel 73b759e8a
8727a7b09d18d23602225c8b9841f85efbaa5872969894571037fc56a12db7ce
01c7111f13a022c5f70dd31eea5f2bbd5bec5c34b5f11fd37b7a34010035f5ba
2f2073b6d09fd5699ced14d7b5221d2d685a536fbd84f1e8b4670e1dd8fe72e0
```

### Checks

The runs above used `c97326bd7`. Devel `878f6c814` (waves 212 and 213) is merged on it as `965db23f9`. Of `src` and
`include` it changes `protocol.h`, `protocol.c`, `inode_rpc.c`, `peer_pool.c`, `ll_run.c`, `plock_init.c`,
`plock_init.h` and two README files, not `raft_host.c` or `write.c`.

On the merged head `965db23f9`, `intel1`:

* build, `test_k122_late_report` and `tests/test_*.py` for `txn_stack_frames`, `txn_batch_apply`,
  `report_log_coverage`, `put_ticket_batch`, `k32_entry_count`, `k168_hint_down`, `k165_report_wait`,
  `w155_report_resolve`, `k190_cut`, `deferred_close_route`, `host_read_deadline`, `read_retry_budget`: PASS;
* `tests/sanitizer_check.sh`, ThreadSanitizer `deferred_close_route`, `k165_report_wait`, `put_ticket_batch` (the
  entries on that list that cut from `raft_host.c`'s report path or its forward) and AddressSanitizer with UBSan for
  those, `report_resolve`, `k190_cut`, `append_cohort`: PASS;
* the forced series again (traced build, TCP), release at once and as leader, 3 each: append 6 of 6 `fsync()` 0 in 6.71
  to 7.02 s, three records 6 of 6 in 6.58 to 6.81 s. The resend came to the forwarder in 7 of 12; no report receipt
  was negative and the mount resolved no report. Held copies: `NOT_PRIMARY` 5, `BUSY` 1, `STALE` 6. `efsd`
  `c30eedd30793b331…`, `efs-fuse` `ef1a33aa2fcd058d…`, `efs-mgmt` `d3b6e38bc2cf0eda…`.

The line that shows a run took the resend is `raft-host: forward-cut cmd=41` (member 2's log): only
`host_remote_cmd_resend` prints it, just before it sends again. In the archived logs of the series above, every run of a
tree with the resend has one such line and every devel run has none.

Combined with `claude/k205-cleanup-starve` `af0395855`, which also changes `raft_host.c` (tree `8398c8f2e`), `intel1`:
build; 33 unit runs, the stack-frame test among them; `gen_settings --check`; TSan 5 and ASan+UBSan 7 entries; the
forced report series 12 of 12 `fsync()` 0 in 6.63 to 7.17 s (the resend came to the forwarder in 4); the cleanup
branch's forced order once (`cleanup_starve.py`: first fence exit 1 after 20.1 s, the other mount's `O_APPEND`
`write()` on the second file 4096 at once). This branch merged with wave 215's tree `d250979af` builds and passes the
stack-frame test and three more unit scripts.

On the Mac, on the merged head: `make docs-check`, `gen_settings --check`, `test_sanitizer_run.py`,
`test_code_graph.py` (15) PASS.

On `c97326bd7` only, not repeated on the head:

* VM `efs1` (aarch64, gcc 15.2.1): `make` rc 0; `make -i test` rc 0 after 501 s with 14 lines naming `NOTRUN` and one
  failed command, `tests/faults/harness.py --self-test`, which refuses storage under `/data1` (the run's temporary
  directory); it passes with that directory under the home directory.
* `efs1`, AddressSanitizer with UBSan through a compiler wrapper: `test_k122_late_report`, `test_txn_batch_apply.py`,
  `test_report_log_coverage.py`, no report. No ThreadSanitizer run of these three.
* [mutants_report.py](../../../scripts/evidence/k205/mutants_report.py): 16 of 16 mutants refused (rule, apply, order).

## Not covered

* The order "the first copy committed, then the resend" is covered by the apply test only (`published`, second apply
  `OK`); no mounted run forces it.
* Gate hosts, `make test-all`, rates; RDMA on the merged head, and the follower release order on RDMA.
* A failed log write at the early release is covered by the slice test, not by a run.
* A batch led by this member when the order is chosen that loses its leadership before it is proposed is forwarded
  under the hold, as before.
* Lane-bootstrap `PREPARE` is still not sent again. `APPEND_CATCHUP` is, since the
  [catch-up page](k205-catchup-resend-20261201.md): it kept the one copy and the 30 s wait, and a `write()` ended
  short after 30 s.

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

On RDMA the same commands take `rdma` and your port range (here
`... run_report_copy.sh "$PWD" /tmp/k205-report 18400-18499 rdma 3`). On `fcstor006` the tree was the unpacked
`efs-base-6ede10a1e.tar.gz` plus `git diff --binary 6ede10a1e <commit>`, built with `EFS_FUSE_PREFIX` set to the
host's libfuse; the devel tree there took `forced_prepare.py` and `run_report_copy.sh` from `c97326bd7`.

The stacks of the waiting `fsync()`: start one run (`ORDERS=at-once CASE=stopped-append`, 1 run, out directory
`<out>`), and 1.5 s and again 3 s after `join first` appears in its `steps.log` run
`for p in $(pgrep -f "efs-fuse .*<out>"); do pstack "$p"; done` (`gdb`, and permission to attach).

Unit checks: `make tests/test_k122_late_report && ./tests/test_k122_late_report`, `python3
tests/test_txn_batch_apply.py`, `python3 tests/test_report_log_coverage.py`, and in a disposable built tree `python3
scripts/evidence/k205/mutants_report.py`.

Raw logs are outside Git under `/Users/mike/efs-artifacts/k205-20261129/report/` with `SHA256SUMS` (the merged
head: `forced-merged-head-965db23f9.tar.gz`; the combined tree: `combined-8398c8f2e.tar.gz`; the stacks:
`fsync-wait-stacks-8398c8f2e.tar.gz`).

## Deleted file's ticket (Dec 2, branch `claude/k205-gone-resend`)

**What the change is.** `efs_meta_apply_publish_reject` answers the caller's verdict (`OK`) for a ticket that is already
`REJECTED`, as it does for the first copy that rejects it, and `host_report_resendable` no longer refuses a
`REJECT_GONE` record. Idempotence: the record is packed only when the ticket was `ADMITTED` at the pack; a second copy
finds `REJECTED` and writes nothing (the reject is a single state change, `efs_put_ticket_reject`); a `PUBLISHED` ticket
still answers `OK`; a later `PUBLISH` copy of the same ticket still answers `STALE` (the ticket is terminal).
Stored ticket states are `ADMITTED`, `PUBLISHED`, `REJECTED`; a ticket that is gone (retired) answers `STALE` as before to
either copy. One verdict moves: a ticket `REJECTED` by a lost admission (`settle`) between the pack and the apply now
answers `OK` to the `GONE` copy where it answered `STALE`; in both cases the file is deleted and nothing is published.

**Tests.** `test_k122_late_report` `report_copy` (first reject `OK`, second `OK`, publish copy after the reject `STALE`,
reject copy after that `OK`); `test_txn_batch_apply` rule (a `GONE` record qualifies); `test_host_read_deadline` route
(a `GONE` report goes through the real `host_remote_cmd` loop after a mark cut: 2 copies, one `forward-cut` line).
Before the change (devel sources, these tests): `test_k122_late_report` FAIL (`second reject`), `test_txn_batch_apply`
FAIL, `test_host_read_deadline` FAIL (abort); after: all PASS (intel1, gcc 14). Mutants: `mutants_report.py` 17 of 17
killed, on the rebased head (devel `756cbaa71`, with the `APPEND_CATCHUP` arm of `host_cmd_resendable`); the last `STALE` of
`publish_reject` is pinned by a retired-ticket case (below).

**Live reproduction: NOTRUN, and why.** A mounted run did not reach a `REJECT_GONE` record. With the file open on the
writing mount, an unlink from another mount (and a rename over it) leaves the row (the open's lease holds it: `nlink` 0
until the last close, `efs_lease_any` in the unlink apply), so the pack finds the inode and the report is an ordinary
resendable one: `fsync()` returned 0 after 6.7 s (unlink) and 6.8 s (rename over) with the forwarded `REPORT` held on the
stopped leader (`forward-cut ... why=leader`, resend to the new leader), as for any report. Fencing the writer's
session after the unlink (`raft-session fence`) reclaims the row, but the revoked mount then does not send the report:
no `REPORT` reached the gate and the run ended with "put tickets outstanding at unmount: 2". So the `fsync()` EIO after
30 s named by reading was **not** shown for a deleted file; a `REJECT_GONE` record needs a deleted row and a ticket still
`ADMITTED`, which an open descriptor's lease prevents. The change is therefore proven at the apply, the classification
and the real resend loop only; the live driver for it was dropped (it did not reproduce, so it is not committed).

**The retired ticket (the window left).** `efs_put_ticket_state` answers RETIRED once the owner's settle has retired the
ticket (`retire_head`, the floor proof). A second `REJECT_GONE` copy that arrives then reaches the last `STALE` of
`efs_meta_apply_publish_reject`, where the first copy answered `OK`; `report_copy` pins it (reject, reject `OK`, publish
copy `STALE`, settle, reject copy `STALE`). The window is narrow: the first copy must have been applied, the answer lost
with the forward cut, the owner must then settle and retire that ticket (it gives up an admission only after its own
report round ends), and only then does the resent copy arrive, inside the same 30 s budget.
What `fsync()` returns then, by reading (not run): the aggregate is `STALE`. The client counts it, retains the snapshot
and, with chunk records in the report, runs its repull and replay rounds with new tickets (`write.c`, "STALE is never an
acknowledgement"); a replay for a deleted file admits a new ticket, finds no inode and packs a new `GONE` record, whose
first copy answers `OK`. So it most likely costs extra rounds, not `EIO`; if the rounds run out (up to 64, with back-off,
inside the 30 s budget) it is the same `EIO` as before, in the narrower window. Not shown by a run.
Making RETIRED answer `OK` for a `GONE` record would be safe in what it decides: the record exists only because the
sender saw the inode gone, a retired ticket never publishes afterwards (PUBLISHED answers `OK` already, REJECTED
publishes nothing), and a deleted file stays deleted. Not done: it needs the floor proof read on a cold path, and the
lead asked to be told first.
