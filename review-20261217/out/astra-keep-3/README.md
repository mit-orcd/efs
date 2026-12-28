# Archived EFS experiments

These reports preserve the method and measured outcomes of older EFS trials. A result applies only to the build and fixture named on its page. No tests were rerun to prepare this collection.

Use one disposable worktree per build. Restore only the named changes. Use assigned test storage, preserve failure evidence and stop private processes before releasing a fixture. Use current site rules for host setup and teardown.

## October and November trials

- [October container experiments and Intel pressure archive](early-containers.md)
- [K132 fence timing check, November 13](early-fence.md)
- [W123 isolated VM evidence, November 12–14](early-w123.md)

## Stage 3 controls

- [Independent recovery, read and profile checks](stage3-diagnostic-replays.md)
- [K290 rename controls and mounted-operation pilots](stage3-rename-controls.md)
- [K350 direct-write controls and local allocation](stage3-storage-controls.md)
- [Stage 3 validation controls and failed attempts](stage3-validation-controls.md)
- [K339 and K341 historical write diagnostics](stage3-writer-controls.md)

## Capacity, recovery and tracing

- [K256 capacity probes on December 16–17](k256-capacity-probes-20261216.md)
- [K358 controlled fragment loss on one host](k358-repair-arms-20261214.md)
- [MariaDB on EFS, December 4–7](mariadb-efs-recovery-20261204-07.md)
- [December 8 follow-up traces of timestamp updates and writes](orcd-attribute-write-traces-20261208.md)

## December client and server measurements

- [Alpha 1.1 copy and mixed I/O, December 18](a11-copy-controls.md)
- [Alpha 1.1 reader controls, December 18](a11-reader-controls.md)
- [Application I/O sizes, December 18](a11-tool-sizes.md)
- [December 20–22 controls for writes, space and metadata](december-capacity-and-metadata.md)

## Reproduction records

The December 28 preservation inventory is in the Astra workspace under
`2026-12-18/read-the-efs-tracker-check-for/part3/`. Its Git tables map
each copy and worktree to commits, patches and additional files. The
incremental bundles depend on the history of `e2bc0880b9a2`.

The December 18–24 archive `late/records.zip` maps original workspace
paths to SHA-256 entries in `manifest.json`. Each row gives the relative
path, digest, mode, modification time in nanoseconds and length. For a
regular file, read the entry named by the digest. For a symbolic link,
the entry contains the link text. Treat archived scripts as records of
the original environment. Check paths and permissions before reuse.
