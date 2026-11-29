# D3 shared record integer codecs

D3 in [the follow-up review](2026-11-29-efficiency-followup.md) is implemented:
fragment, packed-segment, ledger and mapping codecs share private
`src/common/record_endian.h`. Its width-specific 16/32/64-bit byte operations
cover the widths actually used. Call offsets, field sizes, checksum coverage,
validation and row-kind/generation rules are unchanged. This is maintenance
deduplication; no runtime speedup is claimed. Local verdict: PASS for the checks
below; Linux integration and sanitizers remain NOTRUN here.

Source base: `08e7fd97ef0e098b537223c1547d1f96cd27dc26`. Tested implementation is
the commit introducing this page (resolve with `git log -1 --format=%H --
docs/evidence/2026-11-29-efficiency-d3.md`). The private header SHA-256 is
`010bbc1fc2da1a6ed18806016fe7abda53c9e7b58ddbd444899e7ae800560c68`.
Raw source hashes and exact compiler commands are retained with the logs below.
No installed EFS binary was used.

Environment: Darwin 27.2.0 arm64, Apple clang 21.0.0, Python 3.15.2. No cluster,
transport, mounts, storage quota, direct/buffered I/O or daemons. Single-process
fixtures; eight buffer offsets per width, exact high-bit byte patterns, zero,
maximum values and untouched surrounding bytes. Existing malformed-record
checks execute in the focused C tests.

| Check | Exit/result |
| --- | --- |
| `python3 tests/test_record_endian.py` | 0, two cases |
| `EFS_TEST_SANITIZE=1 python3 tests/test_record_endian.py` | 0, ASan/UBSan fixture |
| Same shared-consumer case on baseline four product sources | 1, four missing-helper assertions; expected rejection |
| Reverse be16 writer byte order (`p[--i]` to `p[2 - i--]`) | 1, exact-byte assertion; expected rejection |
| `test_frag_record`, `test_packed_segment`, `test_pack_ledger` | compile 0, run 0 each |
| `cc -std=c11 -D_GNU_SOURCE -Iinclude -fsyntax-only src/meta/pack_mapping.c` | 0 |
| Ledger recovery local build trials | 1; dependency/link limitations, not a passing test |

Reproduce the new gate from the checkout using Python 3 and a C11 compiler:
`python3 tests/test_record_endian.py`. It honors `CC` and the repository's
`sanitize_env.cflags()` and `wrap()` for sanitizer/memcheck runs. Temporary C
sources and binaries are removed automatically. The baseline control runs
`RecordEndian.test_shared_consumers` against the four sources from the base;
the endian mutant runs `RecordEndian.test_exact_unaligned` with the single
header substitution above, then restores the header and repeats the full gate.
The source assertion is intentionally scoped to the four original codecs;
byte fixtures provide the semantic endian/width protection.

For focused C reproduction, compile each `tests/test_NAME.c` for
`NAME=frag_record,packed_segment,pack_ledger` with:

```sh
cc -std=c11 -D_GNU_SOURCE -DBLAKE3_NO_SSE2 -DBLAKE3_NO_SSE41 \
  -DBLAKE3_NO_AVX2 -DBLAKE3_NO_AVX512 -DBLAKE3_USE_NEON=0 \
  -Iinclude -Ideps/blake3 -pthread tests/test_NAME.c \
  src/data/erasure.c src/common/checksum.c src/common/frag_record.c \
  src/common/packed_segment.c src/common/pack_ledger.c src/kv/kv_mem.c \
  deps/blake3/blake3.c deps/blake3/blake3_dispatch.c \
  deps/blake3/blake3_portable.c -o /tmp/efs-d3-NAME
/tmp/efs-d3-NAME
rm /tmp/efs-d3-NAME
```

Raw logs and hashes: `/tmp/efs-d3-evidence/` on the authoring Mac, outside Git.
Initial focused link trials omitted geometry/KV dependencies and failed;
corrected fragment/segment/ledger trials passed. Recovery trials reached the
Mac's missing `fopencookie` dependency; no logging stubs were substituted.
Remove scratch executables after review; retain text logs and source hashes.

Coordinator still must run Linux ledger recovery, mapping/switch,
candidate-alive and validate-once tests, full build/suite and ASan/TSan gates.
The coordinator owns Makefile header dependencies, Python-test wiring,
`tests/budgets.tsv`, navigation graph refresh and aggregate evidence. No limits,
timeouts, attempts or sleeps were added or increased.

Independent review found that narrowing getter return types changed promotion
in mapping's sum of two decoded 32-bit counters. All getters now preserve the
original `uint64_t` return type. A direct fixture requires two decoded maximum
32-bit values to sum to 8,589,934,590 without casts. The narrowing-return mutant
is rejected (exit 1); normal and ASan/UBSan regressions pass (exit 0). This
correction supersedes the first implementation's narrower getter types.
