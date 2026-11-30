# K205 path a: a forwarded PREPARE is sent again after a leader change (2026-11-30)

Rows: [K205](../k/K205.md) (path a), [K204](../k/K204.md) (its open `EBUSY`). **Lands after [K209](../k/K209.md)'s fix, or with it** ([why](#the-price-a-late-first-copy)). Release gate: alpha blockers. Before it: [F1 and the diagnosis](k205-k204-stopped-member-20261129.md), [K204 F3](k204-f3-20261129.md).

## Verdicts

| Question | Verdict |
|---|---|
| `write()`+`fsync()` while the leader that holds the forwarded PREPARE stops, TCP | **PASS**: on devel `442c86344` `fsync()` -1 `EIO` after 30.01 s, 3 of 3; with the change full count and 0 after 6.87 to 7.12 s, 3 of 3. |
| `ftruncate()` (shrink), the same stop, TCP | **PASS**: on devel -1 `EBUSY` after 8.00 s, 3 of 3; with the change 0 after 0.72 to 0.94 s, 3 of 3. |
| The same two over RDMA | **PASS**: on devel `EIO` after 30.04 to 30.07 s and `EBUSY` after 8.02 s, 3 of 3 each; with the change `fsync()` 0 after 6.72 to 6.81 s and `ftruncate()` 0 after 0.60 to 0.76 s, 3 of 3 each. |
| The resent copy applies after recovery recorded ABORT ("B after ABORT") | **PASS**: the second mount's same call returns the full count or 0 (TCP and RDMA). Only the RDMA runs, one per call, reached the cluster at the resent copy's apply; over TCP the second mount's `open()` took 15 s, so its call came long after that record was gone. |
| The first copy runs after the resent one committed ("A after COMMIT") | **PASS** (TCP 2 of 2, RDMA 2 of 2): refused at dispatch, no row changed. Without the refusal (mutant) it writes 32 chunk-stage rows (TCP 2 of 2, RDMA 1 of 1). |
| Healthy RDMA writes, six members | **PASS**: 221 forwarded PREPARE exchanges, all answered OK, 0 refused. |
| Truncate stop series, RDMA, three members | **PASS** as a regression check: 220 runs with a leader stopped, no errno from 57,642 `ftruncate()`, 57,842 `pwrite()`, 57,833 `fsync()`. |
| A late chunk stage, then a shrink, then recovery (unit, added after review) | After ABORT **PASS**: removed. After COMMIT **FAIL without K209's fix** (stage refused for ever, chunk `BUSY`), **PASS** on a trial merge with it. |
| Gate test `tests/test_k205_prepare_stopped.py` (added after review) | **PASS** 37 of 37, then 5 of 5 alone and 80 of 80 at 8 copies with the driver's request selector fixed (fcstor006, TCP): `ftruncate()` 0 after 0.55 to 1.00 s; on devel's `src/` it fails 3 of 3, `EBUSY` at 8.00 s. |
| `utimens()` and `O_APPEND` `write()` with a member stopped | **Not fixed**: their PREPAREs are not sent again; they keep the 30 s wait. |

## What the application sees

One member stops (its TCP stays open) while another member's `write()`/`fsync()`/`close()` or `ftruncate()` has a change forwarded to it, and the others elect a new leader.

* Before: `fsync()` -1 `EIO` after 30 s; `ftruncate()` -1 `EBUSY` after 8 s. A cluster with quorum should return the full count and 0; POSIX lists no `EBUSY` for `ftruncate()`.
* After: both succeed. `ftruncate()` returns 0 within 1 s. `fsync()` still takes about 7 s: the forwarded change was answered 4 ms after the cut, and the rest is the mount waiting for its data fragments on the stopped member until it marks that member silent (`node-waiter-cut`, `fsync-split flush_ms` 6.6 to 6.8 s, `report_ms=0`). That wait is not changed here.

## The change

`host_cmd_resendable` (`raft_host.c`) now also takes a PREPARE, plain or batched, when **every** member of it is one of:

| PREPARE kind / key kind | What it writes | Sent again |
|---|---|---|
| 11 publication / 4 chunk stage, 2 inode pin | the staged image of this publication | yes |
| 3 guard / 60 truncate request ([K204](../k/K204.md)) | a guard no row carries | yes |
| 7 exact value / 5 lane row | only when it writes nothing: new value byte-equal to the expected one, or expected absent and `DEL` | yes |
| 7 with differing values (`utimens`, `O_APPEND` lane images) | a new row image | **no**: a late copy puts an old value back (a lost update; unit case) |
| 13 guard-value, 1 exclusive, everything else | | no |

