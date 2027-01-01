**All twelve pinned commits joined in order. The first six builds passed. Join 7 introduced three storage units with unresolved symbols.**

| # | Branch | Join commit | Files where two sides met | Build | Package units passed / run | Names of those not passing |
|---:|---|---|---|---|---:|---|
| 1 | astra/105 | `ce964a9e15ab` | K588 duplicate in Makefile and tests/budgets.tsv (automatic merge) | PASS | 1 / 1 | None |
| 2 | grok/106 | `cec6611dec48` | tests/budgets.tsv, both client guides | PASS | 4 / 4 | None |
| 3 | grok/108 | `28f9fbc47a0b` | None | PASS | 2 / 3 | `python3 tests/test_k604_fetch_spread.py` (1) |
| 4 | astra/109 | `d71917519409` | tests/test_k510_truncate_caller.py, tests/test_make_test_recipe.py | PASS | 17 / 21 | `python3 tests/test_k466_release_log.py` (1), `python3 tests/test_k481_flush_quota.py` (1), `python3 tests/test_k676_fallocate_size.py` (1), `python3 tests/test_make_test_recipe.py` (1) |
| 5 | astra/111 | `4cfdebfbf774` | None | PASS | 5 / 7 | `python3 tests/k467_setattr.py` (1), `make red-k479` (2) |
| 6 | astra/113 | `a32ebfbd686d` | Makefile, both client guides, tests/k467_setattr.py | PASS | 3 / 4 | `make red-k464` (2) |
| 7 | grok/114 | `eb52c9ee4f33` | Makefile, tests/budgets.tsv, tests/live/k380_reclaim_rebuild.py | FAIL | 5 / 6 | `./tests/test_k355_delete_root` (NOTRUN, no executable), `./tests/test_k391_restart_upload` (NOTRUN, no executable), `bash -c 'make tests/test_k504_first_drive && ./tests/test_k504_first_drive'` (1), `./tests/test_k505_read_root` (NOTRUN, no executable) |
| 8 | astra/116 | `540d6c903161` | Makefile, tests/test_make_test_recipe.py, tests/live/k439_discard_wait.py | FAIL | 9 / 10 | `python3 tests/k683_commit_wait.py` (1) |
| 9 | astra/117 | `04f014047102` | None | FAIL | 12 / 14 | `python3 tests/test_k147_placement_cap.py` (1), `./tests/test_mtime_barrier --directory-reduce` (134) |
| 10 | astra/k-followups-20261230 | `dd1512a51cd8` | None | FAIL | 1 / 3 | `./tests/test_store_gc` (134), `./tests/test_store_gc unlimited` (134) |
| 11 | grok/118 | `6866cf6e3b1d` | tests/budgets.tsv | FAIL | 1 / 1 | None |
| 12 | grok/119 | `581d3499c3b3` | Makefile, tests/budgets.tsv | FAIL | 2 / 4 | `bash -c 'gcc -O2 -g -std=c99 -Wall -Wextra -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 -ffunction-sections -fdata-sections -Wl,--gc-sections -o tests/test_k493_lost_mount tests/test_k493_lost_mount.c src/bench/writer.o libefs.a -lpthread -lm -ldl -libverbs && ./tests/test_k493_lost_mount'` (134), `python3 tests/test_make_test_recipe.py` (1) |

## Results

The base was `7a1711b8fcea`. No production file required manual conflict resolution. The later K467, K380 and K439 fixtures won their conflicts. K380 and K439 need live clusters and belong to Part C. Both distinct K435 commands remain under one target. The K510 caller kept the incoming reply code and the current RPC and K541 fallocate dependencies. Its compile check and unit passed. The two guide totals went to 168 at join 2 and 169 at join 6. The release and lookup counts went to 9 and 8. At join 12, docs-check caught two additional registrations. The total rose to 171, write to 23 and main to 25. All 13 guides matched after correction.

K637's totals run passed with 44 known timestamp discrepancies. K604 lacked the definition of `struct read_miss`. K466 and K676 lacked current release and deadline helpers. The recipe check first stopped on the unregistered K279 unit. K481 returned EIO on A and issued two PUTs on C. K467 failed at join 5 and passed at 6. K479 reported success with one surviving fragment and K464 missed a degraded count. K504 refused admission with only the first drive failing. K683 exceeded the refusal bound. K413 failed arms 0 and 3. K553 stopped at the expected lane length assertion before execution.

