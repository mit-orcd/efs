# Four tests red on devel (Dec 8 2026)

Purpose: a red `make test` blocks every gate. Four tests failed on devel whatever branch was measured. Verdict: all four have a cause and a fix on `claude/devel-red-tests`; red before and green after on amd; VERIFY and landing owed to the coordinator. No limit, budget, bound or timeout changed.

Tested: base devel `24f03f0a5`, head `e2dbda5af` (code commits `b101a10b6`, `7c9b46ae8`, `5740df63c`, `1980492be`, `e2dbda5af`). The eight-at-once counts for k129 and `readindex`, and `make -i test`, ran before `e2dbda5af`, which only adds the mount subtype to the fixture. Builds are the Makefile's own on each host from a `git archive` of the commit.

Environment: amd (32 cores, Ubuntu, gcc 15.2.0, Python 3.14, ext4 home, a logged-in desktop session; three local members per test cluster, transport auto on soft RoCE `rxe0` for K122, TCP for k129, FUSE buffered, `TMPDIR=$HOME/devred/tmp`); fcstor005 (gcc 11.5.0, Python 3.9.25) for the compiler and syntax checks.

## What was wrong

| Test | Application-visible effect | Cause | Fix | Before (devel) | After |
| --- | --- | --- | --- | --- | --- |
| `test_txn_stack_frames.py` | none: a build limit | K218 (`36bff5d04`) put a 2 KB pending-receipt row on `res_cb`'s stack: 12,976 B, limit 12,288 | the row lives in the heap accumulator `res_acc` | FAIL | PASS, 11,152 B (gcc 15), 11,216 B (gcc 11) |
| `test_readindex_pair.py` | none: the test | no product regression. The control must `abort()`; Ubuntu's core handler (apport) takes about 1 s per abort, one at a time, on top of the control's own 2 s wait | the two aborting controls leave through a `SIGABRT` handler | 8 at once: 39 of 48 FAIL | 48 of 48 PASS |
| `test_k122_retained.py` (late-live) | none: the test's precondition | the host's desktop reached into the test mount: `gvfsd-trash` `stat()`s new files, `localsearch-3` `open()`s, reads and `close()`s them. Either, overlapping the `close()`, ends the K122 retention, so "release retains unknown FLUSH" is never logged | fixture: mounts are `fsname=none,subtype=efs-fuse`, the cluster directory holds `.trackerignore` | 8 at once: 17 of 32 FAIL | 32 of 32 PASS (again on `e2dbda5af`); late-dead, unlink-before, unlink-after PASS once each |
| `test_k129_dead_appender.py` | none for a mounted client: the `efs-mgmt raft-append` tool | the command did not follow `NOT_PRIMARY`; under load the group leader leaves member 1 (`status=7`) | it follows the leader hint with the same operation id, as `raft-append-holders` does; the test now sends to members 2 and 3 | 8 at once: 1 of 24 FAIL; the new test against the old binary FAILs alone | 24 of 24 PASS |

Evidence for K122: in 13 of the 17 failing runs the mount's request log shows a `GETATTR` or `OPEN` of the test's inode by the desktop processes between the held `FLUSH` and its reply; in the other 4 `gvfsd-trash` sent a `GETATTR` in the same millisecond as the `FLUSH` (inferred: still admitted when the `FLUSH` began). `close()` still returned `EIO`, and the following `RELEASE` published the bytes and gave the delegation back. With `fsname=none` alone `gvfsd-trash` left the logs and 1 of 32 failed, by the indexer.

On demand, with the fixed fixture (no desktop request reaches the mount): one `stat()` by another process while the `close()` is held fails the test 3 of 3, one `open()` 3 of 3, neither passes 3 of 3. The lines: `efs_metadata_begin` zeroes `flush_cookie` when a metadata read borrows the exclusive file, and `efs_delegation_flush_begin` takes no cookie while a request is admitted; an `open()` breaks the single-handle condition.

`readindex` ran 30 of 30 alone on a quiet amd. apport handles one core at a time for the whole host, so other sessions' aborting tests queue ahead of the control; this is the likely source of the reported 8 of 30.

## Suite results

- `make -i test` on amd: devel has 3 ignored errors (`res_cb` 12,976 B; `test_k90_unmount_enospc` unmount `EBUSY` and an `ENOSPC` assertion under `test-stop-control`), the head (`1980492be`) has none. `k90` passing is one run, not a claimed fix.
- fcstor005: the frame test, `test_readindex_pair` and `py_compile` of the three changed Python files under 3.9 PASS.
- Mac: `test_readindex_pair` stops at the ASan probe on devel and head alike; with `EFS_LEAK_WRAP=env` it passes, controls included.
- `make -i test-long` on amd (`e2dbda5af` code), beside another session's gate for part of the run: 3 failures, none new. Each rerun alone five times:

| Test | devel failed | head failed |
| --- | --- | --- |
| `test_k42_peer_stop_open` (`fusermount3 -u` busy) | 1 of 5 | 0 of 5 |
| `test_stop_progress` (`fusermount3 -u` busy) | 5 of 5 | 4 of 5 |
| `test_k152_double_stale` ("no third REPORT") | 5 of 5 | 5 of 5 |

- `make k122-retained-cleanup-check` (the K122 `free` case) PASS on the head. `test-long` has no full devel run to compare.

## Reproduction

On a Linux host with FUSE, in a tree of the commit, `make -j16 all tests/faults/efsd tests/test_put_ticket tests/test_session`, then:

```bash
python3 tests/test_txn_stack_frames.py
```

Eight copies at once, for any of the other three (K122 with `K122_RETAINED_CASE=late-live` in the environment):

```bash
for k in $(seq 8); do python3 tests/test_readindex_pair.py > run-$k.log 2>&1 & done; wait
```

The readindex failure needs apport as `core_pattern`; the K122 one needs a desktop session indexing the directory that holds `TMPDIR`. Rounds: 6 (readindex), 4 (K122), 3 (k129). Cleanup: the tests stop their own members and mounts; remove `TMPDIR`.

## Limits

- Open for the coordinator: another process's `stat()` or `open()` ending the retention of an unknown `close()` outcome is the client's rule and is not changed here. What happens if the publication at `RELEASE` then also fails was not tested.
- Tests that mount without `k33_daemons` still see the desktop processes.
