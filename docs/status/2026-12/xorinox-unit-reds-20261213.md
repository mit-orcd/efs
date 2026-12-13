# Two unit tests red on xorinox

Dec 13. Follow-up to the Linux run of [K342](k342-eio-cause-20261213.md). Both are test
defects; no product or driver code changed. Verdict: PASS (head has no failing command in
`make -i test`).

Head `1560b58001fb` (the two test fixes) against its parent, devel `7c7cb5cdc488`. xorinox:
Rocky 10.3, kernel 6.12.0-264.22.1.el10_3, XFS on `/data1` (16 allocation groups, 4096-byte
blocks, 512-byte inodes, SELinux enforcing), libfuse 3.18.3 (`io_uring=no`), Python 3.12.16.
No mounts, no RDMA.

## `tests/test_candidate_run.py`

`test_tmp_itself_is_never_a_root` failed (`AssertionError: 2 != 1`) when `TMPDIR` is under
`/data1/efs/runs`, which is where test hosts put it. The test made its output directory under
`TMPDIR`, and `own_roots()` rightly returns a second root there, the matching
`/data1/efs/mounts/...` directory. The driver is correct; the case now uses literal paths.
The test was already in `make test` with a budgets row. On the Mac `TMPDIR` is never under
`/data1`, so it passed.

Devel: 1 of 61 cases red with `TMPDIR` under `/data1/efs/runs`, 61 pass with it unset. Head: 61
pass both ways.

## `tests/test_soak_store_usage.py`

The churn case failed with `12288 != 8192`: 13 passes and 17 failures in 30 runs on devel, 30
of 30 passes on head.

The two numbers are one directory at two times. The walker sizes the store directory while it
still holds nine entries; the test sized it after eight were deleted. 8192 is the kept file,
and the other 4096 is a directory block that XFS frees again.

Whether nine entries need a block differs from run to run because each run's temporary
directory lands in a different XFS allocation group. In 400 directories (`dirblk.py`):

| Allocation group | Directory, parent or child inode number at or above 2^32 | Bytes with 9 entries | With 1 |
| --- | --- | --- | --- |
| 2, 5, 6 | none | 0 (inline, `st_size` 154) | 0 |
| 0 | parent | 4096 | 0 |
| 8 | directory and child | 4096 | 0 |
| 10, 12, 14 | all three | 4096 | 0 |

A block appeared exactly when one of those inode numbers needed more than 32 bits, in 5 of the
8 groups used (250 of 400). That XFS then stores every entry's inode number in 8 bytes, which
no longer fits inside the inode, is our reading of the on-disk format, not something measured.

The only users of this number are the soak's `store < 6 GiB` caps (`scripts/soak/monitor.py`,
`scripts/soak/distributed_profile.py`); nothing needs the directory's size exactly. The test
now takes the directory's size before the walk, so the comparison stays exact.

## `make -i test`

| Tree | Failing commands or cases |
| --- | --- |
| devel `7c7cb5cdc488` | `python3 tests/test_candidate_run.py` (`test_tmp_itself_is_never_a_root`), `python3 tests/test_soak_store_usage.py` (the churn case) |
| head `1560b58001fb` | none |

Failures are the sorted `ignored)`, `FAIL`, `ERROR` and `FAILED` lines of the log. Each run took
about 500 s, over the tracker's 300 s limit for xorinox (it may reboot); it did not.

## Reproduce

In a `git archive` copy of the tree on the host, with the store and temporary directories under
`/data1/efs/runs/<run>`:

```bash
export TMPDIR=/data1/efs/runs/<run>/tmp EFS_STORE_ROOT=/data1/efs/runs/<run>/store
make -j16 test-bins
make -i test > test.log 2>&1
grep -nE "ignored\)|^(FAIL|ERROR)|^FAILED" test.log
for i in $(seq 30); do python3 tests/test_soak_store_usage.py >/dev/null 2>&1 && echo pass || echo fail; done | sort | uniq -c
python3 scripts/evidence/xorinox-unit-reds/dirblk.py /data1/efs/runs/<run>
```

Remove `/data1/efs/runs/<run>` afterwards. Raw logs are not kept.