The K355, K505 and K391 binaries failed to link against the split server helpers, including `server_local_node` and `make_dir_for_file_hint`. Their exit 127 attempts are excluded from the run count. On subsequent joins Make kept going to build the other targets. Both K592 store_gc modes aborted on the format check in join 10. K674 hardlink_alias passed in 11. K670 starts three daemons and belongs to the long list. At join 12 K493 placed the file on the replacement directory, K592 and K677 passed and the recipe saw unregistered Python tests. A includes no repairs of failed units.

## Commands

Ran on fcstor003 as erbmi1, RHEL 9.8 x86-64, private libfuse 3.18.3, TCP environment, under a tracker cluster hold. No release process. Each source archive went into a new directory named by the first 12 characters of the merge. Each unit command below ran once with a 180 s limit after that build. Harness imports, C helpers run by Python, live drivers and POSIX suites are excluded from the unit count.

```sh
git worktree add /Users/mike/git/efs-wt-astra-consolidate -b astra/consolidate-105 7a1711b8fcea
cd /Users/mike/git/efs-wt-astra-consolidate
# Join 1 used --no-ff, then git commit --amend --no-edit after duplicate removal.
# Joins 2–12 used --no-ff --no-commit, git add on resolutions, git commit --no-edit.
# At joins 2, 6 and 12
make docs-check
python3 scripts/check_guide_counts.py
# Per merge, before starting the next
git diff --name-only HEAD^1 HEAD -- tests
id=$(git rev-parse --short=12 HEAD)
# Join 12 archived the full tree, the others used these paths
git archive --format=tar.gz "$id" -- Makefile src tests scripts deps include tools
# Transferred on stdin to the ORCD wrapper, tar -xzm into "$root/src".
# In screen ascons-aN on the granted host
root="$HOME/orcd/scratch/efs/astra-cons-20261231/$id"
export EFS_GIT_ID="$id" EFS_GIT_DESCRIBE="$id" EFS_GIT_BRANCH=astra/consolidate-105
export EFS_STORE_ROOT="/data1/13/astra-cons-20261231/$id" TMPDIR="$root/tmp"
export EFS_FUSE_PREFIX="$HOME/efs/libfuse/3.18.3" LD_LIBRARY_PATH="$HOME/efs/libfuse/3.18.3/lib"
export EFS_TRANSPORT=tcp EFS_EVIDENCE_PORTS=26400-26499 EFS_TEST_NORMAL_UNMOUNT=1 PYTHONDONTWRITEBYTECODE=1
cd "$root/src"
make -j8 all test-bins       # 1–7
make -k -j8 all test-bins    # 8–12
```

