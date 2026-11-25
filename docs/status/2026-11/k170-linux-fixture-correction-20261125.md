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
