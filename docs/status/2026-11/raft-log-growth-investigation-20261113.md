# Metadata Raft growth: retention thresholds, measurement limits, and review options

Phase 1, before the coordinated host window. The completed source-bound workload
and exact historical 211 MB audit are in the
[follow-up finding](raft-log-growth-workload-20261113.md); its results supersede
the workload/host-window NOTRUN status on this earlier page.

Investigation only; tech-lead review pending. No product fix, K-row closure,
merge, or push. Purpose: investigate the Raft/KV bytes left over in the K133
rewrite evidence, including the reported 211 MB after a 900 s workload.
K133, K106, K136 and K137 remain outside this branch's ownership.

**Finding:** the observations do not yet establish a Raft leak. Current source
intentionally waits for **512 MiB of new command bytes per group**, then retains
512 MiB of covered commands. Physical rotation is another threshold. Unmount
is not a trim request. The original measurement was the entire `mdraft`
directory, not `raft.log`. A production-window disk-store experiment confirms
logical prefix retirement and physical reclamation, and supplies counterexamples
to both “a snapshot empties the log” and “idle must shrink the file.” It does
not establish end-to-end snapshot liveness under a rewrite workload.

## Source and navigation

- Base: `8b619076a3915529a91e7e89ab91a55fadd51440`, verified against
  `/Users/mike/git/efs`'s `devel` at investigation start. Independent clone:
  `/Users/mike/Documents/Codex/2026-11-13/efs-raft-log-growth/work/efs`.
- Branch: `investigation/raft-log-growth-20261113`; diagnostic commit:
  `cbea8a15c2b5bc9731fd56d338165378f2919563`.
- All `src/`, `include/`, `docs/status/k/` and `docs/status/README.md` bytes
  unchanged from the base. The user's explicit override leaves status editing
  to the tech lead. No backwards-compatibility design.
- Read `AGENTS.md`, graphify skill/query reference, K133 and its evidence page,
  and K106/K136/K137. Existing graph vocabulary expanded to raft, log, snapshot,
  compact, trim, checkpoint, retention; broad query was noisy/truncated. Narrowed
  to `efs:component:raft`, `host_maybe_snapshot`, `raft_group_snap`, and
  `raft_log_maybe_rotate_locked`, then verified source. Graph INFERRED call
  edges are navigation, not proof. Raw narrow-query outputs retained below.

## What source actually promises (lines at the pinned base)

| Boundary | Source and implication |
| --- | --- |
| Physical layout | `src/server/raft_host.c:13476` creates `mdraft/kv` and `mdraft/log`; `src/raft/raft_disk.c:737` opens `mdraft/log/raft.log`. Snapshot images and applied hints also live under `mdraft`. Its total cannot identify which class grows. |
| Snapshot trigger | `include/efs/raft.h:174` defines `EFS_RAFT_SNAP_BYTES = 512ull << 20`. `src/server/raft_host.c:4326` checks each hosted, nonretired group, skips an ongoing export, and tests **new command bytes**, not record bytes, wall time, client count, or total directory bytes. The pump calls it at `raft_host.c:8404`. |
| Bytes counted | `src/raft/raft_disk.c:618` returns `bytes_all - bytes_old`: command lengths after that group's snapshot. Record headers, other groups, WAL, KV segments and snapshot images are excluded. |
| Snapshot point | `src/raft/raft.c:3123` snapshots at `last_applied`, saves configuration and the SNAP record, then advances `snap_idx`. `include/efs/raft_disk.h:16` requires durable applied KV before snapshot. `raft_host.c:3704` prepares flush/pinned KV view; export runs on the GC thread at `raft_host.c:10818`. This investigation does not prove the durability/error handling of every BUSY path. |
| Logical retention | `src/raft/raft_disk.c:206` drops only the oldest **covered** entries until covered command bytes fit 512 MiB. The unapplied/unsnapshotted suffix remains. The first snapshot at 512 MiB can drop **zero entries**. Retention is a byte window, not a minimum follower match index. |
| Followers | `src/raft/raft.c:996` selects snapshot delivery when a peer falls below `efs_raft_log_floor`. A lagging follower is not an indefinite prefix pin in `raft_group_snap`; inside-window followers use AppendEntries. A short follower receiving an ahead snapshot is handled at `raft_disk.c:498`. |
| Physical rotation | `src/raft/raft_log.c:1096` computes live record bytes across **all groups**, requests rotation when file bytes are at least 3 times live bytes, and amortizes checks by file doubling. Minimum check size is 4 MiB (`raft_disk_internal.h:57`). `disk_save_snap` resets `check_at` at `raft_disk.c:515`; SYNC uses the background rotator. Rotation preserves entries currently live to its capture; it is not an unconditional trim-to-snapshot. |
| Idle/checkpoint | `raft_host.c:7372` explicitly persists applied progress **without compacting**. KV flush/checkpoint progress is not the Raft logical floor. No unmount/idle branch exists in the trigger above. Idle can also contain collector/session metadata traffic; stopped writers do not imply zero new log records. |
| Separate WAL | `src/kv/kv_compact.c:249` publishes the manifest then clears the memtable/resets the WAL. That lifecycle is distinct from Raft rotation. No KV liveness test was run here. |
| Allocation | Linux SYNC preallocates EOF in 1 MiB chunks (`src/raft/raft_log.c:226`); valid record bytes, `stat` length and allocated blocks can differ. Snapshot/rotation temporary files and open unlinked files can add other physical space. |

