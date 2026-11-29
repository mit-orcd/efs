# Second efficiency and duplication review

## Scope and source

Follow-up: implementation and current qualification status are recorded in
[the second fixes report](2026-11-29-efficiency-fixes2.md). The observations below
remain the original reviewed-source findings and diagnostic results.

Review source: `9879ca00abfae3aff77b7aa51c76eea9dcf82ddf`, the current `devel`
after wave 157 and the [completed first-pass cleanup](2026-11-28-efficiency-review.md).
The four first-pass fixes are already merged. This pass changes no product code
and does not mark any new optimization or broader Stage 3 gate complete.
It refreshes the navigation graph and records four source-confirmed follow-ups.
The diagnostic script added with this review is not a product regression gate.

The canonical graph was rebuilt with `sh scripts/rebuild-code-graph.sh` using
Graphify 0.9.97. The initial refreshed graph contained 27,339 nodes, 112,149
directed typed edges and 1,074 communities; the final snapshot also indexes the
new diagnostic script. Exact final inputs and counts are in
`graphify-out/source-manifest.json` and `graphify-out/GRAPH_REPORT.md`.
Extraction uses zero LLM input/output tokens. The HTML is a community overview,
not a full layout of all nodes.

Graph navigation was followed by source inspection. The broad query used actual
graph vocabulary: `scan sort copy alloc lookup cache find grow compare duplicate`.
It was truncated and used only to select components. Narrow `graphify explain`
calls covered `server/packer`, `server/append_queue`, `kv/kv_snap`,
`common/frag_record`, `common/packed_segment`, `common/pack_ledger` and
`meta/pack_mapping`. Missing calls, the partial parse of `include/efs/protocol.h`
and 101 files without extracted symbols remain coverage gaps. Catalogue test
edges are navigation, not measured coverage.

## Findings

### E3 — Packer selection repeatedly sorts and copies large rows

`src/server/packer.c:463` (`pk_attempt`) copies and sorts the candidate prefix
at every binary-search probe, then sorts the accepted prefix again at line 473.
The production caller at line 1854 allows up to `PK_SCAN_MAX == 4096` candidates.
This work precedes reading/packing and is repeated on subsequent passes.

