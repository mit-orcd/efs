# E7 / W173 — bounded dirty-directory collection

Purpose: resolve the dirty insertion/ancestor bookkeeping finding in
[review 4](2026-11-29-efficiency-review4.md). Local source diagnostics and
syntax checks **PASS**. Real incremental fixture execution, ordinary full
Linux, full sanitizer and independent integration review are **NOTRUN here**;
these remain parent integration gates. No live latency improvement is claimed.

Tested product/probe source: `62ce7b3afc4ba3d6b0ab2f45ff60b91f8c997f94`,
based on `d7529ac5aac908da18fec46b11508f4c4463978d`. Real-path assertion and
forced-fallback negative control are at `ac063c7b5` (syntax PASS, execution
NOTRUN locally); this follow-up changes tests only. The evidence-only
commit does not change that source. No product binary was linked locally.

## Change and admission

`src/meta/query_disk_incremental.h` now appends entries and uses intrusive,
one-based AVL links for online duplicate lookup and ancestor insertion.
Lookup/insertion is bounded `O(log n)`; growth preserves indices. No retained
entry pointer crosses `dirty_add`. The append cursor visits each ancestor
entry once, including entries appended during closure. After closure, an
in-place heapsort restores the original ascending inode order, and lookups
switch to binary search. There are no subsequent additions. Heapsort avoids
libc `qsort`'s implementation-dependent allocation. Later parent-rollup
scheduling, cycle/protocol checks and publication logic are unchanged.

On this arm64 host, entry size rises from 328 to 344 bytes; inline entry
scratch rises from 335,872 to 352,256 bytes. The existing
`sizeof(struct incremental)` working admission includes the added metadata.
The unchanged 16 MiB dirty heap cap still admits at most 32,768 entries:
11,272,192 live heap bytes, and 16,908,288 simultaneous old/new heap bytes
at the last growth (the 16 MiB cap bounds the new allocation; caller admission
bounds the simultaneous peak). Caller memory caps may therefore admit fewer
entries than before; no limit or fallback policy is widened. The first heap
allocation is 704,512 bytes; the next is 1,409,024 bytes. Tests check exact
remaining caller allowance and one byte short at both transitions.

Missing-directory and resource coverage remain positive FULL fallbacks;
IO, allocator NOMEM and protocol errors remain fatal. Failed lookups do not
insert an index entry; failed allocation leaves collection/accounting intact.
Cancellation and candidate cleanup remain in their existing surrounding paths.

## Reproduction and results

Environment: local Darwin 27.2.0 arm64; Python 3.15.2; Apple clang 21.0.0.
No cluster, network, mounts, direct IO, product storage quota or daemon is used
by the diagnostic. It compiles extracted production helpers and the exact
closure block, with real entry layout and a synthetic inode lookup. Its
64 MiB allowance is diagnostic configuration, not a new product limit.

From the tested commit, use a fresh output directory for each command:

```sh
python3 scripts/evidence/efficiency/e7_dirty_probe.py --output /tmp/e7-probe
CC='clang -fsanitize=address,undefined -fno-omit-frame-pointer' python3 scripts/evidence/efficiency/e7_dirty_probe.py --output /tmp/e7-probe-sanitized
cc -fsyntax-only -std=gnu11 -D_GNU_SOURCE -Iinclude -Isrc/meta -Isrc/common -Ideps/blake3 -I. -Itests tests/test_query_disk_io.c
make tests/test_query_disk_io
./tests/test_query_disk_io
python3 tests/test_query_dirty_fallback_negative.py
```

The [probe](../../scripts/evidence/efficiency/e7_dirty_probe.py) uses the
existing review3 compiler runner: C11, O0, Wall/Wextra/Werror, sequential
execution, ten-second executable deadline; temporary binaries self-clean.
Remove the selected output directories after inspection if no longer needed.

| Check | Local result |
| --- | --- |
| 4,096 ascending / descending / mixed / deep entries, duplicate-heavy insertion, AVL invariants and post-sort lookup | PASS |
| Ancestor cursor visits / synthetic locate calls | 4,096 each per fixture; final mixed AVL height 13 |
| First and later growth exact caller-cap boundaries, allocator failure, IO/NOMEM/NOT_FOUND/type errors, 16 MiB fallback | PASS |
| Same source diagnostic with ASan + UBSan | PASS |
| Ancestor omission mutant; omitted simultaneous-old-allocation-charge mutant | Both rejected by assertion (expected failure) |
| Full IO test translation unit syntax | PASS |
| Native make / real IO test execution | Build blocked / NOTRUN: unrelated `log_ts.c` requires Linux `cookie_io_functions_t` and `fopencookie` |

The real `dirty_incremental_test` in `tests/test_query_disk_io.c` adds three
1,100-directory star snapshots with ascending, descending and mixed alias
parent order, duplicated directory/file invalidation and heap growth; a fourth
80-deep snapshot changes only the leaf file to require online ancestor closure.
It compares every resulting directory rollup to an independent fresh full disk
fold and checks that the retained old generation keeps its previous totals.
It is registered by the existing IO test main. An unchanged regular-file
sentinel proves that `0 < refolded < inode count`: full fallback refolds every
inode, whereas incremental build must reuse the sentinel. The
[negative control](../../tests/test_query_dirty_fallback_negative.py) forces
the real builder call to FULL, runs only this fixture and requires rejection
by that assertion. Its Linux-only execution is NOTRUN locally. Parent owns
registration of the new negative-control script. Fixture execution and the existing subtree/sort-peak/retained-orphan
negative controls remain Linux integration work.

Raw logs and extracted sources live outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes4-20261129/e7/`.
`probe-a1` passed the initial AVL diagnostic; `probe-a2` added allocator/type
controls; `probe-a3` and `probe-sanitized` passed the final heapsort source.
`native-build.log` preserves the original native build failure; no corrected
native run is claimed. `syntax-a2.log` is empty successful compiler output.
Mutants in `mutant-closure-final` and `mutant-peak` replace respectively
`rc=dirty_add(d,s,parent);` with `rc=EFS_OK;`, and
`bytes>d->limit-d->bytes` with `bytes-s->heap_bytes>d->limit-d->bytes`
in the source returned by `fixture()`, then invoke review3 `run()` and require
`CalledProcessError`. Their assertion stderr is preserved. These are controls
on the source-extracted diagnostic, not product qualification.
