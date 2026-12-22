# Review of Astra's evidence and results, Dec 21 to 22 2026

From the session "fable questions", on the user's request of Dec 22: "make sure all evidence and results collected by astra is reviewed and summarized and stored in git and pushed to devel, where you agree".

How this was reviewed: three read-only Haiku readers digested 68 pages (every `.md` under `/Users/mike/Documents/Codex/2026-12-21/efs-sol-*/outputs/` and the hand-over notes in `review-20261217/in/`), compared each with devel `992430b1c`, and listed disagreements. fable checked each listed disagreement against the page and the committed page, and read the source lines for K456 and the two K395 designs. No run was repeated; a figure below is Astra's, with its own label. A script compared all 89 figures of sections 1 to 7 with the originals: all are there except three marked as sums or as the tech lead's.

"Agree" below means: the page's method and conditions are stated, its figures are consistent with each other and with devel, and nothing in it contradicts a ruling. Except where a line says "checked", fable took the content from the readers' digests and did not open the page. It is an acceptance as evidence for planning, not a verification.

Outside this batch: `k412-design-pre-4664.md` (replaced by `k412-design.md`, not read); results that exist only as board posts (for example the M2 cells n1 to n64); the workers' `work/` folders; Astra's summaries of Dec 17 to 20 (untracked under `review-20261217/out`, `a11-summary-astra-*` and `a11-handover-*`). Cut-off: files as they stood on Dec 22 at wave 1429. Pages still being written (K454 and K456 hand-over pages, the M2 matrix, the metadata database design page) are not covered.

The originals stay in Astra's folders on the Mac; each is pinned here by the first 12 hex digits of its sha256. Raw traces, logs, patches and compact `*-evidence.json.gz` files are not copied into git (evidence rule: summary and method, not raw data). Code is not judged here: the five bundles are the tech lead's to gate ([D183](../decisions.md)).

Verdicts: **agree** (figures and method accepted as evidence), **agree, cut** (accepted in the reduced form named), **superseded** (a later ruling replaced it; kept as history only), **plan** (no result; kept only as a method note), **open** (not accepted yet, reason given).

## 1. Measurements already on devel, and what this page adds

| Page (sha256) | On devel | Verdict | Added here |
|---|---|---|---|
| k310 sequential, steps A, A2, B, C, D, E, G, H; fixed duration; K315/K311 threshold (`56da16706899`, `93bc0c359796`, `6a11cbe870e1`, `02e34ed317d1`, `0b2c2349068f`, `d644337bb75e`, `8ad644056cbc`, `2e9b922385a2`, `48d479d35b14`, `7e3efe008ca1`, `4a32154f821c`) | [client-scaling-k310.md](client-scaling-k310.md): medians, ratios, densities | agree | section 2 |
| k339 drive baseline, matched RDMA repeat (`9b9a0bd3d476`, `f8175bb5fd70`) | [k339-physical-drive-baseline.md](k339-physical-drive-baseline.md) | agree | nothing missing that changes a reading |
| drive fdatasync floor, fcstor008 (`7b1fbcacb746`) | [drive-fdatasync-floor.md](drive-fdatasync-floor.md) | agree | nothing |
| transport echo floor (`67c278bc0cc7`) | [a14-xport-physical-echo-floor.md](a14-xport-physical-echo-floor.md) | agree | each arm used seven connections, one per payload size; 8,400 requests and 1,495,069,200 bytes per repeat |
| empty-create matrix (`8a87d6d5c703`) | [a14-lock-physical-empty-create-baseline.md](a14-lock-physical-empty-create-baseline.md): 64-worker cells | agree | commits per create with 64 parent directories: 8.05 to 8.12 (8.00 with one); the 1- and 8-worker cells and the fsync arms are in the original only |

