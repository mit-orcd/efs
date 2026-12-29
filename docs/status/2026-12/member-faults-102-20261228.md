# 1.0.2: a member that dies, freezes or refuses while writes are out (Dec 28)

Purpose: the early 1.0.2 check where K594 and K595
could hurt, over TCP and RDMA, before the release gates.

Verdict: FAIL (one cell, `test_k106_flock_guards` arm 3, the same on 1.0.1).
Everything else that ran with its fault engaged passed. The RDMA cells marked
NOTRUN below are outstanding.

## What was tested

- Head `778327aa985f`; 1.0.1 is `156e831bb7bd`. The trees sent to the hosts differ
  from the head only in `scripts/evidence/member-fault-102/`.
- Binaries: `make libfuse && make -j8` (libfuse 3.18.3), members
  `tests/faults/efsd`, built on each host from the sent tree.
- fcstor003 (matrix gates, `mlx5_2`, 172.16.223.57) and fcstor004 (named cells,
  `mlx5_2`, 172.16.223.58), both shared with other sessions. 3 loopback members,
  2+1, stores under `/data1/14`, quota 1G to 16G per cell.
- "RDMA" below means daemons and mounts printed `transport rdma: rdma on mlx5_2`.
  Most named tests keep the loopback address with the device forced by
  `EFS_RDMA_DEV`; the held PUT cell and the gates use the 172.16.223.x address.

## Matrix gates (`scripts/qualify.py`, loopback-3)

