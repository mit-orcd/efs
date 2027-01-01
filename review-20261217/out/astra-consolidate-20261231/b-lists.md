**The merge introduced three link failures. After the bookkeeping repairs the Linux build and all ten focused test checks passed. K592 remains inconsistent across the suites.**

| List | Devel passed / run | Joined passed / run | Not passing on joined only | Not passing on both |
|---|---|---|---|---|
| make -i -j8 test | 999 / 1009 | 1013 / 1034 | 11 failed commands and 3 link errors below | 10 NOTRUN below |
| make -i test-long | NOTRUN, fast list only requested for devel | 335 / 342 | K670 and recipe. Three links failed here too. Two fault-build requirements, two D173 cases and K211 detailed below. | K548 reproduced on devel. K211 and D173 start order known from brief. |
| tsan-check | NOTRUN, comparison limited to fast list | NOTRUN, build stopped on the storage tests | Follow-up 204 / 206 at 5c21e478512e, d173_store_gc abort, tsan_tsd_destructor NOTRUN on this compiler | NOTRUN, no devel sanitizer comparison |
| asan-check | NOTRUN, comparison limited to fast list | NOTRUN, K355 link failed | Follow-up 212 / 213 at 5c21e478512e, d173_store_gc abort | NOTRUN, no devel sanitizer comparison |
| docs-check | NOTRUN, comparison limited to fast list | 0 / 1, no Git index in archive | Worktree check PASS after two name maps were refreshed | NOTRUN, no devel docs comparison |
| test_k_register.py | NOTRUN, no separate baseline requested | 10 / 10 | None | None |
| test_make_test_recipe.py | NOTRUN, no separate baseline requested | 0 / 1 | Four unregistered Python tests. Follow-up PASS | NOTRUN, no separate baseline |

## Every ignored Makefile line

| List | Makefile lines at 581d3499c3b3 | Result |
|---|---|---|
| Both joined lists | 1641, 1644, 1896 | Error 1 linking K355, K505 and K391 respectively |
| Fast | 794, 925, 1075, 1097 | Error 1 for test_env_inventory, test_concurrent_create_observer, test_k466_release_log, test_tmpdir_hygiene |
| Fast, recursive make | 533, 469 | Error 1 for test_k676_fallocate_size and test_k604_fetch_spread |
| Fast | 1271, 1272 | test_store_gc and its unlimited mode aborted |
| Fast | 1273, 1274, 1275 | Error 127 for the three missing binaries above |
| Long | 2634 | test_fault_linked failed two of 47. D173 cycle default 24640–24642 was outside the assigned range on both trees. Start order expected 86, got 1 with .efs-durable-epoch. Separate devel start control exhausted its 30 ports before that assertion. |
| Long | 2209 | test_k102_join_rebuild_refused expected the word errno on refusal. Both revisions refused with Permission denied, no rename. |
| Long | 2241 | test_k670_bench_ok, no BENCH_FAIL |
| Long | 2279, 2280 | Exit 77, test_k252_mounted and test_k249_close_slot_put need a fault-build mount |
| Long | 2415 | test_k211_turn_content, past, 372176 B bytes for 376832, zero unknown |
| Long | 2528 | test_make_test_recipe, unregistered scripts |
| Devel fast | None | No ignored errors |

Ten shared NOTRUNs were `test_cluster_stop.py` (no cluster scripts), `test_rdma_memcheck.py` (no Valgrind header), `test_rdma_xprt` and the seven `test_rdma_segmented` modes normal, interrupt, tcp-violation, deadline, burst, burst-asym and churn (TCP environment). The TCP declaration gate passed with its RDMA subcase skipped. The parser assigned a parallel linker diagnostic to test_kv_bench_smoke. The Makefile location names K505, so that extra failure was excluded. The initial TSan archive also printed a tar warning that the tests directory changed during collection. Its fatal error was the same link failure.

## Attribution and repairs

