# Efficiency review 3 E6: linear disk-query path copies

Verdict: PASS focused extracted-C regression and local ASan/UBSan; NOTRUN full
Linux/native disk-query and TSan gates (coordinator owned). This implements
[E6](2026-11-29-efficiency-review3.md#e6--disk-query-path-construction-shifts-an-accumulated-path-per-ancestor).

Source base: `5ec3693989295a24b49e492b0bf647ba2171d67d`, branch
`agent/efficiency3-e6-query-path`. Tested product source SHA256:
`00012e7b384e019ff52fe9f52fd583003f58c13937e8cba471737e4d07182f89`;
regression SHA256:
`a26f517185a5dbb8a0e333490c65bb111d16a261a85ad301db0d278bfe6da00d`.
The evidence commit contains these exact source/test bytes.

`efs_query_disk_path` builds backward in the caller buffer, copying each name
once, then moves the suffix to offset zero once. No heap allocation, additional
array/stack buffer, increased path limit, ancestor limit, or timeout. Separator
placement retains empty-component behavior. Exact capacity admission and the
existing `count + 1` lookup bound are unchanged. Every return preserves the
resolved partial path string on errors, including lookup failures and malformed
cycles; bytes beyond its NUL are scratch, not an output contract. Empty root or
failure before any component writes only `out[0]`, matching the previous helper.

Fixture: macOS arm64, local `cc`, C11 `-O0 -g -Wall -Wextra -Werror`, real
`efs_name_entry` types, synthetic ancestor lookup, no disk/network/cluster,
transport, quota, or buffered/direct I/O. One process, deterministic run under a
10-second deadline. Near-limit fixture has 2,048 one-byte names, 4,096 output
bytes including NUL. It asserts exact bytes, no leading slash, guards on both
sides of the capacity, exact/too-short capacities, empty root/components,
NOT_FOUND/IO/PROTO lookup errors with partial output, and cycle bounds (also
empty names). Copy instrumentation counts all `memcpy` and `memmove` bytes;
combined work must be at most twice `EFS_MAX_PATH`.

Run from repository root (Python 3, C compiler):

```sh
python3 tests/test_query_path_linear.py
EFS_TEST_SANITIZE=1 python3 tests/test_query_path_linear.py
python3 -m py_compile tests/test_query_path_linear.py
python3 tests/test_query_root_refusals.py
python3 tests/test_query_target_route.py
make docs-check
```

All commands exited 0 locally. Sanitizer flags and memcheck wrapping use
`tests/sanitize_env.py`, including `EFS_TEST_TSAN=1` support. The new test reuses
the stable counter/type fixture from `review3_cost_probe.path_probe()`, discarding
its diagnostic `main` and expectations. Temporary compile trees are removed by
`TemporaryDirectory`.

Baseline comparison (same regression):

```sh
git show 5ec3693989295a24b49e492b0bf647ba2171d67d:src/meta/query_disk.c > /tmp/efs-e6-baseline.c
python3 tests/test_query_path_linear.py --source /tmp/efs-e6-baseline.c
```

Expected failure: operation assertion, baseline `moved=4192257 copied=2048`.
Fixed result: `moved=4096 copied=2048`, same 2,048 ancestor lookups. This is an
operation count, not a wall-clock performance claim.

Killed negative control: omit separator writes from the fixed function:

```sh
python3 - <<'PY'
from pathlib import Path
s = Path('src/meta/query_disk.c').read_text()
old = "if(len)out[start+nl]='/';"
assert s.count(old) == 1
Path('/tmp/efs-e6-mutant.c').write_text(s.replace(old, "if(0)out[start+nl]='/';"))
PY
python3 tests/test_query_path_linear.py --source /tmp/efs-e6-mutant.c
rm /tmp/efs-e6-baseline.c /tmp/efs-e6-mutant.c
```

Expected failure: exact partial/success string assertion; observed exit 1 with
child SIGABRT. The original source also fails the final operation-bound assertion
with exit 1/SIGABRT. Initial fixture development corrected a mistaken 13-byte
capacity expectation for the 13-character `x/middle/leaf` string; final baseline
and mutant were rerun after correction.

Raw text logs retained outside Git at
`/Users/mike/Documents/Codex/2026-11-25/efs-stage3-review-20261125/outputs/efficiency-fixes3-20261129/e6/`:
`final.log`, `asan.log`, `baseline.log`, `mutant.log`. No bulk captures retained.
Coordinator must register the new command/budget (suggested 10 seconds), update
the shared diagnostic's expectations, rebuild/check the graph, and run Linux
native query regressions, full build/test, ASan and TSan gates. No host access was
used by this branch.
