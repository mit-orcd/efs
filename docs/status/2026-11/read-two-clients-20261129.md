# Read path against a second client: K187, K195, own bytes on a cache hit (Nov 29 2026)

Verdict: **PASS** for the branch's runs below on one host; gate, review and a combined run with K201 are **NOTRUN**.
Items: [K187](../k/K187.md), [K195](../k/K195.md), [K200](../k/K200.md) (note only, one run), and one defect with no row
yet. All are two mounts of one cluster.
The split of one large `read()` ([K186](../k/K186.md)) is not changed: [options](k186-read-split-design-20261129.md).

## In POSIX terms

- K187: `read()` on a descriptor held open returned end of file at the old size after another client's `fsync()`ed
  append. Now the appended bytes, once the last size request is 200 ms old. If that request fails, the short read or
  end of file is returned as before (no new error).
- K195: with an unflushed write of its own, `pread()` returned the old length after another client's truncate while
  `stat()` reported the new one. Now both give the new length. If the size cannot be asked, `read()` fails with
  `EIO`.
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

## After the static review (`fddeb429f`, devel `4e872f068` merged)

Changed: a failed size request keeps the cached answer (it returned `EIO` or `EBUSY` on an unchanged file); the three
mounted tests no longer sleep: mount B is `tests/faults/mapttl-client` with `EFS_FAULT_MAP_TTL_MS=0` (existing test
client), so each case judges its first read. The 200 ms age itself is covered by `tests/test_k185_read.py`.

When K195 applies (another client truncated the file and this one holds unpublished data) and its size request fails,
`read()` fails (a removed file excepted) where devel returned old bytes. Later ruling: always `EIO`, see below.

Same host and form of commands; devel `4e872f068` with the three new tests copied in, `b14840deb` (before the review
fix), and `fddeb429f`. sha256 prefixes `efs-fuse` / `efsd` / `efs-mgmt` / `mapttl-client`: devel `8d5a455a` /
`3c62b5f6` / `f0d551a7` / `85dc6ca1`, `b14840deb` `db930f3e` / `004d1b7d` / `70a68cb6` / `0ab1a652`, `fddeb429f`
`f48ce3ab` / `acc596c9` / `78f853ce` / `05be3ff9`.

| What | devel `4e872f068` | `fddeb429f` |
| --- | --- | --- |
| `test_k187_held_read_grow` | FAIL: first read 0 bytes, want 100000 | PASS 3 of 3 (5.5 to 6.0 s) |
| `test_k195_read_unflushed_truncate` | FAIL 8 of 8 | PASS 3 of 3 (5.2 to 6.1 s) |
| `test_read_own_bytes` | FAIL 4 of 4 | PASS 3 of 3 (5.1 to 5.4 s) |
| `test_k185_read_truncate`, two mounted `test_k188_*`, `test_k188_written_end` | not run | PASS |
| 33 unit tests that read `read.c` or `ops.c` | not run | PASS |
| `posix_2client.py --local` | not rerun | 72/72 |
| ASan, the three entries; TSan `k170_open_flush` | not run | PASS |

[`eof_noquorum.py`](../../../scripts/evidence/read-two-clients/eof_noquorum.py): one mount holds a file open, two of
three members are stopped, then `read()` at the end (twice) and `fstat()`.

| Build | `read()` at end, quorum lost | `fstat()` |
| --- | --- | --- |
| devel `4e872f068` | 0 bytes at once | size, after 16.0 s |
| `b14840deb` | `EBUSY` after 16.0 s | size, after 16.0 s |
| `fddeb429f` | 0 bytes, after 16.0 s, each read | size, after 16.0 s |

So the answer is devel's again, but a read at end of file now waits for the request deadline while metadata is
unreachable.

## `EIO` on K195, devel `199f48cd0` merged, one member down

- A failed K195 size request is now `EIO` whatever it met (`71f6573c2`; before, `EBUSY` and `EAGAIN` reached `read()`).
  `tests/test_k185_read.py` asserts it for a transport error, busy and try-again; not run on a mount. Not changed:
  `read()` still returns `EBUSY` when four read rounds in a row see the file move (the K185 rule), and a K195 reader
  reaches that if the size reply stays behind the newer truncate four times (unit stand-in only).
- intel1, `617dc46de` (wave 155 merged, before the `EIO` line): the three new tests 3 of 3 each (4.7 to 6.8 s),
  `test_k185_read_truncate`, two mounted `test_k188_*`, `test_k188_written_end`, `test_k191_failed_append`,
  `test_k129_dead_appender`, 37 unit tests, `posix_2client.py --local` 72/72, ASan 3 of 3, TSan 1 of 1: PASS. sha256
  prefixes `efs-fuse` `a9e58e73`, `efsd` `cd68630e`, `efs-mgmt` `d779e162`, `mapttl-client` `5e514e3c`,
  `symlink-replay-client` `a3063ded`.
- intel1, `66c6fac7c` (with the `EIO` line): 37 unit tests and the three new tests once each PASS. Same order:
  `94f9d98a`, `3df902c6`, `11dcafa8`, `8022ff99`, `51b89b04`. The sanitizers were not repeated.

[`eof_noquorum.py`](../../../scripts/evidence/read-two-clients/eof_noquorum.py) `stop1` and `hang1` (script of `fad740e25`,
build of `66c6fac7c`, same port wrapper as above), two runs each: three members, one stopped (`SIGTERM`) or hung
(`SIGSTOP`), member 1 (the one the mount dials) or 2, leading both metadata groups or neither, first call `read()` at
end of file or `fstat()`; 32 clusters. Every call returned 0 bytes or the right size.

| Member down | First call after, `read()` | First call after, `fstat()` | Later calls |
| --- | --- | --- | --- |
| stopped, led the groups | 0.05 to 1.65 s | 0.05 to 1.25 s | at most 0.002 s |
| hung, led the groups | 6.05 to 6.06 s | 6.06 s | at most 0.002 s |
| stopped or hung, led neither | at most 0.002 s | at most 0.002 s | at most 0.002 s |

So with one member down a `read()` at end of file waits only when that member led, once, as long as `fstat()` does on
this build; devel's read at end sends no request (by code, not rerun here). One reading thread; the two groups led by
different members was not measured.

Two members stopped, the same script without an argument, on this build: three reads 13.0, 17.5 and 18.6 s and `fstat()`
18.1 s, all answered (16.0 s each in the earlier run above).

## Cost while K195 applies

While a client holds unpublished data on a file and has seen a truncate epoch newer than its row, every read request
fences the file's mappings (which also clears the size stamp), sends one `GETATTR`, and pulls the mappings of its
chunks again instead of reusing them for 200 ms; a read that ends short sends a second `GETATTR`. It ends when the
client publishes. By code, not measured.

## Limits and evidence

The table under Results is the first build. One host, loopback TCP, synchronous calls. No full gate, `make test`,
gcc 11.5, Python 3.9 run, RDMA or load run; the three new mounted tests have no sanitizer entry. A failed size request
was exercised by the unit tests and the quorum run. Logs: Mac `/Users/mike/efs-artifacts/read-two-clients-20261129/`,
sha256 of `SHA256SUMS.review` (the rerun)
`496faab8bee3ace6fd511c4258039fa495e4482e5e8aa23e072f8f291eaa96cd`, of `SHA256SUMS.wave155` (the last section)
`3a7b9d74c82f8ec5c0c505c73ea272f0bdb59cb1fdc219e45aec8e40da93c152`, of `SHA256SUMS` (first build)
`cafbdf1210a31f3c523327a0921e371e97e39cbe58612a9f80a5c817ad856050`. The host trees were removed.
