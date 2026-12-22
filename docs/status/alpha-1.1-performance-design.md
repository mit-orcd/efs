# Alpha 1.1 design — client I/O, storage and metadata

**Design review · 20 December 2026 · Astra** · reviewed by Fable the same day (the split rule and the B v3 patch below)

[Architecture and exit checklist](alpha-1.1-consolidation.md) · [Decisions D158–D166](decisions.md) · [Test plan](../testing/test-plan.md)

**Start with the ticket wait and the read cache in separate changes.** On writes,
let a worker do other work while the server admits a chunk. On reads, first
separate collisions in the client cache from the cost of asking for attributes
on every read. Hold the early-upload change until it can copy a file without
losing throughput. Changing the storage layout at the same time would make it
hard to tell which change helped.

This is a proposed order for Fable to review. Grok and eleven workers ran
[the investigation](http://127.0.0.1:8765/ui/board/608) on Dec 18–20. Fable accepted
two **candidate** gates, T1 and T2c. No speed-up below has merged. Implementation
on the release tree, new runs and Alpha 1.1 qualification are **NOTRUN**.
This review used the tracker, retained source and results, and devel
`02844a96f`. The K rows own defect status.

[Writes](#write-path-and-ticket-admission) · [Reads](#read-cache-and-exclusive-rights) ·
[Small files](#small-files-and-namespace-operations) · [Storage](#storage-engine-and-scale) ·
[Defects](#defect-review-and-release-boundaries) · [Evidence](#evidence-map-and-handoff)

## What success means

- **Throughput.** D161 asks how close mounted 1 MiB sequential reads and writes
  get to the backing drive. Measure each physical store with a 1 MiB direct-I/O
  file on its filesystem, then the mount on the same hosts. Report both rates,
  their ratio and the cost of the final sync. Keep [K339](k/K339.md)'s one-file,
  one-writer 1 GiB write plus fsync target of 1.5–2 GiB/s visible. No loopback
  percentage establishes either result. Agree on a numeric meaning of “close”
  before declaring success.
- **Space and scale.** D166 keeps one payload file per stored fragment.
  D161 asks for proof at 2³² metadata items per node. Count logical items,
  live KV rows per group and fragment files separately. Whether the same scale
  applies to data files remains an owner question.
- **Correctness.** A successful write can be buffered. A successful fsync must
  make the acknowledged data durable. Preserve session fencing, ordering,
  visibility across mounts, explicit error returns and bounded drain on every
  change. Check contents from an independent mount and again after restart.

## Order of work

| Step | Design choice | What would change the decision |
| --- | --- | --- |
| 1 | Measure the physical baseline, then isolate T1 on the current write path. In parallel, evaluate read candidate A on its own. | Stop if a speed-up moves cost into fsync, copy, recall or teardown. |
| 2 | Measure how often a ticket travels alone and whether the leader or client saturates. Compare T2c with the same leader placement and ticket mix. | Prefer T2c only if it helps under representative placement beyond run-to-run variation. |
| 3 | Recheck the member lock after the ticket changes. Investigate read reuse B independently of slot count. | Require an RDMA gain without a longer storage tail, and a read test that catches stale reuse. |
| 4 | Trace copy stalls and small-file round trips. Qualify the proposed fragment layout on its own. | Keep the upload change on hold until the copy loss is resolved. Settle the split rule before encoding data. |

Do not add percentages across experiments. T1 and T2c ran the client and three
members together on fcstor004. The other studies include real network paths,
principally fcstor004 to fcstor007–009 and fstor007 to fcstor011–013. D160
reserves performance claims for physical hosts. The xefs VM results below
test behaviour only.

## Write path and ticket admission

[W2, reply 3429](http://127.0.0.1:8765/ui/board/654) used the saved
`1cbc9efb6` largest-piece tree, not plain devel. I checked the following
against `~/grok2-w2/base-1cbc9efb6`.

1. The client encodes the chunk and hashes its three fragments
   (`src/client/write.c:7162–7168`). The ticket binds their checksums and
   the publication body digest (`src/meta/put_ticket.c:158–188`). The bytes
   must be known before admission. Preparing a job early does not permit
   issuing a ticket for unknown future data.
2. The inode and chunk lane select the Raft group
   (`src/client/inode_rpc.c:3182`). The leader checks distinct shards,
   proposes one batch command and waits for its verdict, then reads back
   individual results (`src/server/raft_host.c:18038–18056`, apply at 4190).
   One batch entry does not imply one disk sync or one unconditional success.
   The reported 2.2–3.4 ms is an elapsed interval, not a measured Raft-only cost.
3. Admission precedes fragment transfer (`write.c:6303–6311`). Move the wait
   off the pool thread while retaining the immutable job, its budget and deadline.
   Resume exactly once, propagate the saved result and never send on refusal.
   W2's estimate of 3.6–4.4 ms for PUT alone is not a prediction of total service time.

Admission entries per MiB, and the options to reduce them, are [K445](k/K445.md).

### T1 — park the job while the ticket is outstanding

[Thread 658](http://127.0.0.1:8765/ui/board/658), replies 3483–3503.
The prototype reserves a slot under lock before publishing the job. At twice
the pipeline depth (128 in these runs), fall back to synchronous admission.
A single inline chunk can also admit synchronously. Count those separately
from asynchronous batches of size one. The inline share was never measured.

**Reported performance.** With base `4a738da18`, plain candidate `7ba1c53f7`,
one mount, alternating off/on, 8 GiB per writer with 1 MiB dd blocks, three
repetitions, aggregate MiB/s from median wall time:

| Transport | One writer | Two writers |
| --- | ---: | ---: |
| TCP | 591 → 655 | 585 → 630 |
| RDMA | 562 → 630 | 556 → 603 |

The 7–11% gain applies to these four comparisons. Four writers had one
repetition per transport. Bound fallback reached about 21%. Fable closed
the gate at `5160cf601`, later than the rate build.

**What the tests establish.** I checked the three mutant diffs and sampled
the saved xefs2 logs. Each deliberately broken variant tests a different
failure. The evidence spans several revisions.

| Broken behaviour | Observation and limit |
| --- | --- |
| m1 ignores the saved error | Stopping all servers hid the fault because PUT failed too. With healthy storage and an injected error after admission, the mutant synced 16 MiB and the peer read it. The candidate returned EIO. This distinguishes error handling only. |
| m2 skips release after failed admission | The mutant left 23 tickets outstanding at unmount. The candidate and mutant-off control left zero. |
| m3 removes the bound | Under stalls, peak waiting rose from 128 to 363. The bounded run fell back 610 times. |

The lost-answer hook injected an error **after** the release check in
`admit_single_finish` (see #662, reply 3541).
It cannot prove a real ticket leak. [K428](k/K428.md) is withdrawn, superseding
reply 3498. On the final pre-send fault, both inline and asynchronous admission
failed, plain unmount refused with 64 dirty chunks, and explicit discard warned
of loss. After lifting the fault in the recovery run, both mounts saw the
accepted 8,388,560-byte prefix and unmount drained to zero. The three reclaim
failures with tmpfs and intermittent K106 failure also occurred on base.
Fable accepted that comparison. Repeat on disk with the exact proposed head
before describing the suite as clean.

### Singles first, then T2c — share one session read within a batch

[Thread 662](http://127.0.0.1:8765/ui/board/662), replies 3522–3524 and
3547–3553. In `admit_batched` a lone sender clears `sending[g]` before the
single request completes. Another sender can leave alone too. Grok found
88–95% of singles overlapped another in their group. They already share log
syncs. Forcing them to queue could increase latency. Vary writer count and
record singles, group commit, queue delay and leader CPU before changing it.

T2c takes one owner read and checks the touched bits of every distinct shard
when the member hosts and leads the session owner group. Remote owners keep
the per-shard path. Preserve the epoch and state checks **at apply** even
when the earlier check succeeds. A fence can land in between.

I recomputed these off/on medians from the 36 fixed-placement records in
`e-fixed-matrix.txt`. Source `c6b1c9539`, base `cec23633a`, groups 0 and 2 led
by node 1, 2 GiB per writer, three alternating pairs per cell, MiB/s.

| Transport | One writer | Two writers | Four writers |
| --- | ---: | ---: | ---: |
| TCP | 611.7 → 659.7 | 615.5 → 634.8 | 621.3 → 649.6 |
| RDMA | 588.9 → 612.5 | 582.5 → 619.7 | 584.0 → 600.2 |

Local session work fell from 144–253 to 54–93 µs per ticket. The six
medians gained 2.8–7.8%. Fable's 1.5–8% range spans three sessions, including
earlier builds. Baselines drifted about 4%. Default placement was mixed and
leaders differed across arms. The slower RDMA pair sent 59–63% singles
versus 44–45% in the faster rerun. Treat colocated leaders as a best case.

**Fence proof.** Replies 3533–3538 distinguish stored state from the reply.
Both switches admitted zero held tickets after the fence. Removing
`efs_session_accept` from `efs_put_ticket_admit` admitted seven, even though
the later reply check could still refuse. I confirmed that single change in
`df8e794df..7fba1c28d`. Check the ledger, not just errno. The two-shard
harness matched both orders and placements. The initial sanitizer run caught
counter and switch races. After fixes the record reports 136/136 on both base
and candidate, zero sanitizer reports. The POSIX and fence runs preceded
those fixes. Repeat them on the proposed head with both switches, path counts
and both leaders recorded. The unsupported mmap case was skipped.

### Member PUT and the copy regression

[Member timing](http://127.0.0.1:8765/ui/board/652) and
[W1d](http://127.0.0.1:8765/ui/board/653) explain why simply doubling the
pipeline is unattractive. TCP gained 9% while member time per PUT grew 33%.
RDMA gained nothing. Stage attribution was complete on only one member.
The per-mount stripe lock contended on both transports. Removing the wait
shifted time into TCP receive. Only RDMA with two writers on one mount
improved in all three repetitions. One writer was mixed and two mounts flat.
Recheck lock ordering, sealing, resend under ThreadSanitizer and disk-write
tails before considering W1d.

**Hold the early upload.** [Reply 3286](http://127.0.0.1:8765/ui/board/647)
isolated six lines in `dcache_patch` that schedule upload when a patch
completes a chunk. In five TCP rounds on fcstor004 with three remote members,
64 KiB writes over 1 GiB rose from 217.6 to 657.8 MiB/s. The peer saw full
size in 0.13 rather than 0.94 s. Copy fell from 130.1 to 102.7 MiB/s as
REPORTs per GiB rose from 166 to 886. The 1 MiB dd control barely moved.

[W2 replies 3412, 3418 and 3420](http://127.0.0.1:8765/ui/board/654)
used a different TCP lane. Over five rotated rounds of 1 GiB copies:

| Arm | Copy MiB/s | REPORTs per cell | Median read time | Reads over 20 ms |
| --- | ---: | ---: | ---: | ---: |
| a, plain | 102.6 | 170 | 7.95 s | 40 |
| b, immediate upload | 63.0 | 1,083 | 10.18 s | 218 |
| e, upload with grouped background REPORTs | 87.5 | 158 | 9.21 s | 148 |

Arm e delayed background REPORTs for a recent writer below 64 landed
chunks, with a 20 ms idle threshold. Grouping restored the REPORT count and kept the lone-writer gain
(152.5 → 552.6 MiB/s), yet copy still lost 14.7%. I recounted 81,920
reads per arm. Long reads consumed 2.02 s in a and 7.83 s in e across
all five runs. On fcstor011, a follower for group 2, apply waits clustered
near 50 ms. The slow GETCHUNKS messages named the **destination** inode.
That prevents attributing every stalled source read to that request.

Next, join source and destination operations by inode, RPC ID, group,
leader and applied index. Compare a/b/e with fixed leaders, then change
the serving member. Separate time waiting for read authority from time in
the client. Keep fsync, close and pressure flushes outside any background
delay. Repeat lone, concurrent reader, copy, slow-writer peer visibility
and 1 MiB controls. The evidence narrows the loss but does not identify
a safe fix.

## Read cache and exclusive rights

[Candidate A](http://127.0.0.1:8765/ui/board/646) raises `READ_KNOWN_SLOTS`
from 64 to 1,024 (`6d994567e`). Eight readers in eight directories improved
from 1.157 to 1.393 GiB/s in the original comparison. Eight files in one
directory stayed near 0.73 GiB/s. In the later matrix plain and A were
similar. Record inode-to-slot collisions and shard placement in every run.
A larger table cannot remove attribute requests on a shared shard.

[Candidate B v3](http://127.0.0.1:8765/ui/board/655) reuses an attribute
view only with exclusive rights and a matching rights history. A peer
recall or loss must invalidate the old proof, even after reacquisition.
Retain the open, generation, epoch and revision checks. On fstor007 with
fcstor011–013, 72 verified cells compared plain, A and B v3. Relative to A,
64 KiB reads gained 13–128% on RDMA and 34–98% on TCP. The largest gain
was eight files in one directory on RDMA (0.731 → 1.664 GiB/s).

Two gaps remain. Explain the snapshot mismatch on the first read of every
second 128 KiB chunk and the roughly 54,000 serial GETATTRs in RDMA spread
versus 58 on TCP. Then force a peer write, truncate and rights transfer
between view capture and reuse. Read before fstat so refreshing attributes
cannot hide stale data. The concurrent test in reply 3435 stayed green on
the combined mutant. It cannot qualify reuse. Require a failing stale-view
control and check lock order under recall.

## Small files and namespace operations

[PUT cost](http://127.0.0.1:8765/ui/board/649) and
[small-file follow-up](http://127.0.0.1:8765/ui/board/656) identify two
different delays for 4 KiB files.

- **Create.** Five serial rounds keep the directory occupied. With 16
  concurrent creates in one directory, the median delay before FUSE saw
  LOOKUP rose from 0.5 to 24.7 ms. Handoff to first send stayed at 18 µs.
  With fsync, one directory sustained 285–295 creates/s at 4–64 threads.
  Separate directories reached 1,585/s at 64. Prioritize fewer serial
  operations under the parent lock. Repeat [K256](k/K256.md) with leader
  placement controlled on otherwise idle RDMA hosts.
- **Sync.** Five more rounds cover delegation, admission, fragment PUT,
  REPORT and DATA_COMMIT. TCP fsync rose from 4.6 to 8.4 ms at 16 files.
  Metadata rounds grew while PUT stayed flat. Record member request arrival
  and reply departure before assigning that increase to queueing or service.
  Preserve admission before PUT and durable commit before fsync success.

[Metadata, replies 3392–3396](http://127.0.0.1:8765/ui/board/657).
I checked the saved shared-directory counters at depth three. Across 4,000
renames the deltas were 32,000 LOOKUPs, 12,000 GETATTRs and 4,000 renames,
or 12 requests per call. On `3ecc1c370`, `efs_fuse_rename_at` refreshes
both parents and looks up the source (`src/client/efs_fuse/release.c:123–156`).
`victim_observe` can use a known local victim, and stale refusals force a
fresh lookup (`src/client/ops.c:2120–2185`). Sticky directories can require
another check (`efs_fuse/support.c:958`). Twelve is a measured case, not a
fixed protocol cost. Trace each repeated walk before combining lookups.
Preserve sticky permissions and revalidation if the victim changes.

Sixteen simultaneous listings of one 1,000-entry directory took 58 ms
against 2.5 ms alone, with only 2.6 ms of RPC receive time per listing.
Time FUSE handoff and client locks separately. The create result does not
identify the lock for listing or rename. Track the roughly 50 ms follower
wait under [K427](k/K427.md). Similar timing to [K089](k/K089.md) is a
lead, not proof of the same cause.

## Storage engine and scale

**Fragment layout.** D166 supersedes the earlier packed-container proposal.
Keep a payload-only file per stored fragment. Put identity and the eight-byte
checksum in the name, create a fresh name for each version, omit zero
fragments and round stored lengths up to 4 KiB, capped at 64 KiB. Parity
covers the longer data fragment. Through 64 KiB, store one data fragment
and its parity copy on different members. A full 128 KiB chunk stays
64 + 64 + 64 KiB. Containers and io_uring are deferred to 1.3.

**Split rule (Fable, Dec 20).** D166's two texts disagreed: item 4 gives an
even split above 64 KiB, and item 5 listed 65 KiB as 64 + 4 + 64 = 132 KiB.
Item 5's 65 KiB line is an error of Fable's when it wrote the decision down:
it is the result of the first proposal (fill 64 KiB, then the rest), not of
the rule Mike chose ("i take your approach then optimixed for less write
amp"). Item 4 is the rule. Mapping Mike's words to the even split is Fable's
reading, as D166 says, and Mike may correct it. Stored bytes over three
members, for the design's test vectors:

| Chunk length | Fragments (data, data, parity) | Stored |
| --- | --- | ---: |
| 64 KiB | 64, none, 64 (parity is a copy) | 128 KiB |
| 64 KiB + 1 byte | 36 + 36 + 36 | 108 KiB |
| 65 KiB | 36 + 36 + 36 | 108 KiB |
| 68 KiB | 36 + 36 + 36 | 108 KiB |
| 128 KiB | 64 + 64 + 64 | 192 KiB |

A chunk one byte over 64 KiB stores less than a chunk of exactly 64 KiB.
That follows from the rule and is not a defect. Still to measure: the cost
of the rewrite under a new name when a chunk grows past 64 KiB or within
64 to 128 KiB (D166 item 6).

[Space study](http://127.0.0.1:8765/ui/board/650) found three 69,632-byte
files for a 64 KiB payload. [K422](k/K422.md) derives the 3.19–12.7× range
above 16 KiB through 64 KiB. Its mixed-population savings are estimates.
[K423](k/K423.md) records 15–26× peak versus settled space when the packer
ran at 50 files/s against 277 arriving. Measure peak, settled, quota refusal
and time to drain, not just the final footprint. The original cells ran once.

Before freezing [K351](k/K351.md), compare mixed lengths on node9900 and
node9901 with 32 and 16 KiB stripe units respectively. Count stranded extents
and test stripe rounding if needed ([K350](k/K350.md)): done, D166 item 9 closed in wave 1242:
4 KiB lengths kept, no stripe rounding on either host; still owed, a near-full run on a private
store in the 1.1 layout qualification. Include real file and
directory syncs. Specify how readers learn length, generation and checksum,
how scrub detects a wrong name or short write, how packed segments are handled
and how crash recovery reclaims superseded files. Exercise power loss and
restart with efsd on fresh stores. Refuse unsupported layouts at startup.

**Metadata.** Use the [row design](2026-12/a11-metadata-rows-note-20261213.md)
and [K360](k/K360.md) to measure row fan-out and compaction writes.
[Descriptor study](http://127.0.0.1:8765/ui/board/651) saw at most 45
segments per member on 2 GiB of small files and 24 on 4 GiB of large files.
Four small steps with weak fits cannot predict restart time or descriptor
use at scale. Keep [K353](k/K353.md)'s error handling separate from capacity.
Resolve [K352](k/K352.md)'s 32-bit snapshot count before claiming
[K361](k/K361.md)'s scale proof. At 1 billion, 4 billion and exactly 2³²
items per node, measure open descriptors, memory, write amplification,
restart, snapshot export/install and a lagging member catching up. Verify
counts and sampled contents after recovery. Four billion falls short of 2³².

## Defect review and release boundaries

D164–D165 direct newly measured defects to the 1.0 limitations and 1.2 fixes.
D166 explicitly includes reader performance and the zero-fragment layout in
1.1 design. The labels on K422 and K424 were reconciled in wave 1239: both are
1.1 (D166), with what 1.1 does not fix carried to 1.2 by name. This page changes no verdict or release assignment.

| Row | What a user can observe, and what the evidence supports |
| --- | --- |
| [K339](k/K339.md), [K424](k/K424.md) | One writer falls short of the target. Eight readers on separate files can trail eight on one shared file. Keep workload, transport and directory layout with each figure. |
| [K407](k/K407.md) | An unreadable MANIFEST could lead to segment deletion. VERIFIED. The fixes were `0612f399e` and `2f8b08042`. Grok's cases 2–5 entered devel via `8e696489b`, merged in `f0c6ec393`. |
| [K425](k/K425.md), [K427](k/K427.md) | Immediate remount can fail while the old process exits (one observation). Some metadata calls and copy reads pause for roughly a heartbeat. |
| [K428](k/K428.md), [K429](k/K429.md) | Withdraw the leak claim. A persistent admission failure can leave the mounted client retrying after a short write and EIO. The retry rate comes only from fault injection. Recovery preserved the accepted prefix. |
| [K430](k/K430.md) | A 50 ms benchmark window can contain only one read. This is a test assumption, not evidence of incorrect file data. |
| [K431](k/K431.md) | After fencing with dirty data, even forced stop stalled on the off arm. Buffered write counts did not imply durability. The cause remains open. |

The [append branch](http://127.0.0.1:8765/ui/board/641) stays with
[K209](k/K209.md) as later input. The Part A cells belong to
[K401](k/K401.md). Neither is a merged performance change.

## Evidence map and handoff

Use the thread links above with full history. Close-outs
[#663](http://127.0.0.1:8765/ui/board/663) through
[#674](http://127.0.0.1:8765/ui/board/674) list retained host paths.
The following are local audit inputs, not shipped files or a guarantee
of future retention.

- `review-20261217/out/grok-keep/README.md` indexes the bundle heads.
  T1 uses `t1-ticket-5160cf601.bundle` (SHA-256 prefix `26e86866bf02507f`).
  T2c uses `t2c-5-branches-20261220.bundle` (`82f10faee3583d7c`).
  In a disposable clone with the bases, inspect `git bundle list-heads`,
  fetch the named branch, and inspect `1572dcae5:docs/grok2-t2c/`.
  For the table above, group the 36 `t2cft-r` rows by transport, writer
  count and switch, take the median of three rates and divide on by off.
  Exclude `t2cfe` from that comparison.
- T1 controls are in `~/grok2-t1/t1c-final/` and `~/grok2-t1/m1-fault/`.
  For W2, use `~/grok2-w2/lane2/ev/logs/run/c4-copy-r[1-5]-{a,b,e}-nom2.csv`.
  For each pread subtract start_ns from end_ns. Count values over 20,000,000
  ns and take the median of the five per-run sums. M1 counters are in
  `~/grok8-m1/w3377-snaps.txt`, shared rename before/after, types 43/47/87.
- **Recovery warning.** The indexed `candb-v3.diff` lists directories only.
  The complete B v3 source is in `~/grok1-r1/src-candb-v3`. Compare against
  `~/grok1-r1/base` at `6d994567e` with `diff -ru base/src src-candb-v3/src`
  from that parent. The four changed files under `src/client` are
  `client_internal.h`, `efs_fuse/delegation.c`, `read.c` and `write.c`.
  Preserve all four. The reconstructed patch against A applied byte for
  byte (SHA-256 prefix `bd267ec49847861e`, unbuilt). Fable keeps a copy as
  `review-20261217/out/grok-keep/candb-v3-on-candA-6d994567e.patch` and
  checked it: applied to the four base files it gives files identical to
  those in `src-candb-v3` (Dec 20). `candb-v2.diff` there is whole;
  `candb.diff` was not checked.
- The old A11 bundle alone does not identify the
  isolated six-line arm. Use `~/grok2-w2/arm-b-kick-on-a.diff` on the saved
  largest-piece tree and the builds in reply 3412.
- Other Mac records include `~/grok2-split`, `~/grok2-admit`, `~/grok4-s1`,
  `~/grok4-putcost`, `~/grok6-eng-fds`, `~/grok7-cli` and `~/grok8-m1`.
  The earlier D165 archive covers threads only through #652.

For each proposed change, record the tested commit and binary hashes,
mount and storage topology, leaders, switches and path counts, exact
commands, repetitions, failures, verification and teardown. Use the
[change-specific tests](../how-it-works/testing.md#choose-tests-for-a-change)
and the alpha gate on the actual merge candidate. Fable reviews the evidence.
Mike authorizes a merge separately.
