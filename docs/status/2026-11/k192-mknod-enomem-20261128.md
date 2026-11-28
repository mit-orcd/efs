# K192: `mknod()` answers `ENOMEM` in a burst of new files (Nov 28 2026)

Verdict: **PASS on intel2 for the burst: with the fix every `mknod()` of the test succeeds; on devel `56c751ff9` about
130 do and then `ENOMEM`. NOTRUN: full gate, TSan, ASan, RDMA, an NFS re-export. Review follow-up `e330a9641` (below): the same test and the
client tests pass on intel2.** Row K192 (opened on devel
`026632195`), [K189](../k/K189.md) (found while measuring it). Branch
`claude/k192-mknod-enomem`.

## What an application sees on devel

A thread calls `mknod()` for new regular files in a healthy cluster, one after another. About 130 succeed in 0.4 s;
the next returns `ENOMEM` and creates nothing. POSIX gives `mknod()` no such answer for this. `open(O_CREAT)` on the
same mount returns `ENOMEM` at that moment too. After that, one `mknod()` succeeds about every 100 ms and the others
keep failing (98 and 99 successes against 39,163 and 52,307 `ENOMEM` in 10 s of calling without pause). After 30 s
without a call, 132 succeed in a row again. NFS servers create files through `mknod()` (comment on `ll_mknod_run`).

`mkdir()`, `symlink()` and `link()` do not use the table and did not fail (8 threads; 600 each, then 200 each).

## Cause

The client holds one of 128 pending-create slots (`EFS_PENDING_CREATES_MAX`, `open.c`) per create until the server has
cleared that create's pending token. `open(O_CREAT)` adopts the token before it returns. `mknod()` opens nothing and
queued its slot for the retry thread: one `efs_open_retry_pass`, which finishes one queued create, then a 100 ms sleep.
So at most about 10 slots a second came back; draining a full table takes at least 12.8 s (arithmetic, not measured;
measured: full again within 30 s). `efs_fuse_create_at` is also `open(O_CREAT)`'s path, hence its `ENOMEM`.

## Fix

`efs_pending_create_settle` (`open.c`) clears `mknod()`'s token before the reply, on the call's own 30 s budget; the
retry pass gets only what is still owed. A call that settles holds its slot only while it runs (32 FUSE threads by
default).
The drain and the new function share one step (`efs_pending_create_step`). No new sleep, no raised bound, same table
size, no wire or server change.

After the review (`e330a9641`):

- A create that finds all 128 slots held now waits for one: `efs_pending_create_free` broadcasts a condition variable
  on the table's mutex, and `efs_pending_create_alloc` waits on it until the call's deadline (the earlier of the
  inherited one and 30 s), then answers `EBUSY`, as the create path does at its deadline. `ENOMEM` is left for a
  failed allocation. This covers `open(O_CREAT)` too.
- `efs_pending_create_settle` retries `NET` and `NOT_PRIMARY` as well as `BUSY`, on the same budget, and stops at a
  recorded lease answer, which a retry cannot change.
- Its wait is `efs_client_opid_wait_changed(sig, 1)` with `sig` read before the attempt. The `BUSY` it can repeat is
  a full identity window, and that is signalled: `opid_end` bumps the signature and broadcasts `opid_cv`, so the wait
  ends on the event and one that lands during the attempt is not slept through. `NET` and `NOT_PRIMARY` have no local
  event, so 1 ms bounds the wait (`efs_fuse_create_resume_wait` sleeps 1 ms for the same). By reading, the lock and
  lease calls inside the step retry `BUSY` themselves and return it only at the deadline, and the lease and session
  commands retry a lost reply and `NOT_PRIMARY` themselves while a deadline is set, so these come back to this loop
  rarely. No election during a burst was run.

On intel2, tree `fix2` (`git archive e330a9641 -- Makefile include src tests scripts deps`, same commands): the burst
test passes 3 of 3 (600 of 600 in 2.53 to 2.67 s on 1 thread, 2.35
to 2.40 s on 8; the sibling calls unchanged); `refusal.py`, 1 run: no error in 600 calls, in 10 s of calls (2,298
succeed) or after 30 s quiet, p50 4.12 and 31.37 ms for `mknod()` on 1 and 8 threads, 4.89 and 38.08 ms for `open`.
On the same tree `test_pending_create_cleanup.py` (extended: a full table is waited for, woken by a free, answered
`BUSY` at the deadline; `NET` and `NOT_PRIMARY` retried; a recorded answer asked once),
`test_create_credentials.py`, `test_fuse_lease_retention.py`, `test_open_retry_fairness.py`,
`test_k21_retry_fairness.py` pass, and the K184, K189 and K146 daemon tests pass (1 run each).
`test_open_interface` failed to link on `e330a9641` (it lacked stubs for the two signature calls) and passes with the
stubs of `10de7c1e4`. Binaries (SHA-256 prefixes): `efsd` (faults) `ede29bae7322087c`, `efs-fuse` `f5d51e7a85de0f62`.
Captures: `rerun-e330a9641/` in the directory below, whose `SHA256SUMS` is now sha256
`aeecba4e97512a4b49f555660f3ca9656505d4721069b883c63e4ff52b25ccd2`.

