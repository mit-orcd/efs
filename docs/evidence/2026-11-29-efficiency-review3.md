# Third efficiency review — current devel

Review source: `587e15d2c0d55c4f1f5058209cb2f908eeaccfd5`.
Initial diagnostic source: `35329a2cefd6c6eee042a3cd16b90018de5258a5`.
All six source/fixture inputs to the diagnostic are byte-identical between
these commits; `rebase-identity.json` and the per-file SHA-256 values in
`reproduced-a2/results.json` record that comparison. The earlier E1–E4 and
D1–D3/H1 fixes are present. No product source, build rules, budgets or limits
change in this review.

Verdict: three actionable follow-ups remain **OPEN**. Source-extracted
operation-count and codec-equivalence probes **PASS** on macOS. These establish
bounded repeated work and duplication, not production latency or throughput.
Linux, sanitizers, full product qualification and live performance measurements
are **NOTRUN** for this review; earlier qualification does not qualify future fixes.

## Findings and proposed completion criteria

### E5 — ReadIndex inbox retirement searches the captured list repeatedly

Owner: `server/raft_host.read_index`; implementation
[`host_pending_reads`](../../src/server/raft_host.c) around lines 8869–8935.
This production pump helper already compacts the inbox once. Its retirement
loop instead spends repeated work matching each inbox item against every
captured control until it finds the exact consumed frame. This occurs while
`inbox_mu` is held, with `HOST_INBOX_MAX=256`.

| Fixture | Candidate-frame tests | Consumed / retained |
| --- | ---: | ---: |
| 16 accepted canonical controls | 136 | 16 / 0 |
| 64 accepted canonical controls | 2,080 | 64 / 0 |
| 256 accepted canonical controls | 32,896 | 256 / 0 |
| 128 controls followed by 128 ordinary messages | 24,640 | 128 / 128 |
| 256 partially handled controls | 0 | 0 / 256 |

These count evaluations of the matching candidate, not 32,896 full-header
comparisons: pointer checks short-circuit most candidates. The loop is
quadratic in the bounded inbox/captured-list sizes. No contention or live
latency has been measured.

Proposed change: use the captured slot information for bounded direct matching
and retain one stable compaction. Establish the slot-stability invariant under
the sole-consumer lock before relying on it. Preserve pointer identity, length
and byte checks; partial/refused/decode-failed controls; retained FIFO order;
raced arrivals; `read_noted`; byte accounting and metrics. Avoid additional
heap allocation or higher limits.

Done means linear candidate checks at maximum occupancy, unchanged ownership
and accounting under the existing race/refusal fixtures, and successful
affected ReadIndex/host gates followed by ordinary Linux and sanitizer
qualification. Start with `tests/test_raft_pending_reads.py`,
`tests/test_queued_read_control.py` and `tests/test_read_control_host.py`.
The diagnostic reuses the first fixture's source extraction/stubs with the
actual inbox bound; it does not run that fixture's complete regression suite.

### E6 — disk-query path construction shifts an accumulated path per ancestor

Owner: `meta/query_disk`; implementation
[`efs_query_disk_path`](../../src/meta/query_disk.c), line 1412.
Each ancestor prepends its name by moving the entire path accumulated so far.
The subtree and global page paths call it per emitted entry, at lines 1625
and 1670. The server's retained-page call at `src/server/raft_host.c:14069`
reaches it through `efs_query_catalog_page`'s disk dispatch at
`src/meta/query_catalog.c:739`.

| One-character ancestor depth | Output bytes including NUL | Bytes moved by `memmove` |
| ---: | ---: | ---: |
| 1 | 2 | 1 |
| 16 | 32 | 241 |
| 64 | 128 | 4,033 |
| 1,024 | 2,048 | 1,047,553 |
| 2,048 | 4,096 | 4,192,257 |

The last row is a synthetic near-capacity path, not a representative workload.
For depth `d`, this fixture moves `1 + d*(d-1)` bytes in addition to `d` name
bytes. It stubs ancestor lookup, so it makes no claim about disk I/O costs.
The complete output, NUL, surrounding canaries and too-small-capacity result
are checked.

Proposed change: construct backwards within the caller's buffer, then move
the completed path once, or use another bounded approach without new heap
allocation. Preserve path bytes, no leading slash, root handling, error
codes, exact capacity checks and the malformed-parent/cycle bound. Done means
linear copied bytes on the same depth fixtures, short-path behavior retained,
and query/path/capacity/cycle regressions plus ordinary Linux and sanitizer
qualification. Include `tests/test_query_disk_io.c`,
`tests/test_query_subtree_negative.py`, `tests/test_query_retained_orphan.py`
and `tests/test_query_sort_peak_negative.py`; add focused boundary cases only
where existing gates do not exercise the changed helper.

### D4 — two simulator files retain duplicate BE64 codecs

