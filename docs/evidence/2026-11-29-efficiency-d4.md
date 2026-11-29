# D4: simulator BE64 codec consolidation

Purpose: [review 3 D4](2026-11-29-efficiency-review3.md#d4--two-simulator-files-retain-duplicate-be64-codecs).
PASS for the focused maintenance regression, baseline equivalence and negative
controls. NOTRUN for Linux integration and full sanitizer gates pending the
coordinator. This removes duplicated simulator code; no daemon performance gain
is claimed. The wire bytes, offsets, lengths and validators are unchanged.

## Source and environment

Tested source commit: `1f714225b` (`sim: reuse alignment-safe BE64 codecs`),
base `5ec3693989295a24b49e492b0bf647ba2171d67d`. The only product edits are
explicit `efs/byteorder.h` includes, removal of each local `wr64`/`rd64`, and
replacement of their calls with `efs_store_be64`/`efs_load_be64` in
`src/sim/sim_dir.c` and `src/sim/sim_raft.c`. No new helper abstraction.

Local host: arm64 macOS Darwin 27.2.0; Apple clang 21.0.0
(`clang-2100.4.1.1`), C11, `-Wall -Wextra -Werror`, plus the selected sanitizer
flags from `tests/sanitize_env.py`. Each probe compiles a fresh temporary binary
from verbatim extracted product functions and repository headers. This is a
single-process in-memory fixture, no cluster, storage, transport, direct or
buffered I/O, quota or daemon binary. Temporary sources/binaries are removed by
`TemporaryDirectory`; no persistent fixture data.

## Reproduce and results

From the tested commit, with Python 3 and a C11 compiler:

```sh
python3 tests/test_sim_be64.py
EFS_TEST_SANITIZE=1 python3 tests/test_sim_be64.py
EFS_TEST_TSAN=1 python3 tests/test_sim_be64.py
python3 -m py_compile tests/test_sim_be64.py
make docs-check
git diff --check
```

All commands passed locally (exit 0). Normal and sanitizer probes each complete
in a few seconds with no changed deadlines, budgets or retry counts. The test
uses the existing `sanitize_env.cflags` and `wrap` compiler/runtime helpers.
The focused test is explicitly invoked above; this change does not edit Makefile
or the shared sanitizer/gate catalogues.

The regression extracts actual `sim_dir_apply`, `propose_dir`, `pack_raft_ev` and
`unpack_raft_ev` bodies. Directory stubs capture the emitted command and decoded
inode. An independent shift-based oracle checks complete directory commands and
Raft envelopes including one empty entry. Five values (zero, one, maximum,
high-bit-only and distinct bytes) exercise every tested BE64 field. Input bases
0–7 check alignment and complete 128-byte before/after buffers, including
canaries. Shared codec writes additionally check all 24 bytes at offsets 0–7
(40 value/offset cases). Each compiled mutant must fail at runtime: BE32 width,
little-endian width, directory writer offset, directory reader offset and Raft
reader offset. All five were killed in every mode; compiling a mutant is not
counted as killing it.

Baseline behavior passes with the same extracted-function harness. To reproduce
that comparison without modifying source files:

```sh
python3 - <<'PY'
import sys, subprocess, tempfile
from pathlib import Path
sys.path.insert(0, 'tests')
import test_sim_be64 as t
base = '5ec3693989295a24b49e492b0bf647ba2171d67d'
d, r = [subprocess.check_output(['git', 'show', base + ':src/sim/' + n + '.c'],
                               text=True) for n in ('sim_dir', 'sim_raft')]
with tempfile.TemporaryDirectory() as tmp:
    t.run(t.build_source(d, r), Path(tmp), 'baseline-behavior')
assert 'wr64(' in d and 'rd64(' in r
print('EXPECTED structural baseline failure: duplicate codec remains')
PY
```

Behavioral equivalence is expected to pass on both revisions. The separate
structural check rejects remaining duplicate helper names; it distinguishes the
maintenance requirement rather than pretending the baseline bytes were wrong.
The original `review3_cost_probe.py` assumes local helper definitions and cannot
extract them after this fix; it remains unchanged. The focused test above
replaces that D4 extraction for the new source.

## Limits and remaining gates

Attempted locally (exit 2):

```sh
make -j4 tests/test_sim tests/test_raft tests/test_txn tests/test_txn_resolve_faults tests/test_publication_recovery tests/test_lane_bootstrap_recovery
```

macOS lacks `cookie_io_functions_t`/`fopencookie` used by
`src/common/log_ts.c`; no integration binaries ran. The coordinator must run
these directory/simulator, Raft, transaction and recovery binaries on Linux,
plus the full required build/test/ASan/TSan gates. Canonical graph rebuild,
`tests/test_code_graph.py` and graph-label validation are coordinator-owned.
Graphify explanations for `sim/sim_dir` and `sim/sim_raft` preceded source
inspection; navigation is not runtime coverage. The focused fixture does not
exercise the complete migration transaction or every command pack/apply body.

Raw logs are outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes3-20261129/d4/`:
`focused.log`, `focused-asan.log`, `focused-tsan.log`, `baseline.log`,
`local-build.log`, `docs-check.log`; see `SHA256SUMS` there for hashes.
