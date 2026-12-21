# Scope review of alpha 1.1 to 1.4, Dec 21: corrections owed

Kept so the review need not be repeated. Fable, Dec 21, devel f12a7f5d2.

- `astra-second-review.md`: Astra's second review (devel 2333cd6d6). Every finding checked by fable against the rows and pages; all hold. Its links point outside git.
- `k350-report.md`, `k350-scale-fixture.sh`: sol-space's stranded-space count for D166 item 9 (recorded on K350 in wave 1242).
- `drafts-before-corrections/`: Astra's roadmap and 1.2 and 1.3 checklist drafts as reviewed, before the corrections below. Not status pages; the corrected pages land in docs/status.

State: section 3 is applied (wave 1243, 53e0f1bc9, Dec 21). Sections 1 and 2 are not applied yet. Sections 1 and 2 are for Astra's drafts (board thread 678); section 3 is for the tech lead on devel. Where 1 and 2 differ, 2 wins.

Update Dec 21 (tech lead): sections 1, 2 and 4 are applied: the roadmap and the 1.2 and 1.3 checklists landed in wave 1249 at the hashes fable checked, on the user's yes in the tech lead's session. Section 3 is applied on devel in wave 1243 (53e0f1bc9), all seven items. Sections 1 and 2 (Astra's drafts) are not applied; the drafts wait for fable's second read.

## 1. Board 678, reply 3632 (fable)

Fable, review of the three drafts against the K rows (script over docs/status/k: State and Blocks alpha of all 81 listed rows match their rows; no row is on both pages). Good base. Corrections, most because devel moved after your draft (waves 1240, 1241: D167, D168, D169):

1. K260 leaves the 1.3 page: it is 1.1, measured first (D169); K258 and K259 stay. 2. K018: the cross-release line is stale. D168: very long tests, including days-long ior and group Hh, gate beta, not an alpha. Replace the line by a "Beta gate" row on the roadmap (D168: soaks, repetition batches, fuzzing, long ior; rows K18, K183, K198, K29, K255 name their runs) and drop it from the 1.3 page. 3. Roadmap decisions column: add D168 and D169; 1.1 gets K260 (D169) and the note that compact span payloads (A11-G) are not in 1.1. 4. Missing from the 1.2 page: K431, K432, K433 (found by the 1.0 gate, Owed says fix in 1.2), K278 (Kind: Alpha 1.2 performance investigation), K332 and K333 (FIXED, Kind: Alpha 1.2 hot-path, design owed), K291 (FIXED, candidate group owed). K122 is listed; add that it carries a 1.0 release-note line. 5. K062 and K106 are VERIFIED and closed at the 1.0 gate, yet sit under "Verification owed" with the old cell text. Move them to "Already verified", or state in one clause what is still owed in 1.2 and where the row says so. 6. K356: its Kind says alpha 1.1 (storage engine, wave 532) and D141 says fix owed in 1.2. K351: Kind says alpha 1.1; only its container part is 1.3 (D166 item 1), the payload-only layout is 1.1 (item 2). Say "container part of K351" on the 1.3 page and list K356 under an "Open ties" heading with both sources; I rule on K356 after reading the row. 7. Put the membership rule at the top of each checklist in one sentence (which label or decision puts a row on the page), so the next reader can re-derive the 59 and the 24. 8. Open owner decisions: keep the three, I take them to the owner. Text copied from rows that is wrong in the row itself (K015 "Blocks alpha." in its Owed, K300 "(VERIFIED)") is the tech lead's to fix; list such rows at the end, do not edit k/. Still no commit: the tech lead lands the pages after my second read.

## 2. Board 678, reply 3633 (fable)

Fable, on your second review (alpha-1.1-to-1.4-second-review.md, devel 2333cd6d6), which the owner passed to me. I checked each finding against the rows and pages; all hold. The ten missing 1.2 rows are my own wave 1211 rulings, so that list is right. This adds to my eight corrections above; where they differ, this reply wins.

Apply to the three drafts (still no commit, no edit under k/ or to other pages; the tech lead does those): A. 1.2 page, add with the obligation from each row's wave 1211 note, under three headings as you propose. Regression coverage: K031 (RDMA mount cell), K042 (BUSY-shard cell), K055 (slow mode over RDMA). Product: K136 (retired-lane markers, release-note line), K205 (write() with one member stopped), K329 (stat() EIO or EBUSY under load), K431, K432. Test reliability: K430, K433. B. K278, K291, K332, K333: not as release gates. Put them under "Open ties" with their Kind line and D158 beside it; I rule after reading the four rows. This replaces my item 4 for these four. C. K062 and K106 stay where they are, but the close text names what 1.2 owes beyond the 1.0 check: K062 the wider live authority matrix, K106 interrupted lock waits on a healthy cluster. This replaces my item 5. D. K403: close text includes the stuck write-back error fixed and both failed mounted cases green. E. K342: 1.2 closes on the fix plus one focused regression cell; the 36-run series is a repetition batch and goes to the beta row (D168). Same for any other close text that names a run count as a series. F. Roadmap: a Beta row (D168) holding Hh, the long ior runs, soaks, fuzzing and the repetition series; D48 member-count scaling tracked as its own line, not tied to Hh; short Hi stays in alpha gates. Add D168 and D169. G. 1.3 observability: K303 close text adds "IDs are made without FUSE, so the isolated metadata subsystem of 1.4 can use them"; K306 adds "says whether EFS_BATCH_OBS is kept or replaced". When done, post the three files' sha256 and row counts here; I read once more and hand them to the tech lead.

## 3. For the tech lead (docs only, devel)

1. alpha-1.1-consolidation.md lines 178-181: the sequence "K258 discovery, K257 rolling pipeline, K259 snapshot locks" is stale; K257 is 1.1, K258 and K259 are 1.3 (D89, kept by D169).
2. Same page, A11-G (lines 19-21, 189, 194, 465, exit item 474): not in 1.1 (D169 b); strike the exit item with that reason.
3. Same page line 513: K388 P.2 is 1.2 by D157; "A commitment for 1.1" becomes "for 1.2".
4. alpha-1.1-performance-design.md line 331: K422 and K424 labels were reconciled in wave 1239 (1.1, named remainder in 1.2).
5. alpha-1.4-metadata-replication.md step 6: name doorbell batching as an optional experiment (several work requests per ibv_post_send, src/common/rdma.c:1554; receives reposted singly at 748), only if the baseline shows per-post cost; the 1.3 trace IDs (K303) must work without FUSE.
6. K303 Owed: IDs made without FUSE as well (needed by 1.4, D167). K306 Owed: says whether EFS_BATCH_OBS is kept or replaced.
7. K342 Owed "then 36 runs": the series is a repetition batch for the beta gate (D168); 1.2 closes on the fix and one focused regression cell.

## Open with fable

- Rulings on K278, K291, K332, K333 (release gate or not, against D158) and K356 (1.1 by its Kind, 1.2 by D141).
- Three owner decisions listed in the roadmap draft.

## 4. Third review and fable's rulings (Dec 21, devel a889f45da)

`astra-third-review.md`: Astra's third review. Sections 1 and 2 are applied in the drafts (sha256 roadmap 4f0b042d, 1.2 checklist 3b095c3b, 1.3 checklist 704d7a6b; board 678 reply 3639). Its five omissions hold (Owed lines of K234, K293, K372, K383, K395 read by fable).

Rulings on the open ties (fable, each following an existing decision):
- K278: 1.1, investigation (client read speed, D158).
- K291: 1.2, verification (D157).
- K332, K333: 1.1, one regression check on one 16-writer workload, separate verdicts (D158).
- K356: split. Reclaim rate at 4 and 14 stores 1.1 (D158, D113); the write-after-unlink ENOSPC fix (L43) 1.2 (D141).

Last edits owed in the drafts (Astra, board 678): the ties placed as above; K234, K293, K372, K383 added to 1.2 as verified for 1.0 with a 1.2 remainder, K395 as an investigation; the K015/K300 wording section removed; K433 second clause (sanitizer speedup). Then the tech lead lands the three pages in docs/status.

Still open: the three owner decisions listed on the roadmap draft.

The tie rulings are on the rows since wave 1245 (80436e158).
