# K191: a failed append's reservation is released, server part (Nov 28 2026)

Verdict: **PASS on intel2 for the server part on `e25e0fc7a` (merged with devel `fea6134da`, wave 154, protocol 8):
units, source tests, the append cluster tests, the live revoked-session case (64 reservations), the live append failover
runs, and the listed ThreadSanitizer and AddressSanitizer entries. FAIL, the same on devel `fea6134da` without this
change: the live deferred-close case (so the close step has no live evidence), six lock checks of the smoke fence
section, and a LeakSanitizer report from `test_pub_stage`'s own unfreed fixtures (not an entry of the gate's sanitizer
list). NOTRUN: full gate, RDMA, the whole smoke script.
The row is not closed: two cases need the client (below).**
Row [K191](../k/K191.md). Branch `claude/k191-append-release` from devel `b530741b8`; first run on `87d4188e7`, review
runs on `c5871119d`, then with devel merged: `93be1366f` (wave 152) as `bd9bf04c7`, `5e3a28fbe` (wave 153) as
`17f4f42d6`, `fea6134da` (wave 154) as `e25e0fc7a`.

## What an application sees

One file opened `O_APPEND`, a `write()` of n bytes that returned -1 `EIO`. POSIX: the file is as it was.

| The reservation of that write | devel `b530741b8` | with this change |
|---|---|---|
| abandoned by the mount, and the last one | `stat()` size grows by n; `read()` there gives NUL | size and content unchanged |
| unpublished when the mount's session is revoked | NUL bytes | released, from the highest one down |
| met by the last close, owner revoked | NUL bytes | released (`BUSY` while the revoke runs) |
| met by the last close, owner live | NUL bytes | unchanged |

## The rule

A reservation is released (row deleted, watermark back to its offset, size not raised, next append granted that
offset) only where the server can tell that its owner will never publish into it: an abandoned identity or a revoked
session. It must also end at the watermark, have nothing published past its offset, and no publication staged on the
file may reach past it. Anything else is resolved as before, a range that reads NUL. A hole with `EIO` to its writer
is the lesser harm than a release that lets another client's successful append be written over. Protocol text:
[data.md](../../how-it-works/protocols/data.md).

A live owner's last close keeps the hole: the server cannot tell an undelivered abandon (release would be right) from
a `write()` that succeeded before a failed `close()`, whose bytes the mount still holds and publishes later.

A release records the lane rows in its transaction; a hole does not. The checks read the stored rows, and only a release
reads the lanes again through the planner, so a hole takes no more rows than on devel and cannot make another writer's
report answer `BUSY` (`published_tail_hole_takes_no_lane` fails on the first version of this change).

No wire message and no row encoding changed; no fresh format.

## What remains

All keep the behaviour of devel.

1. Last close by a live owner after an abandon it never delivered (the client stops after 10 s): size includes n,
   `read()` gives NUL.
2. A later reservation of the same mount stands behind the failed one: NUL bytes between the earlier data and the
   later append.
3. The writer died with part of the range published: the stored bytes, NUL for the rest.
4. A publication reaching past the offset is being applied at the moment of the release: hole. One staged while the
   release is being prepared makes that abandon answer `BUSY`; the next attempt writes the hole.
5. Not changed; read from the code, not run: a reservation does not look at publications still being applied, so
   another mount's `pwrite()` at or past end of file may be written over by an append granted meanwhile. A released
   offset is open to the same race.

1 and 2 need the client to retry an abandon until it is answered and to send no later reservation and no lease CLOSE
of that file before that. No client file is changed here.

## Merged with wave 154 (`e25e0fc7a`): the review set again, with devel as the control

Devel `fea6134da` (K176: client files and `handler.c`, protocol 8) merged without conflicts; generated architecture
pages and code graph rebuilt. The live harness declares protocol 8 (`test_live_protocol_version.py`: 19 sites PASS; no
hand-built older declaration under `tests/` or `scripts/`). Same host and rules as the review runs below, ports 18800 to
18899, each step bounded at 295 s, 2,032 s in all, no kernel errors, no mount or listener left. `make -j8` with 5
warnings, the `EFS_FAULTS=1` tree with 4. The control is `git archive fea6134da`, built on the same host.

