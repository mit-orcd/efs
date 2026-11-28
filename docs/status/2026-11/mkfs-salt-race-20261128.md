# Two formations on one member: unordered `salt` and group-2 copy count (Nov 28)

Purpose: the wave 151 ThreadSanitizer gate (gcc 11, node9900) reported a data race in `efsd` on devel code, exposed
by the reworked `tests/test_k110_barrier_history.py`. Not a K row. Verdict: **PASS** on intel2 for the new gate entry
`mkfs_salt_race` (fails before, passes after). Full gates NOTRUN.

## What was wrong

No system call returns anything wrong: every writer stores the same committed salt. The defect is undefined
behaviour in `efsd` when the member thread (automatic formation) and a request thread (`efs-mgmt raft-mkfs`) run the
formation on one member, and a failed sanitizer gate.

| Field | Unordered accesses in `src/server/raft_host.c` at `b530741b8` |
|---|---|
| `h->salt` | written in `host_form`; read in `server_raft_host_mkfs` (twice), `host_form` (SALT step), `fill_txid`, `attach_replica`, the start-up log line |
| `h->mb_g2_copied` | written in `host_form`; read and written in `host_notice_pump` (member thread). Not in the original finding; the new test reported it |

Fix (`5cdc217c0`): acquire loads and release stores. Not `h->mu`: `fill_txid` issues ids on operation paths, and
`attach_replica` runs under `h->mu` while the writer did not take it. The SALT step uses `host_form`'s local copy.
The initial write in `server_raft_host_start` stays plain: no thread exists yet.

## Tested

- Source: `b530741b8` plus `src/server/raft_host.c` (sha256 `c856b8ac9b8008b2…`), `tests/test_mkfs_salt_race.py`
  (`67a9e8bb53cc018e…`) and `tests/sanitizer_check.sh` (`e06d1e62bfdcebdf…`), the blobs of `5cdc217c0`. "Before" is
  the same tree with `raft_host.c` of `b530741b8`; its TSan `efsd` BuildId is `d79acf057538a40909e798fd17bee5b700b2b22d`.
  Plain build of the fixed tree: `efsd` `65b7c13727facd98…`, `tests/faults/efsd` `2df7a56f14118c27…`, warnings
  identical to `b530741b8` (5).
- Host: intel2, Linux 6.12.0-211.67.1.el10_2, gcc 14.3.1, Python 3.12.15. Three members on loopback TCP, private
  stores of 1G quota, no mount, no RDMA.

```bash
EFS_SAN_ONLY=mkfs_salt_race bash tests/sanitizer_check.sh tsan
```

For reruns add `EFS_SAN_LOGDIR=<dir>` and then `EFS_SAN_BUILD=<dir>/build`. Plain: `make efsd efs-mgmt
tests/faults/efsd`, then `python3 tests/test_mkfs_salt_race.py`. On intel2 a `sitecustomize.py` on `PYTHONPATH` kept
the test's ports in 18800-18899. The test stops its daemons; its stores stay under `$TMPDIR` for removal.

| Run | Result |
|---|---|
| Before, TSan, 8 runs | 8 FAIL, 2 to 5 reports each, every run at least one naming a `salt` line |
| After, TSan, 8 runs | 8 PASS, 0 reports |
| After, plain, 8 runs | 8 PASS: seven in 3.3 to 4.5 s, one in 22.1 s |
| After, plain, `test_w153_formation`, `test_k33_join_retry`, `test_k110_barrier_history` (devel's) | PASS, once each |
| Source-slicing tests of the touched functions, Mac | PASS |

Two earlier forms of the test (requests to all members, from the first listen or from the first automatic formation)
also failed before (5 of 5, 4 of 4) and the second passed after (9 of 9).

## Limits

- The reported `salt` pairs are between two request threads. The finding's own pair (member thread writes, request
  thread reads) did not appear on intel2, also with report suppression off; the member thread appeared only against a
  request on `mb_g2_copied`. Both pairs use the same changed accesses.
- The reproducer of the finding (`test_k110_barrier_history.py` at `6317f904b`) passed under TSan on intel2 before
  (2 runs) and after (3 runs). gcc 11 on node9900 NOTRUN.
- Not run: `make test`, `make test-long`, the whole TSan and ASan lists.

## Seen, not changed

- `raft-mkfs` that reaches a member while it forms can wait the full 20 s and exit 1 with `UNFORMED` although that
  member recorded the formation milliseconds later: the wait polls readiness to propose and never looks at `formed`.
- A refused `raft-mkfs` reply carries the member's boot value as `salt`, not the committed one.
- The start-up log line reads `formed` and `hosted` without ordering (not reported in these runs).

Logs (outside Git): `~/efs-artifacts/mkfs-salt-race-20261128/salt-logs.tgz`, sha256
`8e0b5236817f8797…`; full value in `SHA256SUMS` beside it. The host's run directory was removed.
