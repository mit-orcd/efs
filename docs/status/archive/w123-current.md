# W123 crash recovery — current state

Undated on purpose: this page is the one place that says where W123 stands. Update it when the source, verdict, failures, active run or next action changes; dated evidence pages keep the detail.

**W123 data cleanup ([D140](../decisions.md), user, Dec 14).** Removed so far: efs1 /data1/efs/w123 (by codex-1); fcstor003, 321 paths, 131,454 MiB (/data1/01, 02 and 03/efs-w123-fleet and the w123-* entries under /data1/01/efs/evidence and /data1/14); fcstor005, 9 paths, 62,856 MiB (/data1/01, 04, 05, 06 and 07/efs-w123-fleet and four /data1/01/efs/evidence/w123-* entries); fcstor006, 10 paths, 53,232 MiB; fcstor011, 6 paths, 53,931 MiB; fcstor012, 6 paths, 52,230 MiB (each the five efs-w123-fleet directories and their /data1/01/efs/evidence/w123-* entries). fcstor004, 90 paths, 2,305,266 MiB (/data1/01, 04, 05, 06 and 07/efs-w123-fleet and 85 /data1/01/efs/evidence/w123-* entries). fcstor007-010, 18 directories, removed by codex-2 together with the old RDMA tree (D139). The removed stores cannot be used for a rerun. The branch and the verdict below are unchanged.

**fcstor013 — D140 complete, Dec 16.** Codex-8 removed all 34 paths in codex-4's inventory (EFS tracker thread 7, reply 214). These were five `efs-w123-fleet` directories in the slots below and 29 named entries under `/data1/01/efs/evidence`. A separate check confirmed every path absent and found no names containing `w123` under `/data1` regardless of case. Astra matched all 34 receipt entries to the inventory and verified the checkout was released (thread 30, reply 232). The W123 hold on K378 is lifted. A fresh checkout is required.

Codex-8 checked the mount boundaries, ownership, allocated sizes and active workload references before removing the exact names without following nested links. Process visibility was limited to the regular account. The check excluded identified PAM and SSH login infrastructure with unreadable descriptors (thread 30, reply 227).

The inventory occupied 1,322,688,262,144 bytes. Available space increased by 1,332,469,780,480 bytes across the five filesystems between the initial and independent final readings. The latter includes any concurrent filesystem changes.

| Volume | Available before (bytes) | Available after (bytes) | Increase (bytes) |
| --- | ---: | ---: | ---: |
| `/data1/01` | 7,665,286,590,464 | 7,673,681,342,464 | 8,394,752,000 |
| `/data1/04` | 6,388,316,139,520 | 7,673,681,408,000 | 1,285,365,268,480 |
| `/data1/05` | 7,666,521,792,512 | 7,673,681,408,000 | 7,159,615,488 |
| `/data1/06` | 7,657,460,502,528 | 7,673,681,408,000 | 16,220,905,472 |
| `/data1/07` | 7,658,352,168,960 | 7,673,681,408,000 | 15,329,239,040 |

Inventory SHA-256 `506d5f2ec037ceacd3a48e35344da42a7c7626a1dcd24cddd1bac6de9a05ad5b`. Removal and verification receipt SHA-256 `74c5aededc38c04aa61b3c8f61bc732244b36eb327e37a8fe13e93f85f515448`. Tracker thread 30 identifies both files.

**Other hosts pending.** fcstor014 and fcstor015 refused sessions at the last check.

**Last recorded checkpoint (Nov 2, 2026; head and port study updated Nov 4)**

Runtime and branch-head details below were not revalidated in the Nov 12
documentation review. Do not infer that the named supervisor still runs.
The branch has new commits dated Nov 12 that this page does not describe.
Selected standalone fixes have since been ported to devel (see the
[November ledger](../2026-11/ledger.md)); this does not accept the whole W123 feature.

- **Source and branch:** branch `devel-w123-recovery`, head `90fc6f34b` (Nov 3, docs; last source change `7b14ff5de`). Active corrected source under test: `c549df4df4d818013c966d1d3c59cccabb01be78` (immutable archive SHA256 `e12488ea5abd6f8645e7311aff16e93ad4af0bebbded7973f59e5a05dae40b9c`). The branch is not merged into devel and nothing is pushed; the dated W123 pages named below exist on that branch and are filed here when it merges.
- **Verdict:** **not accepted.** The closed runtime `983…` passed all 121 correctness gates but its formal performance comparison FAILED (throughput −15.808 % in comparison 2; fsync p95 +1389.763 %, visibility p95 +609.161 %); the later six-arm comparisons also fail throughput (−16.46 %, −15.20 %). Intrusive diagnostics do not qualify performance. The work-queue row stays PROPOSED/NOTRUN for acceptance ([queue](../work-queue.md)).
- **Remaining failures:** the performance FAIL above (metadata-progress waits correlate with slow fsyncs; cause not fixed); the read-observer normal-suite gates failed twice on settings and inventory counts (35/62 vs 38/81), corrected in `c549df4df` and re-validated on Linux only as far as the active run reaches. All failed stores and logs stay in place on their fleet hosts.
- **Run observed at that checkpoint:** components for `c549df4df` RUNNING on fcstor003 (lanes on 02 and 03) under `/data1/01/efs/evidence/w123-fleet-read-observer-counts-20261102`; one supervisor waits for components, a live settings-listing control and 60 s observed quiet on fcstor015, then the v3 wait capture to `fcstor015:/data1/04/efs-w123-fleet/w123-cpu-diagnostic-read-observation-merged-20261102-v3/`. Capture had not started at the last checkpoint (Nov 2).
- **Port study (Nov 4):** [w123-port-study-20261104](../2026-11/w123-port-study-20261104.md) lists the standalone fixes on this branch worth porting to devel regardless of the feature decision (seven ranked by proof, five plausible, the feature and `results/` not to port).
- **Next action:** first recheck the branch and retained run state; if the settings control and the capture pass, use the wait capture to decide the performance fix. Then a fresh correctness pass plus formal comparison on the fixed source before any merge. AMD stays paused. W171's `raft_host.c` split waits for this branch to merge.

**Evidence (dated pages on `devel-w123-recovery`, see the [feature and gates](../../backlog/crash-safe-durable-versions.md) for the design):** `w123-wait-diagnostic-20261031` (current evidence and raw paths), `w123-wait-correlation-20261031`, `w123-full-cpu-diagnostic-20261030`, `w123-devel-integration-20261030` (exact integrated source and methods), `w123-fleet-gates-20261029` (distributed qualification history).