A source-extracted fixture with 4,096 synthetic candidates, each using the permitted
maximum payload, and a one-segment pass cap selected seven entries. It made
**14 sort calls**, submitted **8,208 rows** to those calls in total, and copied
**12,990,384 bytes** through the probe-loop `memcpy` calls. The measured row
size was 1,584 bytes. These are deterministic call/byte counts for the fixture,
not live latency or throughput measurements; sort comparison counts are not
claimed. When the whole prefix fits, the existing code still sorts it twice.
The binary-search design is already documented in
[K151's cursor correction](../status/2026-11/k151-packer-lag-20261122.md): it
prevents starvation caused by choosing a different ordering's prefix. This
finding quantifies an optimization opportunity within that accepted behavior;
it does not propose undoing the cursor correction.

Suggested work: sort lightweight indices once, evaluate each permitted prefix
in that order, and gather the accepted rows once; alternatively first remove
the redundant final sort by retaining the accepted sorted prefix. Preserve
the original key-order prefix, segment byte/record bounds and exact `after`
cursor. Do not reorder which candidates are attempted or raise any pass limit.

Done means: identical selected identities, order and resume cursor across
empty, all-fit, capped, mixed-size and duplicate-inode fixtures; an operation
counter that rejects reintroduction of repeated full-row sorts/copies; existing
`test_pack_select.py`, `test_pack_budget.py`, `test_pack_dup_candidate.py` and
`test_pack_compact_schedule.py` pass, followed by the usual integration gates.
No such implementation or live benefit is claimed in this review.

### E4 — One queued inode makes unrelated append checks scan the table three times

`src/server/append_queue.c:35` (`efs_aq_state`) tests the global `q->n`, then
separately expires entries, finds the caller and finds the FIFO head. With one
live waiter for inode 7, checking inode 99 performs **768 slot visits** under
the same mutex: three complete scans of the fixed 256-entry table. With the
entire table empty, it performs zero slot visits. Both calls correctly return
`EFS_AQ_NONE`; the finding is unnecessary work, not incorrect queue ordering.

`host_append_gate` calls this before a reserve/probe at
`src/server/raft_host.c:21668`. Its comment describing the no-queue-on-this-inode
case as one counter check is only accurate when the global table is empty.
The table is bounded at 256 entries, so this is a bounded constant-factor cost,
not an unbounded complexity or demonstrated contention claim.

Suggested work: combine expiry, caller lookup and head selection in one pass;
consider indexing by inode only if measurements justify the additional state.
Preserve monotonic time sampled inside the mutex, strict lease-expiry comparison,
FIFO order, renewal behavior and the existing full-table unordered fallback.

Done means: the existing `tests/test_append_queue.c` semantics remain identical,
including expiry/head replacement and full-table behavior; an extracted counter
fixture checks the unrelated-inode case and kills a three-pass mutant. Then run
focused append/fairness and integration gates. Live contention remains NOTRUN.

### D3 — Four codecs retain the same integer encoder/decoder pair

The local `put`/`get` functions in `src/common/frag_record.c:7`,
`src/common/packed_segment.c:6`, `src/common/pack_ledger.c:6` and
`src/meta/pack_mapping.c:10` are token-identical after whitespace and parameter
name normalization. All four implement the same big-endian integer operation;
their surrounding record formats and validation are different and must stay so.
This is a maintenance duplication finding, with no measured runtime saving.

Suggested work: a small private shared helper for the used integer widths,
without changing any format, layout, checksum coverage or refusal behavior.
Do not combine the record validators or add compatibility machinery.

Done means: byte-exact fixtures for the used widths and unaligned buffers,
preserved malformed-input checks, and the existing fragment, packed-segment,
ledger/recovery and mapping/switch tests pass. The mapping functions must keep
their own row-kind and generation rules.

### H1 — The whole-image import helper can spin when capacity exceeds 2 GiB

`src/kv/kv_snap.c:238` (`col_grow_a`) doubles a `uint32_t cap` until it reaches
`need`. With `acap == alen == 0x80000000` and `add == 1`, `need` is representable,
so the overflow check in `col_cb` permits it. The next doubling sets `cap` to
zero; subsequent doublings keep zero, and the loop never reaches `realloc`.

The exact extracted function with a synthetic capacity state failed to return
within a 0.5-second subprocess timeout; the child was killed and waited for.
A small-capacity control reached the allocation stub with 8,192 bytes and
returned the expected out-of-memory error. This requires no large allocation
and proves the arithmetic defect, not a real large-image incident.

Scope matters: the graph and a direct source search found only test callers
of `efs_kv_group_import` in the current tree. Production snapshot preparation
uses the later streaming import path. Therefore this is a helper/API defect
with no demonstrated current production trigger, and is lower priority than
E3/E4. Decide whether this whole-image API is still needed; if retained, make
growth overflow-safe or refuse the request explicitly. Do not revive it as a
fallback to streaming import.

Done means: a no-large-allocation boundary regression returns an explicit
failure instead of looping, normal growth still succeeds, and the group-import
tests plus streaming import tests remain green. No timeout or memory bound is
raised. This review does not implement that correction.

## Candidates deliberately not promoted

- `parse_host_port`, the client geometry helpers, recorder shutdown and the
  already-fixed KV/Raft mkdir paths now delegate to shared implementations.
  Repeated wrapper names are not duplicate implementation findings.
- The RAM query-catalog fold has a linear parent search and a duplicate
  unreachable return, but its builder currently has only test callers. It is
  not presented as a production query bottleneck.
- `kv_l0_reserve` and `kv_l1_reserve` have similar allocation scaffolding but
  deliberately different ceilings. They are a possible small cleanup after
  the higher-value items; collapsing their limits would be a behavior change.
- Existing ledger uniqueness checks already sort references instead of doing
  pairwise comparisons. No old quadratic-ledger claim is repeated.

## Reproduction and validation

Run on this source with Python 3, a C11 compiler and pthread support:

```sh
python3 scripts/evidence/efficiency/review_cost_probe.py --output /tmp/efs-efficiency-review-observations
PYTHONHASHSEED=0 sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
python3 tests/test_graph_community_labels.py
make docs-check
```

The probe extracts the named C functions from the checkout, instruments only
loop/sort/copy counts, compiles at `-O0`, and uses temporary executables that are
removed automatically. It records the source commit and SHA-256 hashes of the
inspected product files. The growth boundary uses an allocation stub and a
synthetic capacity state; it does not allocate 2 GiB. Raw generated C fixtures,
compiler logs and JSON observations belong outside Git, as in the command above.
Retain those text records; remove only the temporary executables/run directory
when finished. Reproduction needs no private capture or running EFS cluster.

Initial probe preparation caught an incorrect expected loop count and a wrong
header include before the corrected diagnostic ran. Those were probe-authoring
errors, not EFS failures. The corrected committed script reproduced the counts
and helper timeout. Diagnostic success does not mean the reported helper bug
or inefficiencies are fixed.

| Check | Result |
| --- | --- |
| Append-queue extracted counter fixture | PASS: 0 visits empty, 768 visits for an unrelated inode with one live waiter |
| Packer extracted sort/copy fixture | PASS: counts above, seven selected rows and resume index seven |
| Growth allocation-failure control | PASS: allocator reached at 8,192 bytes, explicit error |
| Growth 2 GiB capacity boundary | Reproduced timeout; source arithmetic explains the zero-capacity loop |
| Four codec pairs | Confirmed identical normalized encoder and decoder token hashes |
| Initial canonical rebuild and graph tests | PASS: eight navigation checks, 13 graph tests, four label tests |
| Product build, full suite, sanitizers, live workload/performance | NOTRUN for this review; no product code changed |

Local observations used macOS 27.2.1 on arm64, Apple clang 21.0.0 and
Python 3.15.2, with no EFS daemons, mounts, transport or storage fixture. Their raw records are
under the parent workspace's `outputs/efficiency-review-20261129/`, including
`reproduced/probe-results.json` and `reproduced/duplicate-helpers.json`.
Final graph and documentation checks accompany the committed snapshot.

Final validation: the snapshot including the diagnostic script contains **27,344
nodes and 112,163 edges**, with 1,059 communities and 2,521 independently
verified input hashes. All 13 graph tests passed (107.295 seconds), all four
label tests passed, and the documentation gate passed. Product files are
byte-identical to the reviewed devel source; the new findings remain open.
