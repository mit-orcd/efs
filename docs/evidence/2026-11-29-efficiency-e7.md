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
Its final four explicit IO selectors are listed below. An unchanged regular-file
sentinel proves that `0 < refolded < inode count`: full fallback refolds every
inode, whereas incremental build must reuse the sentinel. The
[negative control](../../tests/test_query_dirty_fallback_negative.py) forces
the real builder call to FULL, runs only the descending fixture and requires rejection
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

## Native budget discovery and fixture correction history

The first integrated frozen candidate `fa8f5b7a277079f35f7ba52d19ca792c2c6a40a6`
on fstor007 completed the native recipe but reported original OVERBUDGET results:
`test_query_subtree_negative.py` 10.1/5 s,
`test_query_sort_peak_negative.py` 10.5/5 s, and
`test_query_disk_io` 6.4/5 s. These results remain OVERBUDGET; no budget,
selector or deadline is raised. The parent's prior same-host batch recorded
IO at 1.1–1.2 s and the two controls at 2.5/2.6 s. Independent investigation
identified repeated execution of the new real dirty fixture: both existing
negative controls ran the entire IO main, including all three new large stars.
The runtime difference is a fixture cost observation, not product speedup.

Provisional test-only change `88c3ffdfa480d0fe6c0a43a122c2c3d3fff2ed77` kept the
reverse-order star at 1,100 directories to cross inline capacity with real
incremental disk builds. Ascending and mixed stars use 32 directories each;
the 80-deep leaf-change case is unchanged. Every duplicate-invalidation,
retained-generation, fresh-fold comparison and real-incremental `refolded`
assertion remains. Mixed multiplication by 501 is still a permutation at 32.
The separate helper diagnostic still covers all four 4,096-entry orders,
duplicates, deep closure, allocator/error and exact admission boundaries.
That provisional size reduction was not qualified and was superseded before
integration by the full-size selector correction below. The parent separately
owns isolating the two negative controls to their relevant fixtures.

Local full-translation syntax and `git diff --check` PASS on this correction;
`syntax-a4.log` is retained under the raw E7 path above. Linux runtime/budget
qualification of the corrected combined candidate remains NOTRUN here and
must demonstrate the unchanged five-second budgets. Original fa8 runs are
not changed or silently retried. Its AMD full run also continues unchanged
under separate parent qualification orchestration; no concurrent diagnostic
or source mutation is introduced into that running tree.


## Final full-size selector correction

`3d656e68aa17c239c1d59f3a6fb94b1d561fd61e` restores all original fixture
sizes, and splits their execution into four independently registered commands:

| Command argument to `tests/test_query_disk_io` | Fixture |
| --- | --- |
| `dirty-ascending` | 1,100-directory ascending star; real heap growth |
| `dirty-descending` | 1,100-directory descending alias-parent star; real heap growth |
| `dirty-mixed` | 1,100-directory mixed alias-parent star; real heap growth |
| `dirty-deep` | 80-directory chain; leaf-only change and online ancestor closure |

Each retains duplicate invalidation, all-directory fresh-fold comparisons,
retained-old-generation totals and the real incremental refolded-count
assertions. Default execution runs the prior IO suite; each explicit argument
runs exactly one new dirty workload. Unknown or multiple arguments return 2.
The forced-FULL negative control runs the descending workload only and requires
failure of its refolded-count assertion. No product logic, fixture size,
assertion, existing budget or deadline changes. The parent registers all four
commands separately under the unchanged five-second ceiling and both default
sanitizer lists; the final integrated inventory must include those registrations.

The initial local syntax PASS claim for `syntax-a5.log` was incorrect: that
log contains two compiler errors, and later shell commands masked the compiler
exit status before the claim was made. Negative-control Python AST parse and
`git diff --check` passed; neither establishes C compilation. See the correction
and explicit checked compiler run below. Native default/selector execution,
strict-argument exit checks, per-selector budget qualification and forced-FULL
rejection remain Linux integration gates on the new combined source. The
original overbudget results above remain unchanged and discoverable.


## Selector compilation failure and checked correction

Final-source attempt `445786ddec59830f09b855f5984907706ed8e024` failed its
first IO preflight row on both fcstor003 and fcstor008. Each
`make -j16 tests/test_query_disk_io` returned 2, after 6.410/6.375 seconds.
The selector refactor removed the outer order loop but left two early-failure
`continue` statements at lines 817/820. GCC rejected both as outside a loop.
The driver correctly stopped: only build row 1/11 ran; old IO, four selected
fixtures, three negative controls and two strict-argument checks are NOTRUN
for this attempt. No remote source was changed or failed command retried.

The earlier local `syntax-a5.log` PASS report was wrong. Its captured compiler
errors were not inspected, and subsequent Git commands in the same shell
masked the failed exit status. The original failed log remains retained; it
is not a passing check or superseded by a later success.

`0c69eb277d51e88ab45edb08d47aefcc85a12968` changes only those two early
setup-failure `continue` statements to `return`. `CHECK` has already incremented
the failure count, so the selected main returns failure; failed allocation
still frees either allocated array and closes KV. Successful fixture paths,
sizes, duplicate/retained/fresh-fold/refolded oracles, selectors and budgets
are unchanged. Full selected-function inspection found no other residual
`continue` or `break` statements after the removed outer loop.

The corrected whole IO translation unit was compiled with the exact
`cc -fsyntax-only` command above through Python
`subprocess.run(..., check=True, capture_output=True, text=True)`: **PASS**, rc0,
empty stdout/stderr. `syntax-a7-check-true.json` records the exact commit,
command, check mode and result under the E7 raw evidence directory. This is
local syntax validation only; independent C review and renewed Linux runtime,
budget, negative and strict-argument qualification on the corrected combined
source remain owed.
