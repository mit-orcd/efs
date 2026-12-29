# EFS metadata database · Dec 29

## 1. Unchanged v1.0.2-alpha

The tag resolves to `4cdd730c418fd956f6159bcb3577854b9510a452`. This is a new run of the tagged server. The earlier 20 first-election stops used the pre-tag revision and a different stop rule.

| Run | Leaders, ms | All servers list all voters, ms | All membership records reported, ms | Result |
|---:|---:|---:|---:|---|
| 1 | 2943.394 | 2425.939 | 2955.022 | PASS |
| 2 | 3354.333 | 2425.089 | 3499.661 | PASS |
| 3 | 3168.193 | 2625.229 | 3681.745 | PASS |
| 4 | 2812.566 | 2244.525 | 3292.475 | PASS |
| 5 | 3072.820 | 2425.839 | 3084.345 | PASS |
| 6 | 2942.217 | 2425.414 | 2953.842 | PASS |
| 7 | 2994.372 | 2426.461 | 3508.563 | PASS |
| 8 | 3218.902 | 2625.510 | 3693.424 | PASS |
| 9 | 3072.152 | 2425.608 | 3083.746 | PASS |
| 10 | 3046.986 | 2426.456 | 3058.589 | PASS |
| 11 | 3191.474 | 2625.185 | 3700.848 | PASS |
| 12 | 4046.951 | 3427.452 | 4490.613 | PASS |
| 13 | 2968.693 | 2427.459 | 2980.045 | PASS |
| 14 | 2968.199 | 2426.321 | 2979.804 | PASS |
| 15 | 2969.177 | 2427.122 | 2980.886 | PASS |
| 16 | 2995.684 | 2426.737 | 3007.418 | PASS |
| 17 | 3248.651 | 2426.121 | 3488.932 | PASS |
| 18 | 3048.981 | 2427.501 | 3060.996 | PASS |
| 19 | 3047.123 | 2426.370 | 3058.861 | PASS |
| 20 | 2943.434 | 2426.563 | 3481.246 | PASS |

20 of 20 completed runs passed. Median time to agreed leaders was 3047.055 ms. Median time to matching membership was 3084.046 ms. Median observed gap was 11.876 ms.

All timings are measured on fcstor012, three fresh servers per trial on TCP loopback. Monotonic time starts just before the first process starts, after seed initialization. No explicit mkfs. Leaders means all three distinct servers name the same nonzero leader for each group. The membership time requires all six voter sets to contain 1, 2 and 3, with no transition, and matching live membership values for both groups on every server. The latter checks use kind 55 keys 000137 and 000237. Times include sequential polling and are upper bounds on when these states became observable. The interval includes the probes.

PASS also requires three normal exits and an independent read-only inspection of all six stopped records. The reader decodes and compares the actual three-member records. The timings do not measure individual disk syncs. The first observation of all six three-voter masks alone is in the last column of stores/times.tsv.

Retained on fcstor012 in /data1/09/astra102-tagtime-20261229/ including the test driver, build log and raw observations. The read-only checker is /data1/09/astra102-sample-20261229/formation-read.

## 1. Development branch, same method

`astra/meta-102` at `ec6444f3b3cccb04bad120870fefb8034eef8b43`, efsd-meta in metadata-only mode. Both series used three servers and their matching management binary, no mount or explicit format request.

