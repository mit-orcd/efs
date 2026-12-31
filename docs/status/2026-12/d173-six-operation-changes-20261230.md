# D173 · Five changes to metadata operations

30 December 2026 · `astra/meta-102` · [Original baseline and profile](d173-six-operations-20261230.md)

**PASS for this workload.** Five successive builds, five rounds of each of
six operations with each leader placement. All 300 measured cases passed
their content checks. One 32-thread client used the existing 14,328,000-file
database over TCP on three physical voters. No mount or fragment storage.

## Effect of each change

Each pair is **leaders together / split**. Rates are median operations per
second. Each p99 is the median of five round p99s in milliseconds. Each
comparison uses the immediately preceding build. One readdir is a complete
1,000-name listing, including all four pages and the name checks.

| Step | Operation | Before /s | After /s | Change | Before p99 ms | After p99 ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | unlink | 3,664 / 3,807 | 5,064 / 5,401 | +38.2% / +41.9% | 14.300 / 18.045 | 10.527 / 9.235 |
| 2 | readdir | 3,672 / 5,604 | 15,956 / 14,325 | +334.6% / +155.6% | 16.652 / 8.885 | 2.658 / 2.918 |
| 3 | lookup | 117,779 / 136,929 | 120,877 / 151,115 | +2.6% / +10.4% | 0.418 / 0.392 | 0.410 / 0.370 |
| 3 | getattr | 134,379 / 150,594 | 130,325 / 178,583 | -3.0% / +18.6% | 0.368 / 0.388 | 0.367 / 0.307 |
| 4 | rename | 2,825 / 2,908 | 2,975 / 3,119 | +5.3% / +7.3% | 53.213 / 46.929 | 45.103 / 44.895 |
| 5 | mkdir | 13,434 / 12,144 | 13,984 / 13,771 | +4.1% / +13.4% | 3.429 / 4.274 | 3.512 / 3.977 |

## End to end

| Operation | Original /s | Final /s | Change | Original p99 ms | Final p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| lookup | 111,214 / 143,575 | 107,464 / 147,839 | -3.4% / +3.0% | 0.430 / 0.362 | 0.483 / 0.356 |
| getattr | 134,207 / 168,752 | 120,583 / 162,066 | -10.2% / -4.0% | 0.375 / 0.302 | 0.445 / 0.317 |
| readdir | 3,754 / 5,302 | 15,550 / 14,664 | +314.2% / +176.6% | 15.546 / 9.361 | 3.050 / 3.039 |
| rename | 3,152 / 3,032 | 2,918 / 2,766 | -7.4% / -8.7% | 22.068 / 46.546 | 36.162 / 53.779 |
| unlink | 3,664 / 3,807 | 5,150 / 5,169 | +40.5% / +35.8% | 14.300 / 18.045 | 16.495 / 17.815 |
| mkdir | 12,062 / 11,896 | 13,984 / 13,771 | +15.9% / +15.8% | 3.782 / 17.174 | 3.512 / 3.977 |

**Unlink and readdir are the clearest gains.** Both held up on later
builds. The median readdir bursts on y2 lasted only about 8–9 ms.
A longer alternating test is needed for sustained throughput. Unlink's
final grouped p99 was higher than at baseline despite the throughput gain.

**Mkdir improved in both placements.** The timings varied considerably.
The final grouped rates spanned 6,988–14,539/s. **ReadIndex and rename
need another comparison.** Grouped getattr fell on the wakeup change.
The read gains with split leaders were smaller or absent on subsequent
builds. The local rename batch saved proposals but final rename throughput
and p99 were worse than the original baseline in both placements. Compare
matched alternating builds before treating either as a general speedup.

## Changes and checks

1. **Unlink**. In `src/meta/metadata.c` the nlink and eviction walks
   prefetch the inode index in a later shard. An indexed table with zero
   chunks needs no chunk-count probe. The walk still visits every loaded
   table. The client still protects open, dirty, pinned and locked files.
   `tests/test_stage_evict.c` now covers a nameless last-link row with
   a distant alias and unrelated live chunks.
