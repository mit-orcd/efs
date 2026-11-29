# E4 append queue scan consolidation

Purpose: close the source-confirmed E4 repeated state scans in
[the second efficiency review](2026-11-29-efficiency-followup.md).
Focused verdict: PASS. Integration, Linux sanitizer gates and live contention:
NOTRUN here; coordinator owns those gates. Slot visits do not measure contention,
latency or throughput.

Source: base `08e7fd97ef0e098b537223c1547d1f96cd27dc26` plus this commit's
`src/server/append_queue.c` and `tests/test_append_queue_scan.py`.
Tested product SHA-256:
`d2668b3f79c6da46bba929e2b449b0ae28bf93acfade4827a937dbbab940e7dd`.
Test SHA-256:
`b1978a8e192f4bcc150dc2215e0bdc89c375bea748aa13a59b5988343691ebf8`.
The queue state call expires entries, finds the caller and chooses the FIFO head
in one table pass. Monotonic clock sampling remains inside the mutex. Strict
lease comparison, renewal, count maintenance, inode-zero expiration semantics,
FIFO order, global-empty fast path and full-table fallback remain intact.
Join, leave and length implementation are unchanged.

Environment: local Darwin arm64, Apple clang 21.0.0, Python 3.15.2; standalone
C11/pthread fixtures, one thread, 256 fixed slots, synthetic clock. No cluster,
daemons, transport, storage fixture, buffered/direct I/O or quota applies.
Generated executables use temporary directories removed by the regression.

Reproduce from repository root:

```sh
python3 tests/test_append_queue_scan.py
EFS_TEST_SANITIZE=1 python3 tests/test_append_queue_scan.py
cc -std=c11 -Wall -Wextra -Werror -Iinclude -Isrc/server tests/test_append_queue.c src/server/append_queue.c -pthread -o /tmp/test_append_queue
/tmp/test_append_queue
cc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined -g -Iinclude -Isrc/server tests/test_append_queue.c src/server/append_queue.c -pthread -o /tmp/test_append_queue_asan
/tmp/test_append_queue_asan
rm /tmp/test_append_queue /tmp/test_append_queue_asan
```

The Python regression compiles the real source with a counter at each table
loop condition, then runs the existing C semantics and 100 deterministic
mixed-inode tables against the former three-pass state algorithm. It checks
result and entry/count mutations, strict lease boundary, head replacement when
slot order differs from arrival order, unrelated inode expiration isolation,
full-table rejection/reclamation (existing C suite) and zero visits globally empty.
The compile/run commands honor `sanitize_env.cflags()` and `wrap()` for
ASan/UBSan, TSan and memcheck modes. No sleeps, timeouts, lease/size limits or
budgets change.

Baseline reproduction: `git show 08e7fd97ef0e098b537223c1547d1f96cd27dc26:src/server/append_queue.c > /tmp/aq-baseline.c`,
then `python3 tests/test_append_queue_scan.py --source /tmp/aq-baseline.c`.
For the three-pass mutant, copy fixed product source to `/tmp/aq-mutant.c` and
insert `aq_expire(q, ino, now);` and `(void)aq_find(q, ino, uuid);` immediately
before `struct efs_aq_entry *me = NULL, *head = NULL;`. Run the same regression
with `--source /tmp/aq-mutant.c`. Remove both scratch source files afterward.
The mutant retains semantics and restores two redundant scans.

| Check | Exit/result |
| --- | --- |
| Existing C queue semantics, warnings as errors | 0 / PASS |
| Fixed counter + equivalence regression | 0 / PASS; unrelated query 256 visits, empty 0 |
| Baseline counter + equivalence regression | 1 / expected failure; unrelated query 768 visits |
| Three-pass mutant counter + equivalence regression | 1 / killed; unrelated query 768 visits |
| Existing C semantics and extracted scan regression with macOS ASan + UBSan | 0 / PASS |
| Linux full build/test, append/fairness integration, ASan/TSan | NOTRUN, coordinator gate |

Baseline and mutant pass semantic comparisons before failing the visit bound;
the regression C subprocess aborts its assertion and Python exits 1.
Raw local text logs and baseline/mutant source are outside Git at
`/tmp/efs-e4-20261129/`; `SHA256SUMS` records hashes. Compiled standalone binaries
were removed after validation. Reproduction needs no retained private artifacts.
Parent must add the Python regression to the test recipe and budgets catalogue,
refresh the canonical graph and run documentation gates with its combined changes.

## Parent integration follow-up

The [combined qualification](2026-11-29-efficiency-fixes2.md) records the later
Linux native/sanitizer results, exact source identities, corrected rerun and
remaining scope limits. The local NOTRUN statements above describe this original
handback, not the final combined result. Raw authoring text formerly in temporary
paths is retained under the coordinator workspace
`outputs/efficiency-fixes2-20261129/agent-evidence/e4/`; see the combined
page for its absolute root and cleanup status.
