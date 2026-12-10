# unlink() fails with ENOENT on a symlink while another mount is still renaming it (Dec 10)

Reproduced, not fixed. Verdict: FAIL on devel `2e855776f`. Suspected from source in the [K290 design page](rename-forward-batch-design-20261210.md), section 2. K row to be opened by the coordinator.

## In POSIX terms

Two mounts, same directory `d`:

1. Mount A: `rename("d/old", "d/new")`, `old` a symlink, `new` absent. The call is still in progress.
2. Mount B: `lstat("d/new")` returns 0 (a symlink).
3. Mount B: `unlink("d/new")` returns -1 `ENOENT`. POSIX expects 0.
4. `rename()` then returns 0.

Afterwards the name stays: `readdir("d")` on both mounts lists `new`, and `lstat()` on mount A succeeds. With a regular file the same sequence works: `unlink()` waits for the rename to finish, returns 0 and the name is gone.

It needs the rename to be in progress. One mount alone cannot hit it (its kernel holds the directory lock until `rename()` returns), and once `rename()` has returned, `unlink()` works from either mount.

## Results

| run | symlink: unlink() = ENOENT | regular file: unlink() failed |
| --- | --- | --- |
| rename held between DECIDE and RESOLVE (both groups led by one member) | 20 of 20 | 0 of 20 |
| no hold, group leaders on two members, host load 20 to 23 | 3 of 300 | 0 of 300 |
| no hold, the same, with `make -i test` also running | 19 of 1000 | 0 of 1000 |
| control: `unlink()` after `rename()` returned, same mount (no hold, load up to 80) | 0 of 1000 | 0 of 1000 |
| control: the same, from the other mount | 0 of 1000 | not finished (900 s limit) |

`rename()` returned 0 in every round.

## Cause (read from the source; consistent with the runs, not traced in logs)

After DECIDE, reads see the new name by asking the transaction's coordinator, but apply reads plain rows until RESOLVE applies. A regular file with one link gets a guarded unlink entry, whose miss answers "victim moved" and the client retries. `host_ug_capture_own` guards only regular files with one link, so a symlink's unlink goes unguarded: `efs_meta_apply_resolve` misses and `NOT_FOUND` reaches the caller (`src/meta/meta_apply/namespace.c`). Other non-regular files (FIFO, socket, device) take the same path by the source; not run.

Not observed: whether the parent, the name and the symlink's inode were in one metadata group in a given round, and which unlink path answered.

Nearest rows: [K161](../k/K161.md) (a create returns `ENOENT` right after `mkdir` of its parent, another reader of a decided but unresolved name) and [K189](../k/K189.md). I found no row for this case in `docs/status/k/` or `known-errors.md`.

## Reproduce

Environment: amd, user `efs`, three loopback members, TCP, FUSE, quota 1 GiB, stores under `/data1/efs/runs/slunlink`. Source: devel `2e855776f` plus the test-only hook `EFS_FAULT_RENAME_HOLD_DECIDED_FILE` (commit `a9bb81466`; the hook sits in `host_txn_commit_ex`, armed by `server_raft_host_rename_at`; no product code changed). The no-hold runs used the same build with the variable unset.

```bash
make -j16 EFS_FAULTS=1 all tests/faults/efsd
```

```bash
python3 tests/test_symlink_unlink_after_rename.py
```

```bash
python3 tests/test_symlink_unlink_after_rename.py --natural 1000
```

```bash
python3 tests/test_symlink_unlink_after_rename.py --after 1000
```

Set `EFS_STORE_ROOT` and `TMPDIR` first. The first run is the red-before (about 1 minute). It is not in `make test`: it fails until the defect is fixed. The K280 `EFS_FAULT_RESOLVE_DELAY_MS` hook does not reach this window (it delays only a pin finish's RESOLVEs), hence the new hook.

Not run: RDMA, rename across directories, a restart afterwards, FIFO/socket/device names. Run data deleted.
