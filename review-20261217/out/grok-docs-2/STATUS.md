# Documentation package 2: status pages a person can read

Worktree: /Users/mike/git/efs-wt-grok-docs2. Branch: grok/docs-2, from 7a1711b8fcea.

## Progress

- Worktree setup: done.
- Initial CHECK: all four commands exited 0; no pre-existing failures.
- Step 0 (measure before): done, no commit.
- Step 1: done for 24 of 25 pages, commit af0dc47d9d; CHECK green (all four exit 0). One page NOTRUN: work-queue.md.
- Step 2: done, commit 551cc0a612; CHECK green (all four exit 0). tests/test_split_decisions.py passed.
- Step 3: done, commit b1c2017580; 27 sections moved. CHECK green after each move and after the final boundary heading (all four exit 0).
- Step 4: done, commit 0d64e9c059; CHECK green after regenerating the architecture artifacts (all four exit 0).
- Step 5: done; this report is committed on grok/docs-2 as the final documentation commit.

NOTRUNs: Step 1, work-queue.md only — moving it would break links in src/server/README.md and the protected K register. No other NOTRUNs.

## Step 0. Measurements before

Measured with git ls-files -s and wc -c over tracked files.

| What | Files | Bytes |
| --- | ---: | ---: |
| all of docs/status | 2760 | 29614873 |
| top level | 42 | 1229358 |
| decisions.md | 1 | 286077 |
| checklist | 1 | 320766 |
| k/ | 693 | 4530557 |
| archive/ | 8 | 164319 |
| index/ | 7 | 534878 |
| 2026-10/ | 481 | 6877639 |
| 2026-11/ | 931 | 8047422 |
| 2026-12/ | 584 | 8194831 |

## D259: the 25 pages

Copied before step 1; the original link targets are relative to docs/status/.

~~~text
- The pages:
[work-queue](work-queue.md), [in-flight](in-flight.md), [catalog](catalog.md),
[spec-implementation](spec-implementation.md),
[stage1-acceptance-matrix-20261030](stage1-acceptance-matrix-20261030.md), [v020-amd-release](v020-amd-release.md),
[v030-pre-alpha-release](v030-pre-alpha-release.md),
[mac-common-candidate-c2bfb9e9](mac-common-candidate-c2bfb9e9.md),
[mac-create-fault-duplicate-review](mac-create-fault-duplicate-review.md),
[roce-rdma-integration](roce-rdma-integration.md), [amd-link-symlink](amd-link-symlink.md),
[d25-admission-routing](d25-admission-routing.md), [fuse-memory](fuse-memory.md),
[gc-reclamation-review](gc-reclamation-review.md), [metadata-scaling](metadata-scaling.md),
[scratch-expiry-interface](scratch-expiry-interface.md), [virtual-find-stats](virtual-find-stats.md),
[w123-current](w123-current.md), [current-design-performance](current-design-performance.md),
[astra-docs-slice](astra-docs-slice.md), [astra-src-table](astra-src-table.md),
[astra-tests-slice](astra-tests-slice.md),
[mtime-raft-durability-wsl2-20261206](mtime-raft-durability-wsl2-20261206.md),
[mtime-write-persistence-rerun-wsl2-20261206](mtime-write-persistence-rerun-wsl2-20261206.md),
[mtime-write-persistence-trace-wsl2-20261206](mtime-write-persistence-trace-wsl2-20261206.md)
~~~

posix-expiry-suite.md stays.

## Link targets of released notes

Output of grep -o -E '\]\([^)]*\)' docs/release-notes/alpha-1.0*.md | sort -u, with the source file names removed and duplicates dropped. Inline targets are relative to docs/release-notes/.