After the merge of devel `f4b28bb59` (head `226472b46`), same host and commands, `fix` = `git archive 226472b46 --
Makefile include src tests scripts deps`: `intel2.sh` series `build`, `test` (3 of 3: 600 of 600 in 2.38 to 2.67 s),
`unit` (the six tests above), `refusal` (no error; `mknod()` p50 4.05 and 30.71 ms on 1 and 8 threads, `open` 4.80 and
39.09 ms) and `long` pass, and `test_k189_name_matrix.py root nested --families-ab` passes 36 of 36. Binaries (SHA-256
prefixes): `efsd` (faults) `139d243706902162`, `efs-fuse` `a4cf4f4e083500e3`. Captures: `rerun-226472b46/`;
`SHA256SUMS` is now sha256 `9261d4be373b43cf1a862efe78403547a8393c7743d6e792da3b41d33c315b6e`. The devel merge conflicted in `Makefile`, `tests/budgets.tsv` (both
sides' new lines kept) and the generated diagnostics page (regenerated).

## Results

Same test and measurement files on both trees.

| `test_k192_mknod_burst.py` | devel | fix |
|---|---|---|
| 1 thread, 600 `mknod()` | 132 succeed, then `ENOMEM` (0.41 s) | 600 of 600, 2.58 to 2.68 s |
| 8 threads, 600 `mknod()` | 131 succeed, then 8 `ENOMEM` (0.35 s) | 600 of 600, 2.38 to 2.41 s |
| 8 threads, 200 each `mkdir`, `symlink`, `link` | all succeed | all succeed, same times (0.5, 0.5, 3.1 to 3.3 s) |
| runs of the final file | 1 (FAIL) | 3 (PASS), 14.6 to 14.8 s each; budget row 30 s |

An earlier version (600 calls for the sibling cases, one link source) failed 3 of 3 on devel with the same `mknod`
counts and passed 3 of 3 on the fix.

| [`refusal.py`](../../../scripts/evidence/k192/refusal.py), two runs per tree | devel | fix |
|---|---|---|
| first error, one thread | after 132 | none in 600 |
| `open(O_CREAT\|O_EXCL)` right then (second run only) | `ENOMEM` | succeeds |
| next success after the first error | 94 and 16 ms, then one per 101 to 102 ms (median) | no error |
| 10 s of calls without pause | 98 and 99 succeed | 2,370 and 2,273 succeed, 0 errors |
| after 30 s quiet | 132 in a row | 600 in a row (the script's limit) |

**Cost: `mknod()` is slower per call**, by the one metadata commit it now waits for. 120 calls on a new mount, under
the 128 slots, so devel answered none with `ENOMEM`; two runs each:

| call, threads | devel p50, p99, rate | fix p50, p99, rate |
|---|---|---|
| `mknod`, 1 | 2.95 to 3.04 ms, 4.0 to 4.6 ms, 326 to 348/s | 4.08 to 4.10 ms, 6.0 to 6.1 ms, 232 to 237/s |
| `mknod`, 8 | 20.0 to 20.2 ms, 22.6 to 23.1 ms, 390 to 393/s | 31.2 to 31.6 ms, 35.7 to 36.8 ms, 249 to 252/s |
| `open(O_CREAT\|O_EXCL)`+`close`, 1 | 4.80 to 4.91 ms, 7.3 to 7.8 ms, 201 to 202/s | 4.72 to 4.97 ms, 8.2 to 8.7 ms, 198 to 207/s |
| `open(O_CREAT\|O_EXCL)`+`close`, 8 | 38.0 to 39.1 ms, 43.0 to 43.3 ms, 204 to 209/s | 37.9 to 38.7 ms, 44.2 to 44.5 ms, 207 to 208/s |

Devel's lower numbers hold only for the first 128 calls; its sustained rate is about 10/s.

Other checks on the fix: `test_pending_create_cleanup.py` (extended: freed at once; `BUSY` retried; the caller's
deadline bounds it; another error queued at once), `test_create_credentials.py` (`mknod` settles on the 30 s budget),
`test_fuse_lease_retention.py`, `test_open_retry_fairness.py`, `test_k21_retry_fairness.py` and `test_open_interface`
pass on intel2; K184 and K189 held cases pass (1 run each), `test_k146_flock_release_retry.py` 3 of 3.
On the Mac the 79 `tests/test_*.py` files that name the client module or are catalogued for the two changed files were
run: 73 pass; 6 fail there on devel too or cannot run (no built library or daemon, no FUSE, a Linux-only call). The
four of them that need only Linux (`test_namespace_bounds`, `test_k150_collector`, `test_put_drain`,
`test_faults_env_ignored`) pass on intel2 at `a8ad66a3c` (no capture kept: the run directory was removed).

## Limits

- When 128 creates are owed at once (cleanups that reached their 30 s deadline or got another refusal, creates whose
  reply was lost, or more than 128 creating calls running, which needs `max_threads` above the default 32), a further
  create waits and gets `EBUSY` at its deadline; before the review it got `ENOMEM` at once. A waiting call keeps its
  FUSE thread. Run only in the unit test (full table: woken by a free; `BUSY` at the deadline).
- By reading, not reproduced: a cleanup whose lease command has a recorded refusal keeps its slot until unmount (the
  retry pass requeues it); whether the server can record one for this command was not checked.
- By reading: while the cleanup cannot commit, a `mknod()` whose file exists now replies only when the cleanup
  succeeds or the 30 s budget ends (then success). The lease call retries lost replies, `NOT_PRIMARY` and `BUSY`
  itself until that deadline, so a leader change does not queue early. No fault was injected.
- By reading, older than this branch, not reproduced: a queued cleanup that was sent without an answer, followed by an
  open of the same file on that mount, can be answered a recorded `STALE`; the drain then requeues it for good and the
  slot is lost until unmount. `mknod()` now queues far less often.
- One host, three members on loopback TCP, one mount per case.

## Evidence

Host intel2: 8 CPUs, Linux 6.12.0-211.67.1.el10_2, gcc 14.3.1, TCP, buffered I/O, three members and the mounts on one
host, daemon ports 18800 to 18899, member quota 1 GiB (test) and 4 GiB (refusal). Daemons: `tests/faults/efsd` with no
fault armed (the K184, K189 and K146 runs arm their own).

Trees (`git archive`): **devel** is `56c751ff9` plus the test and `scripts/evidence/k192` from `e2e9d170c`; **fix** is
`7f6d4a52e` plus the same files from `e2e9d170c` (`src/` is that of `7f6d4a52e`). The unit, K184, K189 and K146 runs
used `7f6d4a52e`. SHA-256 prefixes: devel `efs-fuse` `e81f9d29fc6b155b`, `efsd` (faults) `b4606d66266dc263`; fix
`95b62f463b4f4776`, `2d933d3989831b97`.

Reproduce, with `ROOT` an empty directory on a private Linux host with FUSE ([`intel2.sh`](../../../scripts/evidence/k192/intel2.sh)):

```bash
mkdir -p ROOT/src/base ROOT/src/fix
git archive 56c751ff9 | ssh HOST tar -x -C ROOT/src/base
git archive e2e9d170c tests/test_k192_mknod_burst.py scripts/evidence/k192 | ssh HOST tar -x -C ROOT/src/base
git archive e2e9d170c | ssh HOST tar -x -C ROOT/src/fix
```

then on the host, for `T` in `base` and `fix`, one series at a time:
`bash ROOT/src/T/scripts/evidence/k192/intel2.sh ROOT T build`, then `test`, `refusal`; for `fix` also `unit` and
`long`. Cleanup: no `efsd` or `efs-fuse` process or mount left, then remove `ROOT`.

Captures (logs only, outside Git): `/Users/mike/efs-artifacts/k192-20261128/`, `SHA256SUMS` sha256
`601a116d8d5f8862e5f742bd9c960acd165059f54d3f725c9d6e7781f8186a3f` for the runs of this section. The first fix run of `refusal.py` was overwritten on the host and is not
cited; the runs cited are `out/{base,fix}-refusal`, `out/base-refusal-1`, `out/fix-refusal-2`, `out/{base,fix}-final`
and `out/{base,fix}-test`.
