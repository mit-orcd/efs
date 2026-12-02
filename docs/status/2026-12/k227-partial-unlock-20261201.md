# K227: `fcntl()` record locks over part of an own lock (partial unlock, upgrade, downgrade)

Date: Dec 1 2026. Row: [K227](../k/K227.md), blocks alpha. Branch `claude/k227-partial-unlock` from devel `05aab9b0c`.
Release gate: the mounted case below, PASS on the change, FAIL on devel. Witness before the change:
[k227-k228-witness-20261201.md](k227-k228-witness-20261201.md) (120 of 120 partial unlocks freed nothing).

**Verdict: PASS. `F_UNLCK` of the head, the middle and the tail of a write lock frees exactly those bytes, seen from a
second process on the same mount and on a second mount, by `F_GETLK` and by `F_SETLK`. A request of the other type over
part of an own lock replaces exactly that part. 25 of 25 mounted runs, 50 checks per run. `F_OFD_SETLK` locks are not
removed when their open file description is closed (by a run, below): a row of its own is proposed, not fixed here.**

## What POSIX asks, and what devel did

POSIX (`fcntl()`): a lock request by a process over part of a range that process already holds replaces that part: an
`F_UNLCK` frees it, `F_RDLCK` or `F_WRLCK` of the other type changes its type; the bytes of the old lock outside the
request keep their type. Another process then gets the freed bytes, and not the kept ones.

| Call (process A holds `F_WRLCK` on bytes 0-99) | Devel `05aab9b0c` (the two lock-request rows by reading, not run) | The change |
|---|---|---|
| `F_UNLCK` bytes 0-49 | returns 0; a second process is refused all of 0-99 | returns 0; refused 50-99 only |
| `F_UNLCK` bytes 30-69 | returns 0; refused all of 0-99 | refused 0-29 and 70-99 only |
| `F_UNLCK` bytes 50-99 | returns 0; refused all of 0-99 | refused 0-49 only |
| `F_RDLCK` bytes 30-59 over the write lock (downgrade) | the member keeps one record 30-59 and drops the rest of 0-99 | other readers get 30-59; writers are refused all; the ends stay write locked |
| `F_WRLCK` bytes 30-59 over a read lock 0-99 (upgrade) | same: the ends are lost | readers are refused 30-59 only; writers all |

Cause (read, then run): the member stored one record per `(range, owner)`. `efs_lock_release` removed a record only when
its range equalled the request or the request was the whole file, and `lock_grant` deleted every own record the new
range overlapped and stored only the new range, so a grant over a part also dropped the ends. The mount kept the same
rows and dropped any row a request touched. Nothing on disk is involved.

## The change

| Where | What |
|---|---|
| `src/meta/lock.c` `efs_lock_release` | Every own record the request overlaps is deleted; the parts outside the request are written back as records of the old type. One Raft entry, one KV batch, as before. |
| `src/meta/lock.c` `lock_grant` | Same cut; own records of the request's type that it overlaps are united with it (one record), so the records of one owner never overlap. |
| `src/meta/lock.c` limits | A cut that leaves more than `EFS_LOCK_CAP` (32) records on the file in that domain (the cap counts all owners, not one), or does not fit the batch, is refused with `ENOLCK` (POSIX allows it for `F_UNLCK` and the lock requests). The batch and the receipt array hold two more entries than before. |
| `plock_init.c` `plock_rows_drop` | The mount's rows are cut the same way (they feed the local conflict test, the pin of a locked inode, and the release by range at a `close()` beside a waiting thread); a grant replaces the owner's rows over its range. |

An unlock of the whole file, the release at `close()` (K226) and a lock that names the same range and type as a record
are unchanged. No format changed: a record is the same key and value.

## Results

Host `fcstor006` (Red Hat Enterprise Linux, 24 CPUs, libfuse from `$HOME/efs-deps`, TCP, three members and two mounts on
loopback, buffered I/O). Source: devel `05aab9b0c` plus this change (head in the hand-over note).