2. **Readdir**. In `src/meta/meta_apply/readdir.c` the page keeps the
   values it already decoded. It may use them when a complete intent scan
   was empty and the shard revision stayed unchanged over both scans.
   `metadata_dirty` in `src/kv/kv_lsm.c` advances that revision on both
   intent and dentry writes. Changes, saturation, staged writes, storage
   errors, non-LSM stores and split-local resolution retain point reads.
   There is no new lock across scans. Tests cover an intervening change,
   an unavailable revision, intents, the resume cursor and migration.
3. **Lookup and getattr**. `host_read_control` in `src/server/raft_host.c`
   starts a pending round, publishes and records eligible proofs under the
   existing locks. `host_waiters_wake_release` in `src/server/group_view.c`
   drops the host mutex before signalling. The reader still needs a
   fresh round and the appropriate applied index. The three live drain cases
   in `tests/test_read_proof_shutdown.py` passed separately. The first
   invocation lacked its compiled client and stopped before starting a
   cluster. I built the missing prerequisites and ran the full test.
4. **Rename**. `host_rename_txn_prepare` uses the existing transaction
   batch for eligible local proposals. This requires one participant shard,
   the same LOCAL directory, a file, an absent target and no expiry move.
   The single-shard unit exercised six ordered PREPAREs in one proposal.
   It failed the one-proposal assertion against the prior commit. On the new
   build it passed, including no DECIDE on failed submission or BUSY apply.
   The decision, resolution and subsequent layout checks remain in force.
5. **Mkdir**. `efs_kv_mkdir_shard` in `src/kv/kv_key.c` already keeps
   nested directory inodes in their parent's group. The timed cases create
   nested directories. The scattered root children are setup. In
   `src/client/inode_rpc.c`, `rpc_create_target` now prefers the parent
   group for these requests when both voter sets coincide (one to three
   known members). Root children, unknown membership and larger memberships
   retain dual routing. The route assertion failed on the prior code and
   passed after the change. The test checks one operation identity per call.

### What the rename change saved

| Leaders | Applied entries before | After | Log syncs before | After |
| --- | ---: | ---: | ---: | ---: |
| Together | 116,956 | 65,095 | 32,187 | 32,604 |
| Split | 117,849 | 65,803 | 33,792 | 33,445 |

The applied deltas sum both groups on one voter between the initial
position and the final digest. Each window includes setup, warmup,
all six operations, checks and any concurrent housekeeping. It contains
10,368 renames. Five fewer entries per rename would save 51,840 entries.
The observed savings were 51,861 and 52,046. The sync columns sum the
last `batch-obs` log sync counters across all three voters, including
startup (`src/raft/raft_log.c`, `BO_SYNC`). They are separate counters
with a broader interval. A reduction in entry count did not produce a
similar drop in durable syncs. No quorum or persistence setting changed.

## Throughput across the whole sequence

| Build | Lookup | Getattr | Readdir | Rename | Unlink | Mkdir |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Baseline | 111,214 / 143,575 | 134,207 / 168,752 | 3,754 / 5,302 | 3,152 / 3,032 | 3,664 / 3,807 | 12,062 / 11,896 |
| Unlink | 112,961 / 141,620 | 139,578 / 158,309 | 3,672 / 5,604 | 3,114 / 2,733 | 5,064 / 5,401 | 11,298 / 10,560 |
| Readdir | 117,779 / 136,929 | 134,379 / 150,594 | 15,956 / 14,325 | 2,838 / 2,860 | 5,427 / 5,442 | 14,502 / 11,008 |
| ReadIndex | 120,877 / 151,115 | 130,325 / 178,583 | 15,883 / 15,239 | 2,825 / 2,908 | 5,414 / 5,411 | 14,324 / 12,670 |
| Rename | 117,335 / 146,851 | 129,789 / 167,441 | 16,301 / 15,419 | 2,975 / 3,119 | 5,208 / 5,389 | 13,434 / 12,144 |
| Mkdir | 107,464 / 147,839 | 120,583 / 162,066 | 15,550 / 14,664 | 2,918 / 2,766 | 5,150 / 5,169 | 13,984 / 13,771 |

