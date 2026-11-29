# Read path against a second client: K187, K195, own bytes on a cache hit (Nov 29 2026)

Verdict: **PASS** for the branch's runs below on one host; gate, review and a combined run with K201 are **NOTRUN**.
Items: [K187](../k/K187.md), [K195](../k/K195.md), [K200](../k/K200.md) (note only, one run), and one defect with no row
yet. All are two mounts of one cluster.
The split of one large `read()` ([K186](../k/K186.md)) is not changed: [options](k186-read-split-design-20261129.md).

## In POSIX terms

- K187: `read()` on a descriptor held open returned end of file at the old size after another client's `fsync()`ed
  append. Now the appended bytes, once the last size request is 200 ms old.
- K195: with an unflushed write of its own, `pread()` returned the old length after another client's truncate while
  `stat()` reported the new one. Now both give the new length.
- No row yet: after another client wrote the same range, a later `pread()` longer than this client's own unflushed
  `pwrite()` returned the other client's bytes there. Now this client's own.
- K200 run (devel behaviour, not changed): A `flock`s or `fcntl`-locks, `pwrite()`s, unlocks; B locks, reads the old
  bytes, writes, `fsync()`s; A `fsync()`s; a third mount reads A's bytes. Unlock publishes nothing.

## Source, build, environment

- Fix: `9c89c6817` on `claude/read-two-clients-531a24` (later commits: budget rows, graph, this page and scripts).
  Before: `fea6134da` plus the new tests.
- sha256 prefixes, fix: `efs-fuse` `a1f9f16a`, `efsd` (fault build) `9d48a1f2`, `efs-mgmt` `f0e519b9`,
  `mapttl-client` `7336424e`. Before: `efs-fuse` `422d8f1e`, `efsd` `2cc60955`, `efs-mgmt` `943468bf`.
- intel1: 8 cores, kernel 6.12.0-211.67.1.el10_2.x86_64, gcc 14.3.1, Python 3.12.15. 3 members on loopback TCP, test
  fixture stores of `tests/k33_daemons.py` under `$HOME`, FUSE direct I/O, ports 18700 to 18799.

## Run

From the branch on the Mac, then on the host. `gate_ports.py` uses 18900 to 18999; this run used a host copy with the
two numbers changed to 18700 and 18799.

```bash
git archive 9c89c6817 | ssh intel1 'mkdir -p ~/efs-read2/fix && tar -x -C ~/efs-read2/fix'
```

```bash
make -j8 tests/faults/efsd efs-fuse efs-mgmt tests/faults/mapttl-client libefs.a
```

```bash
python3 scripts/evidence/k185/gate_ports.py tests/test_k187_held_read_grow.py
```

The same form runs `tests/test_k195_read_unflushed_truncate.py`, `tests/test_read_own_bytes.py`,
`tests/test_k185_read_truncate.py`, `tests/test_k188_flush_after_truncate.py`, `tests/test_k188_held_append.py`,
[`lock_order.py`](../../../scripts/evidence/read-two-clients/lock_order.py) and
[`posix2_local.py`](../../../scripts/evidence/read-two-clients/posix2_local.py) (from the root of the built tree).

```bash
EFS_SAN_ONLY="client_memory inode_lock_stripes k170_open_flush" bash tests/sanitizer_check.sh asan
```

Cleanup: remove `~/efs-read2`.

## Results

| What | Before | Fix |
| --- | --- | --- |
| `test_k187_held_read_grow` | FAIL: after 5 s still 0 bytes, want 100000 | PASS, 3 of 3 (5.6 to 6.9 s) |
| `test_k195_read_unflushed_truncate` | FAIL 8 of 8 (1048576 bytes read) | PASS 8 of 8, 3 runs (6.3 to 7.3 s); 6 of 8 without `748aba1af` |
| `test_read_own_bytes` | FAIL 4 of 4 | PASS 4 of 4, 3 runs (5.5 to 6.6 s) |
| lock run | A's bytes, B read old under its lock | not run (no change touches unlock) |
| `posix_2client.py --local` | 72/72 | 72/72 |
| `test_k185_read_truncate`, two mounted `test_k188_*`, `test_k188_written_end` | not run | PASS |
| `read_truncate.py --parts grow,held,own` | not rerun | grow: old at +0 s, current from +1 s; K185 verdict PASS |
| 33 unit tests that read `read.c` or `ops.c` | not run | PASS |
| sanitizers | not run | ASan 3 of 3 PASS; TSan 1 of 1 (`k170_open_flush`; the other two are not in its list) |

## Limits and evidence

One host, loopback TCP, synchronous calls. No full gate, `make test`, gcc 11.5, Python 3.9 run, RDMA or load run;
the three new mounted tests have no sanitizer entry. A failed size request was exercised by unit stubs only.
Logs: Mac `/Users/mike/efs-artifacts/read-two-clients-20261129/`, sha256 of `SHA256SUMS`
`cafbdf1210a31f3c523327a0921e371e97e39cbe58612a9f80a5c817ad856050`. The host tree was removed.