A forwarded PREPARE whose sender has closed the connection is not dispatched (`handler.c`, `EFS_MSG_RAFT_MKFS`): the sender reads no answer, and a cut shuts that socket (RDMA: the control socket). Log: `handler: forwarded PREPARE refused, sender closed group= tx=`. No new timer, no changed bound, no format change.

## The price: a late first copy

Sending the PREPARE twice lets the transaction commit while the first copy is still somewhere (before this change a forwarder never sent a PREPARE a second time, so a late forwarded copy had no committed twin). Should that copy run later on a member that leads again, and pass the closed-sender test, it writes records that the recovery pass removes, with one case it cannot remove:

* **A chunk stage with a shrink before recovery, on a tree without K209's fix.** The late copy stages the committed record again; an `ftruncate()` that shrinks the file before the recovery pass reaches the stage (about 0.1 to 6 s) makes every later attempt to finish it fail. The application then gets `read()` -1 `EBUSY` and cannot publish that chunk again (`fsync()` -1 `EIO`), where POSIX expects the bytes and 0; the written bytes are in the file's chunk row, hidden by the leftover copy. This is [K209](../k/K209.md)'s state: it ends only when a later transaction retires on the file's metadata shard 60 s or more afterwards, or with `unlink()` (K209's page, on its branch). K209's fix writes no stage for a published record. Unit case `test_k205_late_stage_then_shrink`: without the fix the stage of the shrunk file's own shard is refused (`STALE`) every time and its chunk stays `BUSY`; on a trial merge with the fix (`a0dba2685`) nothing is staged. After ABORT, on either tree, the late copy stages, the shrink applies and recovery's ABORT RESOLVE **removes** the stage (it deletes without testing the truncate epoch). The forced mounted form of the stranded case was not run.
* **A chunk stage with no shrink:** a `write()`, `fsync()` or `close()` publishing that chunk is held (retried on busy) until recovery removes the record. Measured in the mutant, where the record was already 12 s old by transaction age: removed 0.10, 0.10 and 1.55 s after it was written; the second mount's `write()`+`fsync()` took 0.14, 0.10 and 1.62 s (0.09 to 0.13 s with the refusal). Recovery counts its 5 s from the **transaction's** birth and runs once a second, so a copy that lands while the transaction is young holds the call up to about 6 s, and under a recovery backlog the call can end `EIO` at its 8 s budget (both by reading, not measured).
* **A lane row (truncate mark):** the late copy writes the same bytes, but recovery's commit raises that row's **version counter by 1**. No version guard or exclusive PREPARE in `src/` reads a lane row's version (all `efs_txn_ver_get` users read, by reading), so nothing refuses on it. Unit case asserts exactly that difference.
* **An inode pin alone** can stay until a shrink or the decision's reclaim (60 s or longer); only a shrink waits on it and finishes it (by reading).

**How often the precondition can occur.** All of these together: the forward was cut; the old member became leader **again** (nothing hands leadership back by itself: a step-down happens on stop, retirement or an incompatible entry, a transfer only on operator request; so a second election it wins); the copy had still not been dispatched by its connection thread, although a running member dispatches a received request at once; and the closed connection was not visible (the FIN lost in a partition, or the close landing between the test and the proposal). A member that merely stops and resumes reads its queued request while it is not the leader of the newer term, where nothing can commit. In the stop series 8 forwarded PREPAREs were cut; the stopped member refused 5 of those first copies 9.1 to 9.4 s after the cut, which is the moment it resumed from its 10 s stop. The other 3 left no refusal line, and no late record followed: from the resume to the end of the log no `txn-recover ... -> COMMIT (resolved)` names a transaction born at or before that cut. Where those three first copies went is not logged.

## Forced cases

`scripts/evidence/k205/forced_prepare.py`, six members on one host, group 0 led by member 2 (it coordinates and forwards), group 2 by member 3, two mounts through member 1, an 8 MiB file. Holds are FIFOs; waits are for log lines, status answers or returned calls, with one exception: after-commit takes the "before" rows once four samples a second apart agree (an idle cluster applies one entry a second to key kind 46, packing candidates, which the comparison leaves out; seen with `efs-mgmt kvdigest <member> 2` once a second).

**B after ABORT** (the resent copy applies after recovery aborted; the second mount calls at that moment):

| Run | First call | Recovery | Second mount, same call |
|---|---|---|---|
| write, TCP | full, `fsync()` 0, about 16.4 s | ABORT at age 6.3 s | full, 0; `open()` 15.0 s, then 5.05 s |
| write, RDMA | full, 0, 16.26 s | ABORT at 5.8 s | full, 0; `open()` 0.001 s, then 5.13 s |
| truncate, TCP | 0, 7.31 s | ABORT at 7.0 s | 0; `open()` 15.0 s, then 0.004 s |
| truncate, RDMA | 0, 7.75 s | ABORT at 7.7 s | 0; `open()` 0.001 s, then 0.004 s |

One earlier TCP run of each also passed. The durations are the stopped member, not the record: the TCP `open()` is one `LOOKUP` sent to it (10 s) plus the mount's attempts to declare itself to it; the 5 s of the write is `fsync-split flush_ms` 5.0 to 5.1 s with `report_ms=0` (fragments placed away from it). The first write's 16 s is its report answered `rc=-14 outcome=partial` after the abort, published again, and the same fragment wait. The held reply is released as soon as the second call has started, so that call can meet the resent copy's record only until the coordinator aborts it; the removal of that record was not timed separately.

**A after COMMIT** (member 3 holds the forwarded batch before dispatch and is stopped; the second copy commits; member 3 resumes and leads again; the held copy is released):

| Build | Runs | Held copy | Rows of group 2 that changed | Second mount's `write()`+`fsync()` |
|---|---|---|---|---|
| change | TCP 2, RDMA 2 | refused, sender closed | none; no recovery line for the transaction | full, 0; 0.09 to 0.13 s |
| mutant, refusal removed | TCP 2, RDMA 1 | applied | kind 52 (publication stage) 0 to 32 rows, removed by `txn-recover ... -> COMMIT (resolved)` | full, 0; 0.10 to 1.62 s |

One further mutant run over RDMA and one TCP run of the change stopped in the driver (an unanswered "who leads" right after the resume; an idle cluster that never stood still by log position) and show nothing about the product; both driver faults are fixed.

**Before and after** (`stopped-write`, `stopped-truncate`: member 3 holds the forwarded batch and is stopped until the call returns; runs on the tree without the change):

| Tree | `write()`+`fsync()` | `ftruncate()` | `forward-cut` |
|---|---|---|---|
| devel `442c86344`, TCP, 3 each | `write()` full, `fsync()` -1 `EIO`, 30.009 to 30.010 s | -1 `EBUSY`, 8.001 to 8.002 s | none |
| change, TCP, 3 each | full, 0, 6.87 to 7.12 s | 0, 0.72 to 0.94 s | one `cmd=88 sub=5 ... why=leader` per run |
| devel `442c86344`, RDMA, 3 each | `write()` full, `fsync()` -1 `EIO`, 30.042 to 30.071 s | -1 `EBUSY`, 8.019 to 8.025 s | none |
| change, RDMA, 3 each | full, 0, 6.72 to 6.81 s | 0, 0.60 to 0.76 s | one per run |

## Healthy run and stop series (RDMA, fcstor006)

Trees with `trace_forward.py` and `EFS_K205_ALL_PREPARE=1`, counted by `scripts/evidence/k205/series_count.py`.

* Healthy writes: `six_write.py <tree> 2 3 5 0` (six members; member 5, which leads nothing, gets SIGSTOP and SIGCONT with 0 s between): PASS, about 1.6 GB per file, every call full, `fsync()`/`close()` 0, sampled read-back 0 wrong; 221 PREPARE exchanges, 0 not OK, 0 cut, **0 refused**.
* Stop series: `run_truncate.sh`, three members, 55 runs of `0:stop` and 55 of `2:stop`, twice (220 runs; a run loops `pwrite(2 MiB)`, `fsync()`, `ftruncate(4096)` while that group's leader is stopped 10 s). No errno. Longest `ftruncate()` 6.07 s (group 0) and 2.56 s (group 2), `pwrite()` 6.06 s, `fsync()` 10.29 s (waits on the stopped member that this change does not touch). Running members: 50,112 forwarded PREPARE exchanges, holding only kinds 11/4, 11/2, 3/60 and 7/5; 16 not answered OK: 8 cut by a new leader (`why=leader`, all in `2:stop`) and sent again, and 8 truncate batches answered `-14` (stale) within 2 ms, which the truncate captures again; none waited 29 s. 5 refusals (above).

The earlier `EBUSY` ([F3 page](k204-f3-20261129.md): 1 in 220 stop runs over RDMA) was a forwarded `cmd=88 sub=5` of the truncate. The line quoted there carries no member kinds and that log was not read again; by reading, the truncate's batch is the request guard (3/60) and identity lane marks (7/5), both sent again. At a rate of 1 in 220 a clean series of 220 happens by chance about 37 % of the time, so the proof here is the forced before-and-after pair, not the series.

## Other checks (intel1 unless said)

| Check | Result |
|---|---|
| `make test` | rc 0, 428 s (two earlier attempts stopped on the missing `settings.md` rows and the generated hook count; both added). NOTRUN inside it: cluster scripts absent, RDMA Memcheck (no valgrind header) |
| `test_txn_batch_apply.py`: which PREPAREs are taken; second and late copies after COMMIT and ABORT+RETIRE; the non-identity exact value; `handler.c`'s receive case | PASS; PASS also with the harness built `-fsanitize=address,undefined` (`libefs.a` not instrumented) |
| 18 more harnesses that compile or slice `handler.c` or the forward code, `test_k205_forward_cut.py` among them | all rc 0 |
| `sanitizer_check.sh` asan (`rdma_handler_alignment`, `k205_forward_cut_live`) and tsan (`k205_forward_cut_live`) | PASS, 2 of 2 and 1 of 1 |
| `mutants.py` | 131 mutants, 0 not killed |

## Added after review (2026-11-30, fcstor006, devel `fdea83805` merged)

intel1 refused ssh (`Connection reset by peer`, three attempts), so these ran on fcstor006, TCP over loopback unless said. Trees: "head" = this branch with the additions; "K209" = a trial merge of head with `claude/k209-stuck-publication-8bdca0` `a0dba2685` (never committed; the one source conflict, the generated count `EFS_SETTINGS_FAULT_HOOKS`, regenerated: 122); "devel" = head with `src/` and `include/` of `fdea83805`.

* **Unit** (`test_txn_batch_apply.py`, `test_k205_late_stage_then_shrink`): the late copy of two chunk stages after COMMIT and after ABORT, before and after `TXN_RETIRE`, then the fixture's shrink (it stamps the shrunk file's own shard only), then recovery's RESOLVE twice. With `K209_FIX 0` (committed): head PASS, K209 tree FAIL. With `1`: head FAIL, K209 tree PASS. **The commit that merges K209's fix must set it to 1**, or this test fails there. The existing replay cases pass on the K209 tree too. PASS on head also with the harness built `-fsanitize=address,undefined`, no report.
* **Gate test**, row in `tests/budgets.tsv` (20 s, 1 slot, tags `server/raft_host,server/handler`; the recipe model reads 1,686 of 1,750 s). Whole command, wall time: alone 8.2 to 12.0 s (10 runs); three rounds of 8 copies at once, 12 listeners each, 7.9 to 12.2 s (24 runs, 24 cores); K209 tree 8.7 to 12.0 s (3 runs); devel 15.3 to 16.2 s (3 runs, FAIL). Without FUSE it prints `NOTRUN:` and exits 0.
* **Read-back made strict:** the `stopped-*` cases accepted the old bytes after a call that had succeeded. Now a successful call's bytes or size must be read back. Reruns with that rule: `stopped-write` over TCP 2 and over RDMA 2, `stopped-truncate` over RDMA 2, `stopped-write` TCP 1 on the K209 tree: all PASS.
* **One of those runs showed nothing: the driver had held the wrong request.** The second RDMA `stopped-write` passed with no `forward-cut` on any member: `write()` returned the full count after 5.0 s (0.02 s in the other runs), `fsync()` 0, 11.5 s in all. The driver chose the request to hold by one byte, byte 2 = 5. That is the inner tag of a PREPARE batch, but in a mount's own PUT-ticket admission, which it sends to member 3 itself, byte 2 is the first byte of the mount's session id (`opid_seed_locked()` makes that byte odd, so it is `05` for one mount in 128). That run's writing mount had `session uuid=053ad2d8…` and the hold came about 1 ms into `pwrite()`: member 3 was stopped during data placement, and the held request was never a forward. A diagnostic build that prints the held bytes then made the same selection once: `02 27 05 70b3…` (tag 39, `PUT_TICKET_ADMIT`, not forwarded) beside `session uuid=0570b3…`. The first run's bytes were not printed; its cause rests on the session id and the timing. (An earlier version of that build printed no newline, so the driver never stopped the member: its three runs are not results.)
* **Driver fixed:** it now selects byte 1 = 88, the batch tag, a position no client identity reaches, and fails a `stopped-*` run without member 2's cut of a PREPARE batch to member 3 (`after-commit-write` already waits for that line). A run passes only with a cut PREPARE batch. Another batch (`RESOLVE`, `DROP`) held first can make a healthy run fail (by reading; not seen in the runs below).
* **With the fixed driver** (diagnostic build of head): 64 of 64 PASS, each hold `82 58 05` (a forwarded PREPARE batch) with one cut: `stopped-write` TCP 16 and RDMA 16 (6.59 to 7.02 s), `stopped-truncate` TCP 16 (0.53 to 0.99 s), `after-commit-write` TCP 8 and RDMA 8, each late copy refused. Devel `stopped-truncate` 3 of 3 FAIL, `EBUSY` 8.00 s. The gate test itself: 5 of 5 PASS alone, 8.0 to 11.3 s; on a plain build of `afd22b2ef`, 10 rounds of 8 copies at once, 80 of 80 PASS, 7.6 to 12.3 s each (`ftruncate()` 0 after 0.53 to 1.02 s). The 37 gate-test runs above used the old selector; each had exactly one such cut (counted in their logs).

`test_txn_batch_apply.py`'s budget row is tagged `server/raft_host.txn`, which may not select it for a change in `handler.c` alone; the new gate test's row carries `server/handler`.

## Limits

* `utimens()` and `O_APPEND` `write()` keep the 30 s wait on a stopped member. Covering them needs the lane `seq` to move whenever the append bar changes, and their wrappers; later piece.
* From four members up the leader cut works only where the forwarder holds a replica of the target group (as F1); elsewhere the down mark ends the wait later.
* The closed-sender test narrows only: a lost FIN, or a close between the test and the proposal, gets through. Each forwarded PREPARE pays up to five system calls for it. Its cost was not measured.
* **Pin order (without K211's change):** `pub_pin_prepare()` looks for any intent on the inode row before it looks for its own record, so a second copy of a recorded pin answers `EBUSY`, not OK, if another transaction took such an intent between the copies (by reading, `src/` of `de6538f3d`; not run, and what the call then returns was not traced). The change moving that check is on the K211 branch, not on devel.
* The receive side drops the connection after a refusal.
* The gate test runs the resend only through `ftruncate()` over TCP; no gate test runs the refusal against live daemons, and no sanitizer entry runs either.
* With K209's fix a late copy of a published chunk record writes no stage, so on that tree the mutant of "A after COMMIT" is expected to change no chunk-stage row, and the first bullet of the price no longer applies to a published record (by reading; both forced cases are to be run again on that tree).
* One host per cluster, buffered I/O; RDMA on fcstor006 only. Not run: nine members, separate hosts.

## Reproduce

Linux, FUSE, a copy of the checkout.

```
make -C <tree> -j16 all tests/faults/efsd libefs.a
make -C <tree> test
python3 <tree>/tests/test_txn_batch_apply.py
python3 <tree>/tests/test_k205_prepare_stopped.py   # the gate test; the same on a devel tree fails
python3 <tree>/scripts/evidence/k205/mutants.py <tree>
EFS_SAN_ONLY="rdma_handler_alignment k205_forward_cut_live" bash tests/sanitizer_check.sh asan
EFS_SAN_ONLY="k205_forward_cut_live" bash tests/sanitizer_check.sh tsan
python3 <tree>/scripts/evidence/k205/forced_prepare.py <tree> after-abort-write      # also after-abort-truncate, after-commit-write
python3 <tree>/scripts/evidence/k205/forced_prepare.py <tree> stopped-write          # also stopped-truncate; and on a devel tree
```

RDMA: `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0`. `EFS_K205_PORTS=lo-hi` bounds the listeners. A devel tree for "before" takes this commit's `forced_prepare.py` and `src/`, `include/` of `442c86344`. Mutant for "A after COMMIT": in `handler.c` replace `if (tx && efs_conn_peer_closed(conn)) {` with `if (0) {`, rebuild `tests/faults/efsd`. Series, on a second copy:

```
python3 scripts/evidence/k205/trace_forward.py <traced>
make -C <traced> -j16 all tests/faults/efsd
export EFS_K205_ALL_PREPARE=1 EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0
EFS_K205_PORTS=<lo-hi> python3 <traced>/scripts/evidence/k205/six_write.py <traced> 2 3 5 0
sh <traced>/scripts/evidence/k205/run_truncate.sh <traced> <out>/round1 <lo-hi> 55 "0:stop 2:stop"     # twice, <out>/round2
python3 <traced>/scripts/evidence/k205/series_count.py <out>/round1/trunc-2-stop 2
```

Each forced run takes 1 to 2 minutes and leaves its work directory (`$TMPDIR/efs-k205f-*`); delete it when read. The series takes about 50 minutes.

## Environment, identity, raw logs

Source: `src/` of `51a648c17` in every "change" build (the commit adding this page changes in `include/` only the generated count `EFS_SETTINGS_FAULT_HOOKS`, 119 to 121, and nothing in `src/`); "devel" is `src/` and `include/` of `442c86344`. One host per cluster, daemons and mounts on it, `tests/faults/efsd`, quota 4G (forced), 32G (healthy writes). Linux, FUSE, buffered I/O. The first after-abort and after-commit runs used the driver before the `stopped-*` cases were added to it (after-abort also before the after-commit rows check was rewritten); the committed script has run the `stopped-*` and `after-commit-write` cases, not the after-abort ones.

| Host | `tests/faults/efsd`, `efs-fuse`, `efs-mgmt` (sha256, first 16 hex) |
|---|---|
| fcstor006 (24 cores, kernel 5.14, `mlx5_0`, RoCE; TCP over loopback), change | `10a7bff89654c5c5`, `914c6add285368a9`, `1df6c59569d25df5` |
| fcstor006, devel / mutant / traced (`efsd` only differs) | `3f20293bfc29d34a` / `a2149905dc8897a1` / `02d4857fecf7546b` |
| intel1 (8 cores, kernel 6.12, TCP loopback), change | `fd870c7f8b531f4b`, `3f4b3bb904915a80`, `e463818de930b535` |
| intel1, devel (`efsd` only differs) | `e7ff09c5a5d8cfcc` |
| fcstor006, after review (kernel 5.14.0-687.39.1), head | `25ecbdf66ec7616d`, `ed5d241d1d9f072a`, `b1934c7d09d4bf28` |
| fcstor006, after review, K209 tree / devel | `c77aa71f240aaa10`, `d1b4636693e9d540`, `54b49d56fa1ef00f` / `980fc957d8678f71`, `f9827c6685a3aba5`, `ee43a2eb1bf0d8e9` |
| fcstor006, fixed selector, head with the diagnostic print / devel | `84a9a4689fb6742d`, `2988c8eabd31bed2`, `9587da9201ca6f0b` / `93df8ec932f9fcad`, `f3ee94409fe78e3a`, `ff3bdf7da2bd0456` |
| fcstor006, plain `afd22b2ef`, parallel rounds | `1dbbdc661485f8a4`, `0b40f7c4feedd7ab`, `107e135c46e3b2b7` |

Listeners: the cluster runs used 18400-18499 on fcstor006 and 18700-18799 on intel1. In the units and sanitizer entries on intel1 only the tests that start daemons through `k33_daemons.py` drew from 18700-18799 (a copy with that `free_port`, not committed); the rest of `make test` was not confined. Raw logs outside Git under `/Users/mike/efs-artifacts/k205-20261129/prepare/` (`SHA256SUMS` one level up): `fcstor006-prepare-resend-logs.tar.gz` `1ac5475a3122b25f` (forced runs, pair, healthy run, series, member logs, binary hashes), `intel1-prepare-pair-units-logs.tar.gz` `d2f2345c96713053` (pair, units, `make test`, sanitizer entries, mutants). Where a cell was run twice on fcstor006, the second run's result file replaced the first's (the first's figures were read from the runner's output; its member logs are kept). Both hosts' run trees were removed; no process, listener or mount of these runs remained. The runs after review used ports 18400-18499; their logs (with the member logs of the run that showed nothing) are `fcstor006-w170-review-logs.tar.gz` `5b925d1e57595732`; the diagnostic build's first loop (held bytes, session ids) is `fcstor006-w170-selector-logs.tar.gz` `68d29a8d6567f4a1` and the runs with the fixed selector are `fcstor006-w170-selector-verify.tar.gz` `0b3b4af0e97e2821`; the parallel rounds are `fcstor006-w170-selector-parallel.tar.gz` `aa5b45eeecb539b0`. The diagnostic build adds to `handler.c`'s held line the body length and its first 40 bytes in hex. The "after review" builds take `src/` and `include/` of this branch with devel `fdea83805` merged.
