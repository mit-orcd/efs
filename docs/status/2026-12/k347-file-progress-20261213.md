# K347 fix: an append-lock wait follows its file (2026-12-13)

Item: K347. Stage: **VERIFY**; K347 stays open. Verdict: the unit cell **PASS**; the mounted rerun (K367 + K369) is
**NOTRUN**. It covers the s11 kind of failure only (the append-lock wait), **not** the three `stage=put` failures.
Branch `claude/k347-file-progress`, gated head 7aa78123605c, against devel 6d2a54d5801a. Design: fable's option 1 on
the [progress reading](k347-progress-20261213.md).

## The change

`fsync()`, `write()` or `write_buf()` waiting for a file's append lock counted 30 s from the holder's last event and
returned `EIO` (`EAGAIN` for a write) while the file's data was still being stored. It now counts the same 30 s from
the later of that event and the time the file's data was last stored: a fragment PUT acknowledged
(`put_recv_reply`) or a `REPORT` record applied (`report_applied`). No bound is longer and no sleep is added.

Client only: `progress.c`/`.h`, those two functions of `write.c`, one line of `efs_fuse/append.c` (the lock is a
file's) and `efs_fuse/write.c` (installing the kill watch marks the call killable).

## Which waits read the file's stamp

| wait | reads it | why |
|---|---|---|
| append lock, call with a SIGKILL watch | yes | s11: the waiter followed a holder that recorded nothing |
| append lock, call without one (`close()`, truncate, `fallocate`, `utimens`, a recall's flush outside `write()`/`fsync()`) | no | it could not be killed; keeps devel's bound |
| writeback inode lock (same code, striped) | no | one stripe holds many files |
| one PUT's own wait | no | a stuck chunk beside acknowledged ones would never end |
| RPC retry loops (`efs_wait_over`) | no direct read | they wait on a member, not on the file |
| `put_win_*`, `span_wait`, `wb_sync_ino`, unit gate | no direct read | they already follow the doer's record |

**The waiting call itself.** Its record takes the file's time, so its later waits inherit it. All the lock waits inside
`write()` (append reservation and the `unit`, `shared-entry`, `shared-write`, `reserve` and `burst` flushes) are
extended like `fsync()`'s.

**Calls behind a queued `write()` do not wait longer.** (This replaces the earlier statement that a `read()` or a
metadata call there could be kept past 30 s. Source reading, not run.) While queued it holds its span (`rw_span`), its
delegation admission and, in shared mode, `shared_write`. Of these only the span lets a waiter follow the write's
record; the delegation waits pass no source (`efs_wait_cond(..., NULL, ...)`).

| call behind it | follows the write | kill watch | ends by |
|---|---|---|---|
| `read()` over two or more chunks of the span (`O_APPEND` spans the file) | yes, `span_wait` | none | its 16 s call deadline (`LL_DATA_DEADLINE_MS`), as on devel |
| another shared-mode `write()` of the file (`efs_delegation_write_begin`) | no | yes (`fuse_call_interrupted`) | its own bound, unchanged |
| a metadata call or a delegation recall waiting for the admission (`quiesce`, `efs_metadata_begin`) | no | none added | its own bound and call deadline, unchanged |

**What changes for the call behind it.** A `read()` that arrives in the first 14 s of the write's 30 s wait has the same
outcome as on devel: its 16 s end first (`EIO`), and only the write it waited behind can now succeed later instead of
failing. One that arrives later could succeed on devel, because the write failed and released the span inside the read's
16 s; if the write now goes on, that `read()` fails. The same holds for any call whose own bound outlasts what was left
of the write's: it could get through on devel and can now fail while the write goes on. The last arm of the cell below
shows the `read()` case on the real span table and `progress.c`; not reproduced on a mount.

**Known limit (text for the K347 row):** `read()` on a file can return its usual error at about 16 s while a `write()` to
the same file that it waited behind succeeds later; that read wait has no kill watch, before or after the fix (a
pre-existing gap: unkillable client waits, beside K370).

A call queued behind it on the append lock follows the lock's holder, not the queued waiter.

**Kill.** `fuse_call_interrupted` (`efs_fuse/write.c`) asks for a pending SIGKILL, and it wakes the append-lock
sleeper. A SIGKILL that follows a handled signal is seen at the next look, up to 30 s later, as before.

## Limits

* `close()`, truncate, `fallocate` and `utimens` keep devel's bound at the append lock.
* Known limit, shown in the cell, not reproduced on a mount: `read()` behind a queued `write()` can fail at about 16 s while that write succeeds later,
  and the read wait has no kill watch, before or after the fix (above).
* No claim on the three `stage=put` failures (s12, s17#9, s17b#11).
* It changes s11 only if that file's PUTs were acknowledged inside the window. That is inferred, never logged. The new
  `file_ms_ago` on the give-up line settles it on a rerun.
* A `REPORT` stamps only when the run is for one inode.
* Each fragment acknowledgement takes one client-wide mutex.
* 1024 direct-mapped stamp slots: two files in one slot evict each other, and the waiter then behaves as on devel.

## Log lines

`append-held ino= holder_op= held_ms=` when a lock held 1 s or more is released. `append-wait-timeout` gains
`file_ms_ago=` (-1: nothing of the file was seen stored).

## Cell and results

`python3 tests/test_k347_file_progress.py`: the real `progress.c` on a stepped clock with the real append table, kill
watch, `put_recv_reply` and `report_applied`. The holder records nothing unless the arm says so.

| arm | devel | head |
|---|---|---|
| another flusher's PUTs of the file acknowledged every 5 s | `EBUSY` at 30 s | lock at 100 s |
| its `REPORT` records applied every 5 s | `EBUSY` at 30 s | lock at 100 s |
| acknowledgements stop at 20 s | `EBUSY` at 30 s | `EBUSY` at 50 s |
| acknowledged as in the first arm, SIGKILL at 40 s | `EBUSY` at 30 s | `EBUSY` at 40 s |
| the **holder's** own PUTs acknowledged | lock at 100 s | lock at 100 s |
| nothing; another file; a file in the same slot; BUSY replies | `EBUSY` at 30 s | `EBUSY` at 30 s |
| no kill watch; a plain lock of no one file | `EBUSY` at 30 s | `EBUSY` at 30 s |
| a `read()` arrives behind the moving write at 20 s (16 s deadline); release at 40 s | write fails at 30 s, `read()` succeeds at 30 s | `read()` fails at 36 s, write succeeds at 40 s |

The first four arms are the red-before ones. "The holder's PUTs acknowledged", the design's original wording of the
first arm, is **already green on devel**: the waiter follows the holder's record, so it is a control, not a red arm. Devel was run by copying the test into a
`git archive 6d2a54d5801a` tree (its log-line checks fail there too, as the lines are new). Removing the slot's inode
check, or the per-file test, fails the matching arm. The `read()` arm was added later: it shows behaviour and is not a
red-before arm; it was run on the Mac against devel
`ece321032`, and the whole cell at `f05c1e999` three times under TSan on amd (rc 0, no warning).

Gate on amd (x86_64, gcc 15.2.0, private libfuse 3.18.3, stores under `/data1/efs/runs/k347-<commit>`), each tree from
`git archive`:

```
EFS_STORE_ROOT=/data1/efs/runs/k347-<commit>/store TMPDIR=/data1/efs/runs/k347-<commit>/tmp make -j8
EFS_STORE_ROOT=... TMPDIR=... make -i test
EFS_TEST_TSAN=1 python3 tests/test_k347_file_progress.py      # head, three times
```

* Both builds succeed.
* `make -i test`, failing lines sorted with numbers and paths normalised: head adds none. Devel has 3 ignored make
  errors and head 2 (devel's extra one is `test-stop-control`, with an `AssertionError` and a `Traceback`); the other
  35 failing lines are the same.
* The new cell ran in head's `make test`, all arms as above. TSan: three runs, no warning.
* Eight copies of the cell at once, three rounds: slowest 0.176 s.
* `make docs-check` passes.

Not run then: `make test-long`, a mounted case, the K367 + K369 rerun. The later gate is below; the mounted case and
the rerun are still not run.

## Gate with devel bf88ad695 (Dec 13) — PASS, no new failure

Head b39603828 (= the branch merged with devel bf88ad695). intel1: 8 CPUs, 15 GB, Rocky 10, gcc 14.4.1, TCP loopback,
stores under `/data1/efs/runs/k347-*`. Devel arm: d94c7f1f4.

```bash
export EFS_STORE_ROOT=/data1/efs/runs/k347-<commit>/store TMPDIR=/data1/efs/runs/k347-<commit>/tmp
make -j8 && make asan-check && make -i test > test.log 2>&1      # and make -i test-long > long.log 2>&1
python3 scripts/test_compare.py devel.log head.log --host intel1
make -j8 test-bins efs-kv-bench && <one differing command>       # reruns: devel, then head, alternating
```

* `make asan-check` on b39603828: PASS, 142 run, 0 failed. The devel baseline is 142/142 on 8247f1795 (K373 gate);
  later devel commits change no `src/` behaviour.
* `make -i test` on b39603828: the rows only in head are nine RDMA NOTRUN (the devel `test` run was on efs3, which has
  a soft RDMA device) and `test_test_compare.py`, which passed: its PASS line contains "expected FAIL lines" (fixed on devel by 848047139).
* `make -i test-long` ran on **1d2b79a90** (the branch with devel d94c7f1f4, before this merge), not on b39603828:
  intel1 5693 s; devel on efs3 9699 s, where 13 cases were refused for disk space. Head-only:
  `test_k122_same_chunk.py multi8`. Later devel changes in `src/`: K373 only (`attr.c`).
* The 33 differing commands, devel and b39603828 alternately on intel1: 24 pass on both (devel
  `test_kv_bench_smoke.py` needed `efs-kv-bench` built first), 9 NOTRUN on both (the eight `test_rdma_*` commands and
  `test_get_integrity.py`: no RDMA device on intel1). **Outstanding:** no valid head run had an RDMA device.
* `test_k122_same_chunk.py`, five alternating runs per arm, failures devel/head: default 5/3, multi8 2/2,
  multi2 0/0. It fails on both trees.
* `test_writer_fence_merge.py` on the Mac: 0 of 20 fail on d94c7f1f4 and on 1d2b79a90. One earlier pass failed on
  both (devel rc=1, head rc=2), output not kept, cause unknown.
* The late-reader arm on 1d2b79a90, Linux: PASS.

Raw logs: intel1 `/data1/efs/evidence/k347-gate-20261213` until the branch is merged.

## PUT ticket wait (Dec 13, branch `claude/k347-ticket-wait`, on K384's change)

A `write()`, `fsync()` or `close()` whose upload finds its lane-shard stream full waits for tickets to be retired,
which happens after a REPORT publishes them. It was renewed only by older tickets of its own stream, so a REPORT
publishing other shards for more than 30 s let it fail (`EBUSY`) although the mount was publishing. It is now renewed
by any older ticket's retirement, on any shard (`settle_forget`, `put_ticket_owner.c`). The older tickets are a fixed
set, so a waiter behind publications that retire none of them still ends after 30 s, as before. No timeout changes.
Not changed: the 1 s bound of an admission outside a wait scope, the ledger-full line, and a single REPORT RPC, which
retires nothing before its reply.

`tests/test_k171_ticket_wait.py`, `older_tickets_of_other_streams_renew`: red on `506ddd644`, plain and TSan (the
cell-only scratch diff, SHA-256 `c9bc5dad2b91234029e979456f961a582cc5aabd089442572d3b98787dbfb916`: `K347: the ticket
wait failed while a REPORT published other shards' tickets`), PASS on the branch, plain and TSan.
`only_older_tickets_renew` keeps the negative: newer tickets renew nothing. From source and unit cells; not seen on a
cluster. Gate below.

## A background replay's re-uploads (Dec 13, same branch)

fable's ruling: an acknowledged re-upload is progress, since the same wait must behave the same whoever holds the slot.
A foreground holder's PUTs already stamped its record; a background REPORT's did not, so a waiter behind a STALE replay
failed (`EBUSY`) after 30 s although fragments were being stored. The replay's fan-out threads now carry the record the
REPORT lent its slot, and each acknowledged PUT stamps it (`replay_fan_thread`, `put_recv_reply`). A replay with no
acknowledgement for 30 s still fails its waiter.

`tests/test_k171_report_wait.py`, `a_background_replays_acknowledgements_renew_the_waiter`: the real fan-out and PUT
reply, only the fan's own thread acknowledged; acknowledged and refused (`BUSY`) arms. Red plain and TSan with either
half of the change removed (no stamp in `put_recv_reply`; record not passed to the fan's thread). PASS plain and TSan,
20 runs each on the Mac, no TSan warning. The replay's PUT runs on its fan thread:
`dcache_replay_stale_ex` → `dcache_put_now` → `efs_client_put_fragments_parallel` → `put_fragments_parallel_once`, which
reads every reply with `put_recv_reply`; none of these hands the PUT to another thread (no `pthread_create` or PUT pool
on the path). Source change SHA-256 `6332e0a4da5f997759a68c7582c90d182bbe040ae511b3ef7978a1745fbe1ca1` (changed lines only); the two
removals, hunks only, SHA-256 `37f42902edbf321d12eb1a9c6777fc32562d1a281ff406c57056b1a295fee7d8`. Gate below.

## Gate for both commits, Dec 13: PASS (stage VERIFY)

Head `efa83afcb` against base `devel` `3f1ce59c2`, private libfuse 3.18.3, each arm a `git archive` plus `deps/blake3`.

| run | hosts | base | head |
|---|---|---|---|
| `make -i test`, 822 commands, `scripts/test_compare.py` | xefs3 (base), xefs2 (head): x86_64 VMs, Fedora 42, 2 CPUs, `-j2` | 17 did not pass | 17, the same; exit 0 |
| `make asan-check`, 143 entries | fcstor003, mounts under `/tmp/efs/mounts/k384-asan`, stores in `/data1/09` | 0 failed | 0 failed |

The 17 are RDMA NOTRUN cases and missing sanitizer runtimes and tools on the VMs. `make tsan-check` was not run: the new
cells ran under TSan on the Mac only.

