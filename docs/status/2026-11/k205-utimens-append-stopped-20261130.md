# K205: `utimens()` and an `O_APPEND` `write()` with a stopped member, on devel (Nov 30)

Item [K205](../k/K205.md), the part left open after the `PREPARE` resend. A measurement on unchanged product
source; nothing is fixed here.

The `utimens()` part is fixed on a later branch: [`utimens()` with a stopped member](k205-utimens-once-20261130.md).
The first forwarded `PREPARE` of the `O_APPEND` reservation is sent again on a later branch:
[`O_APPEND` with a stopped member](../2026-12/k205-append-once-20261201.md).

**Verdict: FAIL on devel `e0d74a62a`.** With the member that holds a forwarded change stopped:

* A 1 MiB `write()` on an `O_APPEND` descriptor returns -1 `EIO` after 30 s and appends nothing. POSIX expects the
  count. 18 of 18 runs, TCP and RDMA.
* `utimens()` returns 0, but only after 30.1 s. 18 of 18 runs.
* An `O_APPEND` `write()` that has returned its full count can get `EIO` from `fsync()` after 30 s, although the bytes
  are in the file when read afterwards (the held command is `REPORT_PUBLISH`; 1 run on each transport, and
  [9 of 9 more on TCP at `042fdb605`](#the-held-size-report-dispatched-later-devel-042fdb605-tcp)).
* A second mount's `utimens()` on the same file: `EBUSY` was not seen in 12 of 12 runs on idle hosts, and the runs did
  not go to the limit, about 76 s of busy answers by reading. Its calls waited up to 6.6 s and returned 0.
* A second mount's `O_APPEND` `write()` on a descriptor it already held also returned `EIO` after 30 s (6 of 6).

## What was run

Six `efsd` processes (the `EFS_FAULTS` build) on one host, 4 GiB quota each, buffered I/O, two FUSE mounts through
member 1 and a new mount for the read-back. One 8 MiB file written and `fsync()`ed first. Group 0 (the file's inode) is
led by member 2, group 2 by member 3. A test gate on member 3 holds one forwarded request before dispatch; member 3
then gets `SIGSTOP` until the measured call has returned, `SIGCONT`, and the held request is released. Where the table
does not say otherwise, the held request is the first forwarded batch, a `PREPARE` of the file's lane rows.

| | TCP | RDMA |
|---|---|---|
| Host | `intel1`, Core Ultra 7 256V, 8 CPUs, 6.12.0-211.67.1.el10_2 | `fcstor006`, EPYC 7402P, 24 CPUs, 5.14.0-687.39.1.el9_8, `mlx5_0` (RoCE) |
| Ports | 18700 to 18799 | 18400 to 18499 |
| `tests/faults/efsd` SHA-256 | `e23fc5e373df5285…` | `fb445a28340fe6f4…` |
| `efs-fuse` SHA-256 | `f1212c2b210d158e…` | `f9d6885da1cc8430…` |

Source: `src/`, `include/`, `Makefile` and `tests/` of `e0d74a62a`, plus the log lines that
`scripts/evidence/k205/trace_forward.py` adds to the host's copy of `raft_host.c`. Harness: the first round (plain and
`second` runs, healthy runs) ran `forced_prepare.py` as of `089d36dd7`, with earlier, uncommitted versions of the
runner and the summary script; the second (`held` runs, held commands) ran `6d48a602e`.

## Reproduce

Needs Linux, FUSE, Python 3.9 or newer, a free range of 100 ports, and for RDMA a device. On a copy of the tree:

```sh
python3 scripts/evidence/k205/trace_forward.py .
make -j8 all tests/faults/efsd
HOLDS="stopped-utimens/2:7 stopped-utimens/1:6 stopped-append/2:7 stopped-append/1:41 stopped-append/8:11 stopped-append/1:6" \
  sh scripts/evidence/k205/run_stopped_calls.sh "$PWD" /tmp/k205-out 18700-18799 tcp 3
```

`rdma` in place of `tcp` for RDMA (`EFS_RDMA_DEV`, default `mlx5_0`). One cluster runs at a time; the script removes
the stores, keeps logs under the output directory and ends with `ALL-DONE` and the listener count (0 in all runs here).
Each run waits at most 300 s. `scripts/evidence/k205/stopped_calls_summary.py <run.log>` prints the figures below.
The summary script counts the commands inside a forwarded batch from log lines cut at 200 to 260 characters; those
counts are incomplete and none is cited here.
A run passes when the call returned no error and the new mount reads what the acknowledged calls wrote; every run
that failed here failed only on the returned error (read-backs: each acknowledged record once, no zeros, no unknown
bytes).

## Results

### The measured call (9 runs per cell)

| Call | TCP | RDMA | No member stopped (1 run, TCP / RDMA) |
|---|---|---|---|
| `utimens()` | 0 after 30.08 to 30.10 s | 0 after 30.09 to 30.11 s | 0.052 / 0.006 s |
| 1 MiB `write()`, `O_APPEND` | `EIO` after 30.00 s, nothing appended | `EIO` after 30.02 to 30.04 s, nothing appended | with `fsync()` 0.19 / 0.04 s |

Member 2 waits on its forward to member 3 for the whole 30 s. The mount's own 30 s receive deadline ends the call:
for `utimens()` the mount sends the request again and that attempt succeeds (`inode-rpc: retry type=63 why=recv`, then
`slow-ok attempts=2`); for the append it gives up (`retry-stop type=71 reason=deadline`), abandons the append and
returns `EIO`.

### The second mount, same file, from the stop until the first call returned (3 runs per cell)

| Second mount's call | TCP | RDMA |
|---|---|---|
| `utimens()` by path, every 0.25 s | all 0; longest 6.02 to 6.10 s | all 0; longest 5.76 to 6.56 s |
| `futimens()` on a descriptor opened before the stop | all 0 (85 to 87 calls a run); longest 5.76 to 6.58 s | all 0 (93 calls a run); longest 6.40 to 6.41 s |
| open, 4 KiB `O_APPEND` `write()`, `fsync()` by path | full count and 0 after 30.08 to 30.10 s, of which `open()` 5.33 to 6.28 s | full count and 0 after 29.98 to 30.01 s, `open()` 6.06 to 6.47 s |
| 4 KiB `write()` on an `O_APPEND` descriptor opened before the stop | `EIO` after 30.06 to 30.10 s, nothing appended | `EIO` after 29.99 s, nothing appended |

The long `futimens()` calls got busy answers (`saw_busy=1`, 8 or 9 attempts) and ended when member 2's recovery scan
aborted the stalled transaction, at an age of 5.2 to 6.4 s. By path, the first call also waited on a name lookup (a
6.06 s receive from the stopped member, or busy answers). Why the second mount's append waits as long as the first
call, longer than the stalled transaction exists, was **not traced**. By path, that append returned its count about
when the first call failed and member 3 was resumed (the script resumes at once; within about 0.1 s by the step times),
after 23.5 to 24.8 s in `write()` and `fsync()`: it is not shown to succeed with the member still stopped, and this
series cannot say which of the two ended its wait.

Room left before a second mount's `utimens()` would get `EBUSY`, **by reading, not run to the limit** (`ll_setattr`,
`efs_fuse_utimens_ino`, `efs_client_rpc_setattr`): the call sets no caller deadline (`ftruncate()` sets 8 s), so one
`SETATTR` round ends at its 16th busy answer, after 9.55 s of pauses plus the member's own time, and the mount sends up
to 8 rounds. `EBUSY` would need more than about 76 s of busy answers. Used here: 8 or 9 of one round's 16 attempts,
5.8 to 6.6 s. The abort that ended the wait came 5.2 to 6.4 s after the transaction began, on idle hosts; **no run was
under load**.

Recovery lines, counted in the raw member logs of all runs: all 36 of member 2's are `ABORT` at 5.2 to 6.4 s. The six
outside that range are member 3's, the resumed one: three `ABORT` at 27.8 to 27.9 s (3 of the 12 second-mount
`utimens()` runs), two `COMMIT` at 6.7 and 12.7 s and one refused abort at 6.7 s (held-command runs). A 27.8 s line is
**not** a transaction that stayed pending that long. In the TCP run member 2 sent that transaction's `DECIDE` 8 ms after
it began and its `TXN_RETIRE` 35 ms after (both matched by the first byte of its id), all answered OK; it began 2.6 s
after the first one, while member 3 was stopped. Member 3 sent `DECIDE`, 64 `RESOLVE`s and `TXN_RETIRE` for it again
within 0.5 s of `SIGCONT`, by reading from a state it had not finished catching up. The two RDMA runs have the same
timing; member 2's own `DECIDE` there is in no forward log. The other three of the six lines were not traced.

