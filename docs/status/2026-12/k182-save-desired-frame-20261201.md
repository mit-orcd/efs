# K182: the stack frame of `save_desired` with gcc 14 and 15 (Dec 1)

[K182](../k/K182.md). Earlier measurement: [Nov 29 page](../2026-11/k182-stack-frames-20261129.md).

**Verdict: PASS for the frame test with gcc 11.5.0 and 14.3.1 and for `make test` with gcc 15.2.1 (K182's owed gcc 15
run); gate hosts and `make test-all` NOTRUN.** Commit to reproduce from: `7fdf7c68a` (the fix on devel `59783a5de`). The
runs used the same fix before the branch was rebased, `36127c50e` (on devel `ad78727f5`, off the branch since); the two
do not differ in `src`, `include`, `tests`, `Makefile` or `scripts`.

## What failed

With gcc 14 and 15, `python3 tests/test_txn_stack_frames.py` (part of `make test`) refused devel since wave 202:
`save_desired` in `src/server/raft_host.c` had a frame of 8,256 bytes (8,240 on aarch64) against the default limit of
8,192. gcc 11 passes because it inlines the function into `server_raft_host_submit`, whose limit is 20,480. No system
call of an application is affected; the failure stops the build's test run.

The function runs for an operator's membership command (`efs-mgmt raft-change`): it writes the wanted voter set to
`mdraft/desired.<group>.tmp`, `fsync()`s it and `rename()`s it over `desired.<group>`.

## Change

`7fdf7c68a`: one of its two 4,096-byte path buffers is allocated instead (`path` stays on the stack). No limit is
changed. Same files written in the same order. One new outcome: if that allocation of about 4 KB fails, the command is
answered `EFS_ERR_NOMEM` and nothing on disk is changed. The `.tmp` name is no longer cut at 4,095 bytes; a path that
long now fails in `open()` and the command returns `EFS_ERR_IO` (by reading).

## Results

Devel is `ad78727f5` (wave 208). Frames in bytes, project `CFLAGS` with `-fstack-usage`.

| host, compiler | tree | frame test | `save_desired` | `server_raft_host_submit` |
| --- | --- | --- | --- | --- |
| `intel1`, x86-64, gcc 14.3.1 | devel | FAIL | 8,256 | 8,432 |
| `intel1`, x86-64, gcc 14.3.1 | fix | PASS | inlined | 8,432 |
| `fcstor006`, x86-64, gcc 11.5.0 | devel | PASS | inlined | 12,336 |
| `fcstor006`, x86-64, gcc 11.5.0 | fix | PASS | inlined | 8,576 |

VM `efs1`, aarch64, gcc 15.2.1, tree `36127c50e`: `make` rc 0, `make test` rc 0 in 557 s with the frame test's PASS
line; 14 `NOTRUN` lines (RDMA, the Memcheck gate, the allocator observer, the cluster stop and remount scripts). Before
the fix this command failed there on this test (`ef757c331`, [K205 page](k205-append-once-20261201.md)). `efsd`
`c69281b6b56c698e…`, `efs-fuse` `af4dcb94c9b8078e…`.

In each pair of full listings (every frame over 4,096 bytes in the six sources) one line differs: `save_desired` with
gcc 14, `server_raft_host_submit` with gcc 11. `load_desired` is 4,144 bytes in all four. A frame-test PASS includes
its two mutants (the transaction accumulator back on the stack, full-size cohort slots) being refused.

`intel1`, [`save_desired_check.py`](../../../scripts/evidence/k182/save_desired_check.py) (the function cut from the
source, ASan, UBSan, LSan): success writes the four bytes and leaves no `.tmp`; a failed allocation, `open()`, `write()`
(`ENOSPC`), `fsync()` (`EINVAL` on `/dev/null`) or `rename()`, and a missing directory, return the error with the old
file unchanged and no leak: PASS. The script holds the two mutants and runs them: no `unlink()` after a failed write or
rename and no `free()` are each refused (2 of 2; on `intel1`, Dec 1, from a tree of devel `05aab9b0c`'s `raft_host.c`).
Not covered: a short `write()` (fewer than four bytes), which no device here produces.

## Reproduce

Linux with gcc, from a tree of `7fdf7c68a` (for devel, the same tree with `59783a5de`'s `src/server/raft_host.c`; the
check script comes with the next commit):

```sh
make test    # gcc 15.2.1, with TMPDIR on a disk with room
python3 tests/test_txn_stack_frames.py
python3 tests/test_txn_stack_frames.py --print
python3 scripts/evidence/k182/save_desired_check.py
```

On `fcstor006` the flags need `EFS_FUSE_PREFIX=$HOME/efs-deps/libfuse`, and the tree was `6ede10a1e` unpacked with the
binary diff to the tested tree `36127c50e` (without `graphify-out`) applied. Raw logs outside Git,
`/Users/mike/efs-artifacts/k205-20261129/k182/`, SHA-256:

* `efs1-gcc15-maketest.tar.gz` `8b6dfcc4ef0e1e79dcc3b9a912ede8c58b05df1081af0355c27a5e735e1ff234`
* `fcstor006-gcc11-frames.tar.gz` `e01596c10e426151567d0b3b8263ce6964c87b174a2e80ecf44baba720d3d992`
* `intel1-gcc14-frames.tar.gz` `2b6e709370941b12e5179f74831148845491a866428d2188e67509b2716fe70a`

## Limits and what is owed

The failed-allocation and other failure cases ran only in the cut-out harness, not in a daemon. No cluster and no
membership change was run (`tests/live/raft_read_freshness.py` uses the command). The check script is not part of
`make test`. Not run: `make test-all`, the sanitizer lists, gate hosts.

By reading, not changed: `save_desired` does not `fsync()` the directory after its `rename()`, so a power loss may bring
back the earlier `desired.<group>`; whether anything repairs that was not checked.