[`src/sim/sim_dir.c`](../../src/sim/sim_dir.c), lines 12/22, and
[`src/sim/sim_raft.c`](../../src/sim/sim_raft.c), lines 29/39, each define
`wr64`/`rd64`. The reader bodies are identical after removing comments; the
writers also implement the same eight-byte loop. Existing
[`efs_store_be64` / `efs_load_be64`](../../include/efs/byteorder.h) already
provide these alignment-safe operations.

The probe passes 40 value/offset combinations (five boundary/distinct-byte
values at offsets 0–7) through both local codec pairs and the shared helpers,
checking decoded values and all 24 buffer bytes, including canaries.
This is a maintenance improvement in simulator code, not a daemon throughput
claim. Reuse the existing helpers; do not introduce another abstraction.
Done means equivalent bytes and simulator directory/Raft/transaction/recovery
gates passing, with no wire-format or validation change.

## Method, reproducibility and limits

The canonical rebuild uses `sh scripts/rebuild-code-graph.sh`, with Graphify
0.9.97 and its own Python environment. Vocabulary expansion covered scan,
sort, copy, alloc, lookup, cache, find, grow, compare, duplicate, hash and
resize. Broad traversal was truncated and used for discovery only; narrow
component explanations preceded source confirmation. Graph relationships and
catalogued test routes are navigation, not runtime coverage.

A tree-sitter scan parsed 5,380 C/header function definitions in tracked
`src`/`include`, excluding parse-error functions. It grouped comment-free
identical bodies of at least 60 tokens; a second pass also normalized local
and parameter identifiers. Both found two groups: the simulator readers and
`host_checkpoint_stop` / `host_kv_stop`. The latter use different worker types
and independent lifecycles, so shared text alone does not justify merging
them. Small helpers, excluded parse-error functions and semantic near-matches
are outside this scan; it is not an exhaustive duplication verdict.

Committed reproducer:
[`scripts/evidence/efficiency/review3_cost_probe.py`](../../scripts/evidence/efficiency/review3_cost_probe.py).
From this repository, with Python 3 and a C11 compiler:

```sh
python3 scripts/evidence/efficiency/review3_cost_probe.py --output /tmp/efs-review3-new-output
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
python3 tests/test_graph_community_labels.py
make docs-check
```

Choose a new output directory for each attempt. The probe extracts the actual
helpers, adds operation counters and compiles three temporary C fixtures with
`-std=c11 -O0 -Wall -Wextra -Werror -pthread`, using repository headers.
Each fixture has a 10-second execution deadline. Runs are sequential and
local, with synthetic lookup/core/decoder state; no daemon, transport, cluster,
mounted filesystem, buffered/direct workload or storage quota is involved.
Temporary compiled binaries are automatically removed; source, compile logs,
stdout/stderr and results remain in the explicitly chosen output directory.
Retain those text results when citing a run.

Environment: macOS 27.2.1 arm64, Python 3.15.2, Apple clang 21.0.0
(`clang-2100.4.1.1`). No EFS product binary is built. Input SHA-256 values
and exact compiler commands are recorded with the results.

Raw evidence is outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-review3-20261129/`.
`reproduced/` and `probe.log` retain the original diagnostic compile failure:
macOS fortification already defined `memmove` / `memcpy`, so redefining them
failed `-Werror`. The corrected diagnostic undefines those macros before its
counter wrappers. `reproduced-a2/` and `probe-a2.log` retain the successful
three-probe rerun. This was a diagnostic portability failure, not a product
failure; no failed gate is reclassified as passing.

## Refresh validation

The final graph indexes 2,527 inputs and contains 27,378 nodes, 112,475
edges and 1,136 communities. All input hashes match the reviewed tree.
Extraction used zero LLM/API input/output tokens; the HTML is a community
overview because the graph exceeds 5,000 nodes.

Known gaps remain explicit: a partial parse of `include/efs/protocol.h`,
101 code files yielding no symbols, and 3,840 unresolved calls omitted.
No absent dependency or complete coverage is inferred from those gaps.
The informational wording probe reaches the intended owner within ten nodes
for only 4 of 26 paraphrases. This is reported, not asserted by the suite;
passing graph checks do not establish robust natural-language lookup. Exact
recorded question routes are checked separately. No improvement over the
older 5-of-13 sample is claimed: the sample and graph differ.

| Check | Result | Retained log |
| --- | --- | --- |
| Final canonical rebuild and eight known-bug navigation checks | PASS | `graph-build-final.log` |
| Thirteen graph regression tests | PASS (109.459 s) | `code-graph-test.log` |
| Four community-label tests | PASS | `graph-labels.log` |
| Architecture, links, candidate plan and other documentation checks | PASS on corrected staging | `docs-check-a2.log` |
| Production source/build/budget diff against review source | Empty | no runtime change |

The original documentation check failed because the new report was not yet
staged, so the tracked-file link checker classified the new script as orphaned.
`docs-check.log` retains that failure. Staging the report corrected the
input set; the unchanged check then passed. No gate was weakened.
