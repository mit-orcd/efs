# Metrics integration into devel — November 14, 2026

Purpose: review and integrate `devel-metrics` into current local `devel`, and
qualify the merged functional behavior. Related W113 phase observability;
this is not whole Alpha acceptance or a new performance qualification.

Verdict: **scoped functional integration PASS across complementary hosts**.
The individual runner statuses below remain unchanged: no single full run is
claimed COMPLETE, and unavailable external checks/timing overruns are not
silently reclassified as passes. Local devel receives the reviewed merge and
repairs; no push.

## Source and review

Integration source: `02c8681155d43789c1b92cf08ac8214607929c24`, merging
`devel` `416254f86c1c577f323869bf2351f5498a359428` and metrics tip
`e9ef4ccb285a55545894fab348285339f430504f` in an isolated worktree.
Runtime changes merged without conflicts. Regenerated the conflicting
diagnostics index and all architecture/graph outputs from the combined tree;
no generated graph union was accepted as authoritative.

Reviewed collector ownership/publication/thread retirement, optional reporter
startup after the FUSE fork, batched I/O counter publication, the instrumentation
at client/RPC/writer/Raft/apply boundaries, and overlaps with current devel.
The current devel fixes remain present. No request routing, durability barrier,
quorum, deadline or allocation budget was changed in conflict resolution.
New phase metrics are disabled by default; existing I/O statistics still default
to full. Snapshots remain approximate and inclusive.
No additional runtime fix was indicated by review.

Review found that the benchmark single-arm CLI ignored `--compact`. The
integration follow-up applies the same headroom preflight and fail-closed
pruning used by campaigns, including closed failed arms. A regression exercises
the public CLI and verifies that only result/cleanup receipts remain and the
original workload error propagates. This harness-only follow-up is checked
separately and in the fresh full gate. The first gate exposed missing metrics
headers/link dependencies in 11 extracted-function harnesses. These now include
and link the real collector, without stubbing metrics or weakening assertions.
`gen_settings.py` also corrected the observability inventory count from 35 to
38. The repaired source is `a94b10463557201714c4b5acbd4ead402379ca8f`.

## Environment and reproduction

Linux xorinox, x86_64, kernel `6.12.0-211.67.1.el10_2.x86_64`, GCC
`14.3.1 20251022`, system FUSE 3.16.2, XFS data disk with 2.5 TiB free
at preflight. A new private source/scratch directory is used; no existing
cluster, VM or other agent process is changed. No VM images are created.
Build/test parallelism is eight. Performance comparisons are not run on this
shared host; earlier [bounded overhead evidence](metrics-bounded-20261113.md)
remains scoped to its tested source.

Initial xorinox source archive SHA256:
`2c6ff78607359604519856edf813836c5f5463687a9e8dc8fef224eb734566e1`.
The archive contains the merged tracked source, excluding generated graph
bulk; binary build strings are `unknown` because the source copy has no Git
metadata. Exact binaries are bound independently:

- efsd: `3e53beb5ea41780b8f5781c062adc197088d039c02e7d6e08d7ddac3552b8724`
- efs-fuse: `0da561ebe0c7ccdc9e24037ba920d9886712563e6378a91f4d7da9742cffdedb`
- efs-mgmt: `7f4ac4a4de273ce218f1e3d563e20e14f86309533ec09e09978cd9970f9b1e03`

The fresh repaired full gate runs on fcstor013 (RDMA devices mlx5_0 through
mlx5_3) in a separate private `/tmp` tree. Its first build refused system FUSE
3.10.2's missing `max_threads` member before running any tests. The resumed
clean build uses a task-private copy of existing FUSE 3.16.2, following
`scripts/evidence/task-gh/build.sh` to select the system setuid mount helper;
the shared dependency and host installation are unchanged. `EFS_FUSE_PREFIX`
names that private copy, with a `lib64` link for the standard gate runner.
Repaired source archive SHA256:
`e6015d7c457cb729a6bf10f7e38049cd2a64b23f107dff175323aa39ec515dea`.

From a clean copy of the repaired integration source, with gcc, make, Python, libibverbs
headers and FUSE installed:

```sh
TMPDIR=NEW_PRIVATE_SCRATCH EFS_BUILD_JOBS=8 EFS_TEST_JOBS=8 bash scripts/make_test_summary.sh
# After the suite exits, run each mode once with a distinct output directory:
python3 tests/live/metrics_smoke.py --output NEW_PRIVATE_OUTPUT --mode off
# Repeat for counters, sampled, full.
```

The live smoke uses three normal TCP/O_DIRECT daemons, private loopback ports,
discovery disabled, 1 GiB quota per daemon, two independent FUSE mounts, and 128 fsynced 4096-byte
files verified through the second mount. Enabled modes check reported stages,
zero unavailable threads, and mode-specific sample counts. Each fixture must
close all five processes and leave zero mounts before pruning. Deadline is
600 seconds per smoke; suite command deadlines remain the committed 900 seconds.

## Validation

