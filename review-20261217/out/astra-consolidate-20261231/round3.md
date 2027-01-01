# Astra consolidation, round 3

All four named cases passed on `fcstor003` at `3da8dea1a904`. The four commits follow `bb234b9d88d4` on `astra/consolidate-105`.

| Item | Commit | Files | Unit case | Result |
|---|---|---|---|---|
| T1 · K391, K505 | `052a29367578` | `src/server/store.c`, `tests/test_k505_read_root.c` | `test_k505_read_root` → `test_index_limit` | PASS. Both tables stayed at 2,048 slots and 1,536 entries. Lookup and verified read took four probes each on a miss and one each on a hit. A second copy updated the hint and set the duplicate mark. |
| T2 · K429 | `4ca805c1096a` | `src/client/write.c`, `tests/test_k176_flush_park.py` | `test_k176_flush_park.py` → `two_workers` | PASS in default and `K429=1` runs. B finished its stored batch after A parked. One foreground PUT woke A for exactly one retry. |
| T3 · K391 | `a0a56826e6fd` | `src/server/store.c`, `tests/test_k391_restart_upload.c` | `test_k391_restart_upload` → `failed_create` | PASS. With two paths and active inventory, a failed create followed by a retry left one file and one fragment charged. A failed overwrite preserved both. The usage recount agreed. |
| T4 · K592 | `3da8dea1a904` | `src/server/store.c`, `tests/test_k592_fragment_longer.c` | `test_k592_fragment_longer` | PASS. 256 file reports, one limit notice at `long_reads=257` because the first file was read twice, and 260 reads counted. |

K391 stops admitting new keys when it first skips a key. This remains true after a deletion frees space, since a newly admitted key could already have a copy outside the index. Until a fresh inventory rebuild, misses go to the ordinary path walk. The server logs the change once. K505 keeps updating existing hints and uses the home-first walk for missing hints.

The K355 shortcut in `server_delete_fragment_if_sum` still requires a found entry without `UP_DUPLICATE`, so it needed no change.

In T2, a successful batch no longer clears another batch's wake. A successful store consumes the wake, or a new kick lets the next reclaim walk take the retry. The test holds B's completion until A has parked so that B's earlier store cannot wake A.

For T3 I chose removal. After a failed write or sync, the writer closes the descriptor and unlinks only a file it created with `O_EXCL`, still under the fragment mutex. The location tables still record only successful writes. The test injects `EIO` into `writev` after open on path 0, then retries on path 1. If unlink itself also fails and the file may remain, the writer disables active inventory so the next lookup walks the paths. The test did not inject this second error.

## T1 measurement

One run on fcstor003 used the Q3 key sequence and placement. Each synthetic fragment started on its four-path hash home and stayed there when a fifth path was added. K505 was empty with four paths in both runs. The table shows K391 with four paths and K505 with five. The PUT time covers a competing call to the same note function for a known key, including its wait for the writer. It excludes disk and network I/O.

| Run | Keys | Table | Entries / slots | Array | Bytes / stored key | Write lock held | Longest competing PUT observed | PUT at 786,432 entries |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| Q3 · `26bf711a5e9f` | 1,000,000 | K391 | 1,000,000 / 2,097,152 | 80 MiB | 83.89 | 48.590 ms | 48.600 ms | 48.600 ms |
| T1 · `3da8dea1a904` | 3,000,000 | K391 | 786,432 / 1,048,576 | 40 MiB | 13.98 | 25.210 ms | 25.218 ms | 0.002 ms |
| Q3 · `26bf711a5e9f` | 1,000,000 | K505 | 799,818 / 2,097,152 | 80 MiB | 83.89 | 40.452 ms | 40.460 ms | 40.460 ms |
| T1 · `3da8dea1a904` | 3,000,000 | K505 | 786,432 / 1,048,576 | 40 MiB | 13.98 | 22.668 ms | 22.675 ms | 0.002 ms |