| Join | Command or target | Observed on the introducing merge and comparison | Disposition |
|---:|---|---|---|
| 1 | `test_env_inventory.py` | Expected every compile mode to be listed. `EFS_RDMA_WAKE_COUNT` was missing. | Registered the mode in the generator input. PASS. |
| 1 | `test_concurrent_create_observer.py` | Observer expected the base suite digest. K279 added optional timing. Reviewed unchanged 8 × 20 workload, 15 s watchdog and cleanup. | Updated the pin. Native run, negative controls and watchdog PASS. |
| 3 | `test_k604_fetch_spread.py` | Wanted a compiled fetch pool. K559's embedded `struct read_miss` was incomplete in the slice. | Included the declaration. 62/62 workers, PASS. |
| 4 | `test_k466_release_log.py` | Wanted eight error records. The fixture omitted K625's two give-back calls. | Supplied both stub names. PASS. |
| 4 | `test_k676_fallocate_size.py` | Wanted boundary errno checks. `LL_REQUEST` was missing and two old deadline helpers were unused. | Modeled scope entry and exit, retained all size and error checks. PASS. |
| 7 | `test_k355_delete_root`, `test_k505_read_root`, `test_k391_restart_upload` | All three link commands failed on the moved node and directory helpers. Each subsequent invocation got exit 127. | Included cluster_nodes.c and meta_nodes.c as in K340 and tracked both dependencies. All three PASS. |
| 10 | `test_store_gc` and `test_store_gc unlimited` | Expected FRAG_FORMAT at one extra byte. Both aborted at test_identity line 106. Join 12 logs the length but serves the intact bytes. | D8. Incompatible K592 assertions. |
| 11 | `test_k670_bench_ok.py` | The closed port yielded exit 1 and “Failed to discover cluster” without the expected BENCH_FAIL. | D8. Run by name. |
| 12 | `test_tmpdir_hygiene.py` | Expected registered temporary paths. K592 and K677 called mkstemp directly. | D2. |
| 1, 7, 9 | `test_make_test_recipe.py` | First missing K279. Final list also missing K435, K486 and K413. Result after registering names was 1760 s with 1750 s allowed. | Wired K279. Listed the manual cases. Moved only the added long K670 cell out of the timed list. 1730/1750 s and 838/900 s, PASS. |
| 4, 8, 9 | `docs-check` | The remote tar tree lacked a Git index. Local checks found missing delegation-error and watch_loop_exit mappings and no concern for efs_dcache_pressure_scan. | Regenerated the key list and registered the new function. Full local PASS at `39109cd90a61`. |

## Commands and interpretation

Joined means the unmodified merge `581d3499c3b3`. Baseline means `7a1711b8fcea`. Each had its own full Git archive on fcstor003, private libfuse 3.18.3 and a fresh XFS run root as in [A](a-joins.md). TCP, ordinary build, no release gate. Full lists were run once. Counts include started test commands, with explicit NOTRUNs and missing executables charged against passes. Build failures are listed separately. The two sanitizers originally stopped at the same storage link errors. The additional runs used the B bookkeeping commit `5c21e478512e`.

```sh
# Under screen, use the A environment for each id, with EFS_MOUNT_ROOT=/tmp/efs/mounts
# and TMPDIR=$EFS_STORE_ROOT/<step>. The step names are fast, long, san, attribution, fix, controls and bench.
make -i -j8 test > "$root/bfast.log" 2>&1                # joined
make -j8 all test-bins                                  # in the separate devel tree
make -i -j8 test > "$root/bfast.log" 2>&1                # devel
# Joined, long and san screens. Sanitizers built with six jobs and ran two entries at a time.
export EFS_EVIDENCE_PORTS=26400-26469
make -i test-long > "$root/blong.log" 2>&1
make docs-check
python3 tests/test_k_register.py
python3 tests/test_make_test_recipe.py
export EFS_EVIDENCE_PORTS=26470-26499 EFS_SAN_JOBS=6 EFS_SAN_RUN_JOBS=2
EFS_SAN_LOGDIR="$root/btsan" make tsan-check
EFS_SAN_LOGDIR="$root/basan" make asan-check
python3 scripts/test_compare.py ../../7a1711b8fcea/bfast.log ../bfast.log --host fcstor003
# Individual probes in the exact merge archives, one command at a time
# 1
python3 tests/test_env_inventory.py
python3 tests/test_concurrent_create_observer.py
python3 tests/test_make_test_recipe.py
# 3
python3 tests/test_k604_fetch_spread.py
# 4
python3 tests/test_k466_release_log.py
python3 tests/test_k676_fallocate_size.py
python3 scripts/gen_diagnostics.py --check
# 7
make tests/test_k355_delete_root
make tests/test_k505_read_root
make tests/test_k391_restart_upload
# 9
python3 scripts/check_concern_map.py docs/how-it-works/write-path-map.md src/client/write.c src/client/put_window.c
# 10
./tests/test_store_gc
./tests/test_store_gc unlimited
# 11 and 12 respectively
python3 tests/test_k670_bench_ok.py
python3 tests/test_tmpdir_hygiene.py
# Additional devel controls
make -j1 tests/faults/efsd tests/faults/units/libefs.a
python3 tests/test_k102_join_rebuild_refused.py
export EFS_TEST_LIBEFS="$root/src/tests/faults/units/libefs.a"
python3 tests/test_d173_cycle.py
python3 tests/test_d173_start_order.py
# Fresh 5c21e478512e archive, plain library
unset EFS_TEST_LIBEFS
make -k -j6 all test-bins
./tests/test_k355_delete_root
./tests/test_k391_restart_upload
./tests/test_k505_read_root
python3 tests/test_k279_message_pause.py
python3 tests/test_k604_fetch_spread.py
python3 tests/test_k676_fallocate_size.py
python3 tests/test_k466_release_log.py
python3 tests/test_env_inventory.py
python3 tests/test_concurrent_create_observer.py
python3 tests/test_make_test_recipe.py
make docs-check
EFS_SAN_LOGDIR="$root/fixtsan" make tsan-check
EFS_SAN_LOGDIR="$root/fixasan" make asan-check
# Local worktree with Git index
python3 scripts/gen_settings.py --check
python3 scripts/gen_diagnostics.py
make docs-check
```