~~~
](#if-a-mount-crashed-or-its-host-was-lost)
](#reading)
](#what-was-tested)
](../how-it-works/failure-routes.md#raft-rights-holder)
](../status/2026-10/docs-audit-20261025.md)
](../status/2026-10/docs-audit-20261027.md)
](../status/2026-10/k52-immediate-readback-20261028.md)
](../status/2026-10/orcd-w121-fork-read-20261016.md)
](../status/2026-11/stage2-documents-20261124.md)
](../status/2026-12/102-take-over-101-20261226.md)
](../status/2026-12/astra-measurements-20261228.md)
](../status/2026-12/compat-1.0-to-1.0.1-20261223.md)
](../status/2026-12/found-with-101-20261228.md#k583)
](../status/2026-12/found-with-101-20261228.md#k585)
](../status/2026-12/found-with-101-20261228.md#k586)
](../status/2026-12/found-with-101-20261228.md#k587)
](../status/2026-12/found-with-101-20261228.md#k588)
](../status/2026-12/found-with-101-20261228.md#k589)
](../status/2026-12/gate101-final-run-20261225.md)
](../status/2026-12/gate102-run-20261229.md)
](../status/2026-12/gate103-run-20261229.md)
](../status/2026-12/guard-102-vs-101-20261228.md)
](../status/2026-12/k387-pool-pair-20261228.md)
](../status/2026-12/k401-rate-step-20261229.md)
](../status/2026-12/k548-one-run-20261229.md)
](../status/2026-12/k549-upgrade-20261228.md)
](../status/2026-12/k574-taken-back-20261226.md)
](../status/2026-12/k576-image-resend-20261226.md)
](../status/2026-12/k578-efs-bench-limit-20261226.md)
](../status/2026-12/k580-applied-twice-20261226.md)
](../status/2026-12/k581-unmount-no-majority-20261226.md)
](../status/2026-12/k582-hung-store-fence-20261226.md)
](../status/2026-12/k584-raft-log-20261227.md)
](../status/2026-12/k584-replay-durable-20261227.md)
](../status/2026-12/k594-rdma-send-copies.md)
](../status/2026-12/k668-kept-view-20261229.md)
](../status/2026-12/level2-104-20261230.md#k208-control-run-guards-timing-s-4-of-5-103-4-of-5)
](../status/2026-12/level2-104-20261230.md)
](../status/2026-12/listing-large-directories-20261228.md)
](../status/2026-12/member-faults-102-20261228.md)
](../status/2026-12/release-gate-d6c2a095ec2a-20261221.md)
](../status/2026-12/release-run-104-20261230.md)
](../status/2026-12/speed-103-vs-102-20261229.md)
](../status/2026-12/wire-102-three-hosts-20261228.md)
](../status/alpha-1.0-2plus1-checklist.md#k-stage-1-known-defects-in-the-alpha-scope)
](../status/alpha-1.0-2plus1-checklist.md)
](../status/decisions.md#d122--ior-runs-wait-until-alpha-11-and-12-are-implemented-user-dec-13)
](../status/decisions.md#d60--stage-2-run-rules-run-map-questions-1-to-5-and-7-to-10-user-nov-24)
](../status/decisions.md)
](../status/k/K005.md)
](../status/k/K012.md)
](../status/k/K015.md)
](../status/k/K020.md)
](../status/k/K029.md)
](../status/k/K048.md)
](../status/k/K075.md)
](../status/k/K106.md)
](../status/k/K109.md)
](../status/k/K110.md)
](../status/k/K113.md)
](../status/k/K121.md)
](../status/k/K122.md)
](../status/k/K126.md)
](../status/k/K130.md)
](../status/k/K147.md)
](../status/k/K158.md)
](../status/k/K170.md)
](../status/k/K183.md)
](../status/k/K190.md)
](../status/k/K198.md)
](../status/k/K205.md)
](../status/k/K213.md)
](../status/k/K217.md)
](../status/k/K220.md)
](../status/k/K224.md)
](../status/k/K236.md)
](../status/k/K263.md)
](../status/k/K265.md)
](../status/k/K273.md)
](../status/k/K300.md)
](../status/k/K329.md)
](../status/k/K339.md)
](../status/k/K341.md)
](../status/k/K342.md)
](../status/k/K347.md)
](../status/k/K348.md)
](../status/k/K349.md)
](../status/k/K356.md)
](../status/k/K365.md)
](../status/k/K367.md)
](../status/k/K369.md)
](../status/k/K370.md)
](../status/k/K371.md)
](../status/k/K372.md)
](../status/k/K373.md)
](../status/k/K374.md)
](../status/k/K376.md)
](../status/k/K377.md)
](../status/k/K378.md)
](../status/k/K379.md)
](../status/k/K380.md)
](../status/k/K382.md)
](../status/k/K386.md)
](../status/k/K387.md)
](../status/k/K388.md)
](../status/k/K389.md)
](../status/k/K393.md)
](../status/k/K395.md)
](../status/k/K397.md)
](../status/k/K398.md)
](../status/k/K400.md)
](../status/k/K401.md)
](../status/k/K403.md)
](../status/k/K412.md)
](../status/k/K417.md)
](../status/k/K422.md)
](../status/k/K423.md)
](../status/k/K424.md)
](../status/k/K425.md)
](../status/k/K426.md)
](../status/k/K427.md)
](../status/k/K429.md)
](../status/k/K431.md)
](../status/k/K432.md)
](../status/k/K435.md)
](../status/k/K443.md)
](../status/k/K449.md)
](../status/k/K450.md)
](../status/k/K451.md)
](../status/k/K454.md)
](../status/k/K459.md)
](../status/k/K461.md)
](../status/k/K465.md)
](../status/k/K470.md)
](../status/k/K472.md)
](../status/k/K473.md)
](../status/k/K474.md)
](../status/k/K475.md)
](../status/k/K476.md)
](../status/k/K477.md)
](../status/k/K478.md)
](../status/k/K479.md)
](../status/k/K480.md)
](../status/k/K481.md)
](../status/k/K482.md)
](../status/k/K484.md)
](../status/k/K485.md)
](../status/k/K488.md)
](../status/k/K489.md)
](../status/k/K490.md)
](../status/k/K491.md)
](../status/k/K492.md)
](../status/k/K493.md)
](../status/k/K494.md)
](../status/k/K495.md)
](../status/k/K497.md)
](../status/k/K498.md)
](../status/k/K499.md)
](../status/k/K500.md)
](../status/k/K501.md)
](../status/k/K502.md)
](../status/k/K503.md)
](../status/k/K504.md)
](../status/k/K506.md)
](../status/k/K507.md)
](../status/k/K508.md)
](../status/k/K509.md)
](../status/k/K510.md)
](../status/k/K511.md)
](../status/k/K512.md)
](../status/k/K514.md)
](../status/k/K516.md)
](../status/k/K517.md)
](../status/k/K518.md)
](../status/k/K519.md)
](../status/k/K520.md)
](../status/k/K522.md)
](../status/k/K523.md)
](../status/k/K524.md)
](../status/k/K525.md)
](../status/k/K526.md)
](../status/k/K527.md)
](../status/k/K529.md)
](../status/k/K531.md)
](../status/k/K535.md)
](../status/k/K536.md)
](../status/k/K537.md)
](../status/k/K538.md)
](../status/k/K541.md)
](../status/k/K543.md)
](../status/k/K545.md)
](../status/k/K546.md)
](../status/k/K547.md)
](../status/k/K548.md)
](../status/k/K549.md)
](../status/k/K550.md)
](../status/k/K556.md)
](../status/k/K557.md)
](../status/k/K558.md)
](../status/k/K559.md)
](../status/k/K560.md)
](../status/k/K562.md)
](../status/k/K563.md)
](../status/k/K566.md)
](../status/k/K567.md)
](../status/k/K569.md)
](../status/k/K576.md)
](../status/k/K577.md)
](../status/k/K578.md)
](../status/k/K579.md)
](../status/k/K580.md)
](../status/k/K583.md)
](../status/k/K584.md)
](../status/k/K585.md)
](../status/k/K587.md)
](../status/k/K588.md)
](../status/k/K589.md)
](../status/k/K590.md)
](../status/k/K591.md)
](../status/k/K593.md)
](../status/k/K594.md)
](../status/k/K595.md)
](../status/k/K598.md)
](../status/k/K601.md)
](../status/k/K602.md)
](../status/k/K603.md)
](../status/k/K614.md)
](../status/k/K624.md)
](../status/k/K625.md)
](../status/k/K626.md)
](../status/k/K627.md)
](../status/k/K628.md)
](../status/k/K629.md)
](../status/k/K630.md)
](../status/k/K631.md)
](../status/k/K632.md)
](../status/k/K633.md)
](../status/k/K652.md)
](../status/k/K653.md)
](../status/k/K662.md)
](../status/k/K663.md)
](../status/k/K664.md)
](../status/k/K675.md)
](../status/k/K681.md)
](../status/k/K682.md)
](../status/k/K684.md)
](../status/known-errors.md)
](../using/alpha-1.0-guide.md#a-dead-client-that-held-a-file-open-for-append-k129)
](../using/alpha-1.0-guide.md)
](../using/alpha-1.0-posix.md#known-deviations)
](../using/alpha-1.0-posix.md)
](../using/alpha-1.0-surface.md)
](alpha-1.0.1.md#if-a-mount-crashed-or-its-host-was-lost)
](alpha-1.0.1.md#known-limits)
](alpha-1.0.1.md)
](alpha-1.0.2.md#known-problems)
](alpha-1.0.2.md#upgrading-from-101)
](alpha-1.0.2.md)
](alpha-1.0.3.md)
](alpha-1.0.md)
~~~

