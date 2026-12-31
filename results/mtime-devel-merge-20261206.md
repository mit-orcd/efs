# POSIX/client integration and parked mtime investigation

The user authorized merging the reviewed private work into `devel` and deleting
temporary data on 2026-12-06. Merge `c788b978057efb7d016b896a0dbe7e092b0fa6a7`
joins canonical `113742933dc5d968f9bc128c7a9303c9a35be788` with Sol's
`fd6ed4e3ccae46206ab93c505c9b9690edb7323a`.

## Scope and verdict

Product C and header bytes are identical to the integrated
`687c6f9cc66a11311ad6650f1cb2ff0c2f1acb1d` cohort used by the retained WSL2
comparisons. This lands the integrated K236 client, held-descriptor freshness,
timestamp/export-root authorization and sparse-seek fixes, regression coverage,
and evidence history. The merge retains canonical D84 private libfuse 3.18.x
build defaults. The observed runtime comparisons used libfuse **3.18.3**.

**Merge validation: PASS within the checks below. Alpha C7: FAIL/open.** This is
not a new full-suite qualification or a claim that all POSIX cases pass. Strict
`pwrite(O_APPEND)` failures remain recorded. The mtime investigation is **not
currently reproducible; parked**, reopening on recurrence at the original
80-write/15-second bound. A specific fixing commit is not established. See the
[latest full-context comparison](../docs/status/archive/mtime-raft-durability-wsl2-20261206.md)
for topology, workload, binary identities, timing, earlier failures and limits.

No product conflict required resolution. Build/documentation conflicts retained
the newer D84 default. Three existing regression scripts were missing from the
fast test recipe and catalogue; the merge wires them without changing their
bodies or limits. WSL2 validation found that the imported
`tests/faults/fullwait_delegation.o` also needed the existing private-libfuse
order-only prerequisite. The merge adds it to `FUSE_TARGETS` and `make clean`.

## Merge checks

Run from the merged source checkout:

```sh
python3 tests/test_posix_export_root_access.py
python3 tests/test_posix_sparse_seek_boundary.py
python3 tests/test_posix_low_cache_driver.py
python3 tests/test_k236_shared_call_table.py
python3 tests/test_write_budget.py
python3 tests/test_make_test_recipe.py
make docs-check
sh scripts/rebuild-code-graph.sh
python3 tests/test_code_graph.py
```

These passed on the Mac integration checkout; the graph tests ran 15 cases.
Graph extraction retains partial-parser and unresolved-call limitations and is
not runtime coverage. The gate model remains 1707 seconds within the unchanged
1750-second bound. Intentional whitespace in the retained trial patch is not a
new code-formatting change.

On Windows WSL2 kernel 6.18.58.1 with Python 3.12.16, in an isolated source-only
directory, run:

```sh
python3 tests/test_make_test_recipe.py
python3 tests/test_build_libfuse.py
python3 tests/test_qualify_driver.py
```

The recipe and qualification driver passed on the initial merge archive
(`c55889587f1ce65d4caef0a784b54bf845e98990f0703d79858320ee476e1d22`).
The libfuse check failed on the missing prerequisite described above. After the
Makefile-only correction, both affected checks passed on corrected archive
`d5c4023162b5d9ec87b317f5c2f1484a8cb83509527c003e67062e93eef17a32`.
The unchanged qualification driver was not rerun. These checks use stub/local
fixtures; no new EFS product build, cluster workload or profiling cycle was run.

The initial failure and passing logs are retained together in
`/Users/mike/Documents/Codex/2026-12-04/amd-posix-slowdown-20261204/outputs/mtime-wsl2-merge-validation-logs.tar.gz`,
SHA-256 `53e42cd4657b7e794d35dd5f91b477c969b73ac59b8d8f82e37dbc1072553c8c`.
Mac-only preliminary refusals (restricted loopback, Linux `/proc` unavailable,
and the libfuse temporary-directory assertion) are recorded in
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/mtime-merge-20261206/local-validation.json`;
they were not relabeled as passing Linux checks.

## Cleanup and retained evidence

The user-authorized cleanup removes task-owned disposable staging copies,
reproducible build objects, passing-run generated storage and inactive merge
validation directories. It preserves failed-run stores, all original failure
records, traces, logs, reports, manifests, reproduction helpers, verified
evidence archives and shared installed libraries. No other chat's work or
active MySQL data is included.

The exact child cleanup inventory is
`/Users/mike/Documents/Codex/2026-12-04/amd-posix-slowdown-20261204/outputs/mtime-temp-cleanup-PRUNED.txt`.
WSL2 per-path inventories are retained beside the raw v3 evidence under
`/home/mike/efs-artifacts/efs-687c6f9-write-trace-v3-20261206/PRUNED.txt`
and `PRUNED-build.txt`. Parent temporary checkout cleanup is recorded separately
under `outputs/mtime-merge-20261206` in the review workspace after confirming
all checkout branch tips are ancestors of canonical `devel`.

The latest trace archive remains unchanged, SHA-256
`982c45ef7a65867a2beec07567ac228c67b386b441b71737fda3c72b1ea91ac5`;
the preceding v2 archive remains unchanged, SHA-256
`92191fc8b1603e4249cf073cfcdba237a6998aaf9b827ec26cf64c16199286c2`.
Cleanup does not turn any retained failure into a pass.