| Check | Devel | Change |
|---|---|---|
| `tests/test_lock.c`, new `test_partial_unlock_and_replace` (head, middle, tail, downgrade, upgrade, union, refusal over another owner's lock) | 8 failures | `test_lock: OK` |
| `tests/test_k227_partial_unlock_mounted.py`, one run, both mounts | FAIL at the first partial unlock: "refused slots [0..9], POSIX [5..9]" (1 of 1) | PASS, 50 checks |
| same, eight copies at once, three rounds | not run | 24 of 24 PASS, 2.7 to 5.2 s each (alone 4.1 s) |
| `test_lock` under ThreadSanitizer and under AddressSanitizer+UBSan | not run | PASS, no report |
| `make test` (`fcstor006`, `make -j8 test`, source = this change) | not run | rc 0; the first run stopped at `test_k226_record_lock_release.py` (its server stub removed exact ranges only: the stub now cuts like the member), the second passed whole |
| `test_k226_record_lock_release.py`: plain, `--mutants`, TSan, ASan | PASS | PASS, 20 of 20 mutants killed, no report |

The mounted case: process A holds a lock on bytes 0-99 of a file in ten slots of ten bytes; a forked process, on A's
mount and on the second mount in turn, asks `F_GETLK` and a non-blocking `F_SETLK` (write and read) for every slot after
each step, and the refused slots must equal POSIX's set. Steps: unlock head, middle, tail, then the rest, then `close()`
of a descriptor with a part still locked; upgrade 30-59 of a read lock; downgrade 30-59 of a write lock, a write again
inside the read part, a read request over five own ranges. `tests/budgets.tsv`: 10 s, 1 slot (`test-long`).

## `F_OFD_SETLK` at the last close (by running, not fixed here)

Open file description locks carry the description as owner. One run on each of two mounts (`fcstor006`): process A
takes `F_OFD_SETLK` `F_WRLCK` on bytes 0-99; another process is refused (`EAGAIN`); A closes that descriptor while a
second description of the file stays open on the mount; 0.3 s later the other process is still refused (2 of 2 mounts).
So the lock outlives the close of its description, and by the code nothing sends it again: the `FLUSH` that K226 uses is
keyed by the process's lock owner. Not run: a longer wait, close of the last descriptor of the file anywhere (the
file's last close drops every record, K226), `F_OFD_GETLK`. Proposed row text for the coordinator:

> K2xx: a lock taken with `F_OFD_SETLK` is not removed when its open file description is closed. A process takes
> `F_OFD_SETLK` write on bytes 0-99, closes that descriptor while another description of the file is open on the mount,
> and another process still gets `EAGAIN` 0.3 s later (2 of 2 mounts, `fcstor006`, Dec 1). POSIX (`fcntl()`, open file
> description locks): the lock is released when the description is closed. Blocks alpha: yes if OFD locks are claimed in
> the limits page, which names `fcntl` ranges only (grep: "lock" in `alpha-1.0-posix.md`). Owed: release by
> description at `close()`; gate case.

## Proposed text (the coordinator owns rows)

- K227 Disposition: "Fixed on `claude/k227-partial-unlock`: the member cuts a record at a partial `F_UNLCK` or a lock of
  the other type (head, middle and tail; upgrade; downgrade), and the mount's rows the same; mounted case 25 of 25 PASS,
  devel FAIL 1 of 1, `test_lock` red before (8) and green after, TSan and ASan clean."
- README line, linking this page: "K227: partial `F_UNLCK`, upgrade and downgrade of part of a record lock: PASS on the
  branch, not yet on devel."

## Review fixes (Dec 1, tech lead's list)

- A type change of an exact own record at the cap returned `ENOLCK` (the new record takes the old one's key, but the count added one); fixed in `lock_grant` (`over`), unit case `test_partial_cap_and_eof` (red before).
- Unit cases added: `ENOLCK` at the cap with the original lock unchanged (new range and split), `EAGAIN` that leaves older own pieces, unlock of a lock to end of file, exact type change at the cap.
- `test_lock` runs under ASan and UBSan in the gate (`tests/sanitizer_check.sh`, `EXPECTED['asan']` 117).
- The mounted case now also checks `l_start` and `l_len` of `F_GETLK` at edges that are not slot edges (33-46 freed, 50-56 downgraded).

## Known difference: `l_pid`

`F_GETLK` returns the conflicting lock's `l_type`, `l_start` and `l_len` as POSIX does, but `l_pid` is 0 where a local file
system returns the holder's pid (independent witness of this branch: 0 of 17,680 probes differ from tmpfs except `l_pid`).
To return it: the lock record's value (now one byte, the type) would carry the holder's pid, taken from the FUSE request
context at the `F_SETLK`; `lock_put`, the cut and the union of `lock_cut`/`lock_grant` would copy it into the pieces; the
`GETLK` reply (today it reuses `nlink`, `size`, `ctime` for type and range) would need a field for it; a record format
change, which this project takes on a freshly formatted cluster. The pid names a process of another mount's host and
namespace, so it is only useful as a number to print. Not done here.

## Not changed, not run

Adjacent same-type ranges are not merged into one record (they are stored as two; `F_GETLK` reports the first conflicting
record, which can be a part of a POSIX-merged lock: after `F_WRLCK` 0-9 and `F_WRLCK` 10-19, `F_GETLK` over 0-19 names 0-9 where POSIX reports one lock of 20 bytes). Joining them would cost one more scan and cut per grant (the neighbours' records are read already) and would let a split of a joined lock need up to two more slots at the cap; not done here, row text proposed with the K227 text. The 32-record cap now also bounds what a split can leave. NOTRUN:
two hosts, RDMA, `F_SETLKW` waiters woken by a partial unlock (the existing wake-up is unchanged and runs after every
unlock), a leader change during the cut, a mount run by root. `make test-all` and the gate hosts are the coordinator's.

## Reproduce

Linux with `/dev/fuse`, `fusermount3` and libfuse 3, from the tree:

```bash
make -j16 efsd efs-mgmt efs-fuse tests/faults/efsd tests/test_lock
./tests/test_lock
python3 tests/test_k227_partial_unlock_mounted.py
```

The test uses a private directory under `TMPDIR` and removes it. Raw logs of this run: `~/efs-artifacts/k227-20261201/`
on `fcstor006` (`SHA256SUMS`).