Q3 sampled the doubling at 786,432 entries. T1 sampled every doubling and the first refused insertion in each table. Both longest waits in T1 occurred at 393,216 entries, when 524,288 slots grew to 1,048,576. At 786,432 entries neither table grew. These are single-run observations. Each slot is 40 bytes. The array column gives final allocations, and the last resize briefly holds the old 20 MiB alongside the new 40 MiB for that table.

## Verification

The build and each list ran on fcstor003 using the same source archive, with separate builds for the sanitizers. The fast list used ports 26400–26469 and the sanitizer lists used 26470–26499. No time limit changed.

| Command | Round 2 | Round 3 | Result |
|---|---:|---:|---|
| `make -j8 all test-bins` | PASS | PASS | Built the binaries for the named cases and fast list from the archive used for the measurement. |
| `make -i test` | 1,025 / 1,035 | 1,025 / 1,035 | Exit 0, ten NOTRUN, no ignored errors. |
| `make tsan-check` | 205 / 206 | 205 / 206 | Target failed with exit 2. The same single control reported NOTRUN in both runs. |
| `make asan-check` | 213 / 213 | 213 / 213 | PASS, exit 0. |

Each sanitizer list matched round 2 by test name and result, including `d173_store_gc` passing on both builds. The named checks also passed for `test_k355_delete_root`, `test_store_gc`, `test_store_durability`, `test_store_overwrite` and `test_k171_reclaim_count.py`. The K391 restart cases with four and fourteen paths passed alongside the two-path case.

### Fast-list differences from round 2

| Changed line or result | Round 2 · `5182807b6c67` | Round 3 · `3da8dea1a904` |
|---|---|---|
| None | 1,025 / 1,035, ten NOTRUN, zero ignored errors | 1,025 / 1,035, same ten NOTRUN, zero ignored errors |

`scripts/test_compare.py` found zero added or removed commands, zero changed failure classifications and no unexplained count difference. I also checked the combined log for `(ignored)` because `make -i` continues on errors. The totals follow round 2's command parser. The two SKIP entries and the RDMA part of the declaration gate below are outside the ten explicit NOTRUN results.

### Worktree checks

| Command | Result |
|---|---|
| `python3 scripts/gen_settings.py --check` | PASS |
| `python3 tests/test_env_inventory.py` | PASS, including negative controls |
| `make docs-check` | PASS, including both concern maps, diagnostics, failure routes and the PUT lifecycle |

### NOTRUN and skips

| List | Entry | Reason |
|---|---|---|
| Fast | `test_cluster_stop.py` | The cluster stop/remount scripts were absent at `/home/erbmi1/git/cluster`. |
| Fast | `test_rdma_memcheck.py` | `valgrind/memcheck.h` was unavailable. |
| Fast | `test_rdma_xprt` | No usable IB device in the TCP test environment. |
| Fast | `test_rdma_segmented` in normal, interrupt, tcp-violation, deadline, burst, burst-asym and churn modes | All seven reported no usable RDMA device in the TCP test environment. |
| Fast, subcase | `test_declaration_gate` RDMA frame path | No usable IB device. The TCP frame path passed. |
| Fast, SKIP | `test_efs_build.py` | The source archive had no Git checkout. |
| Fast, SKIP | `test_soak_symlink_probe.py` → `test_atomic_refusal_and_targets` | The XFS scratch directory could not store a 4,095-byte symlink target. |
| TSan | `tsan_tsd_destructor` | The control exited 3. This toolchain produced no report with the `credit_destroy` suppression removed, so the control could not demonstrate the case. The runner counted it as a failure. |

## Evidence and head

See [paths.md](paths.md) for the retained scripts, test directories and logs. Under `$HOME/orcd/scratch/efs/astra-cons-20261231/3da8dea1a904/`, `focus.summary` records each named command and exit code. `measure.summary` has the per-resize timings. The list logs are `fast.log`, `tsan.log` and `asan.log`. The tracker released fcstor003 with HTTP 200 after the screens finished. No Astra mounts, member processes or client processes remained.

The new head is the **4 (verification)** report commit on `refs/heads/astra/consolidate-105`. Its sole parent is the tested revision `3da8dea1a904`. Only `round3.md` and `paths.md` differ from that revision.