| binary | sha256, head | sha256, head `EFS_FAULTS=1` | sha256, devel `fea6134da` |
|---|---|---|---|
| `efsd` | `e192bd6636e20766cf50f306313f43d5288ea1531de44b6e26c7e62b776dc19a` | `60ed1d86287266afccd1aa318dea9ceaba8e07eef2df4467a7a57bc0761cb824` | `71a4e7a2960948f88610217c80ac7814cf49882b659770959f91627aa2fa6a1c` |
| `efs-fuse` | `ca580fedf10caf5f86973e3f9bdf115afcc6b13d26167bd807258b8e27b7487a` | `8b92d701e307fc1d118d34839d5d0a2a99169c7ce83c778662e43ef897b4d132` | `eb3413934b464cddf1f0711399ef9d74ce52bb3c5f5a6294f63b3342228556a4` |
| `efs-mgmt` | `bba5c41c1917e8d2d6cc1f150d3d0c9bf75e533475a7f78a20e6224043654fb8` | `a52595774e6a3100ff842da98a35a1ee3e06b1ed230bc982307ed09cf52a19a5` | `ec7ee5d5f14e449352a7b8b37974ce92fc67704338bd3a9bd978df3c43550478` |
| `libefs.a` | `5c0ec091cba393d903b45524a2088ef8db22d1bf60f47c37e6eddc95675ec583` | `5787bf3fc92d6ccb9ff67499ed4061c1c865c9c155d778dd967e217e8def1a33` | `cd1523fd59ae025c88b58eb663f8ba90ebb46f56dc150a65431ebad514ab1947` |
| `tests/faults/efsd` | `ca2be21b2314a7fbee685c02b508cbb8d2aeea3ccc39d22fe9e6d085db265c11` |  |  |
| `tests/faults/symlink-replay-client` | `17ef266273f68601edbf02f883457af6abc4c0aee0732ee3ec27ac0926c2d6f6` |  |  |

| set, on the head | result |
|---|---|
| the 13 C tests | 13 of 13 exit 0 |
| Python tests that name `csrc`; other source readers | 241 of 241; 31 of 31 exit 0 (the same 3 cluster tests not run) |
| the 14 append cluster test runs of the first run | 14 of 14 exit 0 |
| `gc_reclamation.py --session-append` | PASS |
| `append_failover.py` lost reserve replies, 2,000 records | PASS, 4 of 4 failed writes injected; server logs: 4 `append-abandon … retired=1`, 4 distinct `seq`; 0 holes |
| the same with step-down, 4,000 records | PASS, 8 of 8 injected; server logs: 8 `retired=1`, 8 distinct `seq`; 0 holes |
| `append_failover.py` step-down, 4,000 records; kill, 4,000 records | PASS, 0 failed writes, both |
| ThreadSanitizer | PASS, the entries of the wave 153 table below |
| AddressSanitizer + UBSan + LeakSanitizer | PASS, the same entries as below, except `test_pub_stage` |

