# K344: fsync() after 8 or more incarnations of a member (Dec 13)

For [K344](../k/K344.md) (State VERIFY, blocks alpha). Source: devel `e9240f91c` (before K363), and `7f8147418` (with K363) for the cell; the branch adds this page and the cell script, no source change.

**Verdict:** the daemon cell **PASS** on devel `e9240f91c` and `7f8147418`, **FAIL** (the expected red) on the commit before the fix. K110 `sigkill-8k` x5 on `e9240f91c`, before K363: **PASS**, 5 of 5, no data-loss finding.

## What was owed beyond `test_k36_recovery`

The row's line:

> Owed: The ruled fix (the restarted member verifies and syncs unproven fragments) with a red-before of 8+ incarnations of one root; then K110 sigkill-8k x5 on intel2.

| part | state before today |
| --- | --- |
| The fix | merged (wave 447) |
| Prove path on real daemons | covered by `tests/test_k36_recovery.py` (wave 563): a crashed run's fragment is verified, a damaged one refused |
| Ring eviction (more than 7 earlier incarnations) | covered only with stubbed members: `test_ring_depth` in `tests/test_data_commit.c` (in the fast gate). `test_k36_recovery` restarts node 3 three times before its prove step, inside the 7-entry ring |
| Red-before of 8+ incarnations on real daemons | **owed**: the cell below |
| K110 `sigkill-8k` x5 | 7 runs passed on the fix branch (row, Disposition); repeated below on devel |

## The cell

`scripts/evidence/k344/incarnations.py`: three private `efsd` members and one `efs-fuse` mount over TCP loopback. A writer holds one descriptor, writes 1 MiB with all members up, then members 2 and 3 are each SIGKILLed and restarted 9 times, one down at a time, with 64 KiB written while each is down and 64 KiB after it verified. No `fsync()` before the end. Both members end at incarnation 10, so their barrier rings no longer hold the incarnation that acknowledged the first 1 MiB. Then `close()`, `fsync()` on two fresh `O_WRONLY|O_APPEND` descriptors, and a read through a new mount.

Host efs2 (aarch64, Fedora 42, 4 CPUs, 1 GB), stores on `/data1` (XFS), buffered I/O, private libfuse 3.18.3, 1 GiB quota per member. About 20 s per run.

| build | runs | `close()` | `fsync()` | cold read | DATA_PROVE / history |
| --- | --- | --- | --- | --- | --- |
| `49b127718` (before the fix) | 3 | 0 | -1 `EIO`, again `EIO` (3 of 3) | 3,407,872 bytes, exact | no DATA_PROVE; 33, 37, 34 fragments "lost" |
| `e9240f91c` (devel) | 3 | 0 | 0, 0 (3 of 3) | 3,407,872 bytes, exact | 28, 40 and 40 fragments proven by verification, 0 absent |

The fourth arm, `7f8147418` (devel with K363), passed 3 of 3 with the same script: `close()` 0, `fsync()` 0 and 0, cold read 3,407,872 bytes exact, fragments proven by verification and none absent.

In POSIX terms: before the fix `fsync()` reports `EIO` for data that is stored and reads back exact through a new mount; a caller that trusts it may discard good data. On devel `fsync()` returns 0 after the restarted members verified and synced those fragments.

Reproduce, in a tree built with `make efsd efs-fuse efs-mgmt tests/faults/efsd` (the red needs the same script and a tree of `49b127718`, both as `git archive` copies):

```bash
EFS_STORE_ROOT=$PWD TMPDIR=$PWD python3 -u scripts/evidence/k344/incarnations.py /path/to/built/tree
```

`EFS_STORE_ROOT` and `TMPDIR`: a fresh directory on a disk. Exit 0 is PASS; daemons and mounts are stopped on exit. Remove the directory afterwards.

## K110 `sigkill-8k` x5 on intel2