Thus a healthy group may retain roughly one covered window plus the new
unsnapshotted suffix, before framing; physical logs may be substantially larger.
This is not a proved global bound: export/apply stalls, uncommitted suffixes,
multiple groups, capture races and failed rotations require separate evidence.
A recovery checkpoint advancing does not substitute for a successful snapshot.
A follower that needs an image additionally needs successful export/transfer/
import; the disk-store experiment below exercises none of those host conditions.

## Observations from retained workloads (read-only; not new runs)

Original captures are preserved on their hosts and copied outside Git to:
`/Users/mike/Documents/Codex/2026-11-13/efs-raft-log-growth/work/raw/`.
All sizes below are decimal bytes from member n1's **whole `mdraft`**, not a
logical-entry count or isolated Raft file. Full extracted series are retained as
`*.series.json` beside exact text copies.

| Capture / phase | Acknowledged writes | mdraft bytes |
| --- | ---: | ---: |
| nuc run150, t=0 / 39 / 78 / 145 s | 0 / 100 / 188 / 308 | 3,344,454 / 5,441,606 / 8,588,909 / 10,686,061 |
| same, writers done | 323 | 10,686,061 |
| same, unmounted +601 s | unchanged workload count | 12,783,213 |
| nuc run300, t=0 / 31 / 61 / 90 s | 0 / 473 / 800 / 914 | 3,344,454 / 13,830,214 / 19,074,669 / 22,220,397 |
| same, writers done / unmounted +302 s | 1,869 | 31,472,660 / 33,569,812 |
| amd growth-c900, t=0 / 30 / 301 / 600 / 870 s | 0 / 4,824 / 14,098 / 18,427 / 22,649 | 5,441,606 / 39,832,876 / 123,048,826 / 161,867,972 / 198,564,977 |
| same, writers done / unmounted +30 / +60 s | 23,096 | 206,953,585 / 210,099,313 / 211,147,889 |

`c900`'s aggregate growth averages about 0.224 MB/s over the nominal 900 s
write phase; t=301..870 is about 0.133 MB/s. The post-unmount 60 s adds
4,194,304 bytes (about 0.070 MB/s). These are **directory** rates: allocation,
KV flushes, GC traffic and compaction can change them. They are not Raft command
generation rates. The source of each byte remains unmeasured in these captures.

Counterexamples and limitations:

- The `c900` series is not monotonic: n1 falls from 117,785,023 at 180 s to
  114,801,790 at 210 s; other drops also occur. Aggregate metadata is already
  reclaiming something; this does not prove Raft reclamation.
- `growth-b900.log` goes from 147,088,392 at writers done to 133,054,173 at
  +30 s and stays there at +60 s. It cannot serve as an A/B product comparison:
  exact source/binary identities of these amd `b`/`c` trees are not established.
  Their run headers give only tree names; the archived build metadata uses
  `EFS_BUILD_ID=unknown`. A current directory name is not an immutable run ID.
- The nuc K133 page attributes runs to `eeadf00d3` (pre-guard comparison
  `6290ca516`), 3 members, TCP, 1 GiB/member, two FUSE mounts, four writers,
  eight 128 KiB chunks, `pwrite` + `fsync`; shared loaded nuc. Its logs prove
  **one EIO each** in run150 and run300. Neither is an error-free workload
  PASS. Sampling is irregular (e.g. 39, 78, 145 s); the old printed
  `ops/s_interval` always divides by 30, so it is not a valid elapsed-time rate.
