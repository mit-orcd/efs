# Store-root harness follow-ups (December 8, 2026)

**Purpose.** The six gaps wave 340 left in
[test daemon stores under `EFS_STORE_ROOT`](harness-store-root-20261208.md). Test,
script and documentation changes only; no product code. **Verdict:** VERIFY on
branch `claude/store-root-followups` (cut from devel `8e386dcc6`); not merged.

**Tested source.** Base devel `8e386dcc6`; head `af169ac2b` (the code and docs
changes below; two later commits change only this page, the index and the
generated architecture pages). Builds from `git archive`, so build ids read
`unknown`. Hosts: amd (32 threads, ext4 `$HOME`, XFS `/data1`, TCP, O_DIRECT
stores, 1 GiB quota per member) and nuc (8 threads, XFS `/data1`). `EFS_STORE_ROOT=/data1/efs/runs/<run>`,
`TMPDIR` under `$HOME`. amd carried other sessions' sanitizer, benchmark and gate
runs all along (load 20 to 230), so its timings are loaded ones.

## Results

| Item | Base `8e386dcc6` | Head | Verdict |
| --- | --- | --- | --- |
| 1 K54 step (i), amd, 8 copies at once x 3 rounds | 22 of 24 red: 21 at "the returned member did not seal the epoch it learned" (step (i)), 1 formation failure (`raft-mkfs rc=-29`, overload) | 24 of 24 PASS | PASS |
| 2 timeout leftovers, 3 s after the kill, amd / nuc | `k190_unmount_hold` 4 / 4 processes, 1 / 1 mount; `k131_rename_open` 5 / 5 processes, 2 / 2 mounts; `k38_shared_chunk_pressure` 0 processes, 2 / 2 mounts; `k22_snapshot_import` 0 processes, 1 / 1 mount | 0 processes and 0 mounts in all eight cases | PASS |
| 2 after a whole amd `test-long` | 9 processes, 5 mounts left | 0, 0 | PASS |
| 3 docs | `test-hosts.md` said never use `/data1`, trees and `TMPDIR` in `/tmp` | follows AGENTS.md | PASS (`make docs-check`) |
| 4 `qualify.py` | stores in `/tmp` or `$HOME` accepted | refused: `--loopback --work` under tmp (executed), `private_cluster.root` shapes, `_node start` store (executed in `test_qualify_driver.py`; its Linux half ran on the hosts as part of `make test`) | PASS; no live `qualify.py` run |
| 5 `test_store_durability`, amd, `TMPDIR` on ext4, `EFS_STORE_ROOT` on XFS | async case skipped (3 of 3) | async case ran, 2.2 to 2.4 s (budget 5 s), 3 of 3 PASS; nuc 2.3 to 3.2 s | PASS |
| 6 | see "Item 6, not converted" | | partial, by design |
| `make -i test` | amd 0 failed (1065 s); nuc 0 failed (530 s) | amd 0 failed (1140 s); nuc 0 failed (619 s) | PASS |
| `test-long` (278), amd, 8 jobs | 27 failed, 1 NOTRUN, 4486 s, load 125 at the end | 18 failed, 0 NOTRUN, 3698 s, load 48 | not green, loaded host |
| `test-long`, nuc | NOTRUN: no long runs on nuc (rule) | NOTRUN | |

`test-long` on amd, head's 18: `test_d4_plateau`, `test_k106_accept_starved handover`,
`test_k122_same_chunk` (5 cases), `test_k128_utimens_writer`, `test_k131_rename_open`,
`test_k136_utimens_lanes`, `test_k137_foreign_hold`, `test_k190_unmount_hold`,
`test_k190_wave skew`, `test_k192_mknod_burst`, `test_k236_cross_mount` (2 cases),
`test_k38_shared_chunk_pressure`, `test_pub_unit_forward_abort`. Seventeen fail in
the base run too (disk and load deadlines, as in the
[earlier page](harness-store-root-20261208.md)). The one in head only,
`test_k136_utimens_lanes`, failed in that page's run too and then passed 3 of 3
alone on each tree (here again 3 of 3 on base and on head). Base alone failed
10 more (`k121_decision_rows`, `k190_wave decide` and `proto`, `k201_twoends`,
`k204_own_marks`, `k41_packer_placement`, `k54_member_down_fence`,
`k96_status_slots_live`, `pack_dup_candidate`, `report_stepdown`) at a higher load
and 11 min earlier in the queue than head's; the K54 one is item 1. No red was
shown to come from these changes, but at this load that is "not seen", not "proven":
a quiet-host `test-long` of head remains owed.

## Limitations and remaining gates

- amd `test-long` head vs base is not a clean comparison: base ran at load 52 to 125,
  head at 28 to 232, from other sessions' work. Owed: one `test-long` of head on an
  idle host, and nuc's, which the rule keeps off nuc.
- The janitor needs `os.pidfd_open` (Linux 5.3, Python 3.9) and `setsid`; it is not
  reached on a Mac, where no test starts real daemons. A daemon deliberately left running
  by a test that ends is also killed (none of the 278 `test-long` commands did that).
  Children made by `fork` without `exec` that inherit the janitor's pipe delay its
  cleanup until they exit.
- Loopback `qualify.py` now keeps its mount points under `--work` on the data volume
  (as the stores already were); a host whose AppArmor refuses FUSE mounts there needs
  its rule (the amd rule was widened on December 8).
- `qualify.py`'s `private.root` (the harness stores of a described cluster) still uses
  `live_path`; a loopback run's is under `--work`.
- Not run: RDMA hardware, ORCD slots, sanitizers, `scripts/qualify.py` on a live
  cluster, any of the converted evidence scripts or `gc_reclamation.py` (NOTRUN; the
  test-suite checks that slice it passed).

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