Initial xorinox full gate: 696 commands, 14 FAIL, 11 NOTRUN, 797 seconds,
27-second build, four over-budget rows. Failures were the 11 harness build
errors, stale settings count, `test_qualify_driver.py` refusing fixtures under
`/data1/efs` (corrected to a private `/tmp` scratch), and `test_bench_cli.py`
seeing only one 117 ms read in its 50 ms arm. The benchmark reported zero I/O
errors; its unchanged isolated rerun passed. No timing threshold was changed
and the initial failure remains in the compact record. Nine NOTRUN entries
needed usable RDMA hardware; two were existing external-script/hardware-driver
host limits. This original run is FAIL, not retrospectively relabeled PASS.

All 17 xorinox follow-up commands passed: rebuilt binaries, generated settings,
the location-sensitive driver check, every repaired harness (including apply
ring TSan/negative controls), the unchanged benchmark CLI, and metrics controls.
The original four-mode functional smoke also passed in off/counters/sampled/full:
128 files and 524,288 verified bytes each, all five process exits zero and no
remaining mounts. Each raw fixture was pruned immediately after closure.

Fresh repaired fcstor013 full gate: 696 commands, 3 FAIL, 8 NOTRUN, 837 seconds,
38-second clean build. All three failures were host sanitizer runtime limits:
`test_kv_key_prefix.py` could not attach LeakSanitizer under `ptrace_scope=2`;
`test_session_latch_tsan.py` and `test_apply_ring.py` could not link the absent
`/usr/lib64/libtsan.so.0.0.0`. Five additional sanitizer probe paths reported
NOTRUN for the same host limitations. The other three NOTRUN entries were the
external cluster scripts, missing Valgrind headers, and the qualification-driver
self-test's external hardware lane. RDMA declaration/transport and all seven
segmented cases ran without failure. The four over-budget rows were K110
barrier history (10.1/10 s) and D39 model shards (57/45, 32.3/25, 10.8/10 s).
Their budgets were not changed; they are timing limitations, not a performance
acceptance. All four post-gate metrics smoke modes PASS with the same exact
file/byte counts and zero remaining processes/mounts.

Corrected-source xorinox fast gate on the large XFS data disk: **561 commands,
0 FAIL, 11 NOTRUN, 32 seconds, 27-second build**. Its runner status is INCOMPLETE
because nine checks need usable RDMA hardware (covered on fcstor013), alongside
the existing external-cluster-script and qualification-driver host limits.
The five remaining sanitizer checks from fcstor013 ran separately on xorinox:
`session_latch_tsan`, `apply_ring`, `raft_ack_window`, `stage_evict_lru`, and
`sanitizer_gate`, all rc 0 with **no NOTRUN**. Key-prefix, read-index and host-outbox
sanitizer controls passed in the fast suite. This is complementary coverage,
not a fabricated clean single-host full-gate result.

An earlier attempt at this fast gate used xorinox's small root-filesystem
`/tmp` (12 GiB free). Seven tests failed on safe-headroom startup refusal or
associated interrupted cleanup. The final attempt used a fresh directory on
`/data1/maik` under the existing account; no quota, headroom policy, host
configuration or test assertion was relaxed. That failed summary is retained
compactly; its raw source and stores were removed.

Final fcstor013 binaries (same repaired source archive):

- efsd: `05b106940f84723174f1004b09a5db8e905d863ded8789efdc87b40a1c3b1160`
- efs-fuse: `1274dffb2dd99acf818820f7311f08ad60c49bbffd4662bcbbac7f775254618b`
- efs-mgmt: `bc96cc6e4213fdb72aa1e1bdde453505940f0200046c53ba8e85f648185e2ff7`

fcstor013 environment: Linux `5.14.0-687.39.1.el9_8.x86_64`, GCC 11.5.0,
private FUSE 3.16.2, 406 GiB root-filesystem free at preflight. The existing
shared dependency and sanitizer/security policy remain untouched.
Local collector/report/pruning controls PASS. Local collector ASan/UBSan and
TSan controls PASS in off/counters/sampled/full and 64-slot exhaustion modes;
no sanitizer diagnostics. This is collector-only sanitizer coverage, not a
whole-library sanitizer claim, and Mac LSAN is not claimed.

Documentation and recipe checks PASS. Canonical graph rebuild PASS:
20,520 nodes, 86,800 edges and eight known-bug navigation checks. All 13 graph
tests PASS; 2,159 unresolved call edges remain an explicit navigation gap.

## Retention

Only compact source/build identities, gate summaries, mode receipts and cleanup
records remain under ignored `artifacts/metrics-merge-20261114/`, with
`PRUNED.txt`. Copied receipts were hash-verified before cleanup. All new raw
stores, payloads, source/build copies, raw logs and task-private FUSE files were
removed after verifying no owned processes or mounts remained. No VM images
were created. The temporary integration worktree/source archives are removed
after the local fast-forward; the metrics branch and its earlier compact
performance evidence remain. Nothing is pushed.

Reproduction needs the committed source and documented toolchains, not any
removed capture. Use a fresh scratch directory with sufficient safe headroom;
the qualification-driver harness refuses fixtures under `/data1/efs`. On
xorinox the writable data-disk fixture was under `/data1/maik`; on fcstor013 it
was under `/tmp`. Run the remaining sanitizer commands above unchanged on a
host where their runtime probes work. External cluster-control integration
and full Alpha acceptance remain outside this scoped merge verdict.