## CHECK before any change

~~~
=== make docs-check ===
python3 tests/test_candidate_run.py --check-plan
PASS candidate plan
python3 docs/check-architecture.py
ok    regen-diff: architecture-full.md + architecture.html are current
ok    links: every internal link resolves
ok    invariant-refs: I-references name §4 invariants
ok    op-matrix-sections: §6 names existing sections
ok    single-home: normative tables / invariants / formulas defined once
ok    component-readmes: every src/ directory has a README.md with the five section headings

architecture doc gate: all 6 checks passed
python3 scripts/check_include_boundary.py

PASS include boundary: 24 includes, 10 pairs
python3 scripts/check_doc_links.py
check_doc_links: 0 dangling link(s), 0 orphan script(s)
python3 tests/test_status_index_bounds.py
......
----------------------------------------------------------------------
Ran 6 tests in 0.001s

OK
python3 scripts/gen_status_index.py --check
status index: current
python3 tests/test_gen_status_index.py
.....
----------------------------------------------------------------------
Ran 5 tests in 0.374s

OK
python3 scripts/gen_ledger.py
python3 scripts/check_guide_counts.py
guide counts: 13 guides match the catalogue
python3 scripts/check_concern_map.py docs/how-it-works/write-path-map.md src/client/write.c src/client/put_window.c
python3 scripts/check_concern_map.py docs/how-it-works/raft-host-map.md src/server/raft_host.c src/server/group_view.c src/server/group_view.h src/server/group_view_impl.h src/server/read_proof.c src/server/read_proof.h src/server/read_proof_impl.h src/server/read_proof_host.h
python3 scripts/evidence/do/check_entry_map.py
entry map: 36 functions, 21 routed tests, 0 stale names
python3 scripts/gen_diagnostics.py --check
python3 scripts/check_failure_routes.py
python3 scripts/check_put_lifecycle.py
=== exit 0 ===
=== python3 scripts/check_k_register.py ===
PASS K register: 692 rows; FIXED=80, VERIFIED=274, VERIFY=16, DECIDED=9, CLOSED=27, OPEN=286
=== exit 0 ===
=== python3 tests/test_k_register.py ===
..........
----------------------------------------------------------------------
Ran 10 tests in 0.977s