### Separate finding during the unlink test

A local staging test with parent 128, regular file 129 and 128 shards
observed a successful lookup, then `EFS_ERR_NOT_FOUND` from
`efs_export_unlink_name_ex(..., 1)` and absence afterward. This reproduced
on both `bc97d302876a` and `e81e99fafbbf`. In `src/meta/metadata.c` the
`if (ptab != dtab)` following `remove_inode_slot` guards the success return,
so the equal-table path can look for the same name again. The client
at `src/client/ops.c:2521` ignores this local return after the authoritative
RPC. No user-visible unlink failure was observed. This separate issue
remains open. The benchmark change did not alter the return path.
The local reproducer `six-cross-shard.c` sits with the receipts. It uses
the sparse-ghost test with 129 in place of 256 and logs the two results.

## Reproduce and verify

Use the [baseline procedure](d173-six-operations-20261230.md#repeat)
with identical warmup and loop counts, stock persistence settings and
the same TCP ports, local NVMe slots and voter addresses. Ordered voters
were fcstor004, fcstor009 and fcstor011. The client and group 0 leader
ran on voter 1. Group 2 ran on voter 1 first and voter 3 second.
Use exclusive tracker holds. Check mounted, writable `/data1/03`,
the prior orderly receipt, PID, persisted store and closed ports on
each host. The retained stores are
`/data1/03/astra102-d173-three-t0gbig-20261230/nN`. Keep the stores
and logs in place. Each pass uses a new prefix. Only the files made
and verified by that pass are unlinked.

| Run prefix | Source | Server SHA-256 prefix | Client SHA-256 prefix | Together / split log SHA-256 prefixes |
| --- | --- | --- | --- | --- |
| x1 | `a93c372adff1` | `446db496935391a8` | `ebefa95a77ac6e7f` | f16254189991f07a / b6ff78942bdef3ff |
| y1 | `30aeace7bc4a` | `c0f2ee3286a8dfc8` | `96fa6043d3e839b6` | 70094d8acc1c9f72 / dff41f5808b483f2 |
| y2 | `2d9cc5bb662d` | `fa1304d7459c1697` | `d803c11be4643fb5` | 90c14569830a13a5 / e4d9991fa07ddb7d |
| y3 | `182d851760b3` | `e2f59e8e8e05868f` | `b0c5c44f70830238` | 12bf104bdae9c6b5 / 6ef8ebea8b7ecdb3 |
| y4 | `69f5940244f6` | `5e8059fcc4b9f317` | `55359bfd8c6b000b` | 8fdc075496385df4 / 2065ca11fda8d224 |
| y5 | `e81e99fafbbf` | `da038dacf7b08f81` | `2947253fc3aeaccd` | dc3f0249bf95634f / 8614c4454cc7467f |

The original baseline server was `0f3e66927024`. Its client source is
listed under x1. For y1 through y5 send each source commit via
`send-src.sh`. On voter 3 unpack the corresponding tree with `git archive`.
Use a fresh archive for each build. Run the following in that order,
with the unit checks after building the regular library and before
adding server measurement counters.

```sh
make -j4 -f Makefile -f scripts/evidence/d173-batch/six.mk EXTRA_DEFS=-march=x86-64-v3 six
cc -O2 -march=x86-64-v3 -std=gnu11 -pthread -Wall -Wextra -Werror -Iinclude -o stopped-digest scripts/evidence/d173-batch/stopped_digest.c libefs.a -lm -ldl -libverbs
python3 -B scripts/evidence/d173-batch/instrument.py --follower --view-waits
make -j4 EXTRA_DEFS=-march=x86-64-v3 efsd efs-mgmt efs-bench
```

The chosen unit checks passed. Build each C target with the same flags.
Run each Python name as `python3 -B tests/test_NAME.py`. The unit stores
use `EFS_STORE_ROOT` in a separate directory under the assigned slot.
The test time limit was 180 s each except K114 (100 s). For the shutdown
test first build `tests/test_read_proof_shutdown_client tests/faults/efsd efs-mgmt`.
Run `EFS_TEST_KEEP=1 python3 -B tests/test_read_proof_shutdown.py` on
voter 1 in a separate test root. Its three fixture stores remain under
`/data1/03/astra102-d173-y3-drain-20261230/`.

| Step | C tests or arguments | Python tests |
| --- | --- | --- |
| y1 | `tests/test_stage_evict`, `tests/test_hardlink_alias`, `tests/test_child_vec_index` | `stage_evict_lru`, `k485_late_row`, `opid_admission` |
| y2 | `tests/test_meta_apply test_readdir_ test_stored_decode_owner` | `readdir_migration_race` |
| y3 | `tests/test_read_proof`, `tests/test_group_view` | `read_control_host`, `read_waiters`, `readindex_admission`, `k341_read_round_start`, `read_proof_shutdown` |
| y4 | — | `txn_prepare_batch_rename`, `txn_batch_apply`, `txn_batch_mixed`, `txn_prepare_batch`, `k166_rename_dseq`, `k126_rename_split_absent`, `k149_rename_victim_order`, `rename_budget`, `txn_apply_retry` |
| y5 | — | `opid_admission`, `create_retry_identity`, `metadata_read_route`, `dual_ladder_not_primary`, `metadata_retry_budget`, `w155_identified_resolve`, `w155_report_resolve`, `k497_report_unformed`, `k114_read_sites mkdir`, `k114_read_sites report` |

Copy the same measured binaries to their hosts and verify checksums.
Run `timeout 1100 ./six "$seed" "$fresh_prefix" baseline "$new_phases"`
on voter 1 after the three seed checks. Use `six_summary.py` with
`--split` for the second placement. The 10 runs each retained the previous
full digest as origin and checked the new starting position. Both groups
matched across three voters after every placement with equal commit
and apply positions. Terms and leaders stayed stable within each run.
All 30 measured daemon stops reported orderly exits with metadata persisted.
No observed Raft log sync errors.

The series began at 14,380,601 inode rows. All 14,328,000 original files
were retained. The final count of 14,486,201 includes 105,600 new parent
and mkdir directories. The final offline check ran
`timeout 250 ./stopped-digest "$store/mdraft/kv"` on each stopped store.
All three compared equal to each other and to the final live counts
and per-kind digests for 29,562,407 keys per voter. The group 0 and 2
positions were 7,941,668 and 7,914,564. Each stopped report had SHA-256
`99b7e2322e833d6a894cf05b60d15c62b3bca8b6a4252d18041d51a7b15618db`.
All three tracker reservations were released.

Retained receipts use the baseline evidence roots. The ten run names are
`y1gbaselinea` through `y5gbaselinea` and `y1sbaselinea` through
`y5sbaselinea` under `~/orcd/scratch/efs/astra102-d173-three-20261230/`
and locally under `astra102-package5/d173-three-20261230/`.
`six-operation-series.tsv` includes the original 60 rows and 300 new ones.
The log hashes above cover `six.log`. Positions are in `pre.txt` and
`digest.txt`. The last counter samples are `n1.last` to `n3.last`.

**Scope.** These were sequential short runs, always together first.
The client shares CPU with voter 1. Cache warmth, changing directory
prefixes, an increasing directory count and background work add variation.
Only fresh names, same-parent non-overwriting renames and empty file
unlinks were timed. There was no FUSE, RDMA, physical power-loss test
or full release gate. These are observations on this workload.
