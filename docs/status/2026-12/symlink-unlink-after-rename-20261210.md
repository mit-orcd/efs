# unlink() fails with ENOENT on a symlink another mount has just renamed (Dec 10)

Reproduced, not fixed. Verdict: FAIL on devel `2e855776f`. Suspected from source in the [K290 design page](rename-forward-batch-design-20261210.md), section 2. K row to be opened by the coordinator.

## In POSIX terms

Two mounts, same directory `d`:

1. Mount A: `rename("d/old", "d/new")`, `old` a symlink, `new` absent. The call is still in progress.
2. Mount B: `lstat("d/new")` returns 0 (a symlink).
3. Mount B: `unlink("d/new")` returns -1 `ENOENT`. POSIX expects 0.
4. `rename()` then returns 0.

Afterwards the name stays: `readdir("d")` on mount B lists `new` and `lstat()` succeeds. With a regular file the same sequence works: `unlink()` waits for the rename to finish, returns 0 and the name is gone.

One mount alone cannot hit it: its kernel holds the directory lock until `rename()` returns.

## Results

| run | symlink: unlink() = ENOENT | regular file: unlink() failed |
| --- | --- | --- |
| rename held between DECIDE and RESOLVE (both groups led by one member) | 20 of 20 | 0 of 20 |
| no hold, group leaders on two members, host load 20 to 23 | 3 of 300 | 0 of 300 |
| no hold, the same, with `make -i test` also running | 19 of 1000 | 0 of 1000 |

`rename()` returned 0 in every round.

## Cause (read from the source; consistent with the runs, not traced in logs)

After DECIDE, reads see the new name by asking the transaction's coordinator, but apply reads plain rows until RESOLVE applies. A regular file with one link gets a guarded unlink entry, whose miss answers "victim moved" and the client retries. `host_ug_capture_own` guards only regular files, so a symlink's unlink goes unguarded: `efs_meta_apply_resolve` misses and `NOT_FOUND` reaches the caller (`src/meta/meta_apply/namespace.c`). Other non-regular files (FIFO, socket, device) take the same path by the source; not run.

## Reproduce

Environment: amd, user `efs`, three loopback members, TCP, FUSE, quota 1 GiB, stores under `/data1/efs/runs/slunlink`. Source: devel `2e855776f` plus the test-only hook `EFS_FAULT_RENAME_HOLD_DECIDED_FILE` (this branch; no product code changed).

```bash
make -j16 EFS_FAULTS=1 all tests/faults/efsd
```

```bash
python3 tests/test_symlink_unlink_after_rename.py
```

```bash
python3 tests/test_symlink_unlink_after_rename.py --natural 1000
```

Set `EFS_STORE_ROOT` and `TMPDIR` first. The first run is the red-before (about 1 minute). It is not in `make test`: it fails until the defect is fixed. The K280 `EFS_FAULT_RESOLVE_DELAY_MS` hook does not reach this window (it delays only a pin finish's RESOLVEs), hence the new hook.

Not run: RDMA, rename across directories, a restart afterwards. Run data deleted.