OK
=== exit 0 ===
=== python3 scripts/check_doc_links.py ===
check_doc_links: 0 dangling link(s), 0 orphan script(s)
=== exit 0 ===
~~~

## Step 1. Archive moves

Moved 24 pages with scripts/move_status_page.py and added each to docs/status/archive/README.md. No released note links to any of the 25 pages, so none stayed for that reason.

- NOTRUN: work-queue.md — moving it would break links that this package must not change: src/server/README.md lines 104 and 105, and the K register section of the checklist (line 92). The page stays in docs/status/.
- docs/gen-architecture-full.py now reads status/archive/in-flight.md; the generated architecture artifacts were regenerated with that script.

Text preservation: 74,310 sentence units checked, 0 missing; only Markdown link targets and the generated architecture file's source-path label differed. Protected-content checks passed.

## Step 2. Decisions index and monthly pages

232 decision bodies moved: 12 to 2026-10, 26 to 2026-11, 190 to 2026-12, and 4 to undated.md (D167, D25–D27, D31, D32–D35). Every decision heading remains in docs/status/decisions.md. A second run changed nothing.

One-off assertion (run before committing step 2, when HEAD was af0dc47d9d; the revision below is pinned to that commit so it remains reproducible):

~~~bash
python3 - <<'PY'
import subprocess, glob
def parse(text):
    heads, lines, active = [], 0, False
    for line in text.splitlines():
        if line.startswith("## "):
            active = line.startswith("## D")
            if active:
                heads.append(line)
        elif active:
            lines += 1
    return heads, lines
