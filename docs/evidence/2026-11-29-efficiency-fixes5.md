# Fifth efficiency follow-up — local tooling and checklist history

Purpose: close the fifth audit's repeated document splitting and AY–BB/AX
attribution findings; the checklist clarification is a bounded W171 follow-up
([structure plan](../status/2026-11/structure-plan-20261102.md)). Verdict: **PASS
for the local tooling/documentation scope**. No runtime performance result or
broader release qualification is inferred.

Tested source is `6c60d83b9ccd2e9b8bcc879fe1597057333c8082`, based on canonical
`72f5ef6cdc1863e54f1664d877b020b3afcc40c9`. The graph builder splits each selected
document once and shares that line list with heading parsing and section traversal.
The checklist places AX's unchanged dated result beside AX and labels AY–BB's
October 28 commissioning state historical. Checked rows do not imply full audit
qualification: AY's generic Done criteria are not a new result; BA's three-member
crash matrix and BB's external cluster-script gate remain NOTRUN. Current defect
owners remain in the K register. The status index link and architecture mirrors
follow the clarification. The final evidence/generated-output commit changes no
tested source, tests, selected documentation or graph configuration.

Environment: local macOS 27.2.1 arm64, Python 3.15.2 for repository checks;
Graphify 0.9.97 in its dedicated Python 3.12 environment, four extraction workers,
zero LLM input/output tokens. No daemon/runtime binary, cluster, transport,
buffered/direct I/O workload, quota or remote host is involved. Prerequisites are
Python 3, make and the pinned Graphify installation described in
[graph tooling](../../tools/graphify/README.md).

Reproduce from a clean checkout of the final commit (no daemon build required):

```sh
sh scripts/rebuild-code-graph.sh
sh scripts/rebuild-code-graph.sh --validate-only
PYTHONDONTWRITEBYTECODE=1 python3 tests/test_code_graph.py
PYTHONDONTWRITEBYTECODE=1 python3 tests/test_graph_community_labels.py
make docs-check
git diff --check
```

Run gates once on the combined source; no workload concurrency or duration/deadline
qualification is claimed. The graph build itself refuses changing inputs. If
editing the status index, regenerate mirrors with
`python3 docs/gen-architecture-full.py` before `make docs-check`. Keep raw gate
logs outside Git. Reproduction needs no private capture. A disposable checkout
may be removed after verifying its changes are retained; preserve unknown work.

The actual baseline/candidate document loops were compared on all 61 selected
documents: 705 section tuples and 6,973 literal mention-edge tuples were identical
for each document input. Five additional inputs cover empty/unheaded text,
CRLF, fences and EOF, with implementation preference and ambiguity suppression
checked. These are semantic comparisons, not measured speedups, RSS or timing.
The added focused tests cover heading/fence/line-number behavior.

Combined refresh PASS: **27,981 nodes / 114,554 directed typed edges**, eight
known-bug navigation checks PASS, validate-only PASS. All 2,630 manifest input
hashes match. Relative to the retained base graph (27,978 / 114,548), exactly the
builder, graph test and edited checklist inputs changed. After excluding community
layout metadata and equating two unresolved Python-import boundary IDs by their
identical inbound source/relation/file/line signatures, all node and edge changes
are confined to the edited checklist and test file. The extractor hashes raw
clone-local source paths into those unresolved IDs; this comparison does not
promote them to resolved imports. Checklist changes relocate 14 section identities
and 212 mention locations; an exact unchanged-source-line mapping preserves all
490 checklist mention tuples and 32 heading labels, including their endpoints,
relationship, confidence, evidence method and mapped locations. The new test
class/methods account for the net three
nodes and six edges. The production call graph and other document locations are
unchanged under that comparison.

Full graph suite: **15 tests PASS**; community-label suite: **4 tests PASS**;
`make docs-check` and `git diff --check` PASS. The documentation worker's first
`make docs-check` failed only because generated architecture mirrors were stale
after its required index link change; regeneration corrected that failure, and
both its repeat and the combined gate passed. No product gate failure was
suppressed. Native/TCP/RDMA/sanitizer and release acceptance gates are **NOTRUN**
for this tooling/documentation-only scope.

Graph limitations remain: partial parse warning in `include/efs/protocol.h` at
line 396, 101 code files without extracted symbols, 3,975 omitted unresolved call
edges and zero recorded self-call edges. The HTML is a community overview above
5,000 nodes. Only 4/26 paraphrase routes reached their owner within ten nodes;
this is reported, not a passing assertion. Graph navigation is not runtime proof.

Raw text receipts and comparison scripts are retained outside Git under
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes5-20261129/`;
`graph-semantics.json`, `independent-document-parity.json`, gate logs and the
canonical preservation receipt bind these claims. The worker accidentally ran
`graphify explain graph` (ambiguous, exit 3) and then
`graphify explain scripts/build-code-graph.py` in the canonical checkout before
using its isolated clone. The subsequent full dirty-path/status/hash comparison
matched the retained prior cleanup snapshot exactly, including the already-dirty
query stamp. No canonical restoration was needed or performed. Unknown/user dirt
was preserved. All generation and qualification ran in the isolated integration
clone; old fifth-review outputs remain preserved.
