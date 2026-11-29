# W173 — fourth efficiency review: code and documentation

Reviewed source: `f3ffafffd7684dfb13c05596b730d18f831fca21` (`devel`).
Purpose: find remaining code cost, duplication and documentation simplifications
after E1–E6/D1–D4/H1; this is a findings-only review. E7 and D5 are tracked by
[W173](../status/work-queue.md); N1 is a follow-up to existing W171.
No product source, build rule, budget, limit or release verdict is changed.

Verdict: **three actionable findings OPEN**. Corrected local source-extracted
diagnostics **PASS**; the first diagnostic failed to compile because its
instrumentation redefined macOS fortified `memmove`/`memcpy` macros. Explicit
`#undef` corrected the diagnostic; the original failure is retained. Neither
attempt is a product qualification run. Linux/full native, sanitizers and live
performance measurements for future fixes are **NOTRUN**.

## E7 — incremental dirty-directory bookkeeping repeats quadratic work

Owner: `meta/query_disk`. In
[`query_disk_incremental.h`](../../src/meta/query_disk_incremental.h),
`dirty_add` (lines 53–82) binary-searches a sorted array, then shifts its suffix
for every distinct insertion. The ancestor expansion at lines 564–577
restarts its search for the first unfinished entry at index zero each time.
The second cost exists even with already-sorted insertion and a flat tree.

These are production paths inside `incremental_build`. The alias passes
(lines 375 and 467) feed parent IDs while iterating child IDs; sorted children
do not imply sorted parents. Descending parent order is a valid stress case,
not a claim about typical workload order.

| Synthetic directory count | Ascending insertion bytes moved | Descending insertion bytes moved | Ancestor done-bit checks, either order |
| ---: | ---: | ---: | ---: |
| 16 | 0 | 39,360 | 152 |
| 1,024 | 0 | 171,798,528 | 525,824 |
| 4,096 | 0 | 2,750,791,680 | 8,394,752 |

The probe compiles the actual dirty-entry layout (328 bytes on this host),
`dir_lower`, `dirty_find`, `dirty_add` and ancestor loop. A synthetic lookup
returns a valid flat directory tree including root. It verifies membership,
one lookup per distinct directory and all done bits. It counts actual
`memmove` arguments and done-bit evaluations, including the terminal scan.
The formulas are `328*n*(n-1)/2` bytes for descending insertion and
`n*(n+3)/2` done-bit checks. Growth separately copies 1,007,616 bytes at 4,096
entries; the final array is 1,343,488 bytes, below the unchanged 16 MiB cap.
The synthetic 64 MiB caller allowance is not a new product limit or a full
scratch-admission test. Disk I/O, publication and live latency are not measured.

Proposed simplification: a bounded stable collection plus explicit unfinished
work queue and an appropriate inode lookup index. Establish whether a phased
sort suffices before introducing a new container. A one-time sort alone cannot
replace online lookup and ancestor insertion. Preserve simultaneous old/new
allocation charging, the 16 MiB/caller caps, duplicate suppression, ancestor
closure, cancellation, error propagation and full-rebuild fallback distinctions.
Do not raise limits to hide the cost. Avoid broad changes to rollup scheduling
unless independently justified; it was not measured here.

Done: membership and processing work scales linearly or `n log n` on ascending,
descending, duplicate-heavy and deep-tree fixtures; unchanged admission,
fallback and publication behavior; focused query tests, ordinary full Linux
and sanitizer gates pass. Start with `tests/test_query_disk_io.c`,
`tests/test_query_subtree_negative.py`, `tests/test_query_sort_peak_negative.py`
and `tests/test_query_retained_orphan.py`. Add real incremental-build coverage:
the diagnostic's stubbed lookup alone cannot qualify a fix.

## D5 — seven remaining simulator BE64 helpers duplicate one existing header

[`sim_lock.c`](../../src/sim/sim_lock.c) lines 15/22,
[`sim_sess.c`](../../src/sim/sim_sess.c) lines 13/20 and
[`sim_txn.c`](../../src/sim/sim_txn.c) lines 24/31 have the same BE64 writer/reader
pair built from BE32 halves. [`sim_ns.c`](../../src/sim/sim_ns.c) line 25 has an
unrolled writer. These are different sites from the completed D4 cleanup in
`sim_dir.c`/`sim_raft.c`.

The existing [`byteorder.h`](../../include/efs/byteorder.h) provides both
alignment-safe operations. Source-extracted comparison with an independent
byte oracle passes five values at offsets 0–7: 40 value/offset cases,
200 writer checks including the shared helper, 800 reader checks, and full
24-byte buffer/canary comparison. No daemon-throughput improvement is claimed.