| failing set | head `e25e0fc7a` | devel `fea6134da` |
|---|---|---|
| `fence_smoke.sh`, the committed smoke script of each tree | 6 lock checks FAIL | the same 6 FAIL; with this branch's script against devel's daemons a seventh, "reservation not released" |
| `gc_reclamation.py --deferred-close` (diagnostic size print added to each run's copy) | size 1,048,576, want 9,437,184 after 180 s | the same; the last record of each of the four stopped stores is equal |
| `test_pub_stage` under AddressSanitizer, `detect_leaks=1` | 1,078,995 bytes in 37,056 allocations | the same totals; exit 0 with `detect_leaks=0` |

### The `test_pub_stage` leak

The first lines of the report on devel `fea6134da`:

```text
==1592261==ERROR: LeakSanitizer: detected memory leaks
Direct leak of 16 byte(s) in 1 object(s) allocated from:
    #1 efs_kv_mem_create src/kv/kv_mem.c:306
    #2 setup tests/test_pub_stage.c:114
    #3 test_late_under_other_stage tests/test_pub_stage.c:718
```

The other two direct leaks are the same allocation from `test_reason_reset` (line 688) and `test_k122_late_prepare`
(line 661). Those three functions return without `efs_kv_mem_free(f.kv)`; the rest of the report is what those stores
hold. In a scratch copy of devel's test with the three calls added, the binary exits 0 with leak detection and no
report. A gate's AddressSanitizer pass says nothing about it, whatever the compiler: `tests/sanitizer_check.sh` names no
`test_pub_stage` entry in either mode (node9900 and its compiler were not tried). Here it ran as an extra entry (`EFS_SAN_LIST`, or by
hand for the control). `make test` runs it without a sanitizer. The test is not changed on this branch.

## Merged with wave 153 (`17f4f42d6`): the whole review set again

Devel `5e3a28fbe` (the formation salt race, in `raft_host.c`, and test follow-ups) merged; one conflict in
`tests/budgets.tsv`, where both sides appended rows (all kept unchanged). Generated architecture pages and code graph
rebuilt. Same host and rules as the review runs below (intel2, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python
3.12.15, 8 cores, ports 18800 to 18899, each step bounded at 295 s), 1,741 s in all, no kernel errors, no process,
mount or listener left. `make -j8` with 5 warnings, the `EFS_FAULTS=1` tree with 4.

| binary | sha256, plain build | sha256, `EFS_FAULTS=1` |
|---|---|---|
| `efsd` | `6e68a6a61c3db3b5348b6d70119ebedcd40d989d5cc843af28c01527801749fa` | `9e480c961cfe9eef2499aeff743a21451a8782718944dff27405d8aaee020f64` |
| `efs-fuse` | `f84f37471a1da8c6e97d25274e1b7faf2b04b805cc7d6dccbcf16096e9e13229` | `9a1fb2dcd30ad8f45c3ec5c4cc1beb31c399efa1d4e52dc15f16cda584e62efc` |
| `efs-mgmt` | `480f44a109f48c556c765856151d6d8b771183e784ae4ae949dd2e32f1a0be99` | `3650e113e9da671ca8df71dd4b2806242182f6a2c9afc475ae48081fcacb1cea` |
| `libefs.a` | `b52a34585f64a414deeae35e5db0cf0936c1379690471034f7424834d3893e14` | `9326adf0fb7ca7a9a9ae7b191bc391fd8e52511eea8cd639770cce76a18e8079` |
| `tests/faults/efsd` | `23cf8844347bc59441a9e977dbcda40e1877ba718d236da1918e2250fce0f1af` | |
| `tests/faults/symlink-replay-client` | `7f0d8194280691b475ed14652100c6cb0125ca9f6af61d3bcdcee96c85d8f849` | |

| set | result |
|---|---|
| the 13 C tests | 13 of 13 exit 0 |
| Python tests that name `csrc`; other source readers | 239 of 239; 30 of 30 exit 0 (the same 3 cluster tests not run) |
| the 14 append cluster test runs of the first run | 14 of 14 exit 0 |
| `gc_reclamation.py --session-append` | PASS |
| `append_failover.py` lost reserve replies, 2,000 records | PASS, 4 of 4 failed writes injected; server logs: 4 `append-abandon … retired=1`, 4 distinct `seq`; 0 holes |
| the same with step-down, 4,000 records | PASS, 8 of 8 injected; server logs: 8 `retired=1`, 8 distinct `seq`; 0 holes |
| `append_failover.py` step-down, 4,000 records; kill, 4,000 records | PASS, 0 failed writes, both |
| `fence_smoke.sh` (the two smoke functions) | the changed line PASS; the six lock checks FAIL (cause below) |
| `gc_reclamation.py --deferred-close` | **FAIL**: after 180 s size 1,048,576, want 9,437,184; the last record of each of the four stopped stores equals that of the devel `b530741b8` control. The sizes are printed by a diagnostic line added to this run's copy of the case; the committed case prints only the timeout |
| ThreadSanitizer | PASS: `raft_store`, `meta_apply`, `append_transaction`, `session`, `mkfs_salt_race` (new from devel); `test_append_cleanup`, `test_append_interleave`, `test_pub_stage`, `test_txn_retire`, `test_append_receipt`, `test_txn`; `k191_failed_append`, `k129_dead_appender` with instrumented daemons |
| AddressSanitizer + UBSan + LeakSanitizer | PASS: `raft_store`, `meta_apply`, `append_transaction`, `session`, `append_receipt`, `txn`, `sim`; `test_append_cleanup`, `test_append_interleave`, `test_txn_retire`; both daemon tests. **FAIL** `test_pub_stage`: 1,078,995 bytes in 37,056 allocations, the totals of the devel `b530741b8` control |

The server's `append-abandon` lines have no `rc=` field; the mount logs one line with `rc=0` for each. Devel
`5e3a28fbe` itself was not run as a control.

## Merged with wave 152 (`bd9bf04c7`)

Devel `93be1366f` (K170) merged without conflicts; it changes client files and no server file. The generated
architecture pages and the code graph were rebuilt. Same host, 446 s, no kernel errors, `make -j8` with 5 warnings.

| binary | sha256 |
|---|---|
| `efsd` | `dc94ec822b01498f463e280c9b73da73f67320aa4b1b7bcfc20d37170c546ff2` |
| `efs-fuse` | `297f3e1153763edd9b9f285c1e2eedcf8fe35e3ce5aaaff52cbf83010ef721ab` |
| `libefs.a` | `550e4b4a9a49dc7a1c02c14bb0f675f7981c89fa2d41de9a77f0734455cf76d7` |
| `tests/faults/efsd` | `21d5fbe3adca6ef05f3543104538dc1ecd249ecc3eb76042dd6af17c3792d5fa` |
| `tests/faults/symlink-replay-client` | `656b6a976037a684eacc6e5b3f3a0727c40b1ba0fbaa5770fbdc29a950ef3e98` |

| set | result |
|---|---|
| the 13 C tests | 13 of 13 exit 0 |
| Python tests that name `csrc`; other source readers | 239 of 239; 30 of 30 exit 0 (the same 3 cluster tests not run) |
| the 14 append cluster test runs of the first run | 14 of 14 exit 0 |
| `gc_reclamation.py --session-append` | PASS |
| `append_failover.py` lost reserve replies, 2,000 records | PASS, 4 server `retired=1`, 0 holes |

The sanitizers, the other failover runs, the deferred-close case and the smoke functions were not repeated on that head;
they were on `17f4f42d6` (above).

## Review runs on the earlier head (`c5871119d`)

Same host, ports 18800 to 18899, each step under 300 s, no kernel errors. Build: `make -j8 efsd efs-fuse efs-mgmt
libefs.a`, 3 warnings (devel `b530741b8`: 3); the `EFS_FAULTS=1` tree 4.

| build | binary | sha256 |
|---|---|---|
| `c5871119d` | `efsd` | `3adb5adac6954d9531bc0d809b1b5d517f95783aae237727b143ba1e59786486` |
| `c5871119d` | `efs-fuse` | `c9aa3ee41e6eed70e01619876a5cfe3fda2819ec34584cd0fc14960ddf989c4a` |
| `c5871119d` | `libefs.a` | `2acccc024b9af9f3af46ffee18b17e4b1c7d9c8c22901046d806aec417897b60` |
| `c5871119d`, `EFS_FAULTS=1` | `efsd` | `82c1678aa9e08421783cfb69918cec12c269dfb654c0028056cae93bb6e7e4e2` |
| `c5871119d`, `EFS_FAULTS=1` | `efs-fuse` | `9419b53c2c57e16054217bc5e398a17b4cfcc0d2be36e5ef49bc43b0b7f11b94` |
| `c5871119d`, `EFS_FAULTS=1` | `libefs.a` | `9f1388c52c462f37cf984a2875670abfc5dc5e47f2b76b6ecacd5acbbad7d1bb` |
| devel `b530741b8` | `efsd` | `3eecf60c00920192e2ac31b7e7efb92705e08f80603092ac39c2c0b7ef07f9d4` |
| devel `b530741b8` | `efs-fuse` | `77a98f46223b7e3a52207576ddb11e8244d64732df683f4055870bd777790165` |
| devel `b530741b8` | `libefs.a` | `8b071a59ebdea986919575e1a6f44340fc35d7e903ff3935d3d20ae12b0e3a6c` |

### Live cases

| case | result |
|---|---|
| `gc_reclamation.py --session-append`: 64 reservations of a revoked session, completed in two cold halves of 32 | PASS, 65 s: size and bytes are the original ones, `open=0 reservations=0` in every store, physical reclaim. The cleanup goes through a leader hosting group 0 only (the case asserts it); its output does not show whether a release transaction held rows of both groups |
| `gc_reclamation.py --deferred-close`: a live owner's close with 64 open reservations, cold restart | **FAIL, devel identical** (whether the case is stale or the server wrong is not established): after 180 s `stat()` size 1,048,576, want 9,437,184; stopped stores hold one close marker, 64 `OPEN` reservations, no lock. Cause not investigated |
| `append_failover.py`, lost reserve replies, 2,000 records | PASS, 4 of 4 failed writes are the injected ones; 4 server `append-abandon … retired=1`; **0 holes** in all three views, so each was released |
| the same with step-down, 4,000 records | PASS, 8 of 8 injected, 8 `retired=1`, 0 holes |
| `append_failover.py` step-down, 4,000 records | PASS, 0 failed writes |
| `append_failover.py` kill, 4,000 records | PASS, 0 failed writes |
| `check_session` and `check_sess_fence` of `raft_host_smoke.sh`, three local daemons | the changed line (size 0 after a fence) PASS; six other checks FAIL, devel identical |

The step-down, lost-reply step-down and kill runs were first started with 8,000 records and were cut by the 295 s bound
with 5,600 to 6,100 records visible, without a verdict; the recorded 20,000-record run without failover was not started.

The smoke script cannot start a daemon on devel or here: it passes flags removed by K33 and names retired hosts. The
two functions were extracted unchanged from the committed file and run against local daemons. With this branch's script
against devel's daemons the changed line fails (`size=131072`, "reservation not released"), so it tells the two apart.
In the six other failures every `raft-fcntl` answers `INVAL` (6), with devel's script and daemons too, so that
section's waiter and old-epoch lock checks show nothing. Cause, read from the code and not run with a fix: `efs-mgmt`
(`cmd_raft_lock_op`, `src/mgmt/efs_mgmt.c`) ends a lock or unlock request with the 20-byte session suffix, while
`src/server/handler.c` has required the range and the 36-byte operation identity since `caea7c3d5`, and answers `INVAL`
before the host is reached (the replies carry `primary=0 ino=0`). The section's `wex` waiter would need more than that:
`server_raft_host_flock` refuses `WAIT` outside the retained-wait framing. A defect of the tool on devel, which
`raft-flock` shares by the same function; not fixed here.

### Sanitizers

gcc 14.3.1, `tests/sanitizer_check.sh` builds, each unlisted binary checked for `__tsan_init` / `__asan_init`.

| entries | ThreadSanitizer | AddressSanitizer + UBSan + LeakSanitizer |
|---|---|---|
| listed: `meta_apply`, `append_transaction`, `session` | PASS | PASS |
| listed ASan only: `append_receipt`, `txn`, `sim` | | PASS |
| `test_append_cleanup`, `test_append_interleave`, `test_txn_retire` | PASS | PASS |
| `test_append_receipt`, `test_txn` | PASS | (listed above) |
| `test_pub_stage` | PASS | **FAIL, devel identical**: 1,078,995 bytes in 37,056 allocations leaked; the three direct leaks are `efs_kv_mem_create` in the test's `setup()` |
| daemon tests `k191_failed_append`, `k129_dead_appender`, instrumented `efsd` and `efs-fuse` | PASS | PASS |

`test_session` passes on intel2 under both; it crashes only in the Mac harness used for unit checks (not investigated).

The Python source-slicing tests of this change build their own harness without a sanitizer and were not repeated here.

## First run (`87d4188e7`)

Host intel2, one machine, kernel 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15, 8 cores; local XFS under
`$HOME`; every cluster is three daemons (four in the live case) on loopback, TCP, buffered, default quota of the test
harness. Build of `87d4188e7`: `make -j8`, 5 warnings, the same lines as devel `b530741b8`.

| binary | sha256 |
|---|---|
| `efsd` | `2dd59829ab1dccc2ba73f6341c8a7930eff910a6dbfd1afd4f780eaeb162b6a7` |
| `efs-fuse` | `562b4c047978890e0741fe259d0c07f85356f6c75ff84b5174ae45d4ffcf982e` |
| `libefs.a` | `cb617aa556e6b01ca3f4a06d66a51bdfc996e6430100d171ac989e3eaf6469e5` |
| `tests/faults/efsd` | `c5e2ad7ed97b064aa81694e259d73b5a01191e67a0e54c0611479ef2ce7cf4c1` |
| `tests/faults/symlink-replay-client` | `727a38345a9ed24469a9c5108e6edeb537182f817951432f45c66cb14d892c52` |

| set | result |
|---|---|
| C tests: append cleanup, transaction, interleave, receipt, owned capture, publication stage, meta apply, txn (three), session fence guard, expiry, sim | 13 of 13 exit 0 |
| Python tests that name `csrc` | 238 of 238 exit 0 |
| Other source-reading tests | 30 of 30 exit 0; 3 cluster tests in that list not run (`k168_hint_down`, `k22_leader_admission`, `stage3_h_correlation`) |
| `k191_failed_append` (4 s), `k188_held_append` (`rewrite`, `cut`, all cases) | exit 0 |
| `k129_dead_appender` (31 s), `k129_idle_appender`, `k137_shared_append`, `k137_foreign_hold`, `k142_ordered_wait`, `k114_false_cut append` | exit 0 |
| `k121_late_truncate` (`fenced`, `session`), `k42_reap_owed`, `k54_member_down_fence` | exit 0 |
| `tests/live/gc_reclamation.py --session-append` | **FAIL**, stale test, see below |

The live case aborted at `tests/live/session_append.c:72`, on devel too: the helper expected a session `FINISH` to be
refused `BUSY` after the only touched shard had acknowledged. `FINISH` answers `OK` as soon as every touched shard has
(`finish_fence`, `src/meta/session.c`), and a reservation registers no shard but the inode's. The test was stale; the
`BUSY` check now comes before that acknowledgement (review runs below).

After that run one unit case was tightened (`staged_publication_keeps_range` admits its ticket first, so the late
`BUSY` is the stage `PREPARE`'s own); the file passes on the Mac and was not rerun on Linux. The new and changed
Python tests compile under Python 3.9.6 on the Mac; intel2 ran them on 3.12.15 only.

On the Mac the 11 other catalogued append tests (`scripts/tests_for.py` for the changed parts) exit 0. Removing the
second staged-publication check makes `staged_publication_keeps_range` fail.

A first run of `3237c2b34` (before the staged-publication fix) on the same host passed the same sets; its C list
named `test_txn_batch_apply`, which is a Python test, and reported it as a build failure.

Raw logs, outside Git: `~/efs-artifacts/k191-append-release-20261128/` on the Mac (`k191-all.tgz`
`e09302e2c1fca8a4c2539ab33e5666a0f815999598a25f624a849df3ae12510e`, `k191-logs.tgz`
`827981ae3587f116ce51696fe9ec7b6fed930ac1e771ac048e1f447272395708`; review runs `k191-review.tgz`
`06b39b1f8bcf64adbc99da4559bc3eb43982d3f5859cdfe9634f9ddb0ba85a52`; merged head `k191-merged.tgz`
`db4d66a36916702f3210468f41aa52ed78e44de0f665366b12cca31c86883c01`; `17f4f42d6` `k191-wave153.tgz`
`f9a4aced40e4404503c190158d8bfc0d163958f0f2df303ecdfee478e43390fd`, its console `wave153-run.out`
`ae3934556dfaceb41732978f381c4ba48f4c0dbcd57d5c73c345d7bf3d230cea`, the abandon lines of its failover runs
`k191-wave153-abandon.tgz` `3e4064d2e70cdbee0d8e7e72ded63acbd6d758f89e0f8cfbf21053c5c406b391`; `e25e0fc7a`
`k191-wave154.tgz` `1cdaa5378b044de640025d71132516b57d77fff2b33cb16bc946d127ecc9cb9d` (head and devel control, the
three-call scratch copy and its log), `wave154-run.out`
`8100c1aeb3f7fb6a8cc9fb378570e3a7727b3dd03f31cc49d5991b437f378dbe`, `k191-wave154-abandon.tgz`
`f7b3bf05d0edf943c1b8104a95b7c7cbc0291cbb431a3a58d21cbcbf4912c5fb`, run scripts `wave154-drivers.tgz`
`5fd1e06a7619147d3694965b724120af1f203a09f745b51e45b972a505cdfe9a`; `SHA256SUMS` beside them). The work directory on intel2 is removed.

## Baseline

On devel `b530741b8`, same host, with this branch's two tests copied in:

- `test_k191_failed_append.py` FAIL: `stat()` on both mounts 262,144 bytes, want 131,072; the other mount read
  393,216 bytes, zeros in [131072, 262144).
- `test_k129_dead_appender.py` FAIL: size after the fence 16,384, want 8,192.

On the Mac, `tests/test_append_cleanup.c` fails on devel in `abandoned_lost_reply`, `fenced_lost_reply`,
`fenced_rows_highest_first`, `abandon_order`, `release_applied_twice` and `old_identity_new_row`;
`tests/test_k191_close_step.py` fails against devel's `raft_host.c` (`EFS_RAFT_HOST_SOURCE`). On `3237c2b34`, the
first version of this change, `staged_publication_keeps_range` fails: a release went ahead under a staged
publication.

## Reproduce

Linux with FUSE 3 and libibverbs headers, any host with about 10 GiB free. The cluster tests start their own daemons
on loopback and remove their directories.

```bash
make -j8 efsd efs-fuse efs-mgmt libefs.a tests/faults/efsd tests/faults/symlink-replay-client
```

```bash
for t in test_append_cleanup test_append_transaction test_append_interleave test_append_receipt test_pub_stage; do make tests/$t && ./tests/$t || break; done
```

```bash
for t in test_k191_close_step test_k191_failed_append test_k129_dead_appender; do python3 tests/$t.py || break; done
```

The live cases take two scratch directories and four loopback ports from `--port`; they keep their directories, which
are removed by hand afterwards. The deferred-close case's stopped stores are read with the helper it builds,
`<root>/gc-*/close-step inspect <root>/gc-*/n1/mdraft/kv 4097`.

```bash
python3 tests/live/gc_reclamation.py --session-append --port 18860 --root "$PWD/g1" --root "$PWD/g2"
```

```bash
python3 tests/live/gc_reclamation.py --deferred-close --port 18870 --root "$PWD/g3" --root "$PWD/g4"
```

The lost-reply failover runs need a fault build, made in its own clean tree (objects are not rebuilt for a changed
flag); the others a plain one.

```bash
make -j8 EFS_FAULTS=1 efsd efs-fuse efs-mgmt && python3 tests/live/append_failover.py --rel . --root "$PWD/fo-lost" --port 18820 --records 4000 --writers 4 --peer-writers 1 --lose-reserve-every 211 --lose-reserve-max 8 --failover step-down --interval 4 --first-event 3
```

The other runs: `--records 2000 … --lose-reserve-every 97 --lose-reserve-max 4` without `--failover`; step-down is
`--records 4000 --writers 4 --failover step-down --interval 4 --first-event 3`; kill is
`--records 4000 --writers 4 --failover kill --interval 12 --first-event 5 --down 3`.

The two smoke functions, sourced from the committed script, against three local daemons (a built tree, an empty
directory):

```bash
bash scripts/evidence/k191/fence_smoke.sh "$PWD" "$PWD/fence-run"
```

```bash
EFS_SAN_ONLY="meta_apply append_transaction session" EFS_SAN_LOGDIR="$PWD/san" bash tests/sanitizer_check.sh tsan
```

Unlisted binaries and daemon tests run from the built tree (`san/build`) with `EFS_SAN_LIST=<file of name|command>`;
`asan` the same. The leak control, in a clean tree of the commit under test:

```bash
make -j8 CC=gcc EXTRA_DEFS="-fsanitize=address,undefined -fno-omit-frame-pointer -march=x86-64-v3 -mtune=generic" LDFLAGS="-lpthread -lm -ldl -libverbs -fsanitize=address,undefined" tests/test_pub_stage && ASAN_OPTIONS=detect_leaks=1 ./tests/test_pub_stage
```

## Open points of the review, not verified

Raised by the static review of `c3fb8b7d2`; neither traced nor run:

- whether a publication stage on a lane that was not active at the check is refused after the second scan of staged
  publications;
- `host_publication_command_valid` (`src/server/raft_host.c`);
- the session check of `publish_ticketed` (`src/meta/meta_apply/publish.c`) at commit.

## Limits and gates not run

NOTRUN: full gate, gcc 11 frames, RDMA, 6 and 9 member clusters, the whole of `tests/stress/raft_host_smoke.sh`, a live
close step of any owner (the deferred-close case stops before it completes a row; `test_k191_close_step.py` covers only
its routing), a run under Python 3.9, K176's own C and cluster tests on this head, a failover run over 4,000
records that finishes.
