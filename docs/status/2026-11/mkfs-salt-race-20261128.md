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

The test is `tests/test_mkfs_salt_race.py`, written by the test follow-ups session: three members form, group
leadership moves to node 1, and eight `efs-mgmt raft-mkfs` requests reach node 1 at once. All must answer 0. It
proves the ordering only under ThreadSanitizer.

- Source: `b530741b8` plus `src/server/raft_host.c` (sha256 `c856b8ac9b8008b2…`, unchanged since `5cdc217c0`),
  `tests/test_mkfs_salt_race.py` (`23f88895d1d43fd4…`) and `tests/sanitizer_check.sh` (`e150acdb6d4814c8…`).
  "Before" is the same tree with `raft_host.c` of `b530741b8` (`e5fdd59a7f6b3ff7…`); its TSan `efsd` BuildId is
  `e534d18b0c04a1385156d3988cf7d3dd109969e1`. Plain build of the fixed tree: `efsd` `cff1dee793195258…`,
  `tests/faults/efsd` `13d8ed1876cf6f15…`, 5 warnings (same set as `b530741b8`, compared in the first run).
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
| Before, TSan, 11 runs | 11 FAIL, 2 or 3 reports each: every run one or two on `salt` and one on `mb_g2_copied` |
| After, TSan, 11 runs | 11 PASS, 0 reports |
| After, plain, 8 runs | 8 PASS, 3.4 to 3.6 s |
| After, plain, `test_w153_formation`, `test_k33_join_retry`, `test_k110_barrier_history` (devel's) | PASS, once each (first run) |
| Source-slicing tests of the touched functions, Mac | PASS |

An earlier test of this branch (requests while the member formed by itself) also failed before and passed after, but
one plain run in several took 22 s through the first item under "Seen, not changed"; it was replaced.

## Limits

- The reported pairs are between request threads. The finding's own pair (member thread writes `salt`, request thread
  reads) did not appear on intel2; the member thread appeared only against a request on `mb_g2_copied`, and only with
  the earlier test. All use the same changed accesses.
- The reproducer of the finding (`test_k110_barrier_history.py` at `6317f904b`) passed under TSan on intel2 before
  (2 runs) and after (3 runs). gcc 11 on node9900 NOTRUN.
- Not run: `make test`, `make test-long`, the whole TSan and ASan lists.

## Seen, not changed

- `raft-mkfs` that reaches a member while it forms can wait the full 20 s and exit 1 with `UNFORMED` although that
  member recorded the formation milliseconds later: the wait polls readiness to propose and never looks at `formed`.
- A refused `raft-mkfs` reply carries the member's boot value as `salt`, not the committed one.
- The start-up log line reads `formed` and `hosted` without ordering (not reported in these runs).

Logs (outside Git): `~/efs-artifacts/mkfs-salt-race-20261128/` (`SHA256SUMS`): `salt-logs.tgz` `8e0b5236817f8797…` (earlier
test), `salt2-logs.tgz` `8a72ef69538e050a…` (this test). The host's run directories were removed.
