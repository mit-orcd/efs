# K280: same-size ftruncate() under own exclusive rights (December 9)

Verdict: red-before PASS, fix PASS on an idle-host fixture; gates below. Stops at VERIFY. Not merged; branch
`claude/k280-same-size-truncate` from devel `6b1412df7`. Follows [the wait trace](k280-truncate-wait-trace-20261209.md).

## In POSIX terms

`ftruncate(fd, size)` where `size` equals the file's size, on a mount that holds exclusive cache rights (K236): POSIX
changes nothing when the size does not change, so it must return 0 at once. Before: the client takes a change barrier,
which recalls the mount's own rights; the member refuses the SURRENDER while a committed publication is not retired
and drives its 64 RESOLVEs one Raft entry at a time inside the handler; the call fails EIO at the client's 8 s bound
though nothing was to change. After: 0 in under 0.2 s. On-disk effect of the fix: none.

## What changed

- Test hook (`EFS_FAULTS` builds only): `EFS_FAULT_RESOLVE_DELAY_MS=n` in `src/server/raft_host.c`
  (`host_fault_resolve_entry_delay`) holds every Raft entry of RESOLVEs that a drive inside a client call proposes
  (stop set: `host_pins_finish`) for n ms and logs `raft-host: fault: RESOLVE entry held n ms`. It sits per proposed entry,
  not per command in apply. **A batched re-drive must call the same helper once per TXN_BATCH entry**, or the fault is
  not in play and the test passes without proving anything.
- Fix: `efs_fuse_truncate_ino` (`src/client/efs_fuse/namespace.c`, `truncate_same_size_own`) returns 0 when the
  handle is open, the file is regular and not setuid/setgid, the mount holds the file's exclusive rights
  (`efs_metadata_local`, `src/client/efs_fuse/delegation.c`, which takes a reference without waiting, like the
  reading branch of `efs_metadata_begin`), and `efs_client_stat_open` (authority size overlaid by the local dirty size,
  what getattr uses under own rights) equals the requested size. By-path truncate keeps the old path.
- Not advancing mtime/ctime: no SETATTR is sent for a same-size truncate. POSIX marks st_ctime and st_mtime for update
  only when the size changes, so this is allowed (Linux updating them regardless is not required).

## Test: tests/test_k280_same_size_truncate.py

Three loopback daemons (`EFS_FAULTS` efsd), one mount, a 16 MiB file (`K280_SIZE_MIB`) written and fsynced four times
(cache rights at the third), `EFS_FAULT_RETIRE_DROP_FILE` keeping the pin, 600 ms per RESOLVE entry. The member log shows
`txn-sweep ... parts=64` for a 128 MiB file (`K280_SIZE_MIB=128`, `K280_DELAY_MS=150`: 64 serial entries are 9.6 s, over the 8 s bound; the probe
table below was measured so). The gate fixture is lighter (16 MiB, 600 ms: the participants of that file were not counted; the red-before
below shows its pin outlasting 8 s on devel). The hold lasts only while the drop file exists, so removing it before teardown ends it. A drive
that batches by Raft group is a few entries at either setting. `--probe --only=OP` runs same, grow, chmod or utimens on a fresh cluster.

| Op, devel `6b1412df7` + hook only | Result | RESOLVE entries held (all drives in the window, 128 MiB, 150 ms) |
| --- | --- | --- |
| same-size ftruncate | EIO after 8.00 s | 331 |
| growing ftruncate | EIO after 8.00 s | 283 |
| chmod | EIO after 30.07 s | 435 |
| utimens | EIO after 30.05 s | 440 |
| same-size ftruncate, with the fix | 0 after 0.00 s and 0.11 s (2 runs) | 0 |

The counts include the sweeper's and finisher's drives and retries beside the call's own, so they are not "one drive =
64"; the assertion `K280_MAX_ENTRIES=n` (off by default) bounds them for a future batched fix. Chmod, utimens and a
growing truncate wait behind the same change barrier (the mount's own SURRENDER blocked by the pin's serial drive); chmod
and utimens give up at the 30 s bound of their RPC, truncate at 8 s. They are **not fixed here**: the cure is the member
finishing the pin faster (batched re-drive, design `/Users/mike/git/efs-bundles/root-notes-20261219/design-k280-redrive-batch-20261209.md` (outside Git) of the fable-questions notes),
its own row. With a 600 ms hold these times show "waits behind the drive", not a measured real-world duration.

## Environment and reproduction

amd (32 CPUs, shared, host load 70 to 90 during the runs), three loopback members, TCP, buffered I/O, stores
`/data1/efs/runs/<run>` (`EFS_STORE_ROOT`), scratch trees of the branch head and of devel plus the hook.

```bash
EFS_STORE_ROOT=/data1/efs/runs/k280x python3 tests/test_k280_same_size_truncate.py          # PASS: ftruncate under 2 s
K280_SIZE_MIB=128 python3 tests/test_k280_same_size_truncate.py --probe --only=chmod         # the other ops
python3 scripts/evidence/k280/ab_run.py BASE HEAD STORE MOUNTS SRC 18                       # the loaded dd series
```

Runtime about 14 s solo, 20 to 25 s with 8 copies at once on amd. The test-long budget total is full (1750 of 1750 s), so it is not in `make test-long`: it runs as candidate live group K280 (`scripts/candidate_groups.tsv`, plan line tier a).

## Gates

| Check | Result |
| --- | --- |
| `gen_settings --check`, `tests/test_env_inventory.py`, `tests/test_sanitizer_run.py`, `make docs-check` | PASS (Mac) |
| `make -i test`, amd, base vs head | PASS: head-only reds were the four slicer harnesses (`test_write_privileges`, `test_k170_open_flush`, `test_truncate_admission`, `test_k171_progress`/`delegation_lifetime`) that did not know `truncate_same_size_own`/`local_take`; fixed, each of the six touched tests rerun 8 times alternating base/head: 48 of 48 PASS on both. The other differing lines: the `FAIL files=N` lines are negative cases (`expected_rc=1 actual_rc=1`) whose file count varies run to run on both sides, and `test-stop-control` was red once in the base run; it passed 3 of 3 on head rerun alone |
| Sanitizers, head, instrumented (`tests/sanitizer_check.sh`) | tsan and asan PASS: `k280_same_size_truncate_live` (58 s, 50 s), `k170_open_flush`, `k171_progress`. Base is red for the new entry by design (that is the red-before) |
| Loaded dd series, `ab_run.py`, 8 a side alternating, LOAD=both SPIN=96 DISKW=8, host load 122 to 207 per run (recorded in the driver's log) | `ftruncate()` EIO at 8.00 s: base 3 of 8 (runs 1, 8, 13), head 0 of 8. Other EIO at 31 to 67 s (a `write()` or `fsync()` under the same overload) hit both: base 4 of 8, head 5 of 8; they are not this row (K283/other rows) and the fix does not claim them. Runs: base ok 1; head ok 2 |