Reuse `efs_store_be64`/`efs_load_be64` without another abstraction. Preserve
buffer lengths, offsets and caller validation. Done: equivalent bytes at the
actual call sites, simulator lock/session/transaction/namespace/recovery
coverage, ordinary Linux and sanitizer gates. The helper diagnostic is not
actual operation-path coverage. Begin with the `sim` catalogue and
`tests/test_sim.c`; do not assume an inherited graph test edge proves coverage.

## N1 / W171 — restore a short status index with one current verdict home

[`docs/status/README.md`](../status/README.md) is again **241 lines / 4,679
whitespace-separated words**, against W171 phase 1a's explicit under-120-line
landing page and at-most-ten-effort Current table. The plan and completed
split are in [W171](../status/2026-11/structure-plan-20261102.md) and the
[November ledger](../status/2026-11/ledger.md). This is a regression of that
existing work, not a new architecture proposal.

There is concrete drift, not just length: the R3 paragraph at line 46 says
`acc5047f0` is not merged and no gate ran. `git merge-base --is-ancestor
acc5047f0 f3ffafffd7684dfb13c05596b730d18f831fca21` exits zero, and
[K174](../status/k/K174.md) records wave 130, gate `31cc06b36`, **VERIFY**,
**blocks alpha: yes**, with the **candidate run still owed**. The linked
[dated R3 report](../status/2026-11/r3-renamed-file-stale-attrs-20261127.md)
also opens with the historical unmerged checkpoint without a current pointer.
The candidate gate is not closed by the merge or this review.

The efficiency-review paragraphs contributed to the growing entry point too.
Move their detailed source-specific gate narratives to their existing evidence
homes/ledger and retain one short route to the latest status. Preserve original
failures, source IDs, outstanding gates and historical text. Label the R3
checkpoint as historical and point to K174; never rewrite old tests as current
qualification. Check other current entries against their owners individually.

Done: the original W171 landing-page bounds hold, current rows lead to one
verdict home with remaining gates, chronology stays discoverable, link and
documentation gates pass, and a task lookup can reach K174 without reconciling
contradictory current summaries. A small guard for the established landing-page
bounds may prevent recurrence; do not introduce another copied status register.

## Reproduction and graph scope

Reproducer:
[`scripts/evidence/efficiency/review4_cost_probe.py`](../../scripts/evidence/efficiency/review4_cost_probe.py)
(uses the existing review3 compiler runner). From the recorded source plus
this diagnostic, with Python 3 and a C11 compiler:

```sh
python3 scripts/evidence/efficiency/review4_cost_probe.py --output /tmp/efs-review4-new-output
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
python3 tests/test_graph_community_labels.py
python3 docs/gen-architecture-full.py
make docs-check
```

Use a new output directory per attempt. Each C fixture runs sequentially with
a 10-second deadline, compiled `-std=c11 -O0 -Wall -Wextra -Werror -pthread`.
Temporary binaries are removed automatically; generated fixture source,
compiler output and JSON remain in the requested directory. No network,
daemon, mount, cluster, real storage quota or buffered/direct-I/O workload is
involved. Environment: macOS 27.2.1 arm64, Python 3.15.2, Apple clang 21.0.0.
The result JSON records exact input hashes and compiler commands; no EFS
product binary is built.

Graphify 0.9.97 uses the canonical tracked-file builder, four local workers,
zero LLM/API calls. The initial refreshed graph has 27,433 nodes / 112,658
edges; 13 graph and four label tests PASS. Eight known-bug routes pass, but
only 4/26 paraphrased owner questions reach the expected owner within ten
nodes. `protocol.h` has a partial parse warning, 101 code files yield no
symbols, and 3,847 call targets remain unresolved. The HTML is a community
overview above 5,000 nodes, not a full layout. The final refresh includes this
new diagnostic: **27,441 nodes / 112,685 edges**, 3,853 unresolved calls;
manifest source `19b2e0be7a54085fe4f6360ddf907ead7f68e81c`. All 2,536 manifest
input hashes match the working source. Product, test and build files remain
byte-identical to reviewed devel. `make docs-check` passes with no dangling
links or orphan evidence scripts.
Final graph validation repeats successfully: 13 graph tests and four label
tests PASS; the paraphrase diagnostic remains 4/26.

Broad queries were truncated and used only for discovery. Component
explanations preceded source inspection. The status landing page is outside
the graph's explicit document scope; following the documentation navigation
links supplied that evidence. No exhaustive whole-codebase verdict is claimed.
Intentional generated architecture mirrors, bounded read-cache associativity,
and different KV/Raft worker lifecycles are not promoted as duplication fixes.

Raw logs, source hashes and graph explanations are retained outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-review4-20261129/`.
`probe-a1` is the original diagnostic compile failure; `probe-a2` is the
corrected PASS. Review changes and generated graph artifacts do not qualify
future fixes or change any Stage 3/alpha acceptance gate.