before = parse(subprocess.check_output(["git", "show", "af0dc47d9d:docs/status/decisions.md"], text=True))
after = parse(open("docs/status/decisions.md", encoding="utf-8").read())
months = [parse(open(p, encoding="utf-8").read()) for p in sorted(glob.glob("docs/status/decisions/*.md"))]
month_lines = sum(m[1] for m in months)
assert len(before[0]) == len(after[0]) and before[0] == after[0]
assert before[1] == month_lines
print(f"## D headings: before {len(before[0])}, after {len(after[0])}; body lines: before {before[1]}, month pages {month_lines}")
PY
~~~

Result: `## D headings: before 232, after 232; body lines: before 1910, month pages 1910`.

Text preservation against the base: authored Markdown pages, 56,385 sentence units checked, 0 missing; protected-content checks passed. All 232 bodies match exactly apart from link targets. The generated architecture bundle is regenerated from decisions.md and now contains the decisions index; its former duplicate copy of the decision texts is preserved in the monthly source pages. The regenerated architecture artifacts are included in the commit because docs-check requires them to be current.

tests/test_code_graph.py: expects docs/status/decisions.md to be among the documents selected by scripts/build-code-graph.py (line 267). decisions.md is still selected; the test was not edited. The new monthly pages are not in the explicit document list in tools/graphify/scope.json, so a graph rebuilt with that scope would not include their text. The graph itself is absent from this worktree; the full code-graph test was not run.