intel2 (x86_64, Rocky 10.3, 8 CPUs, 15 GB), stores on `/data1` (XFS), three members on loopback TCP, buffered I/O, private libfuse 3.18.3, 8 GiB quota, default `--down 5` kills. Built on intel2 with `make EFS_FUSE_PREFIX=/data1/efs/libfuse/3.18.3` from a `git archive` of `e9240f91c` (intel1, its build host, was held by another session). Five runs one after another, each in a fresh directory:

```bash
python3 -u tests/live/append_failover.py --root $R/run --port 19500 --rel $S --records 8000 --writers 4 --failover kill --interval 4 --first-event 3 --down 5 --post-fsync
```

`$S` is the built tree, `$R` a fresh directory under `/data1/efs/runs`; ports 19501 to 19503 must be free. The run directory can be removed once it passed.

| run | wall | kills | each writer's final `fsync()` | slowest `fsync()` | proven by history / verification / lost |
| --- | --- | --- | --- | --- | --- |
| 1 | 429 s | 35 | 0 | 1.7 s | 529 / 388 / 0 |
| 2 | 466 s | 38 | 0 | 1.9 s | 475 / 409 / 0 |
| 3 | 430 s | 35 | 0 | 2.1 s | 559 / 340 / 0 |
| 4 | 429 s | 35 | 0 | 1.2 s | 785 / 551 / 0 |
| 5 | 503 s | 41 | 0 | 2.8 s | 487 / 458 / 0 |

In every run: no write returned an error; `fsync()` on a further fresh descriptor after recovery and after the warm reads returned 0; the file read back through the writing mount, a peer mount and a cold mount was 32,768,000 bytes with all 8,000 records once, no holes, the same SHA-256 in all three views; verdict PASS. Logs: `/data1/efs/logs/e9240f91c2cf/k344i-k110` on intel2.

## `make -i test` and `make -i test-long`, head against devel

efs2 (1 GiB VM, XFS `/data1`, soft RoCE `rxe0`), this branch's page and script on top of `e9240f91c`, against devel `e9240f91c`, each from `git archive`, `make -i -j2 EFS_FUSE_PREFIX=/data1/efs/libfuse/3.18.3`, head first. The head adds only docs and `scripts/evidence/k344/incarnations.py`: no source, test or Makefile line differs (all 1,695 tracked files under `src`, `include`, `tests` and `Makefile` compared identical on the host). Every `(ignored)` line was compared, aborts and signals included; all are `Error 1`.

`test` fails 2 commands on head and 1 on devel; `test-long` fails 26 on each, 23 of them in both. Devel only: `test_k205_prepare_stopped`, `test_k205_utimens_stopped`, `test_k106_accept_starved handover`. Head only, each rerun alone in both trees:

| head-only failure | in the full run | alone, head | alone, devel |
| --- | --- | --- | --- |
| `test_rdma_segmented churn` | RDMA setup failed | 1 of 5 failed | 4 of 5 failed |
| `test_k122_same_chunk 4k-disjoint` | longest call 1.03 s, bound 1.00 s | 0 of 5 failed | 0 of 5 failed |
| `test_k192_mknod_burst` | burst not done in 25 s | 0 of 2 failed | 0 of 2 failed |
| `test_report_stepdown` | write 3.72 s, bound 3.0 s | 1 of 3 failed (3.44 s) | 0 of 3 failed |

With no source difference, these are timing and soft-RoCE results of this VM. The first head rerun of `report_stepdown` (the 3.44 s one) started while a FUSE process left from a stopped rerun was still alive, with its daemons already stopped and its mount gone. `test_report_stepdown` also passed in devel's full run, so it failed 2 of 4 runs from the head tree and 0 of 4 from devel. Logs: `/data1/efs/logs/k344i-tests` on efs2.

## Limits

- TCP only; no RDMA run.
- K110 and `make -i test` / `test-long` ran on `e9240f91c`, before K363. Only the cell ran with K363, which changes the fragment checksum that DATA_PROVE compares.
- The cell has no damaged fragment; `test_k36_recovery` and `test_store_durability` cover the refusals.
