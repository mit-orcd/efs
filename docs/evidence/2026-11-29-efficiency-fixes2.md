# Second efficiency fixes: integration qualification

Purpose: qualify the E3, E4, D3 and H1 fixes from the
[second efficiency review](2026-11-29-efficiency-followup.md).
Current verdict: focused local tests PASS; combined Linux qualification PENDING.
No live performance, hardware-RDMA, soak or broader Stage 3 acceptance is claimed.

The four Sol light agents worked in isolated branches from
`08e7fd97ef0e098b537223c1547d1f96cd27dc26` (wave 158). Parent integration
preserves each handback and incorporates the reviewed corrections. Gate source
and final receipts will be recorded here when qualification completes.

| Item | Change | Focused evidence |
| --- | --- | --- |
| E3 | Sort bounded candidate pointers once, select the original cursor prefix, gather accepted rows once | [Packer](2026-11-29-efficiency-e3.md) |
| E4 | Combine append state expiry, caller and FIFO head selection in one scan | [Append queue](2026-11-29-efficiency-e4.md) |
| D3 | Share byte-wise integer primitives while preserving record layouts, validators and wide sum arithmetic | [Codecs](2026-11-29-efficiency-d3.md) |
| H1 | Refuse whole-image collector capacity doubling before uint32 overflow | [Snapshot growth](2026-11-29-efficiency-h1.md) |

The parent registers all four regression commands in `make test` with new budget
rows and builds the canonical navigation graph. Existing budgets, pass limits,
timeouts and attempt counts are unchanged. Baseline failures and killed mutants
remain in the individual reports. Full integration gates use the unchanged
default sanitizer selectors plus these four instrumented focused fixtures.

Parent review caught a narrowed codec return type changing addition promotion;
the corrected implementation and regression preserve the previous 64-bit sum.
An initial local documentation run rejected a newly introduced cross-directory
private include. The correction reuses the established byte-order interface;
the include allowance is unchanged. These were review/integration corrections,
not hidden passing gates.

Local combined native checks passed the four new regressions, existing packer
selection (21 mutants), budget and scheduling tests, recipe validation and
settings generation. The updated read-only diagnostic reports one pointer sort,
4,096 sorted references, seven accepted rows, 22,176 gather/copy bytes and exact
resume cursor seven; queue visits are 256 for an unrelated inode and zero when
globally empty; the synthetic 2 GiB growth boundary returns an explicit error
without reaching the allocator. Counts do not establish live latency or throughput.
Whole-image import currently has only test callers; production streaming import
is unchanged and still requires its Linux regression gates.

Raw parent evidence is outside Git under the coordinator workspace's
`outputs/efficiency-fixes2-20261129/`. Reproduction needs no private captures:
use the committed individual regressions and `scripts/evidence/efficiency/review_cost_probe.py`.
Temporary compiler outputs are removed by the fixtures. Linux gate scripts,
commands, exact build identities, original failures and cleanup receipts are
retained externally with the final qualification summary.

## First Linux attempt and harness correction

The first full run on `6b286c46752893f45366a38ea73a811607ad87a9`
failed command 443, `python3 tests/test_pack_compact_progress.py`: its extractor
looked for the deleted local `put` helper and raised `ValueError` before C
compilation. This original run remains FAIL in its own sealed record. The test
now includes the shared byte-order header and uses it when constructing model
keys. All 14 existing mutations and controls remain, and the corrected local
command passes. The harness does not honor sanitizer environment flags, so no
instrumented run is inferred from those flags. A complete corrected native run
is required before merge. No product source, pass bound, budget or timeout
changed for this correction. Original-source sanitizer results will be recorded
with their own exact source and an explicit product-input comparison.