### Which forwarded command waits (member 3 stopped while holding it)

| Held command, member 2 to member 3 | `utimens()` TCP / RDMA | `O_APPEND` TCP / RDMA | Sent again on devel |
|---|---|---|---|
| first lane `PREPARE` batch (9 runs) | 0 after 30 s / same | `EIO` after 30 s / same | no |
| `RESOLVE` batch | 0 in 0.88 s / 0.76 s | `write()` full count in 6.90 s / 6.63 s, `fsync()` 0 | yes |
| `DECIDE` | NOTRUN (none forwarded) / 0 in 0.69 s | NOTRUN / full count in 6.65 s, `fsync()` 0 | yes (RDMA) |
| publication `PREPARE` | not forwarded | full count and 0; total 11.4 s / 13.4 s | yes |
| `REPORT_PUBLISH` | not forwarded | full count in 0.14 s / 0.03 s; **`fsync()` `EIO` after 30.1 s / 30.0 s; the record is in the file** (see below) | **no** |
| the append's later lane `PREPARE` batches; `TXN_RETIRE` | NOTRUN | NOTRUN | not measured |

One run per cell below the first row. "Sent again" is the coordinator's `forward-cut` line for that command. The causes
of the 6.6 to 6.9 s and the 11.4 to 13.4 s were **not traced**.