| Gate | What happens in it | TCP | RDMA |
| --- | --- | --- | --- |
| b6-member-down | a member is stopped, then started and rebuilt | PASS | PASS |
| append-failover | metadata leaders step down under appends (no member dies) | PASS | PASS |
| e1-manifest | client and cluster stop and start, data verified (no member fault) | PASS | PASS |
| k14-torn-read | readers beside writers (no member fault) | PASS | PASS |
| fragment-integrity | placement and decode | PASS | NOTRUN: TCP only (the matrix's note, D60) |
| k13-tickets | replay under a foreign session is refused | PASS | NOTRUN: the live harness forces TCP |
| d5-expiry | POSIX suite with the expiry policy | PASS | NOTRUN: the live harness forces TCP |

A fact from the `fragment-integrity` logs: one tool ran on `transport auto` and
picked `mlx5_0`, not `mlx5_2`, in both runs.

## Named tests

| Test | Fault | TCP | RDMA |
| --- | --- | --- | --- |
| `test_k106_halt_fsync_live` (fsync, META, TRUNC) | SIGSTOP at +5 s | PASS, 0 errors | PASS, 0 errors |
| the same with SIGKILL (META 0 and 1) | member killed | PASS, 0 errors | PASS, 0 errors |
| `test_k106_accept_starved` (handover, prlimit) | member refuses | PASS | PASS |
| `test_k106_flock_guards` 1, 2 | SIGSTOP | PASS | PASS |
| `test_k106_flock_guards` 3 | SIGSTOP, SIGINT | **FAIL** (1.0.1 too) | **FAIL** (1.0.1 too) |
| `test_k106_inflight_live` | per request kind | PASS for 18 kinds | NOTRUN: forces TCP |
| `test_k109_stalled_member_unmount` | stalled member | PASS | NOTRUN: forces TCP |
| `test_k135_refused_full_put` | full member | PASS | PASS |
| `test_k90_unmount_enospc` | full member | PASS | PASS |
| `test_k545_wal_failed_image` | failed WAL | PASS | PASS |
| held PUT, SIGSTOP | see below | PASS 4 of 4 | PASS 4 of 4 |
| held PUT, SIGKILL | see below | PASS 3 of 3 | PASS 3 of 3 |

Units with no transport, all PASS: `test_k106_commit_cut`, `test_k106_poke_wait`,
`test_k545_reads_refused`, `test_k545_halted_member`, `test_k545_attach_fail_reader`,
`test_k545_image_refused`, `test_k594_send_copy` (with ASan and TSan).

NOTRUN:
- `test_k587_create_attach`: not on this head.
- `test_k106_inflight_live` kinds `create`, `putsegment`, `readsegment`,
  `readpack`: the test reported `not-triggered`, so they count as not run.

### Failing line

`test_k106_flock_guards` arm 3: a blocking `flock(LOCK_EX)` that gets `SIGINT`
raises `BlockingIOError: [Errno 11]`, not `EINTR`; the test then ends with
`UNMOUNT FAILED` on its own holder mount, which it leaves open in this arm. Same
on `156e831bb7bd` on fcstor004, both transports.

`scripts/evidence/member-fault-102/flock_intr.py` calls libc directly on two mounts and shows the errno. POSIX
expects `EINTR` from a signal. One run per entry:

| Call | Head, live | 1.0.1, live | Head, frozen | 1.0.1, frozen |
| --- | --- | --- | --- | --- |
| `flock(LOCK_EX)` | `EAGAIN` after 250 s | `EAGAIN` after 245 s | `EAGAIN` after 269 s | `EAGAIN` after 266 s |
| `fcntl(F_SETLKW)` | `EINTR` at once | `EINTR` at once | `EINTR` after 18 s | `EINTR` after 18 s |

The `flock()` behaviour is already recorded: [K106](../k/K106.md) and the
[K520 page](k520-flock-waiters-20261223.md). No interrupt is registered for
`flock` (`src/client/efs_fuse/plock_init.c`), and the request gives up after its
own retries. With a 2+1 layout, node 3 frozen, `F_SETLKW` took 18 s to answer a
signal on both builds.

## Held fragment PUT over both transports

`scripts/evidence/member-fault-102/held_put.py stop|kill`: member 2 holds the first fragment PUT it receives
(`EFS_FAULT_HOLD_REQUEST_FILE`), so the client's fragment is posted and
unanswered; then the member gets `SIGSTOP` (resumed after the calls return) or
`SIGKILL`. Every run that counts held an `EFS_MSG_PUT_CHUNK` that was pending at
the fault.

| Measured | SIGSTOP | SIGKILL |
| --- | --- | --- |
| `write()` of 4 MiB | full count | full count |
| `fsync()`, `close()` | ok | ok |
| Time to return | 5.0 to 7.0 s | 0.02 to 0.04 s |
| Read back on new mounts, during and after | equal | equal |
| `efs-fuse` alive, second write | yes, ok | yes, ok |
| Completion error lines | 0 | 0 |

That the sends were K594's kind (no copy) was checked with the `EFS_FAULTS=1`
build, RDMA, 3 runs per fault, all passing: `efs-fuse` printed at unmount 219 to
260 fragment sends without a copy and 3 to 12 copied. The counter is per mount,
so it does not name the one held PUT; the cell writes a 4 MiB file before the
hold, which is what registers the buffers.

The first kill runs exited 2 and are not counted: the cell had not told the
harness that the kill was intended, so the harness watchdog interrupted the start
of the reader mount. Fixed in the cell, then rerun 3 times per transport.

## Reproduce

On a mount host, `REF` a commit in a bare repository holding this tree:

```bash
bash scripts/evidence/member-fault-102/gates.sh REF SHA12 RUN "tcp rdma" "fragment-integrity k13-tickets k14-torn-read e1-manifest b6-member-down append-failover d5-expiry"
```

```bash
bash scripts/evidence/member-fault-102/cells.sh REF RUN ADDR
```

In a built tree, with `EFS_STORE_ROOT`, `TMPDIR` and `EFS_MOUNT_ROOT` set:

```bash
bash scripts/evidence/member-fault-102/killed.sh LOGDIR STOREDIR
```

```bash
python3 scripts/evidence/member-fault-102/flock_intr.py live
```

`gates.sh` and `cells.sh` write everything under `/data1/05/RUN` (changed after
the run, which used the scratch and `/data1/14`: the scratch quota filled). Both
still read `REF` from the repository on the scratch. `gates.sh` has fcstor003's
RDMA address. In the run, `cells.sh` also started
`test_k109_stalled_member_unmount` with the RDMA settings: its cluster stayed on
TCP while its `efs-bench` load asked for RDMA, nothing was created, and the
900 s limit ended it. That is the script's setup, not a result; `efs-bench` over
RDMA against RDMA members works on both builds. Its first gate attempt lacked
`EFS_STORE_ROOT` and used a too long socket path; neither counts.

Raw logs, not kept in Git: fcstor003 `~/orcd/scratch/efs/g3`; fcstor004
`~/orcd/scratch/efs/{cells102-1838,fl-1902,fl2,k3,a3,killed,hf}`.
The held-send runs used tree `ce73391a83fc` (tests only differ from the head).

## The four in-flight kinds that did not engage

None engaged on `778327aa985f` or on 1.0.1 (fcstor004, unchanged test). By source:

| Kind | Why it did not engage | Now |
| --- | --- | --- |
| `create` | `open(O_CREAT)` sends `CREATE_RETAINED` (the `createfile` kind); `INODE_CREATE` is what `mkdir()` sends | load is `mkdir()` |
| `readsegment` | `GET_SEGMENT` reads a file the packer has moved into a segment; the files were never packed | the test packs 12 small files in batches (fault build's packer waits) |
| `putsegment` | `PUT_SEGMENT` is sent only between members (`packer.c`, `segment_rebuild.c`) | unchanged: no mount call waits on it |
| `readpack` | `PACK_OBJECT_READ` is sent only between members (`raft_host.c`) | unchanged, the same |

With the changed `tests/test_k106_inflight_live.py`, over TCP:

| Kind | Head (2 runs) | 1.0.1 (1 run) |
| --- | --- | --- |
| `create` | ok in 6.16, 6.16 s | ok in 6.06 s |
| `readsegment` | ok in 6.98, 4.04 s | ok in 7.03 s |

```bash
python3 tests/test_k106_inflight_live.py create readsegment
```

The changed test ran from a copy of its tree's `tests/` under `/data1/14/inf`,
with the binaries fcstor004 had built for each version.

## Release run on 940b8f4070da (Dec 29, one run each)

`cells.sh` on fcstor005 and `gates.sh` on fcstor003, run from commit
`7f50b3a48a`, tree `940b8f4070da`, both hosts shared, everything under
`/data1/05`. Builds rc=0.

- Gates: PASS, TCP and RDMA. `fragment-integrity`, `k13-tickets` and `d5-expiry`
  are NOTRUN over RDMA as above, although their second pass logs PASS.
- Named tests and units: PASS as in the tables above, with
  `test_k106_inflight_live` ok for 20 kinds and `putsegment`, `readpack` not
  triggered (TCP).
- **FAIL**: `test_k106_flock_guards` 3, TCP and RDMA, the recorded one:
  `BlockingIOError: [Errno 11]` (log line 11; line 1 is the unmount of its
  still busy mounts). Not rerun on 1.0.1.
- NOTRUN: `test_k109_stalled_member_unmount` with RDMA settings (rc=124, empty
  log, as above).
- Held PUT: stop and kill PASS, one run each per transport. The fault build's
  copy counter was not run on this tree.
- `killed.sh` not run (not on the release run's plan); its result above is for
  `778327aa985f`.

Kept, not in Git: fcstor005 `/data1/05/mf940` (`log/`), `mf940.log`, `mf940.sh`;
fcstor003 `/data1/05/g940` (`out/`), `g940.log`, `g940.sh`.
