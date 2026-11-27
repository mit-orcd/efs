# Frozen append qualification driver reproduction

Purpose: reproduce the separate qualification drivers used to investigate the
remaining native timing gates for append source
`65615f71e15302ee28f44701b42d3c567b09df3e`. Generator verification: **PASS**;
both outputs compare byte-for-byte with the staged drivers. This is tooling
verification, not acceptance of the native suite.

Use `linux_controller.py` from that exact source archive (SHA-256
`d9c088b0f7c1f1bd57ffdaaf47d728a002f2da3998d6df47c3b8dd6834b5bcee`). The generator
rejects a different controller and refuses to overwrite an output file:

```sh
python3 scripts/evidence/append-tail/review_driver.py timing \
  --controller /tmp/efs-af30/normal/scripts/evidence/append-tail/linux_controller.py \
  --out "$QUAL_EVIDENCE_ROOT/review-timing-controller.py"
python3 scripts/evidence/append-tail/review_driver.py two-jobs \
  --controller /tmp/efs-af30/normal/scripts/evidence/append-tail/linux_controller.py \
  --out "$QUAL_EVIDENCE_ROOT/review-two-job-controller.py"
```

The timing driver substitutes only the `timing-check` case list: three runs
each of the existing CRC32 binary and K131 rename-open test, reading their
unchanged 1-second and 30-second budgets from `tests/budgets.tsv`. Its SHA-256 is
`abad3aa2e1c30df5b3bc326c604500064ada3fdf4fcb18d2d7cdcc3506abedca`.
The two-job driver substitutes only `EFS_TEST_JOBS=2` for `EFS_TEST_JOBS=4`.
Its SHA-256 is
`e525422f2c95217fa0e5fc5a4fcdc704700d7f034c7ff854ec972d5dc10e3bce`.

Invoke the generated driver with the normal controller arguments, using
`--stage timing-check` or `--stage full` respectively and a fresh `--out`
directory. Candidate source and binaries are unchanged. Four-CPU affinity,
8 GiB memory, zero swap, task limits, 20 GiB aggregate disk cap, unchanged
scanner and guard limits, all assertions, per-case budgets and total runtime
deadlines remain enforced by the pinned controller. Reducing concurrency is
not a budget waiver; a run that exceeds any existing budget remains incomplete.

Prerequisites and environment are those of `linux_controller.py`: admitted
idle Linux host, systemd user cgroups, FUSE, the pinned source and OWNER/SOURCE
markers. Set `EFS_FUSE_PREFIX`, `QUAL_EVIDENCE_ROOT` and
`QUAL_EXTRA_EVIDENCE_ROOTS` for every owned retained tree. Do not overlap another
workload in the shared four-CPU allocation. The controller records actual
limits, source, driver hash, commands, log hashes, accounting samples and
process/mount closure. Preserve original incomplete summaries and failure logs.
After qualification, retain text evidence and prune disposable owned build,
payload and runtime-store trees only after confirming empty owned processes
and mounts; record the removal in `PRUNED.txt`.

External receipts: `fstor007:~/efs-artifacts/append-final-20261127-fstor007/`.
The `g7-full` run remains **INCOMPLETE**, 885 cases, zero correctness failures,
three documented host-limit skips, CRC32 1.0/1 seconds and K131 30.7/30 seconds.
`review-timing` passes all six isolated repetitions with clean closure;
these do not replace a complete passing native run. The canonical status page
`docs/status/2026-11/append-linux-qualification-20261127.md` owns the overall
merge disposition and remaining host gates.
