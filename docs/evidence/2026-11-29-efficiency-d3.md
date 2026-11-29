# D3 shared record integer codecs

D3 in [the follow-up review](2026-11-29-efficiency-followup.md) is implemented:
fragment, packed-segment, ledger and mapping codecs use the existing
`include/efs/byteorder.h` primitives. Only the missing byte-wise be16 load/store
pair is added there; existing be32/be64 implementations are reused. No new
private header remains. Field offsets, widths, checksum coverage, validation,
row-kind and generation rules are unchanged. This is maintenance deduplication;
no runtime speedup is claimed. Focused verdict: PASS. Linux integration remains
NOTRUN here.

Source base: `08e7fd97ef0e098b537223c1547d1f96cd27dc26`. Tested final implementation
is the commit introducing this revision of the page (resolve with
`git log -1 --format=%H -- docs/evidence/2026-11-29-efficiency-d3.md`). Exact source
hashes and compiler commands are retained in the raw records below. No installed
EFS binary was used.

Final tested SHA-256 hashes:

| Source | SHA-256 |
| --- | --- |
| `include/efs/byteorder.h` | `6618e6cbb4dce7d6a648a48e2676ed962759ce5e13f8a91a4144f9b38ac80a09` |
| `src/common/frag_record.c` | `e8da7a50e0dd78dd1b2c2b481c1d6b66243968b371fa46e6a7e171d8f4babeb6` |
| `src/common/packed_segment.c` | `b808849f6a79620314be426dbe1eacb6e7d7369af7ac9c622621eb20dfdcbe87` |
| `src/common/pack_ledger.c` | `84aa18970f06bfcf9fcd1bb7f9774b6e6766015b2b8eee6d25bd6e2fee4b1d25` |
| `src/meta/pack_mapping.c` | `964d12921a83aa7fa83177f3c51ee403824bb7e227c6bfce4493c4e25ed67d36` |
| `tests/test_record_endian.py` | `1b810b8d4bf7c279d8b16a00c79e2ecccfc4d4031f281a853aa2dd04c7445268` |


Environment: Darwin 27.2.0 arm64, Apple clang 21.0.0, Python 3.15.2. No cluster,
transport, mounts, storage quota, direct/buffered I/O or daemons. Single-process
fixtures; eight buffer offsets per width, exact high-bit byte patterns, zero,
maximum values and untouched surrounding bytes. Existing malformed-record
checks execute in the focused C tests.

| Check | Exit/result |
| --- | --- |
| `python3 tests/test_record_endian.py` | 0, three cases |
| `EFS_TEST_SANITIZE=1 python3 tests/test_record_endian.py` | 0, ASan/UBSan fixtures |
| Shared-consumer case against baseline four product sources | 1, expected rejection |
| Reverse be16 store byte order | 1, exact-byte assertion; expected rejection |
| Remove mapping counter-sum cast | 1, actual abandon filter assertion; expected rejection |
| `test_frag_record`, `test_packed_segment`, `test_pack_ledger` | compile 0, run 0 each |
| Mapping syntax-only compile | 0 |
| Include-boundary and documentation gates | 0 each |
| Ledger recovery local build trials | 1; dependency/link limitations, not a passing test |

Reproduce with Python 3 and a C11 compiler:
`python3 tests/test_record_endian.py`. It honors `CC` and repository
`sanitize_env.cflags()` and `wrap()` for sanitizer/memcheck runs. Generated C
sources and binaries are temporary and removed automatically. The byte fixtures
use the real shared header. The third case extracts the actual `abandon_maybe`
function, its struct and offsets from mapping source. An active, foreign-owner
row with count 1, live `UINT32_MAX` and dead 2 must reach full decode: its full
sum differs from count, even though a 32-bit sum wraps to 1. A truly settled
row still skips. This protects the existing fail-closed validation route.

