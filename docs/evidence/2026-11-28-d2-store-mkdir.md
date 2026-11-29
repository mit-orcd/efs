# D2: common bounded store directory creation

PASS (local contract regression and documentation gate); full Linux/SAN gates
NOTRUN here and remain with the integrating reviewer. Tested source commit:
`fd80b6bfe4cd3067ccbb3ae41dd337bcbd0e268a`. This summary adds no code changes.

The LSM and Raft disk wrappers retain their own path-sized stack buffers and
call `efs_mkdir_p` in `include/efs/mkdir.h`. No behavior change is intended:
empty or over-bound paths return EFS_ERR_INVAL without touching errno; mkdir
uses mode 0755, accepts EEXIST (including terminal regular files), and returns
EFS_ERR_IO with the failing syscall's errno otherwise. Scope excludes other
mkdir helpers with different contracts. No performance claim is made.

Local environment: macOS arm64, Apple clang through `cc`, Python 3.15; no
cluster, transport, direct I/O, quotas or enabled server features. The test
uses isolated temporary directories and tiny files; mocked syscalls check
both source-extracted wrappers at each component's declared path limit.
One process runs sequentially, each child has a ten-second deadline.

Reproduce from the source commit with a C compiler and Python 3:

```
python3 tests/test_store_mkdir.py
python3 tests/test_kv_mtab_batch.py
python3 tests/test_make_test_recipe.py
cc -std=gnu11 -Iinclude -Isrc/common -Ideps/blake3 -fsyntax-only src/kv/kv_lsm.c src/raft/raft_disk.c
make docs-check
```

All commands above passed locally. The store test checks empty, maximum
accepted and first rejected lengths, absolute/repeated/trailing separators,
mode, nested existing directories, terminal EEXIST, intermediate non-directory,
and injected EACCES/ENOSPC failures with errno and early-stop assertions.
Its two negative builds change the bound to reject the longest accepted
path, or invert the EEXIST error condition; each failed the intended oracle
for both wrappers. Temporary files and binaries are automatically removed.
There is no stored baseline timing; semantics are checked against explicit
contract assertions and source-extracted production wrappers.

`make -j4 libefs.a` is blocked on this macOS host by existing GNU-only
`cookie_io_functions_t`/`fopencookie` usage in src/common/log_ts.c. The unrelated
prefix test's normal binary passed but its sanitizer runtime probe aborts
because LeakSanitizer is unsupported on this platform. Full Linux build,
complete extract-source fixture suite, SAN, combined graph regeneration and
integration review remain with the parent gate. Raw local command logs are
in `/tmp/d2-build.log` and `/tmp/d2-docs-check-verified.log`; reproduction does
not depend on them.

Review follow-up at `285a2f42d6f5306925ad85a0c2bb6c5144f10de5`:
the driver now uses `sanitize_env.cflags()`, `wrap()` and
`timeout()` so sanitizer and memcheck gates instrument and wrap all six
binaries. Compilation must succeed, positive binaries must pass, and each
negative binary must print its specific assertion oracle without sanitizer
diagnostics; a compile failure or runtime setup failure is not a mutant kill.
Both `python3 tests/test_store_mkdir.py` and
`EFS_TEST_SANITIZE=1 python3 tests/test_store_mkdir.py` passed locally with
two positive cases and all four intended mutant rejections. The latter
instruments AddressSanitizer and UndefinedBehaviorSanitizer together; this
successful direct harness run does not supersede the separate prefix-test
LeakSanitizer probe limitation above or the pending full Linux/SAN gate.

Combined-source qualification and reproduction at
`f01db61654a60542b88ac21a830b2907fb656647` are recorded in the
[four-finding integration review](2026-11-28-efficiency-review.md). The historical local verdict
and source identity above remain unchanged.
