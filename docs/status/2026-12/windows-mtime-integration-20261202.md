# Append fixes merged; fresh 24-hour issue collection

The user explicitly requested merging the accumulated candidate and moving to
Windows plus Mac VM 24-hour issue collection on 2026-12-02. This integration
combines current devel `47e10a164430a0cd431005d34ddb22e8c8c57e11` with candidate
`d540981d17bdf256e251f69967a4c68762e144b2`. It is not a timeout-repair or
release-qualification PASS. Preserve the original failures; collect new issues
without fixing product code during either run.

## Integrated changes

The candidate includes bounded allocated-store accounting, nonblocking stop
admission, fresh-generation reuse for write-only append opens, a protected
chunk lookup/growth check, overlapping existing read proofs, and guarded
single-shard append completion. Associated regression fixtures are included.
The optional `EFS_RESOLVE_DIAG` diagnostic is compiled out of default builds;
its bounded REPORT/resolver timing does not establish caller or RPC identity.
Newer devel changes are retained. The only textual merge conflicts were the
function catalog and generated architecture HTML; the catalog retains both
sets of functions and generated documents are rebuilt from their sources.

## Source-bound evidence and unresolved issues

On Windows/WSL host `DESKTOP-JCOFGQ9`, source d540 was built with GCC 14.4.1,
stock O3, `make -j2`, both macro-off and diagnostic
`EXTRA_DEFS=-DEFS_RESOLVE_DIAG`. Both builds completed, 139 compile commands
and 142 total commands each, all 5,388 source byte/mode checks exact.
Default result SHA256: `0c1751a6c68dd4bb5b7b7dcb06cb13d44201354459239b907e6f48d2b5306df6`.
Diagnostic result: `b2b6eb99b84fa48a7be1f49507ebfeaa6771dc17614d5b9e2814b3becbe23b7d`.
Binary hashes in those receipts are remote producer/readback metadata.

The once-only diagnostic used three TCP members, four main FUSE mounts, two
four-worker backgrounds and the full 601-case basic/identity/peer/persistence
selection. Original mtime 80-write/15-second and persistence 500-file/60-second
bounds remained unchanged. Main clients and helpers ran as UID1000 with
buffered Python I/O. Only selected clients enabled RPC profiling; the three
servers enabled the compiled RESOLVE diagnostic. Original memory, store and
free-space guards remained in force. This was a finite 504.81519055366516-second
cycle, not a 24-hour run.

Original result **FAIL**: 589 PASS, four FAIL, six SKIP, two ACL NOTRUN.
Both mtime cases passed in this particular cycle; both deep-directory cases
timed out at 15 seconds. Persistence prepare timed out at 60 seconds; dependent
verify listed 424/500 files, which does not establish loss of acknowledged
writes. Final backgrounds completed 478+478 successful transactions. All
original stops completed and the independent union of 503 units in both
scopes and 177 mount paths had no remaining owned process, mount or cgroup.
Earlier normal and diagnostic mtime failures remain unresolved.

Result SHA256: `b38e2fab0bb62dabf759e1df28892ee8f5fb649e176e6f4b360b1637291a8521`.
Closure: `e7b7bac1d497ecaf2da5bc5c785b7ca6149c4e8cf984bad521fc45ea9f642ee4`.
Evidence manifest: `12449b6c3f0a331b9f5436bf73c87e907acd3ea1e39e3edcbdd6a859537ac9a9`.
External raw evidence is retained at
`/Users/mike/Documents/Codex/2026-11-29/efs-windows-24h-20261129/outputs/resolve-d540-full-stat/cycle-01/runtime`;
remote fixtures remain under
`/home/mike/efs-artifacts/windows-resolve-d540-full-stat-01` for this open investigation.
No raw captures or stores are committed. Independent integrity and conditional
analysis receipts are under the parent task's
`outputs/windows-mtime-fix-20261130/review`.

On the merged tree, local resolver diagnostic, single-append, store-accounting
and chunk-table regression commands passed. The ReadIndex pair command printed
its functional PASS, then exited nonzero in the AddressSanitizer availability
probe because leak detection is unsupported on this Darwin platform. Its
original stdout/stderr are retained under the parent task's
`outputs/merge-and-soak-20261202`; this is not a sanitizer PASS and was not
retried or hidden.

The local source-only diagnostics and earlier source-specific Linux gates
remain recorded separately. The d540 Linux native gate on fcstor003 was
**NOTRUN**, rejected before execution by automatic transfer approval review.
It is not silently credited to the merged source. Full merged-source native,
sanitizer, hardware and release gates are not newly qualified by this merge.

## Reproduction and new run policy

For source-level checks, use the committed regression sources, for example:

```sh
python3 tests/test_resolve_diag.py
python3 tests/test_append_single_host.py
python3 tests/test_readindex_pair.py
python3 tests/test_soak_store_usage.py
```

A normal Linux build requires the repository's documented compiler/FUSE
prerequisites and `make -j2 all`; diagnostic reproduction additionally uses
`EXTRA_DEFS=-DEFS_RESOLVE_DIAG`. The mounted tests are the committed
`tests/posix/posix_suite.py`, `posix_2client.py`, `posix_persist.py`, and
`scripts/soak/continuous.py` with the established cluster setup. Source tests
and ordinary runs do not require the private diagnostic captures.

The new Windows and Mac runs must pin the actual merged devel commit and
fresh normal binaries, unset all five profiling flags, use fresh identities
and original topology, quotas, case deadlines, workload concurrency and clean
stop policy. Mac VM reproduction uses the established
`python3 scripts/soak/prepare_continuous.py LOCAL IDENTITY BUILD_ROOT` and
`python3 scripts/soak/start_continuous.py LOCAL` entry points; the source-bound
preparation and startup receipts carry the exact selected configuration.
Windows uses its existing 86,400-second controller, not the finite diagnostic
entry point. Record actual starts and expected ends in the run receipts.
Ordinary case failures are latched and collected; safety/resource failures
retain their original stop behavior. No retries to erase failures, product
patches, widened case budgets or mid-run source redeployment. Keep bounded
logs and issue ledgers, then close only owned resources and retain failures.

At integration time both fresh 24-hour runs are **PREPARING**, not PASS or
completed. Their eventual receipts, not this merge, determine their outcomes.
