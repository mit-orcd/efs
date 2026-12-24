# Unmerged branches, Dec 24, 2026

For the tech lead to decide deletions; nothing was deleted. Devel `e2970aaead`. Scope: local `claude/*`, `coord/*`,
`docs/*`, `test/*` with `git branch --no-merged devel`.

**How the verdicts were reached:** commit subjects, `git cherry`, a trial merge, which files and added lines devel already has,
row states and the coordinator's pending notes. No test was run and most diffs were not read line by line, so "obsolete" for a
test or trial means its row is closed or the commits are held elsewhere, not that every arm was compared. Check a sha before
deleting where that matters.

Counts: 31 after the cut, 32 still useful, 26 obsolete, 8 all on devel; 97 in all. `(wt)` = checked out in a worktree whose session is
not in the running list.

| Branch | Head | Row | What devel lacks | Verdict |
|---|---|---|---|---|
| `claude/append-4a` (wt) | `f273a3accf` | K209, K211, D155 | APPEND-4A source change (6 files) and test_append_4a.c | after the cut: lands with APPEND-4A in alpha 1.2 (D155, moved from 1.1) |
| `claude/beautiful-margulis-f03bf5` | `b769cefcdb` | K476, K495 (C1b) | C1b design pages and scripts, 21 files | still useful: All 64 commits are on claude/c1b-on-f25fe1cf6 (left out here); this name can go |
| `claude/cells-k001-k111` | `ca3c6238ff` | K001, K049, K054 | test cells, test_k049_rdma_live.py | still useful: an RDMA cell devel does not have; the rows are VERIFIED, so only if the cell is wanted |
| `claude/cells-vm` | `60f4a27fc8` | K194, K196, K338 | K194 arms, test_k196_mounted_appenders.py, test_k253_root_utimens.py | still useful: three mounted tests devel does not have; rows VERIFIED |
| `coord/k520-land` | `338cfcdcaf` | K520 | fix-k520 merged with devel | after the cut: or now with Mike's yes (D199: 1.0.1, fable go); needs devel merged again |
| `claude/d166-c1b-red` | `cda23c293c` | K476 | C1b red units (its three test files are also on c1b-on-f25fe1cf6) | obsolete, because C1b itself (claude/c1b-on-f25fe1cf6) carries these tests with the change |
| `claude/d173-trial-c1b` | `2df2a3e152` | K476, D173 | a trial merge of D173 onto C1b, 121 files | obsolete, because its tip commit says "not for landing as it is"; D173 (f5446a0ad) is on claude/vigilant-margulis-0c2dd7, C1b on claude/c1b-on-f25fe1cf6. Not compared: whether the merge resolution is wanted again |
| `docs/rate-rows-20261223` (wt) | `5fbdf1202b` | D189 | a second counts table | still useful: docs only; 61 of 82 lines on devel |
| `claude/fix-k265-rebased` | `6368906d81` | K265 | 1 source file, landing page and scripts | after the cut: lands with K265 (all its commits are on claude/k401-on-k265) |
| `claude/fix-k378-b` (wt) | `52e611b1ff` | K378 | 4 source files, 4 new files | after the cut: lands with K378 b (1.2; fable go on an earlier head, coordinator notes) |
| `claude/fix-k454` | `84b459f06a` | K454, K492 | 8 source files, create-rate script, unit | after the cut: lands with K454/K492 (1.2) |
| `claude/fix-k461` | `635678b456` | K461 | raft.c change, tests, K456 cell page | after the cut: lands with K461 (row OPEN) |
| `claude/fix-k468` | `a6f33870c0` | K468 | three lines of measurements on the K468 row | still useful: docs only; the row is FIXED, these measurements are not on it |
| `claude/fix-k485-refusal` | `acbe3afb85` | K485 | trial condition in write.c, scripts, page | obsolete, because K485 landed in another form (row FIXED); coordinator notes say delete |
| `claude/fix-k505` | `ef851d1848` | K505, K516 | 3 source files, pages, count scripts | after the cut: lands with K505 (green, coordinator notes) |
| `claude/fix-k506` (wt) | `8ac69a9370` | K506, K507 | 18 source files and tests | after the cut: lands with K506/K507 (all its commits are on claude/k469-image-sum) |
| `claude/fix-k507` | `f0a5278aa3` | K507 | 9 source files, two tests | after the cut: lands with K507 |
| `claude/fix-k508-ab` | `6ef1019e2b` | K508 | earlier A/B form of the K508 fix | obsolete, because K508 landed (row FIXED); its commits are also on claude/k501-source |
| `claude/fix-k510` | `38c751ade9` | K510, K478 | 11 source files, tests, form page | after the cut: lands with K510 (all on claude/fix-k517-2) |
| `claude/fix-k517` (wt) | `1ee8152c8c` | K517 | earlier head of the K517 mapping | obsolete, because every commit is on claude/fix-k517-2 |
| `claude/fix-k517-2` | `28c9d46d50` | K517, K510 | 15 source files, mapping page, tests | after the cut: lands with K517 and K510 (coordinator notes: ready) |
| `claude/fix-k520` | `a1e78882d6` | K520 | the unlock change, scripts, page | after the cut: or before it if Mike says yes: all commits are on coord/k520-land (D199: 1.0.1) |
| `claude/gallant-tesla-a2ff9f` | `ce186e0ce4` | K423 | nothing of substance: 187 of 189 added lines are on devel; the two others are a moved count and budget row | all on devel, in another form (row FIXED) |
| `claude/hunt-k075-k048-7b1a9b` | `211f417742` | K395, K378 | mounted K395 and K378 cells | still useful: red cells for K395 (OPEN) |
| `claude/k106-quota-16g` (wt) | `b92d7f241c` | K481, K106 | test_k481_flush_quota.py and two by-name cases | after the cut: lands with the K481 fix (row OPEN) |
| `claude/k136-retired-lanes` | `17e229cd60` | K136 | a unit red by design and its page | still useful: the K136 row is VERIFIED with nothing owed; K454 is the open matter it touches |
| `claude/k265-steal-order` | `d424bed6f1` | K265 | a trial change and its measurement page | still useful: as a record only: the commit says the trial is not for landing; the K265 row names it |
| `claude/k387-create-red` (wt) | `c5a275a552` | K387 | a red unit test_k387_create_refused.py | obsolete, because K387 is FIXED and landed with its own tests; arms not compared one by one |
| `claude/k387-io-prepare-red` (wt) | `e038732aea` | K387 | a mounted red test | obsolete, as above (K387 FIXED); mounted arm not on devel |
| `claude/k387-lookup-red` (wt) | `80d971881f` | K387 | a later form of test_k387_create_refused.py | obsolete, as above |
| `claude/k387-net-hook` (wt) | `d028e045d3` | K387 | a fault hook in write.c and a mounted test | obsolete, as above |
| `claude/k387-pub-io` (wt) | `671f39f4b1` | K387 | hooks and mounted guards | obsolete, as above |
| `claude/k387-red` | `ce7bbea98f` | K387, K449 | private counters and scripts; its new files are on devel | obsolete, because 1216 of 1326 added lines are on devel and K387 is FIXED; the rest is diagnostics |
| `claude/k387-resend-red` (wt) | `17f287f1f8` | K387 | extra arms in test_pub_stage.c | still useful: test arms not on devel (45 of 267 lines) |
| `claude/k388-append-cell` (wt) | `e4547ec191` | K388 | test_k388_append_cell.py | after the cut: lands with the K388 range work (1.2) |
| `claude/k388-design-20261217` (wt) | `a1a72555e3` | K388 | the whole range-layer trial: 31 source files, design page | after the cut: lands with K388 (1.2); K388 row and the 1.1 consolidation page refer to it |
| `claude/k393-design` (wt) | `fe17ae28c6` | K393 | send-cap change, design page, tests | still useful: for the 1.2 design with K516 (row: owed is the common design) |
| `claude/k398-delete-red` | `b6b36694cd` | K398 | test_k398_old_delete.py | still useful: K398 is FIXED with other tests; this mounted red test is not on devel and the row names it as reproducer |
| `claude/k398-rebase-reds` | `bb220a63b1` | K398 | docs and generated pages; its new files are on devel | all on devel, in another form: 1117 of 1199 added lines, no missing file, K398 FIXED |
| `claude/k401-random-prefetch` | `f63ac8af3b` | K401 | read-ahead change and cells, ends in a WIP commit | after the cut: lands with K401 (all on claude/k401-on-k265) |
| `claude/k412-fix` (wt) | `2cc5a335d0` | K412 | a times-only SETATTR in namespace.c; first commit is a measurement | after the cut: lands with K412 (row OPEN) |
| `claude/k424-cell` (wt) | `9b6e11f59a` | K424 | test_k424_stale_read.py | still useful: the cell for an OPEN row |
| `claude/k454-retired-lanes` (wt) | `db03e62db7` | K454 | measurement page and scripts | still useful: the K454 row refers to the page |
| `claude/k465-fallocate-held-red` | `63ec630147` | K465, K510 | a red unit for fallocate() ending at 8 s | after the cut: lands with K510 (the fixed 8 s), still OPEN |
| `claude/k465-k470` | `2af15e9cf8` | K465, K470 | docs and check scripts; no file missing | all on devel, in another form: 319 of 326 added lines (pair landed, rows FIXED) |
| `claude/k469-image-sum` | `bf179f2fcc` | K469, K506, K503 | K469 design and red unit on top of fix-k506 | after the cut: lands with K469 (fable accepted the design, five conditions) |
| `claude/k469-red-devel` | `6cfdd1ef47` | K469 | test_k469_snap_bitflip.c against devel | after the cut: lands with K469; the same file is on claude/k469-image-sum |
| `claude/k470-on-pair` | `98611d7e9f` | K470 | docs and check scripts; no file missing | all on devel, in another form: 470 of 476 added lines (K470 FIXED) |
| `claude/k470-open-unit` (wt) | `6bb31ec00e` | K470 | an earlier page and test_k466_create_post_step.py | still useful: the K466 create test is not on devel; the K470 row names it as reproducer |
| `claude/k473-eio-hunt` | `de8360fdf7` | K473 | the hunt page, load program and units | still useful: evidence the K473 row refers to; decide when K473 lands |
| `claude/k475-live-cell` | `2a70ad3a6e` | K475 | repair of tests/live/k475_silent_live.py after K494/K498 | still useful: the K475 row says the live test is stale and is repaired before the gate |
| `claude/k475-takeover-run` | `989fe310ed` | K475 | take-over scripts and page for hardware RDMA | still useful: the K475 row still owes that run |
| `claude/k485-step2-red` | `a8bad0b437` | K485 | a red unit; the page lines are mostly on devel | obsolete, because K485 landed; coordinator notes say delete |
| `claude/k489-on-join` | `296f0a4e1d` | K489 | trial change (12 source files), pages, tests | still useful: for 1.2 (D202); the row says this trial does not land |
| `claude/k489-queue-expiry` | `bcb7f605ca` | K489 | earlier K489 line | obsolete, because every commit is on claude/k489-on-join |
| `claude/k494-on-devel` | `c8e37307cc` | K494 | nothing of substance: 105 of 107 added lines are on devel | all on devel, in another form (row FIXED) |
| `claude/k497-superseded-stale` | `5c51fb8238` | K497, K501 | K501 pages and two tests | obsolete, because K501 landed in the smaller form (D203); claude/k501-upload-wait keeps the larger one. The K501 row names a test from here |
| `claude/k500-two-writers` | `bd42f3cfd5` | K500, K474 | mounted drivers, counter patch, page | obsolete, because K500 is FIXED with its own tests; the K500 row refers to the page, keep the sha there |
| `claude/k501-on-k508` | `e3ec844991` | K501 | earlier K501 form | obsolete, because every commit is on claude/k501-upload-wait |
| `claude/k501-source` | `713eca20cd` | K501, K508 | piece 1 of K501, earlier | obsolete, because K501 landed in another form; upload-wait is the named 1.2 start. Not compared commit by commit with it |
| `claude/k501-upload-wait` | `3e7fc2eda4` | K501, K527 | the upload-wait form, pages, unit | after the cut: is the 1.2 start for K527 (coordinator notes) |
| `claude/k506-resend-cell` | `7449d40b31` | K506 | test_k506_resend_cell.py and two hook lines | after the cut: lands with K506 |
| `claude/k508-cell` | `70f689dc5f` | K508 | cell scripts and pages (RUN, GIVEUP, UNMOUNT) | still useful: as the record: rows K508 and K217 refer to its pages; devel has only the gate cell |
| `claude/k508-replay-zeros` | `696ea7183d` | K508 | a red unit variant, 9 of 11 lines on devel | obsolete, because K508 landed and devel tests the replay |
| `claude/k509-form-c` | `7eb0e9e85c` | K509 | 3 source files, two pages | after the cut: lands with K509 (1.2) |
| `claude/k515-mute-hook` | `d11590db20` | K515 | a test switch and its test | after the cut: lands with K515 |
| `claude/k515-resend-pause` | `b436a657c7` | K515, K475 | raft.c resend pause, tests, page | after the cut: lands with K515 |
| `claude/k516-no-resend` | `3eefad6e96` | K516 | the small write.c change | still useful: the K516 row calls it a candidate for 1.2 |
| `claude/k517-unit` | `4f8ec7cee3` | K517 | test_k517_reply_errno.py | obsolete, because the same file is on claude/fix-k517-2 and claude/unit-k534-k517 (not compared line by line) |
| `claude/k518-page` (wt) | `2f265f75d3` | K518 | a few row lines; git cherry finds the patch on devel | all on devel, the patch is upstream; the row was edited after |
| `claude/k521-measure` | `2cad481140` | K521 | nothing | all on devel, merging it changes no file |
| `claude/k527-pair` | `0f21b196db` | K527 | two-mount cell and pass rule, nothing run | after the cut: lands with K527 step 1 (the K531 landing condition) |
| `claude/k529-red` | `4d2ddf9511` | K529 | red unit test_k529_given_up_head.py | after the cut: lands with the K529 fix |
| `claude/k531-print-devel` | `9d13d44231` | K531 | private prints for a measurement | obsolete, because the commit says not for landing and the measurement is on devel's K531 pages |
| `claude/k531-print-trial` | `b77baf47c6` | K531 | private prints and a trial bound | obsolete, because not for landing; the bound is on claude/k531-bounded. K531 pages name the sha |
| `claude/k531-red` | `ce3f368dc2` | K531 | red unit test_k531_superseded_puts.py | obsolete, because claude/k531-bounded carries the test with the fix |
| `claude/k534-telemetry` (wt) | `99388d074c` | K534 | test_telemetry.c repair | after the cut: lands as tests only |
| `claude/k535-lock` | `ab4925a32d` | K535 | fix, race scripts, page | after the cut: lands after the cut (fable go); all commits are on claude/k537-stop-path |
| `claude/k535-mount-race` | `72d4e10dba` | K535 | earlier page and script | obsolete, because claude/k535-lock and k537-stop-path carry the race script and page |
| `claude/libfuse-bounded` (wt) | `938856410e` | build | make libfuse uses a fetched copy first and bounds network calls | still useful: devel's build_libfuse.sh has neither |
| `claude/live-gate` | `8004cef63c` | K262 | trace tools and recorded tables | still useful: only as the K262 record; K262 is OPEN |
| `claude/r2-distinct` (wt) | `bc26b172bc` | K109, K113 | plan lines for distinct-host groups | still useful: placeholder plan lines for distinct-host groups that devel does not have; K109 is still VERIFY |
| `claude/r2-rdma-cells` (wt) | `f57a9bfd68` | RDMA cells | EFS_TEST_HOST in tests/k33_daemons.py | still useful: one line devel lacks; needed for a one-host RDMA cell |
| `claude/r3-cells-a` (wt) | `5c2a79bb8c` | K75, K106, K130 | three mounted tests | still useful: tests devel does not have |
| `claude/read-log-race` | `ace0188d28` | client | atomic rate limits for two log lines in read.c | still useful: devel's read.c still has the plain static |
| `claude/scratch-k470-k520` | `9b1776eb51` | K470, K520 | a scratch merge | obsolete, because it only merges fix-k520 into the K470 work, both kept elsewhere |
| `claude/scratch-landing-k520` | `345e32aa2d` | K520 | a scratch merge | obsolete, because coord/k520-land carries K520 |
| `claude/scratch-pair-k508` | `440591327b` | K508 | a scratch pairing | obsolete, because the commit says not for landing; git cherry finds nothing new |
| `claude/store-durability-asan` (wt) | `eaea51f601` | K506 | comment lines, and a free() of its own buffer | all on devel, in another form (597da54cfd lists the test, devel's test allocates the longer length). Devel's form has no free(); whether LeakSanitizer reports that was not checked |
| `claude/test-k234-09a2e6` | `603e003eff` | K234, K474 | netem driver test_k234_net.py, k474_pwrite.py, page parts | still useful: two drivers devel does not have; rows refer to them |
| `claude/test-k421-red` | `0943064080` | K421, K395 | red unit test_k421_crossed_hints.py | still useful: the unit for OPEN K421 |
| `test/k156-coord-refusal` (wt) | `82610884da` | K156 | a sliced coordinator unit | still useful: a unit devel does not have; row VERIFIED |
| `test/k480-red-units-20261223` | `f4eaa2d93f` | K480 | red units for K480 | after the cut: lands with K480 (compare first with claude/k480-conn-limit, left out here) |
| `claude/unit-k534-k517` (wt) | `a09936e248` | K534, K517 | two test-only changes | after the cut: lands with K517 or as tests only (coordinator notes) |
| `claude/upload-belief-units` (wt) | `34f9e0c564` | K497, K501 | test-only units and page | still useful: the K501 row refers to them |
| `claude/val-c12` (wt) | `3a562d27e9` | K393, K387 | 5 source files, network_internal.h | still useful: not judged: a Dec 17 review branch of the send path; 30 of 976 added lines are on devel and it was not compared change by change |
| `claude/verify-k20-df` (wt) | `0e8b7e0899` | K20 | a df check at each growth size in test_b_geometry.py | still useful: eight lines devel lacks; K20 is VERIFY |

## Left out

Checked out in a running session's worktree or a session scratch directory (19): `claude/c1b-on-f25fe1cf6`, `claude/fix-k395-allowance`, `claude/fix-k518`, `claude/k106-trace`, `claude/k347-diag`, `claude/k401-on-k265`, `claude/k473-killed-cell`, `claude/k473-on-join`, `claude/k473-on-k485`, `claude/k473-on-step2`, `claude/k480-conn-limit`, `claude/k512-orders`, `claude/k527-step1`, `claude/k531-bounded`, `claude/k531-on-join`, `claude/k531-trigger`, `claude/k536-call-end`, `claude/k537-stop-path`, `claude/vigilant-margulis-0c2dd7`.
Also left out by name: astra/*, sol-*, codex*, grok*, tracker*, lucid-raman.