```sh
# 1  ce964a9e15ab
# git merge --no-ff 8950599332
timeout 180 python3 tests/test_k279_message_pause.py

# 2  cec6611dec48
# git merge --no-ff --no-commit a114a0f6e8
timeout 180 python3 tests/test_committed_directory_stage.py
timeout 180 python3 tests/test_k206_namespace_size.py
timeout 180 python3 tests/test_k608_rename_parents.py
timeout 180 ./tests/test_k637_unlink_rollup totals

# 3  28f9fbc47a0b
# git merge --no-ff --no-commit a12bb722b1
timeout 180 python3 tests/test_k604_fetch_spread.py
timeout 180 python3 tests/test_k665_bucket_keep.py
timeout 180 python3 tests/test_k667_interrupted_reader.py

# 4  d71917519409
# git merge --no-ff --no-commit ab98b98e3a
timeout 180 python3 tests/test_fallocate_errno.py
timeout 180 ./tests/test_find_res_interface
timeout 180 ./tests/test_find_res_interface close_is_not_refused_at_fetch_limit
timeout 180 python3 tests/test_k167_truncate_estale.py
timeout 180 python3 tests/test_k466_release_log.py
timeout 180 python3 tests/test_k478_errno.py
timeout 180 python3 tests/test_k481_flush_quota.py
timeout 180 python3 tests/test_k490_truncate_unread.py
timeout 180 python3 tests/test_k510_open_trunc_behaviour.py
timeout 180 python3 tests/test_k510_truncate_caller.py
timeout 180 python3 tests/test_k517_reply_errno.py
timeout 180 python3 tests/test_k517_reply_range.py
timeout 180 python3 tests/test_k526_size.py
timeout 180 python3 tests/test_k530_driver_options.py
timeout 180 python3 tests/test_k676_fallocate_size.py
timeout 180 python3 tests/test_make_test_recipe.py
timeout 180 python3 tests/test_qualify_driver.py
timeout 180 python3 tests/test_query_callback_affinity.py
timeout 180 ./tests/test_telemetry
timeout 180 python3 tests/test_truncate_admission.py
timeout 180 python3 tests/test_xattr_names.py

# 5  4cfdebfbf774
# git merge --no-ff --no-commit d9c442c5e4
timeout 180 python3 tests/k467_setattr.py
timeout 180 make red-k479
timeout 180 python3 tests/test_k213_whole.py
timeout 180 python3 tests/test_k408_evict.py
timeout 180 python3 tests/test_k408_metrics.py
timeout 180 python3 tests/test_k408_ticket.py
timeout 180 python3 tests/test_k408_wb.py

# 6  a32ebfbd686d
# git merge --no-ff --no-commit 47bb8952a9
timeout 180 make red-k464
timeout 180 python3 tests/k467_setattr.py
timeout 180 python3 tests/test_k167_setattr_estale.py
timeout 180 python3 tests/test_k176_flush_park.py

# 7  eb52c9ee4f33
# git merge --no-ff --no-commit 05625ca1ad
timeout 180 ./tests/test_k340_first_write
timeout 180 ./tests/test_k355_delete_root
timeout 180 ./tests/test_k391_restart_upload
timeout 180 python3 tests/test_k457_eio_unit.py
timeout 180 bash -c 'make tests/test_k504_first_drive && ./tests/test_k504_first_drive'
timeout 180 ./tests/test_k505_read_root
timeout 180 python3 tests/test_storage_root_inventory.py
timeout 180 ./tests/test_store_gc
timeout 180 ./tests/test_store_gc unlimited

# 8  540d6c903161
# git merge --no-ff --no-commit ec6123d625
timeout 180 python3 tests/k483_exit.py
timeout 180 python3 tests/k634_lookup.py
timeout 180 python3 tests/k638_names.py
timeout 180 python3 tests/k683_commit_wait.py
timeout 180 python3 tests/test_k170_open_flush.py
timeout 180 python3 tests/test_k171_commit_wait.py
timeout 180 python3 tests/test_k583_held_follower_create.py
timeout 180 python3 tests/test_k652_parent_gone_resend.py
timeout 180 python3 tests/test_lookup_replacement.py
timeout 180 python3 tests/test_txn_prepare_batch_create.py

# 9  04f014047102
# git merge --no-ff --no-commit 78b9d5c9cc
timeout 180 python3 tests/test_client_memory.py
timeout 180 python3 tests/test_client_metadata_authority.py
timeout 180 python3 tests/test_k147_placement_cap.py
timeout 180 python3 tests/test_k170_drain_scratch.py
timeout 180 python3 tests/test_k570_pressure.py
timeout 180 python3 tests/test_late_getattr.py
timeout 180 ./tests/test_mtime_barrier
timeout 180 ./tests/test_mtime_barrier --directory-reduce
timeout 180 python3 tests/test_pressure_admission.py
timeout 180 python3 tests/test_pressure_contention.py
timeout 180 python3 tests/test_pressure_index.py
timeout 180 python3 tests/test_pressure_notifications.py
timeout 180 python3 tests/test_pressure_signals.py
timeout 180 python3 tests/test_pressure_wait_budget.py

# 10  dd1512a51cd8
# git merge --no-ff --no-commit b2e33e1dc3
timeout 180 python3 tests/test_k398_fsync_fence.py
timeout 180 ./tests/test_store_gc
timeout 180 ./tests/test_store_gc unlimited

# 11  6866cf6e3b1d
# git merge --no-ff --no-commit d0ca254319
timeout 180 ./tests/test_hardlink_alias

# 12  581d3499c3b3
# git merge --no-ff --no-commit 59ccfe7aa3
timeout 180 bash -c 'gcc -O2 -g -std=c99 -Wall -Wextra -D_GNU_SOURCE -Iinclude -Isrc/common -Ideps/blake3 -ffunction-sections -fdata-sections -Wl,--gc-sections -o tests/test_k493_lost_mount tests/test_k493_lost_mount.c src/bench/writer.o libefs.a -lpthread -lm -ldl -libverbs && ./tests/test_k493_lost_mount'
timeout 180 ./tests/test_k592_fragment_longer
timeout 180 ./tests/test_k677_fragment_read_error
timeout 180 python3 tests/test_make_test_recipe.py
```