- The amd `devel900/growth.log` is a remount/divergence experiment and lacks
  the byte series; do not substitute it for `growth-c900.log` or claim the
  latter was an identified devel run.
- No retained evidence gives per-group new command bytes, logical floor,
  snapshot progress, physical raft/WAL split and source/build identity together.
  No original runtime store was opened, changed or copied in this investigation.

Original hashes verified against nuc's SHA256SUMS:
`run150.log` = `aac721eff833b55c88bfc0f6d59be96423bf5187efe76cfb6984e2c4bab79477`;
`run300.log` = `afb5b11d2f60d6a86e3cac597a92abb316261405d24533f8fe12f3c41842a2b1`.
amd originals at `/home/maik/efs-artifacts/taskGB-20261113-k133/amd/`:
`growth-c900.log` = `1f08ca48cbcbbde31f0d7ebe2386c1d8c7f9a70b18ddda4b89df5d98869dffe1`;
`growth-b900.log` = `0e63abbac4229130d03ff2a89b439575d9b6bfc011401217e732bbbe4cfec9c6`.

## New causal experiment: production disk store/window, synthetic commands

Exact tested source: diagnostic commit `cbea8a15c2b5bc9731fd56d338165378f2919563`;
product sources identical to the pinned base. Apple arm64 Darwin 25.6.0,
APFS local disk, Apple clang 21.0.0, `-O2`, `EFS_FAULTS=0`, real
`EFS_RAFT_DISK_SYNC` and production background rotator. No cluster, transport,
FUSE, followers, metadata apply or KV. One group, 2,048 synthetic 1 MiB
commands; 2 GiB generated over the run. No timeout/durability knob changed.
SYNC means this store's existing fdatasync path; this is not a power-loss test.
The harness invokes `save_snap` directly at the real byte threshold, assuming
all synthetic commands applied. This isolates **store** behavior from host
snapshot scheduling, durable KV and export liveness.

From the checkout root, exact committed commands (OUT must be new, outside Git):

```sh
python3 scripts/evidence/task-gb/raft_retention_probe.py /Users/mike/Documents/Codex/2026-11-13/efs-raft-log-growth/work/raw/committed-sync --sync
python3 scripts/evidence/task-gb/raft_retention_probe.py /Users/mike/Documents/Codex/2026-11-13/efs-raft-log-growth/work/raw/committed-early --sync --early-snapshot
```

Run sequentially. Build timeout 120 s, execution timeout 180 s, roughly 2.5 GiB
scratch maximum per run; no ports, mounts or child daemons. Runner records exact
compiler command/version, source/header hashes, diagnostic copies, product diff,
binary and logs before pruning its own synthetic store after child exit.
Failed runs retain their evidence. Retained binary SHA256 for both final runs:
`52292bf6594a30730d148209e6f1a74aad5ec69bf83624e8da4cd944fcfe1a50`.

| Production-cadence SYNC phase | elapsed s | snap / floor / entries | valid physical record bytes |
| --- | ---: | --- | ---: |
| 211 MiB appended | 0.254 | 0 / 1 / 211 | 221,256,507 |
| idle, no append | 2.259 | 0 / 1 / 211 | 221,256,507 |
| first snapshot, 512 MiB generated | 2.597 | 512 / 1 / 512 | 536,887,845 |
| second snapshot, 1 GiB generated | 3.116 | 1024 / 513 / 512 | 1,073,775,682 |
| third snapshot, 1.5 GiB generated | 3.673 | 1536 / 1025 / 512 | 1,610,663,519 |
| fourth snapshot, 2 GiB generated | 4.896 | 2048 / 1537 / 512 | 2,147,551,356 |
| background rotation settled | 4.919 | 2048 / 1537 / 512 | 1,073,775,690 |
| idle tail / reopened | 6.921 / 7.780 | 2048 / 1537 / 512 | 1,073,775,690 |

**PASS (scoped):** command window/floor advancement, physical reclamation,
unchanged idle bytes, cold replay floor/last/term, and payload checks at retained
first/last entries. The async image includes records made dead after its capture;
512 MiB logical retention does not imply a 512 MiB physical file. At the settled
2:1 ratio another rotation is not required by the 3:1 policy.

**PASS (counterexample):** early-control run snapshots at 211 MiB, then explicitly
rotates: 211 entries remain, floor stays 1 and bytes go 221,256,536 to
221,256,544 (rotated snapshot framing). Even forcing these operations cannot
remove the intentionally retained live window. Subsequent byte-cadence snapshots
and rotation still reclaim history; replay/payload checks pass. This control
shifts subsequent snapshot indices, so it is not a throughput comparison.