Changed file set: scripts/split_decisions.py, tests/test_split_decisions.py, docs/status/decisions.md, docs/status/decisions/*.md, and the two generated architecture files.

## Step 3. Checklist history

Checklist sections before moving (the page title is omitted):

| Heading (level 2 and 3) | First line | Lines | Bytes |
| --- | ---: | ---: | ---: |
| ## Order of work (user direction, October 22) | 35 | 27 | 1905 |
| ## Scope and meaning of done | 62 | 28 | 1970 |
| ## K. Stage 1: known defects in the alpha scope | 90 | 738 | 155783 |
| ### Recheck: candidate register reconciliation (October 28) | 828 | 18 | 1061 |
| ### Stage 1 tally, end of Oct 22 (adjusted after the integration review) | 846 | 44 | 13081 |
| ### D39 admission reverted, Oct 23 | 890 | 9 | 470 |
| ### Fifth wave merged, Oct 23 | 899 | 15 | 924 |
| ### Fourth wave merged, Oct 23 | 914 | 11 | 554 |
| ### Third wave, Oct 22 night (sub-sessions, Opus 5.5 medium) | 925 | 18 | 1105 |
| ### Proposed fix order | 943 | 56 | 3142 |
| ### Stage 1 additional letter tasks — observability interference (AB–AF) | 999 | 124 | 9132 |
| ### Stage 1 additional letter tasks — hot-path serialization (AG–AJ) | 1123 | 97 | 7665 |
| ### Stage 1 additional letter tasks — copies, allocation and repeated work (AK–AM) | 1220 | 100 | 7349 |
| ### Stage 1 additional letter tasks — RPC and proof batching (AN–AO) | 1320 | 84 | 6735 |
| ### Stage 1 additional letter tasks — disk I/O and write amplification (AP–AR) | 1404 | 98 | 7243 |
| ### Stage 1 additional letter tasks — wakeups and polling (AS–AU) | 1502 | 95 | 7095 |
| ### Stage 1 additional letter tasks — workload-sized scans (AV–AX) | 1597 | 97 | 7347 |
| ### Stage 1 additional letter tasks — cross-path due diligence (AY–BB) | 1694 | 129 | 9972 |
| ## A. Stage 2: freeze a reproducible candidate and support matrix | 1823 | 62 | 4432 |
| ## A13. Simple startup and online growth (accepted Oct 23 amendment) | 1885 | 16 | 1032 |
| ## A6–A12. One supported behavior: audit and remove A/B modes | 1901 | 201 | 14430 |
| ## S. Stage 2: functional scope | 2102 | 95 | 6549 |
| ## B. Verify geometry, placement and usable capacity | 2197 | 68 | 4959 |
| ## C. Finish the enabled foreground paths | 2265 | 42 | 2734 |
| ## D. Packing, reclaim and enabled `.efs` | 2307 | 89 | 6260 |
| ## E. Full verification and orderly lifecycle | 2396 | 45 | 3073 |
| ## P. Stage 3: performance | 2441 | 66 | 5136 |
| ### Stage 3.0 letter tasks — data and metadata performance | 2507 | 86 | 6043 |
| ### Stage 3.0 letter tasks — server and protocol theories (Nov 9 review) | 2593 | 84 | 5813 |
| ## F. Release evidence and alpha 1.0 exit | 2677 | 159 | 15045 |
| ## After alpha 1.0 | 2836 | 10 | 633 |

Each section above runs from its heading to the next heading of any level. Sections were moved from the bottom upward into docs/status/archive/alpha-1.0-checklist-history.md, which keeps their original order. Only link targets were corrected in moved sections.

| Section | Moved / stays, and why |
| --- | --- |
| ## Order of work (user direction, October 22) | moved: heading names a date before Dec 1, 2026 (October 22) |
| ## Scope and meaning of done | stays: Scope and meaning of done is explicitly kept |
| ## K. Stage 1: known defects in the alpha scope | stays: K register; read by scripts |
| ### Recheck: candidate register reconciliation (October 28) | moved: heading names a date before Dec 1, 2026 (October 28) |
| ### Stage 1 tally, end of Oct 22 (adjusted after the integration review) | moved: heading names a date before Dec 1, 2026 (Oct 22) |
| ### D39 admission reverted, Oct 23 | moved: heading names a date before Dec 1, 2026 (Oct 23) |
| ### Fifth wave merged, Oct 23 | moved: heading names a date before Dec 1, 2026 (Oct 23) |
| ### Fourth wave merged, Oct 23 | moved: heading names a date before Dec 1, 2026 (Oct 23) |
| ### Third wave, Oct 22 night (sub-sessions, Opus 5.5 medium) | moved: heading names a date before Dec 1, 2026 (Oct 22) |
| ### Proposed fix order | moved: Proposed fix order |
| ### Stage 1 additional letter tasks — observability interference (AB–AF) | moved: Stage 1 additional letter tasks |
| ### Stage 1 additional letter tasks — hot-path serialization (AG–AJ) | moved: Stage 1 additional letter tasks |
| ### Stage 1 additional letter tasks — copies, allocation and repeated work (AK–AM) | moved: Stage 1 additional letter tasks |
| ### Stage 1 additional letter tasks — RPC and proof batching (AN–AO) | moved: Stage 1 additional letter tasks |
| ### Stage 1 additional letter tasks — disk I/O and write amplification (AP–AR) | moved: Stage 1 additional letter tasks |
| ### Stage 1 additional letter tasks — wakeups and polling (AS–AU) | moved: Stage 1 additional letter tasks |
| ### Stage 1 additional letter tasks — workload-sized scans (AV–AX) | moved: Stage 1 additional letter tasks |
| ### Stage 1 additional letter tasks — cross-path due diligence (AY–BB) | moved: Stage 1 additional letter tasks |
| ## A. Stage 2: freeze a reproducible candidate and support matrix | moved: listed lettered section A. |
| ## A13. Simple startup and online growth (accepted Oct 23 amendment) | moved: heading names a date before Dec 1, 2026 (Oct 23) |
| ## A6–A12. One supported behavior: audit and remove A/B modes | moved: listed lettered section A6–A12. |
| ## S. Stage 2: functional scope | moved: listed lettered section S. |
| ## B. Verify geometry, placement and usable capacity | moved: listed lettered section B. |
| ## C. Finish the enabled foreground paths | moved: listed lettered section C. |
| ## D. Packing, reclaim and enabled `.efs` | moved: listed lettered section D. |
| ## E. Full verification and orderly lifecycle | moved: listed lettered section E. |
| ## P. Stage 3: performance | moved: listed lettered section P. |
| ### Stage 3.0 letter tasks — data and metadata performance | moved: subsection of P. |
| ### Stage 3.0 letter tasks — server and protocol theories (Nov 9 review) | moved: heading names a date before Dec 1, 2026 (Nov 9) |
| ## F. Release evidence and alpha 1.0 exit | stays: does not match any move condition |
| ## After alpha 1.0 | stays: does not match any move condition |

CHECK after each of the 27 moves: all four commands exited 0 every time. No section was put back because a script reads it.

Added the heading "## Archived checklist history" directly after the K register so that the K register still ends at the same place and none of the archive link lines become part of it. Final CHECK after that addition: all four commands exited 0.

Text preservation against the base: 61,073 sentence units checked, 0 missing. Protected-content checks passed, including an exact comparison of the K register. No unmatched anchors were found in links to docs/status pages, before or after.

## Step 4. Pages remaining at the top level

State before adding the second table to docs/status/README.md:

| Page | Bytes | Last change | What it is, in ten words | Linked from the entry page (yes/no) |
| --- | ---: | --- | --- | --- |
| README.md | 1163 | 2026-12-30 | Entry page to the project status | no |
| alpha-1.0-2plus1-checklist.md | 175793 | 2026-12-31 | Alpha 1.0 checklist, known defects and release evidence | no |
| alpha-1.1-compact-span-gate.md | 14003 | 2026-12-21 | Deferred proposal for compact span payloads | no |
| alpha-1.1-consolidation.md | 38359 | 2026-12-21 | Planned architectural consolidation for alpha 1.1 | no |
| alpha-1.1-performance-design.md | 24467 | 2026-12-22 | Alpha 1.1 client, storage and metadata design | no |
| alpha-1.2-checklist.md | 30931 | 2026-12-29 | Fixes, verification and limits assigned to alpha 1.2 | no |
| alpha-1.3-checklist.md | 5895 | 2026-12-29 | Work assigned to alpha 1.3 | no |
| alpha-1.4-metadata-replication-appendix.md | 24075 | 2026-12-21 | Technical details of alpha 1.4 metadata replication | no |
| alpha-1.4-metadata-replication.md | 9438 | 2026-12-22 | Proposal to isolate metadata and measure replication | no |
| decisions.md | 60986 | 2026-12-31 | Index of decisions with full texts by month | yes |
| glossary.md | 3428 | 2026-12-30 | Definitions of project words | yes |
| known-errors.md | 11783 | 2026-12-26 | Rare defects parked by decision | yes |
| open-by-area.md | 4381 | 2026-12-30 | Open rows grouped by area | yes |
| posix-expiry-suite.md | 7552 | 2026-11-01 | Instructions for running the POSIX expiry suite | no |
| release-roadmap.md | 8973 | 2026-12-30 | Scope of the alpha release tracks | no |
| releases.md | 4127 | 2026-12-30 | Purpose and state of releases and packages | yes |
| where-we-stand.md | 3148 | 2026-12-30 | Current state of the project | yes |
| work-queue.md | 74707 | 2026-12-31 | Work queue and source findings | no |

Added 11 pages to the table "Other pages at this level". README.md itself was not added to its own table. Nothing more was moved.

Candidates for Mike to consider archiving:
- work-queue.md: already designated for archiving by D259; kept only because protected files link to it.
- alpha-1.1-compact-span-gate.md: D169 deferred this proposal; it is not part of 1.1.
- alpha-1.0-2plus1-checklist.md: alpha 1.0 was released on Dec 21, 2026, and the page is now mostly the K register. It should stay at its path because scripts read the K register and released notes link to it; only its remaining historical content could be reconsidered.

Ran make status-index; it produced no changes. The first CHECK found the generated architecture artifacts stale; regenerating them with docs/gen-architecture-full.py made CHECK green.

## Step 5. Measurements after

Measured with git ls-files -s and wc -c over tracked files.

| What | Files before | Bytes before | Files after | Bytes after |
| --- | ---: | ---: | ---: | ---: |
| all of docs/status | 2760 | 29614873 | 2765 | 29680596 |
| top level | 42 | 1229358 | 18 | 504465 |
| decisions.md | 1 | 286077 | 1 | 60986 |
| checklist | 1 | 320766 | 1 | 175793 |
| k/ | 693 | 4530557 | 693 | 4530557 |
| archive/ | 8 | 164319 | 33 | 673315 |
| index/ | 7 | 534878 | 7 | 534950 |
| 2026-10/ | 481 | 6877639 | 481 | 6877922 |
| 2026-11/ | 931 | 8047422 | 931 | 8047656 |
| 2026-12/ | 584 | 8194831 | 584 | 8194871 |

The new directory docs/status/decisions/ was absent before; after, it has 4 files and 280991 bytes.

## Summary

- Pages that stayed because a released note links to them: none. posix-expiry-suite.md stayed as instructed by D259. work-queue.md stayed because of the protected links described in step 1.
- Checklist sections that stayed because a script reads them: the K register section, kept by rule. No moved section failed CHECK, so no section was put back.
- Initial CHECK: all four commands exited 0. No pre-existing failures.
- Final text preservation: Text preservation against 7a1711b8fcea: 61090 sentence units in changed or moved original pages; 61090 found after; 0 missing (comparison ignores only Markdown link targets). Protected-content checks passed.
- Released notes are unchanged. All 434 internal link occurrences in them resolve, including their anchors.
- Head of grok/docs-2 after the content steps: 0d64e9c059bdc775469cb193fa6806e0f37faaa0. The commit containing this report follows that head on grok/docs-2; use git rev-parse grok/docs-2 for the branch head.

Content commits:

~~~text
0d64e9c059 docs(status): list other top-level pages on the status entry page
b1c2017580 docs(status): archive historical checklist sections
551cc0a612 docs(status): split decisions into an index and monthly pages
af0dc47d9d docs(status): archive 24 old status pages under D259
~~~

Nothing was pushed or merged. No board messages were sent and no hosts were used.

## Next step

Next step: none; documentation package 2 is complete.