| Run | Leaders, ms | All servers list all voters, ms | All membership records reported, ms | Result |
|---:|---:|---:|---:|---|
| 1 | 3091.684 | 2425.760 | 3102.681 | PASS |
| 2 | 3017.220 | 2423.833 | 3028.440 | PASS |
| 3 | 3067.505 | 2422.341 | 3079.075 | PASS |
| 4 | 2940.350 | 2423.747 | 3344.635 | PASS |
| 5 | 3167.904 | 2422.934 | 3345.455 | PASS |
| 6 | 2783.266 | 2241.982 | 2794.868 | PASS |
| 7 | 2938.024 | 2422.642 | 3340.298 | PASS |
| 8 | 3017.904 | 2423.365 | 3028.916 | PASS |
| 9 | 2992.275 | 2424.482 | 3003.280 | PASS |
| 10 | 3212.250 | 2622.314 | 3223.521 | PASS |
| 11 | 3262.570 | 2421.943 | 3339.610 | PASS |
| 12 | 2988.871 | 2421.200 | 2999.894 | PASS |
| 13 | 2939.117 | 2422.901 | 3348.054 | PASS |
| 14 | 2939.987 | 2422.905 | 2951.625 | PASS |
| 15 | 3626.187 | 2828.251 | 3637.455 | PASS |
| 16 | 3239.974 | 2621.496 | 3250.837 | PASS |
| 17 | 3301.988 | 2424.467 | 3347.427 | PASS |
| 18 | 3223.226 | 2423.398 | 3234.775 | PASS |
| 19 | 2989.686 | 2422.689 | 3330.383 | PASS |
| 20 | 3517.351 | 2827.270 | 3527.451 | PASS |

20 of 20 completed runs passed. Median time to agreed leaders was 3042.704 ms. Median time to matching membership was 3242.806 ms. Median observed gap was 11.559 ms.

Retained on fcstor012 in /data1/09/astra102-metatime-20261229/. Both runs used 24200–24259. The revisions and modes differ. These are startup observations. They cannot isolate a performance change.

The membership check finished more than 100 ms after the leaders check in 9/20 tagged trials and 5/20 branch trials. The longest observed gaps were 537.812 and 408.937 ms respectively. Some of that time belongs to the checks themselves. No delay of a fixed length proves completion.

**Stopping at election remains not sufficient as a completion test.** The earlier test stopped at first agreed leaders. Group 2 was missing in 5/20 trials on 7c714eee80, 4/20 on f39c3203af and 10/20 on d8f6399d32 after the retry change. All three members lacked the record in each affected trial. The retry unit now passes all 13 cases. The later stop rule does not repair the earlier failure. An interruption after commitment with application held led to three clear startup refusals. The other three interruption cases completed after restart.

## 2. Stand-alone metadata library

The first four commits had already extracted the ten definitions from store.c. The ten commits below added one requested function each to `libefs-meta.a` without rewriting that history. The new shared units are src/server/meta_nodes.c and src/server/meta_rejoin.c. The final move routes the existing one-function health object through the library. The two server modes still provide their own reclaim implementation.

| Move | Function | Commit | Original definition preserved | Requested symbols in library | Targeted checks |
|---:|---|---|---|---:|---|
| 1 | server_format_storage_paths | b0f6944373a6 | Yes | 1 | 14/14 PASS |
| 2 | server_local_node | 7f32974031a9 | Yes | 2 | 14/14 PASS |
| 3 | server_dedupe_nodes_locked | 356197e09b8a | Yes | 3 | 14/14 PASS |
| 4 | server_sync_local_membership | c4ffc4d03323 | Yes | 4 | 14/14 PASS |
| 5 | server_nodes_mark_dirty | a925278d8942 | Yes | 5 | 14/14 PASS |
| 6 | server_nodes_flush_dirty | 602675d859e9 | Yes | 6 | 14/14 PASS |
| 7 | server_save_nodes | bbe302df391b | Yes | 7 | 14/14 PASS |
| 8 | server_load_nodes | d7a9ac32fe1b | Yes | 8 | 14/14 PASS |
| 9 | server_rejoin_cluster | dd04c412e35d | Yes | 9 | 14/14 PASS |
| 10 | server_gc_status | 49235589a48c | Yes | 10 | 14/14 PASS |

On fstor007, built both ordinary and metadata-only servers at each exact commit. Compared all ten definitions as bytes, from declaration through closing brace, against store.c at 0c35bcf07b. Checked the archive and both executables with nm. Each daemon contained all ten symbols exactly once at every step. Build and unit output remains in /data1/efs/runs/astra102-move1-20261229/ through /data1/efs/runs/astra102-move10-20261229/, one directory per row.

The fourteen existing checks were D173 identity, message format, data gate, delegation, discovery mode and HELLO, plus store GC, reclaim, overwrite, delete accounting, heartbeat shutdown, store inventory, the offline boundary fixture and the SALT retry unit. No claim of an unfiltered release suite. The tech lead owns the four POSIX suites.

