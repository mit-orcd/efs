# Store-root harness follow-ups (December 8, 2026)

**Purpose.** The six gaps wave 340 left in
[test daemon stores under `EFS_STORE_ROOT`](harness-store-root-20261208.md). Test,
script and documentation changes only; no product code. **Verdict:** VERIFY on
branch `claude/store-root-followups` (cut from devel `8e386dcc6`); not merged.
RESULTS-PLACEHOLDER

## What changed

| # | Change |
| --- | --- |
| 1 | `tests/test_k54_member_down_fence.py`: step (i) waits for the returned member's seal with the same condition poll step (ii) already had (one helper, 15 s bound, no new pause). |
| 2 | `tests/k33_daemons.py`: `guard()` starts one janitor child in its own session (`setsid`, no `fork`). Each daemon pid and each mount point is sent to it as it is made. When the test's end of the pipe closes, however the test ended, the janitor kills those pids by pidfd and runs `fusermount3 -uz` on those mount points. It covers a caller's `subprocess.run(timeout=)` that kills only a driver (`test_k190_unmount_hold`, `test_k131_rename_open`) and the runner's `killpg` (`test_k38_*`, `test_k22_snapshot_import`), where no `finally` runs. `tests/test_k33_setup.py` kills a test with SIGKILL and checks the registered process dies. |
| 3 | `docs/how-it-works/test-hosts.md`: the bare-metal and work-layout text follows "Store locations" in `AGENTS.md` (stores in `/data1/efs/runs/<run>`, trees, `TMPDIR` and mounts under `$HOME/efs-<name>/`, no host names added). `testing.md` names the `qualify.py` rule. |
| 4 | `scripts/qualify.py`: `--loopback` refuses a `--work` that `tests/store_root.py`'s `refusal()` refuses (not under `/data1/efs/runs/<run>` or `/data1/NN`, tmpfs, NFS, volume not mounted). `_node start` uses `refusal()` on the node's own host; `check_private_cluster` checks the root's shape with `DESIGNATED` (the controller cannot see the other hosts' mounts). `--plan` does not check the loopback work directory. `tests/test_qualify_driver.py` patches `refusal` for its stub daemons and asserts the new refusals. |
| 5 | `tests/test_store_durability.c`: the async-acknowledgement case, the only one that needs XFS, takes its directory from `EFS_STORE_ROOT` when set, else `TMPDIR` as before. The other cases stay on `TMPDIR` (one counts directory syncs by path depth). |
| 6 | `k.store_root()` before the store is made in the nine evidence `Cluster.start()` overrides (`scripts/evidence/cgroup-budget/*` ×7, `four-timeout-control/*` ×2); `pump_logging_profile.py` and `forced-reclaim/k229.py` already refuse or delegate. `tests/live/gc_reclamation.py`, which the Makefile and the `qualify.py` gates invoke, defaults its two store parents to the store root instead of `/data1/efs` and `/data2/efs`. |

### Item 6, not converted

Cluster-start overrides outside the nine: `scripts/evidence/ez/ez_remote.py`
(remote stores named by its caller). Dated reproductions here keep their
hard-coded `/tmp/efs-four-timeouts-20261122` work directory; only the refusal was
added.

`tests/live` scripts that call `efsd --node-id/--addr/--port/--storage`, flags
`efsd` rejects since K33 (`efsd.c`: "was removed (K33)"), so they cannot start a
daemon until they are rewritten to the positional CLI: `checkpoint_sync_fault.py`
(work directory defaults to `/data1/efs`), `rdma_async_commit.py` (`/data1/efs`
and `$HOME`), `private_intel_queue_pause.py` (`/data1/efs/...`),
`private_intel_receive_persist.py`, `gc_retained_table.py`, `publication_pending.py`,
`query_publication.py`, `raft_read_freshness.py`, `replay_close_cleanup.py`,
`rdma_snapshot_lag.py`, `rdma_degraded_read.py`, `server_shutdown.py`,
`reclaim_crash.py`, `w154_rebuild_on_return.py`, and the shell drivers
`gate_k28_five_node.sh`, `rdma_four_node_qualification.sh`.
Shell drivers with the current CLI and caller-chosen directories:
`append_oracle_cluster.sh`, `rdma_posix_gates.sh`, `gate_k9_append_load.sh`
(they take the directory as an argument; point it under `/data1/efs/runs/<run>`).
`tests/live/orcd_raft_kv` and `orcd_qvote` are ORCD-only historical runs on `/tmp`.
`qualify.py`'s harness `private.root` (`live_path` only) was not changed.

## Reproduction

On a Linux host with FUSE, as the account that owns `/data1/efs`, in two trees from
`git archive` (base: devel `8e386dcc6`; head: this branch):

```sh
RUN=srf-$T; mkdir /data1/efs/runs/$RUN; mkdir -p $HOME/t-$T
make -j8 && make -j8 test-bins && make tests/faults/efsd tests/faults/fullwait-client
export EFS_STORE_ROOT=/data1/efs/runs/$RUN TMPDIR=$HOME/t-$T
```

1. K54: eight copies of `python3 tests/test_k54_member_down_fence.py` at once, three rounds.
2. Timeouts: start each of `test_k190_unmount_hold.py`, `test_k131_rename_open.py`,
   `test_k38_shared_chunk_pressure.py`, `test_k22_snapshot_import.py` in its own
   session. Once its first mount exists, `kill -9` the driver (children of `k190`,
   `k131`: what `subprocess.run(timeout=)` does) or the whole process group (`k38`,
   `k22`: what the runner's `killpg` does). Three seconds later count the processes
   whose `/proc/<pid>/exe` is under the tree and the `/proc/mounts` entries under
   `TMPDIR`; stop them by exact pid and `fusermount3 -uz`.
3. `./tests/test_store_durability` with `TMPDIR` on ext4, `EFS_STORE_ROOT` on XFS.
4. `make -i test`; `EFS_TEST_TARGET=test-long EFS_TEST_JOBS=8 bash scripts/make_test_summary.sh`.
5. `make docs-check`.

Remove run directories with `~/bin/edelete --force --delete`.
