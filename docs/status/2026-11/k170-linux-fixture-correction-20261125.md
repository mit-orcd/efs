# K170 Linux fixture correction — 2026-11-25

**Local correction controls PASS; Linux retest pending with parent. K170 remains
HOLD/unmerged; soak stays stopped.** No product source or existing test assertions
changed. Parent owns all remote execution and the refreshed exact-source export.

## Retained Linux failure

Parent reported fstor007 qualification of candidate
`2efeda7c48d81067184f261b49d55f73d79375e6`: normal and fault full links PASS;
candidate 19 modes, owner 16 modes plus expected mixed-origin counterexample and
affected native fixtures PASS. The 37-mutant run completed, but its Linux receipt
was pending when this correction was requested. These are parent-reported results,
not independently repeated remote runs by this reviewer.

The first reported failure was GCC `-Werror=misleading-indentation` on generated C:
`if(!report_rc)release_body();return report_rc;`. Compilation stopped; **this failed
fixture did not execute product code**. Its trailing Git lookup would also fail
in the parent's verified source archive. Neither is a product runtime verdict.

## Narrow correction and identity contract

Commit `a37874f4b88b82b87d255d35f1875ed70e44e976`:

- [Branch fixture](../../../scripts/evidence/enomem-branches/run.py) places the
  unconditional return on its own line, without changing behavior or assertions.
- Optional `--source-id` accepts exactly 40 lowercase hex digits. In a checkout,
  Git HEAD remains the default and an explicit ID must match; the Git top-level
  must identify this source root. Outside Git, an explicit ID is required. It is
  labelled caller-supplied archive metadata, not independent content verification.
  Parent must bind it to its verified export hash. No fake `.git` or unknown ID.
- [Discriminator test](../../../scripts/evidence/enomem-admission/test_discriminator.py)
  forwards this argument to its transformed branch runner, preserves requested
  extra compiler flags and uses `CC` for its concurrent capture executable.
  [Discriminator transformation](../../../scripts/evidence/enomem-admission/discriminator.py)
  itself has no Git dependency; its conditional C bodies use braces. No further
  GCC pitfall was established locally; parent GCC retest remains required.

The [mixed-origin baseline helper](../../../scripts/evidence/k170/mixed_origin_baseline.py)
continues to accept the reviewed `--base-tree` export; its owner ID is independent
of the candidate's `--source-id`.

## Local checks and reproduction

Tested commit: `a37874f4b88b82b87d255d35f1875ed70e44e976`, macOS27.2.1 arm64,
Apple clang21.0.0, Python3.15.2. No cluster, mounts, network, RDMA or filesystem
workload. Native fixture: seven branch cases × four request sizes, 32MiB held body,
5s per executable invocation. Discriminator: same 28 cases, 16,000 BUSY calls,
eight concurrent terminal events, saturation/unfinished/capture rejection checks.
Generated-C/binary hashes and compiler identity are emitted in the JSON receipts.

Both scripts passed with default Git identity and explicit matching identity.
Both rejected malformed and mismatched IDs. Fresh archive copies of scripts/src/
include/tests rejected missing identity and passed with explicit identity. Export
copies were temporary and removed after testing; raw output retained outside Git
at `work/k170-linux-fixture-fix-local.log` in the private review workspace.
No GCC executable was available locally; Linux correction retest is NOTRUN here.

From the exact refreshed archive, using the parent's verified full commit ID:

```sh
python3 scripts/evidence/enomem-branches/run.py --source-id "$SOURCE"
python3 scripts/evidence/enomem-admission/test_discriminator.py --source-id "$SOURCE"
```

From a checkout, omit the flag to resolve HEAD, or supply HEAD explicitly. Never
reuse the prior ID after exporting a new commit. Freeze each tested export and
retain archive/binary hashes plus the full compiler output. Parent should rerun
both failed/dependent fixtures on Linux and retain the initial compiler rejection.
Full integration/runtime and natural-workload qualification remain separate gates.
Tracked graph regeneration is still pending for the urgent reconciled candidate;
previous source graph receipts do not qualify these changes.

## PUT-pool GCC TSan compile follow-up

Parent reported refreshed dd06 Linux normal/fault links and native fixtures PASS,
branch/discriminator PASS, core ASan/UBSan PASS and K170 TSan PASS. PUT-pool TSan
then failed compilation: GCC promoted its known unsupported `atomic_thread_fence`
diagnostic at bufpool.c lines48/120 via `-Werror`. This was **not a runtime race
result**. Parent reports both earlier failed attempts closed cleanly. The earlier
full2ef run hit pids.max256 (231 denials, OOM0); the parent schedules its retry at
2048tasks with CPU4/memory8GiB/disk20GiB unchanged. No reviewer remote work.

The fixture now honors shell-split `CC`. Only when thread sanitizer is selected
and the compiler identifies as GCC (GNU macros/banner, not Clang), it adds
`-Wno-error=tsan`. The warning stays visible; general `-Werror`, sanitizer flags,
runtime reports, scenario code and every assertion remain unchanged. No product
source change. **TSan cannot model these fences; a passing TSan run does not prove
fence semantics. Native and ASan controls remain necessary.**

Local native (`CC='cc -O0' python3 tests/test_put_pool_budget.py`) and ASan/UBSan
(`EFS_TEST_SANITIZE=1 python3 tests/test_put_pool_budget.py`) PASS on Appleclang21,
macOS27.2.1 arm64. Source is dd06f2530 plus this fixture-only compiler patch;
fixture SHA256: `0c2fd4918e7a9f1767b8ad04ba80597aa2a74487f1d0667a47b124db6c76e429`. Raw logs remain outside Git:
`work/k170-put-pool-compiler-native.log` and `work/k170-put-pool-compiler-asan.log`.
GCC TSan and refreshed full Linux execution remain parent-owned and pending.
