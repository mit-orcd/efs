# W173 / D5 — share simulator BE64 codecs

Current integrated qualification and remaining gates: [parent record](2026-11-29-efficiency-fixes4.md).
The source-specific local results below remain historical; later Linux results
are recorded once in that parent record.

Verdict: focused portable checks **PASS**. Full Linux/native simulator,
recovery and sanitizer qualification **NOTRUN** here; the parent integration
run owns those gates. No performance improvement is claimed.

Source baseline: `d7529ac5aac908da18fec46b11508f4c4463978d`. Tested candidate:
that baseline plus this commit's four simulator source files and two test
files. No EFS product binary was built. The seven local helpers in
`sim_lock.c`, `sim_sess.c`, `sim_txn.c` and `sim_ns.c` are removed in favor of
explicit `efs/byteorder.h` includes and `efs_store_be64`/`efs_load_be64`.
Offsets, lengths and caller validation are unchanged.

Environment: macOS 27.2.1 arm64, Apple clang 21.0.0
(clang-2100.4.1.1), Python 3.15.2. Single-process sequential synthetic
fixtures; no cluster, transport, storage, direct/buffered I/O, quota or
live simulator service. Temporary C programs are compiled with C11,
`-Wall -Wextra -Werror`, the repository include directories and the existing
sanitizer-aware `tests/sanitize_env.py` flags. No limits or timeouts changed.

Reproduce from this commit with Python 3 and a C11 compiler:

```sh
python3 tests/test_sim_be64_d5.py
python3 tests/test_sim_be64.py
cc -std=c11 -Wall -Wextra -Werror -Iinclude -Isrc/sim -fsyntax-only src/sim/sim_lock.c src/sim/sim_sess.c src/sim/sim_txn.c src/sim/sim_ns.c
```

The new [D5 harness](../../tests/test_sim_be64_d5.py) extracts unchanged full
function bodies and runs `pack_lock`/`unpack_lock`, `pack_prep`'s GUARD branch,
`efs_sim_reclaim` and namespace `pver_bump`/`prep_add`. Five boundary values
at eight buffer offsets are checked with a byte-wise independent oracle;
full lock/transaction buffers include surrounding canaries. Lock truncation,
zero-inode reclaim rejection and namespace read-error propagation are checked.
Five compile-valid negative controls are killed: lock writer/read offsets,
transaction width, reclaim offset and namespace width. The existing
[D4 harness](../../tests/test_sim_be64.py) passes its operation checks and five
negative controls too. Its extraction regex now accepts `uint32_t` return
values so D5 can share the existing compiler runner and extraction method.
All four complete changed translation units pass syntax checking.

Original local D5 attempt passed. The parent Linux GCC 11 focused run
then **FAIL**ed compiling the D5 harness: `-Werror=array-parameter` rejected
the stub pointer parameter for `efs_txn_encode_reduce`, whose public
declaration uses `uint8_t out[EFS_TXN_REDUCE_WIRE]`. The stub now uses the
identical array bound; product code, warnings and assertions are unchanged.
Corrected local D5 operation checks and five negative controls **PASS**;
corrected strict syntax check **PASS**. Parent Linux corrective focused
execution remains **NOTRUN here**. The original remote failure is retained
in the parent fcstor003 sanitizer evidence `01.log`; it is not rewritten as
a pass. A baseline comparison
also passed by importing the D5 harness, replacing each `SOURCES` entry with
`git show d7529ac5aac908da18fec46b11508f4c4463978d:src/sim/sim_<name>.c`,
and appending that revision's lock `wr64` and `rd64` bodies to `HEADER` before
calling `run(source(), temporary_directory, 'baseline-operation-codecs')`.
The namespace baseline writer is byte-equivalent to that baseline writer;
this comparison does not separately extract its local helper.

Dependency stubs observe command bytes and namespace preparation values;
these checks are **not live simulator integration**. They do not cover all
lease-open/close apply branches, MKDIR sequence reads, namespace operations,
Raft persistence or recovery. Existing `tests/test_sim` and the parent full
Linux/native/sanitizer gates remain necessary. The review's helper-only
probe must not be mistaken for these call-site checks or full qualification.
Temporary harness binaries/sources are removed automatically. No new evidence
script or generated graph is introduced; graph refresh belongs to the parent.

Raw text logs are outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes4-20261129/d5/`:
`attempt1.log`, `baseline.log`, `d4.log`, `syntax.log`.