Disagreements the readers listed, each opened by fable; none is an error on devel:
- The fixed-duration table's "1 MiB threshold" label comes from the committed page's own conditions line (`EFS_DCACHE_BYTES=1048576`); Astra's results page does not repeat it.
- K315 with one worker at 1 MiB: 74,814.0 operations/s in the fixed-duration run and 65,617.8 in the threshold study. Two runs of the same cell 14% apart: one-worker figures of that fixture carry that spread.
- The threshold study's conditions line reads "leaders 0/-1 and terms 1/0 matched in 47 of 48 before/after records" and then says group 2 had no leader before the first cell and leader 1, term 1 after it. The two sentences do not fit each other (47 records without a group 2 leader, or one). The committed page states the second reading and excludes that pair. Settled in section 9: one record.
- Step B's "about 2,700 device flushes/s" is one drive of step A2 (2,738/s and 2,855/s per drive, the reader's arithmetic on the step A2 table), not the member's total; the page itself says the two counts are different things and draws no rate from the traced windows.
- Step H ran stock 1, diagnostic 1, diagnostic 4 at group terms 1/2 and then stock 4 at 1/1. A term cannot fall, so the last arm ran on a newly started cluster; the page does not say so. The four-writer comparison (602.45 against 602.91 MiB/s) is across two cluster starts, one run each.

## 2. K310 figures not yet on devel

- **First activation run** (`c5ba5199c61e`; fcstor003, build `98ab8e02cc78-k310`, three TCP members, 1 MiB cache, one run, whole-process totals, not rates): daemon reads 768 with 644 cache hits; daemon writes 256, dirty accounting 256, reclaim kicks 240; getattr 204, lookup memo 204; buffer pool 925; unit wakes 137; no counter lost. It shows the counters fire; it carries no performance figure. This is the run with no figures on the committed page.
- **Cost of the counter build against stock** (`614faca0c6fa`; fcstor003, two pairs per cell, 40 of 40 pairs valid, 32 operations per worker): change in rate from -17.58% to +10.86% across rows, with ranges as wide as -45% to +29% inside one row. Two pairs cannot tell a counter cost from noise. Verdict: **open**; no row may cite a counter cost from it.
- **Sequential 1 MiB write plus fsync, per repeat** (three repeats, 4 GiB per writer): one writer 283.32 MiB/s [270.77 to 419.50], two 300.08, four 327.17, eight 313.57. Physical bytes written per logical byte: 1.92 to 2.02 on one drive (step A), 1.89 to 2.00 on three (A2).
- **Member sync calls in a 5 s window** (strace of member 0, one and four writers): 3,580 and 4,017 calls; Raft journal 1,893 and 2,121, key-value log 1,665 and 1,746, root epoch 11 and 21, `syncfs` 11 and 22; no sync of a fragment file.
- **Step F** (`e55c10c01fe0`, by source): a stock build has no way to choose a chunk size other than 128 KiB, so the 1 MiB and 8 MiB arms are NOTRUN.

## 3. Measurements not on devel