How the record got into the file with `REPORT_PUBLISH` held: 3 ms (RDMA) and 5 ms (TCP) after the mount gave up,
member 2 forwarded a `REPORT_PUBLISH` to the new group 2 leader, member 4, and was answered OK. That was **before** the
held copy was released (13 ms and 56 ms before), so the held copy did not publish the record. The script's `close()`
follows the failed `fsync()` and returned 0; that it sent this second request, and so before `SIGCONT`, is by reading
(the mount logs nothing). The two request bodies and the later dispatch of the held copy were examined in a
[later series](#the-held-size-report-dispatched-later-devel-042fdb605-tcp).

Commands a healthy call forwards from member 2 (one run per transport): `utimens()` one lane `PREPARE` batch and one
`RESOLVE` batch, and `DECIDE` with `TXN_RETIRE` when the transaction's coordinator shard is in group 2. The 1 MiB
append with `fsync()`, in order on TCP: lane `PREPARE`, `RESOLVE`, publication `PREPARE`, `RESOLVE`, lane `PREPARE`,
`RESOLVE`, lane `PREPARE`, `RESOLVE`, `REPORT_PUBLISH`, lane `PREPARE`, `RESOLVE`. No `APPEND_CATCHUP` and no lane
bootstrap occurred in this shape. Data members also forward `PUT_TICKET_STATUS`.

## Limits and what remains

* One host per transport, loopback addresses, one stop position per run. The facts session's halted-member series is a
  different shape and is not compared here.
* The build differs from devel by diagnostic log lines.
* `REPORT_PUBLISH` held under a plain `write()` was not tried.
* NOTRUN: `DECIDE` on TCP (no forwarded `DECIDE` reached the gate; the harness reports `BROKEN`), the append's later
  `PREPARE` batches, `TXN_RETIRE`, `APPEND_CATCHUP`, lane bootstrap.
* Measured on `e0d74a62a`; not run again on the later devel (waves 176 and 177).
* The fix and its gate test are not built.

Two waits that keep the 30 s, **by reading** devel `19229fbd3`, not measured; neither is part of the `utimens()` or the
`O_APPEND` fix:

| Forwarded command | Which call waits | Why it is not sent again |
|---|---|---|
| lane-bootstrap `PREPARE` (kind `EFS_TXN_LANE_BOOTSTRAP`) | the first write into a lane that has no row, plain `write()` too | `host_prepare_resendable` accepts only three other kinds |
| `APPEND_CATCHUP` | the completion of an append that finishes several rows | `host_cmd_resendable` does not list it |

Raw logs (not in Git), `/Users/mike/efs-artifacts/k205-20261129/utimens-append/`:
`intel1-utimens-append-tcp-logs.tar.gz`
SHA-256 `60150cb18c040f2e4ced1cd532543701d6856c0c8ac68b19db0b391f806a7a8f`,
`fcstor006-utimens-append-rdma-logs.tar.gz`
SHA-256 `205e2d84bb862eb4a81c6dc9201dbec9d8d97640620bb43507dd8f4496511c67`.

## The held size report, dispatched later (devel `042fdb605`, TCP)

Purpose: what the member that held the forwarded `REPORT_PUBLISH` does with it once it runs again. This is the
condition on sending that command a second time from the server. Item [K205](../k/K205.md).

**Verdict: the defect is still FAIL (9 of 9: `write()` returns 1,048,576, `fsync()` returns -1 `EIO` after 30.1 to
30.2 s, the file is 9,437,184 bytes with the appended record once). In none of the 9 did the late copy publish
anything.** Nothing is fixed here.

Setup as in "What was run": `intel1`, kernel 6.12.0-211.67.1.el10_2, 8 CPUs, TCP over loopback, ports 18700 to 18799,
six members, 4 GiB quota each, buffered I/O. The 1 MiB `O_APPEND` `write()` and `fsync()` ran with member 3 holding
the forwarded `REPORT_PUBLISH` (`HOLDS=stopped-append/1:41`) and stopped until the call had returned. The held request
was released after `SIGCONT` in three orders, 3 runs each: at once; after member 3 had applied what group 2 committed
(`follower`); after it also led group 2 again (`leader`).

Source: `042fdb605` plus the log lines of `trace_forward.py` and `trace_report_copy.py`. Member numbers inside those
lines count from 0.

| Runs | Build: `tests/faults/efsd`, `efs-fuse` SHA-256 |
|---|---|
| the 9 below | `ea4e49501b8968eb6f29923aebd936fca7050335f26edee3efa1af5a1a39a62e`, `c4c9eb9d26a1b23fb5c29903b9d4a5328d7c80f45e45414db0880c205eddc616` |
| 1 run that also printed the command bytes (`leader`; no ticket line yet) | `4e2abdfbfe3dc837…`, `43ccefce61a4264f…` |
| 6 earlier runs, 2 per order, fewer log lines; same answers | `534093d5dbf14445…`, `43ccefce61a4264f…` |

The version line of all three builds carries the first build's time (incremental builds).

In all 9, a second `REPORT_PUBLISH` (PUT ticket sequence 73, the file's report) had been appended by group 2's new
leader (member 2 or 4) and had applied with 0 **before** the release. That the held copy carried the same ticket is
shown by its bytes or its own ticket line in 6 of the 9; in at-once runs 2 and 3 and `follower` run 1 it was not logged.

| Order, runs | The held copy on member 3 | Applied |
|---|---|---|
| at once, run 1 | its published view still said leader; it appended the command to its log at the old term (index 131, term 2) and answered `EFS_ERR_NOT_PRIMARY` | no apply line for it on any member by the end of the run; the new leader had already applied index 190, so by the log's rule index 131 holds another entry |
| at once, runs 2 and 3 | answered `EFS_ERR_NOT_PRIMARY` with no leader named; nothing appended (run 2's view still said leader: that it had stepped down before the log call is by reading) | no |
| `follower`, 3 | view follower; answered `EFS_ERR_NOT_PRIMARY`; nothing appended | no |
| `leader`, 3 | appended in its new term | `EFS_ERR_STALE` on members 2, 3 and 4; the PUT ticket was already retired at that apply |

* A member serving a forwarded command does not forward it again: a follower answers `EFS_ERR_NOT_PRIMARY`
  (`raft_host.c:6399`, and the leader-only answer at `:17139`).
* The `STALE` apply: by reading, `apply_report_publish_cmd` (`raft_host.c:3501`) checks each record's session without
  writing, and `publish_ticketed` (`publish.c:768`) returns `STALE` for a ticket that is neither admitted nor published
  before it writes. "Published nothing" rests on that, the verdict and the read-back; no row digest was compared.
* Bytes: in 5 of the 9 and in the extra run both copies were logged, each pair 239 bytes differing only inside the
  record's `now` stamp (the second 29.99 to 30.00 s later). In the other 4, member 2 appended the second report itself and
  its bytes were not logged.

For a second copy sent by the server (identical bytes), **by reading, not forced**: if the resend applies first, the
held copy is refused, discarded, answered 0 with no change while the ticket is published (`publish.c:780`), or `STALE`
once it is retired. If the held copy applies first, the resend finds the ticket published and is answered 0, as long as
the ticket has not been retired; the owner retires it after it learns the outcome, and the other retiring paths
(session revocation) were not examined. **Open:** a lost compare leaves the ticket admitted and the owner may retry the
same object against a newer base; that no later state lets the old copy's compare succeed is not shown.

Reproduce, on a copy of a tree at `042fdb605` or later with the four scripts of this commit
(`forced_prepare.py`, `trace_forward.py`, `trace_report_copy.py`, `run_report_copy.sh` under `scripts/evidence/k205/`):

```sh
python3 scripts/evidence/k205/trace_forward.py .
python3 scripts/evidence/k205/trace_report_copy.py .
make -j8 all tests/faults/efsd
sh scripts/evidence/k205/run_report_copy.sh "$PWD" /tmp/k205-report 18700-18799 tcp 3
```

Every run prints `RUN ... rc=1` (the case fails on the `EIO`); the series ends with `REPORT-COPY-DONE`, and each run's
`LISTENERS-END` was 0. (This commit's `trace_forward.py` needs the recovery loop of `042fdb605`; for the older tree of
"Reproduce" above take the script from `b2f361658`, which applies to `e0d74a62a`.) Not run: RDMA; a held report under a plain `write()`. intel1 was left with no process, listener,
mount or run tree. Raw logs (not in Git): `/Users/mike/efs-artifacts/k205-20261129/report-copy/`
`intel1-report-copy-042fdb605-logs.tar.gz`, SHA-256
`a7f277817a98019ece57227661a589f9e1017c10f5c75e8951ae110db621752a`.

## The append's lane `PREPARE` and the lane sequence (by reading, `042fdb605`)

Nothing was run. The question is whether a late second copy of the first lane `PREPARE` of an `O_APPEND` `write()` can
be refused by the rule used for `utimens()`: the lane row's sequence number must rise.

* Today it does not rise. The append sets and clears the lane's append bar (capture `append.c:872`, its check at
  apply `:967`, `:669`, `:1184`, `:1307`, `:1445`) and leaves the sequence alone; only an epoch adoption in the same
  image raises it (`rows.c:173`).
* So a lane row can return to the captured bytes: a present row with no bar, bar set by the reservation, then cleared
  when the append ends with none of its bytes in that lane and no other change. A late copy that compares the whole row
  would match. A row that did not exist is not removed again. Not forced.
* For a lane of the group that does not hold the inode, the rule would refuse today's image even the first time
  (`lanes.c:710`).

Readers: every `unpack_lane()` call in the `.c` files of `src/` (31, none in `src/sim`; the one header line is the
declaration), plus the uses of the numbers they pass on. An
extra increment keeps every **order** comparison true: the late-image check and its stamps (`publish.c:167`,
`:199`-`:214`, `:519`, `:710`, `put_ticket.c:386`, `pack.c:192`, `src/server/packer.c:367`, `chunk.c:483`) and
`lanes.c:710`. A number already written into a span or pack-candidate row (`publish.c:501`; compared at `:466`, `:469`,
`pack.c:458`) does not move. An increment can add a refusal where the lane's number is compared for **equality** across a
window:

| Reader | Answer when it moved |
|---|---|
| `stat()`'s two collections (`attr.c:120`, `:164`) | `BUSY` when the attempts run out |
| an append's end-of-file collection (`append.c:155`, `:616`) | `BUSY` |
| content fence prepare (`lanes.c:264`) | `STALE` |
| lane bootstrap (`lanes.c:623`; already `BUSY` under a bar, `:626`) | `STALE` |
| the lane pins of `truncate()`, `unlink()` and the guarded decision (`pins.c:150`; only lanes of the inode's group) | `STALE` |
| the `stat` revision, 1 + the sum of the sequences (`attr.c:202`): the `unlink()`/`rename()` victim guard (`protocol.h:1333`) and the `truncate()` guard (`:1525`) | `STALE` |

The other decoding sites write the number or do not use it; checks that compare whole row bytes (`chunk.c:252`,
`lanes.c:687`, the writer view, a transaction's expected value) already see the bar change. Other consumers of the
`stat` revision were not traced.

Candidate, not built: the append's lane image raises the sequence **only for lanes outside the inode's group**, the same
in capture and in the apply's check, with the overflow guard; the inode's group refuses a late copy by the decision
record. The pins then see no change; the other readers above can be refused once more by another mount's append, at a
rate not measured. After set and clear the number is one higher, so a late copy is `STALE`. After an append whose
`PREPARE` never committed, a late copy in the other group is still accepted and leaves an intent that recovery removes,
as for `utimens()`. Open: the later lane `PREPARE`s of the same append (completion), and `src/sim`.