Negative controls: run `RecordEndian.test_shared_consumers` with the four
baseline sources exported from the base commit into a temporary tree containing
the test and `sanitize_env.py`. For the endian mutant, swap the two be16 store
indices in `byteorder.h`, run `RecordEndian.test_exact_unaligned`, then restore
the header. For the promotion mutant, remove `(uint64_t)` from `settled =
(uint64_t)efs_load_be32(...) + efs_load_be32(...)` in mapping, run
`RecordEndian.test_abandon_counter_promotion`, then restore the source.
All other converted read expressions were inspected: their uses are assignments,
comparisons, or arithmetic on already widened local variables; this sum needs
the explicit widening before addition.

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
cc -std=c11 -D_GNU_SOURCE -Iinclude -fsyntax-only src/meta/pack_mapping.c
make docs-check
```

Review corrections: the first implementation created a private header duplicating
existing primitives, and mapping's relative include failed the include-boundary
gate. It also initially narrowed getter return types, changing the counter-sum
promotion. Review identified these errors. Final code reuses the allowed public
header, retains width-native return types, explicitly widens the sum and tests
the real filter. No allowance was raised. Initial focused link trials omitted
geometry/KV dependencies; corrected fragment/segment/ledger trials passed.
Recovery trials reached the Mac's missing `fopencookie` dependency; no logging
stubs were substituted.

Raw logs, exact commands and hashes: `/tmp/efs-d3-evidence/` on the authoring Mac,
outside Git. Final logs use the `final-` prefix (or `.final-build`/`.final-run`),
including `final-fixed.log`, `final-asan.log`, `final-baseline.log`,
`final-endian-mutant.log` and `final-removed-cast-mutant.log`; initial review
correction records remain separately named. Remove scratch executables after review; retain text logs and
source hashes. Reproduction needs no private artifacts. Coordinator still owns
Linux recovery, mapping/switch, candidate-alive and validate-once tests, full
build/suite and ASan/TSan gates; Makefile/test-budget wiring, navigation refresh
and aggregate evidence. No limits, timeouts, attempts or sleeps were increased.

## Existing compaction fixture adaptation

The coordinator's native full candidate `6b286` stopped at command 443:
`python3 tests/test_pack_compact_progress.py` line 206 attempted to extract
`static void put(uint8_t *p` from mapping source and raised `ValueError` before
compilation. This is a test extractor dependency on the removed local helpers,
not a product failure. The original failure is retained as
`/tmp/efs-d3-evidence/final-harness-original-failure.log`.

The adaptation includes `efs/byteorder.h` in the extracted fixture, retains
extraction of the actual object-key encoder, removes extraction of the deleted
helpers, and writes model keys with `efs_store_be64`. No product code, test
controls, 14 mutants, deadlines or budgets change. Tested source is the commit
adding this section (use the page's `git log` command above). Environment and
compiler are the same local Darwin/clang environment described above.

| Command | Exit/result |
| --- | --- |
| `python3 tests/test_pack_compact_progress.py` | 0; all original controls and 14 mutants pass |
| `python3 tests/test_pack_base_reads.py` | 0; real segment/reference read checks pass |
| `python3 tests/test_pack_compact_schedule.py` | 0 |
| `python3 tests/test_record_endian.py` | 0; three cases |
| `python3 -m py_compile tests/test_pack_compact_progress.py` | 0 |
| `git diff --check` | 0 |

The existing progress harness does not consume sanitizer environment flags; this
narrow extractor adaptation does not change that plumbing or claim a new
instrumented run. Linux full-suite/native gates remain coordinator-owned.

A search of Python tests and scripts for the four codec paths and removed local
helper signatures found no other test depending on the deleted pair. The shared
`review_cost_probe.py` diagnostic was already adapted on the coordinator branch
and was not edited here. Search results and all new test logs are separately
retained under `/tmp/efs-d3-evidence/final-harness-*`; previous handback logs were
not overwritten. Temporary generated C/binaries are removed by the tests. No
new test or shared Makefile/budget wiring is needed.

## Parent integration follow-up

The [combined qualification](2026-11-29-efficiency-fixes2.md) records the later
Linux native/sanitizer results, exact source identities, corrected rerun and
remaining scope limits. The local NOTRUN statements above describe this original
handback, not the final combined result. Raw authoring text formerly in temporary
paths is retained under the coordinator workspace
`outputs/efficiency-fixes2-20261129/agent-evidence/d3/`; see the combined
page for its absolute root and cleanup status.