`committed-sync/run.log` SHA256:
`4548bd677066064bbf4fc14cc1ab93a05c77e342a1d595c420b86aac4ae5709c`;
`committed-early/run.log`:
`25f83aaee87865fd9a0ec15a0c0694b4ef9ae83f0762b2cf7dce83ff749b64ff`.
Original exploratory NOSYNC and SYNC runs are also retained, not substituted
for these committed-source results. First local build **FAIL**: including the
unused Linux `log_ts.c` wrapper failed on Darwin (`fopencookie`). Diagnostic
runner then omitted that unused object on Darwin with dead stripping; no product
source was edited. The initial failed build command/log/identity remain in
`probe-nosync/`. This is a diagnostic portability failure, not a Raft failure.

## Hypotheses, options and remaining review gate

1. **Consistent with evidence:** expected retained history below threshold,
   compounded by aggregate KV/WAL accounting. Proven for the synthetic disk
   store; not causally assigned to the unidentified historical `c900` binary.
2. **Still possible:** host snapshot/export/apply liveness prevents window
   advancement, excessive metadata command amplification, KV retention, or
   physical rotation failure. None is established by directory growth alone.
3. **Review option A (recommended):** retain current product behavior and get
   a coordinated intel2/amd measurement window. Use a fresh fixture; record exact
   source, full build flags, binary hashes, workload/ack/error/phase timestamps,
   per-member `raft-status` (commit/applied/snap and peer progress), and physical
   `raft.log`, rotation image, KV WAL/segments and snapshot bytes separately.
   `scripts/evidence/task-gb/raft_growth_sample.py` provides bounded read-only
   physical/progress sampling for owned fixtures; synthetic class mapping PASS,
   live integration NOTRUN. It does **not** expose command-byte counters or floor;
   an external/test-only owned-log diagnostic remains needed for that part.
4. **Review option B:** if measured retained-history space is unsuitable despite
   correct liveness, review the 512 MiB cadence/window and 3:1 rotation policy as
   a storage/replication tradeoff. Smaller windows can increase snapshot export
   and follower import work (historical W22 rationale at
   `docs/backlog/work-items.md:1621`). No tuning/fix is implemented or proposed
   as necessary until workload evidence separates those costs.
5. **Review option C:** if logical snapshots advance but physical bytes fail
   to reclaim after an eligible rotation, isolate that failure with exact
   capture/generation/rotation logs. If new bytes cross the threshold but the
   snapshot does not advance, first resolve apply/KV/export prerequisites.

**NOTRUN:** new source-bound 900 s rewrite, mounted-idle/unmount tail with
per-class/logical accounting, threshold crossing in a real metadata host,
follower failure/catch-up, Linux allocation behavior, K136 equality gate, and
throughput cause. This report is not a K-row closure or a no-leak proof.

Host safety: read-only all-user process/mount/port/memory/disk inspections on
intel2 and amd are retained as `*-preflight-network.txt`. At 21:46–21:47 UTC,
intel2 had foreign Task GG TSAN/normal clusters and concurrent test suites
(load 9.74); amd had Task GB's three-member cluster/two FUSE mounts (load 13.54).
No cooperative lock ownership was acquired, no remote diagnostic job launched,
no existing store used, and no foreign process/VM/mount signalled or changed.
The initial restricted-network connection failures are preserved separately.
No intel1/fstor007/node9900 access. nuc was used only for short read-only evidence
retrieval, not tests. A cooperative lock alone would not reserve either host
against those tech-lead sessions. A safe future run requires fresh all-user
inspection plus exclusive `mkdir` of the specified host lock, recording
task/PID/ownedroot; never steal it. Keep jobs sequential and verify owned process
and mount cleanup before removing scratch. No such window existed in this audit.

Raw evidence directory includes exact copies, build/run identities, diagnostic
sources/binaries, graph outputs, preflight snapshots, original failures and a
recursive `MANIFEST.sha256`; `COMMANDS.txt` records retrieval and verification.
No raw logs, runtime stores or bulk payloads are committed. The only commits are
the investigation scripts and this finding; tech-lead review is the next step.

## Scripts

Reproduction and summary scripts of this investigation, in addition to those named above:

- `scripts/evidence/task-gb/raft_log_readonly.py`
- `scripts/evidence/task-gb/raft_retention_probe.c`
