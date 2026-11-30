# K205: `utimens()` and an `O_APPEND` `write()` with a stopped member, on devel (Nov 30)

Item [K205](../k/K205.md), the part left open after the `PREPARE` resend. A measurement on unchanged product
source; nothing is fixed here.

The `utimens()` part is fixed on a later branch: [`utimens()` with a stopped member](k205-utimens-once-20261130.md).

**Verdict: FAIL on devel `e0d74a62a`.** With the member that holds a forwarded change stopped:

* A 1 MiB `write()` on an `O_APPEND` descriptor returns -1 `EIO` after 30 s and appends nothing. POSIX expects the
  count. 18 of 18 runs, TCP and RDMA.
* `utimens()` returns 0, but only after 30.1 s. 18 of 18 runs.
* An `O_APPEND` `write()` that has returned its full count can get `EIO` from `fsync()` after 30 s, although the bytes
  are in the file when read afterwards (the held command is `REPORT_PUBLISH`; 1 run on each transport).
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
(the mount logs nothing). The two request bodies were not compared, and what the held copy did when it was dispatched
afterwards was not examined.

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