## 3. Offline metadata tests

**PASS.** `make -j8 test-meta-only` passed all 11 units on fstor007 at `95be64e1d26fd89749ffea6cf7babebc8fa123d8`. The unit build had no src/client directory, no prebuilt objects or libraries and an absent FUSE prefix. No client, daemon, mount or listening port was used. A separate `make -j8 efsd-meta` then linked the server from that same tree. Checked that the client tree, libefs.a, efs-fuse and efs-bench were absent.

| Unit group | Tests or proof | Result |
|---|---|---|
| 7 C units | Identity, message format, request gate, delegation, discovery, tool response and HELLO | 7 PASS |
| Command coverage | Every command, message and row classified | PASS |
| Formation | 13 retry and error cases from host_form | PASS |
| Shared library | Real peer table, rejoin and concurrent heartbeat against in-memory peers | PASS |
| Inspection | Synthetic KV, partial and divergent membership, read-only digest and refusal cases | PASS |

Commit c3c51c78bd split the targets. Its first clean build exposed duplicate send and receive symbols in the in-memory peer. Commit 95be64e1d2 gives the fixture private names. Both runs are retained on fstor007 under /data1/efs/runs/astra102-offline-20261229/ and /data1/efs/runs/astra102-offline2-20261229/. See units.log, build.log, library-files.txt and server.log in the second run. Existing compiler warnings include possibly uninitialized iterator lengths in kv.h and an unused host_pub_unit_by_ino in raft_host.c.

`make test-meta-live` keeps the separate booked-host cluster matrix. It had 14/14 passes before the archive move at b7b741d491. Those cases required the client tools. They included restart and rejoin, ending a test server during writes, leadership transfer, image recovery, directory spread with the test threshold, missing-record startup refusal and offline inspection. Both missing-record cases used metadata-only mode. Inspection used stopped synthetic stores. The live matrix was not repeated after extraction.

## Checks and retained evidence

On x86 fstor007 at 95be64e1d2, all seven selected entries passed under the address checker and all seven under the thread checker. These are focused lists. The live recovery runs and unit checks are separate.

| Production source or harness | Entry in both lists |
|---|---|
| src/server/meta_nodes.c | d173_boundary |
| src/server/cluster_nodes.c | d173_boundary, d173_store_gc |
| src/server/meta_rejoin.c | d173_boundary |
| src/server/cluster.c | d173_boundary, heartbeat_shutdown |
| src/server/server_health.c | d173_boundary, d173_store_gc |
| src/server/storage_none.c | d173_boundary |
| src/server/storage_port.h | d173_boundary |
| src/server/metadata_only.h | d173_data_gate |
| src/server/raft_host.c, extracted formation path | d173_salt |
| src/mgmt/efs_mgmt.c status and src/client/bench_lat.h | d173_status |
| src/bench/meta_inspect.c, tests/live/d173_formation_read.c and d173_inspect_input.c | d173_inspect |

The final checker logs are in /data1/efs/runs/astra102-asanlib-20261229/ and /data1/efs/runs/astra102-tsanlib-20261229/. Both host holds have been released. All run directories remain. No board messages, merge or push.

Earlier supporting directories below use the name `astra102-<name>-20261229`.

- fcstor012, /data1/09/ — plain, merge, sample, retry and list. The stage checks and 14 live cells are in astra102-list-20261229/stores/.
- fstor007, /data1/efs/runs/ — fastplain, fastmerge, units0, mergechecks, splitA, splitB, splitC, splitD, final, asan, tsan, asan7 and tsan7.

At the final head, the code graph rebuilt, all 15 graph checks passed, and make docs-check and git diff --check passed. Graph output is untracked. The active worktree retains the four earlier draft notes on formation, storage, loader design and future measurements. This status file is the handoff for the three steps.

**Outcome.** On local branch `astra/meta-102` at `95be64e1d2`, the 40 formations that waited for membership, all ten individual library moves and all eleven client-free units passed their stated checks. An election alone still does not establish that every member stored both records. A positive completion signal and the ordinary release suites remain open. No requested step was declined.