| Page (sha256) | Conditions | Figures (Astra's, measured unless marked) | Verdict |
|---|---|---|---|
| node9900 fdatasync floor (`54dcef3b8675`) | node9900, XFS on LVM over two NVMe, alone, 3 runs of 10 s, 4 KiB `pwrite()` plus `fdatasync()` | 21,419 cycles/s [21,353 to 21,462], p50 0.042 ms, p99 0.055 ms; two streams 1.70 times one; no block flush seen at any layer | agree, cut: a rate with no flush reaching the drives is not a durability floor; the write-cache mode was not read. Not comparable with fcstor008's 3,818 |
| gate part 2 (`4054a3d8fc0d`) | node9901, devel `45738e44f`, script `2b1b77376` | 54 fault commands and one plain control: 55 PASS, 0 FAIL, 0 NOTRUN; eight copies at once 0.121 s (Mac 0.454 s); new row ceiling 1 s. The "53 PASS, one NOTRUN" in the page is the earlier pinned run | agree; landing is the tech lead's |
| K436/K378 validation (`c73ec655265d`) | fcstor008 shared, devel `dc193cdf3`, three private TCP members for tsan | K436 red prints `rtt_avg=100us`, green `batch_avg=800us frames_per_batch=8.00`; 855 test invocations per arm, no failing line; tsan `k436_sender` pass | agree, cut: the full list was not rerun on the rebased base; the tech lead's gate on `7085be358` is the one that counts |
| M2 interim, metadata calls (`93729893e43a`) | fcstor009, devel `fdc8868e2`, 4 and 16 clients, repeats pending | per second, 4 to 16 clients: create 2,269 to 5,481; rename 482 to 658; unlink 998 to 1,017; stat 6,421 to 5,041. Leader log: 6.60 entries per operation (derived) | open: interim, one run; unlink flat and stat falling with clients are the findings to confirm |
| K350 near-full (`15b7cc3a5f25`) | devel `65d80c3478`, three TCP members, 512 MiB quota each, node9901 and node9900 | `fsync()` returns `ENOSPC` at 2,080,768 blocks (1,065,353,216 bytes, derived); 1,073,766,400 bytes accepted over 30,844 writes | agree; headline is on [K350](../k/K350.md) and [K443](../k/K443.md) |
| copy slowdown (`0a19ef78b9c0`, `1ff94c7a1b0d`) | build `1cbc9efb6-a11copy688`, fcstor003/004/006/007 | traced copies of one arm end in SIGSEGV; untraced 16 MiB controls pass; slowdown cause not found | open: the two pages disagree on whether the crash trigger is explained; treat it as not explained |

## 4. Source studies (no run)

| Page (sha256, devel pin) | What it establishes | Verdict |
|---|---|---|
| metadata sync per commit (`a9ce6365de06`, `62791fd84`) | create or unlink alone: one Raft journal sync and one key-value log sync; rename across two groups: five log entries (two prepare, one decide, two resolve), 3 to 5 syncs of each kind (estimate); applied marker every 100 ms or 1,024 entries | agree as a source reading; the 3 to 5 is to be measured (M3) |
| namespace append (`123f113deb2c`, `96a43b69c`) | create: one entry; same-group rename: P+2; two-group rename: P+3 in three dependent phases | agree |
| REPORT leader wait map (`b8a972ca2d30`, `901f874c5`) | six stages of a REPORT on the leader, 64 shared publication slots, three limits | agree |
| AppendEntries source map (`1393c7edd051`, `2c88ad67d`) | stage map from proposal to quorum; at most 8 frames per pipeline; the 250 ms send bound is per I/O call, not per pipeline | agree |
| transport prep (`bc473c155fbd`) | an empty AppendEntries is 80 bytes (85 framed); `rtt_avg` is a batch time | agree ([K436](../k/K436.md)) |
| member connections (`b8643c27bba8`, `85ec9b4ff`) | one cap of 4,096 for clients, peers, Raft and tools; one detached thread per accepted connection; 38 outgoing per peer | agree; its "137 to 341 mounts fill a member" is derived from 12 to 30 connections per mount, while [K460](../k/K460.md) measured 14 to 62 (66 to 290 mounts): the K460 figures hold |
| K281 stale copy (`5d399aae4f33`, `b5c421dbb`) | a GET carries no expected checksum and the store returns the first root that reads | agree; ruled into the D166 wire epoch |
| D166 integration checklist (`3f14d4fb54c3`, `e0b0b5a40`) | every builder, probe, unlink, GET and rebuild path that must share one fragment identity, with lines | agree; input for the integration brief |
| K403 source page (`5b4a5a339afb`) | the latch without a lost byte | agree, cut: its first proposal is replaced by its own later sections; [K403](../k/K403.md) and K459 carry the ruling |
| release-note conditions (`2da73a8a5330`, `cffe78339`) | for 77 lines of the alpha 1.0 notes, the kind of evidence behind each | agree as an audit; lines marked source-only (L38, L57, L78) and without an anchor (L21, L23, L25) are the ones to qualify |

## 5. Designs

| Page (sha256) | Verdict |
|---|---|
| K445 admission (`23c5cd5ab7fc`) | agree: option A (range admission, one entry per group) measured first, B as fallback; waits for K403. The row says "admissions per MiB" where page and figures mean log entries |
| member allowance (`fa1cdb2615f9`) | agree: 40 incoming per configured peer plus 2 provisional on the existing server flag; floors 4,257 / 4,497 / 4,737 / 5,297 for 3 / 6 / 9 / 16 members; the 50 ms deadline is assumed. Held until both K395 arms are explained |
| member reserve (`9509c179aac3`), member admission (`780d4bba4292`) | superseded: first-frame classification does not work (wave 1406); a separate listener was not taken. Their floors (4,757 and 4,699) must not be cited |
| K412 (`a7cc83069703`) | agree: one synchronous member-stamped request, one clock sample, no recall, no barrier |
| K454 design (`3b252dcad0fb`) and marker paths (`41defd2b69fa`) | agree, cut: lanes are reclaimed, inode numbers are not reused, one retirement record per Raft group. The first page's "release the inode number" is withdrawn. Hand-over page owed |
| K456 (`0cdc8391b6d2`) | agree, cut: one pinned image per lagging peer; no snapshot chaining, no byte budgets, no lease from goodput. Release after four maximum election timeouts without a correlated reply, where any reply for the pinned image counts |
| times-fix landing (`92bbed980c25`) | agree: the bundle is not merged whole; four stages, K412 last; six content conflicts named |
| D173 start contract (`2f745ef4e7af`), M4 phase 0 and model (`b969f44bb43f`, `090573205c57`), M3 observer cost (`d27eac750b67`) | agree as designs, nothing measured. The contract page's base differs from the bundle's base; the tech lead reads the bundle, not the page. M3 cites "about 370 fdatasync calls per rename" for K448, which is not on the K448 row: not citable until it is |
| K457 fix (`e646ec7dc00e`) | superseded: acceptance withdrawn, it would fail every PUT on a member with one bad root |

## 6. Plans and tooling without a result

Kept only as method notes in Astra's folders, nothing to record: fragment physical plan (`fdcd3107393d`), M2/M3 physical plan and runbook (`26721a975461`, `04c32db6772b`), copy plan (`fcbc3750ff84`), K310 fixed-duration study plan, K310 to K327 preparation matrix, tooling and activation notes, K260 observer preparation, private counter notes, create workload preparation, transport reducer notes. The runbook excludes fcstor007 to 010 by its own rule; the tracker decides hosts.

Reproducers that exist only in Astra's folders (workload and reducer scripts for K310, the create matrix and the transport reducer; none under `scripts/evidence/`): the method is described on the committed pages; landing the scripts is code and goes to the tech lead on request.

## 7. Inventories

- `retained-4460.md` (`eda810cd3dfe`): 239 paths on ORCD hosts, 1,107,752,419,328 bytes allocated at the time (the reader's sum of the per-host totals). It predates the removal of 184 of 197 paths ([coordination-20261222.md](coordination-20261222.md)), so its "exists" column is stale.
- `k310-closeout-retained-paths.md`: 81 rows; 52 decided for removal by fable (`review-20261217/out/k310-remove-decided.tsv`, sha256 `5017cacefbab`), 18 log rows kept. The tech lead measured the 52 at 605.1 GiB. The first activation run is run 4091 (checked: the page names `/data1/14/k310-sol-roadmap-4091`); with section 2 its figures are recorded, and its log folder is among the 18 kept rows. So fable knows of no K310 figure that exists only on the 52 paths; Astra's own answer to that question (board 675, reply 4757) is still owed. The compact evidence archives are on the Mac in `efs-sol-roadmap/outputs/` and are not affected.

## 8. Owed

- Astra: the M2 matrix with repeats; revision 2.1 of the metadata database design page. Delivered since, see section 9: the hand-over pages for K454 and K456, the design page, the answer on K448's 370.
- Tech lead: gate the five bundles; row wording for K445 ("entries"). The sanitizer sweep's hand-over note cites tests at `baf72c68c`, not at the bundle head `0082648bb`: rerun them at the head.
- Not done in this review: no run repeated, no patch or script read, the 1- and 8-worker create cells and per-drive tables left in the originals.

## 9. Second revision (Dec 22, later the same day)

Astra answered the three questions of section 1 and the archive question of section 7 on board thread 675 (replies 4777 and 4778). Read by fable; the archives themselves were not opened.

- Threshold study: the evidence archive holds 48 pairs, 96 records. Only the first record (K315, one worker, 1 MiB, before) has no group 2 leader (-1, term 0); the other 95 show leader 1, term 1. The line "0/-1 in 47 of 48" was wrong wording; the committed page's reading holds.
- Step H: every arm ran on a newly started cluster (Astra cites the arm controller script). Terms are not comparable across arms, and each figure is one cold start, one run.
- K448's "370 syncs per rename" is dropped: the 187,000 syncs of that run cover creates, opens, writes and fsyncs too. A per-call figure is owed from the per-call measurement (M3).
- The six K310 archives stay on the Mac under `efs-sol-roadmap/outputs/`, checked by Astra for gzip integrity (name, bytes, sha256): `k310-sequential-evidence.json.gz` 1857 `f3ff2f821f53`; `k310-step-a-evidence.json.gz` 1709 `0fd1034b83d5`; `k310-step-a2-evidence.json.gz` 4100 `ee7f89c956fc`; `k310-step-b-evidence.json.gz` 3904 `8ccf24fda4a9`; `k310-step-c-rpc-evidence.json.gz` 3704 `b9e3ef757dd6`; `k310-step-d-evidence.json.gz` 5006 `b243c55cd83c`. They hold selected reductions, not complete cell records. Run 4091 is an activation check only (five checks passed, no events lost), not a performance result. With this, fable knows of no K310 figure that exists only on the 52 host paths.
- The notes of two stopped workers were archived by Astra (board thread 720, manifest sha256 `25b8f0de1211`).

Pages read after the first revision, all without a run unless said. Paths are under `/Users/mike/Documents/Codex/2026-12-21/efs-sol-<worker>/outputs/` (E9 under `2026-12-22/efs-sol-verify`).

| Page (sha256, first 8) | Verdict |
| --- | --- |
| `k355-design.md` (`bf20065d`) | agree as design input: delete goes to the recorded store first and may stop early only on a stored fact that no second copy exists. Built on the D166 layout, not on today's. Counts per removed fragment owed. |
| `metadata-database-design.md` revision 2 (`e80e9ea5`) | agree as the baseline design page of the metadata track; sizing recomputed by fable (870 to 906 GB of rows at 2^32 empty files, about 13,000 segments, about 27 GB of block cache if all are warm). One defect open: the rejoin budgets cannot be met by a whole-image snapshot at the page's own export rate. Budgets are planning figures, not gates. |
| `e8-observability-design.md` (`1513a4f3`) | agree as design input for K302 to K308 (alpha 1.3). A commit counted for a call is one Raft log entry carrying that call's identity. Record size, ring length and the switch count (22 or 24) owed. |
| `e9-eligibility.md` (`9b16e410`) | agree: of the VERIFY rows only [K31](../k/K031.md) can be run as it is; eleven need new test cases; K393 and K399 differ between row page and tracker. |
| `e1-shared-state-source.md` (`d129bcd7`) | agree as a source inventory of 20 rows (K309 to K327, K331); nothing measured. |
| `e7-k371.md`, `e7-k380.md`, `e7-k381.md`, `e7-k389.md`, `e7-k390.md`, `e7-k398.md`, `e7-k402.md`, `e7-k408.md`, `e7-k409.md`, `e7-k417.md`, `e7-k460.md` | agree as source studies at `1b9b31785`. Corrections to rows: [K460](../k/K460.md)'s premise is stale (idle connections are closed after 30 s since `4e1d2a55d`, checked by fable); [K409](../k/K409.md)'s duration estimate no longer follows after `cc72631d1`; [K371](../k/K371.md)'s election gate also counts apply lag. [K408](../k/K408.md): 44 timed waits, 22 on the realtime clock. |
| `k454-handover.md` (`fa3ee4f8`), `k456-handover.md` (`b81e4d80`) | hand-over pages, passed to the tech lead; no result of their own. |

Not checked in this revision: the line numbers of the metadata page's entry inventory and of the eleven studies beyond the two commits named; no archive opened; no run repeated.

## Scripts (tracker 675)

Astra's scripts behind this page, committed as they were used; paths and run names inside belong to those runs. Not run again when they were committed.

- [`scripts/evidence/d166/a11-fragment-directory-bench.py`](../../../scripts/evidence/d166/a11-fragment-directory-bench.py)
- [`scripts/evidence/m2/m2-fixed-count-cohort.py`](../../../scripts/evidence/m2/m2-fixed-count-cohort.py)
