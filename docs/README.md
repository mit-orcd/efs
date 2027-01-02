# EFS documentation

Start with the [quick start](using/quickstart.md) to try EFS on one Linux
machine, or the [user guide](using/alpha-1.0-guide.md) to operate a cluster.
EFS alpha 1.0.5.0 is an early release; use disposable data and read the limitations of
[1.0](release-notes/alpha-1.0.md), [1.0.1](release-notes/alpha-1.0.1.md), [1.0.2](release-notes/alpha-1.0.2.md),
[1.0.3](release-notes/alpha-1.0.3.md), [1.0.4](release-notes/alpha-1.0.4.md) and [1.0.5.0](release-notes/alpha-1.0.5.0.md). All but the first also say how to upgrade.

## Use EFS

| I want to… | Read |
| --- | --- |
| Mount EFS and write my first file | [Quick start](using/quickstart.md) |
| Configure, grow or stop a cluster | [User guide](using/alpha-1.0-guide.md) |
| Understand how data is distributed | [Illustrated tour](illustrated/index.html) — open in a browser |
| Search files and inspect directory statistics | [`.efs` commands](using/efs-commands.md) |
| Look up settings, quotas or management commands | [Configuration reference](using/power-user.md), [operations reference](operations/operations.md) |
| Check filesystem support and limits | [POSIX subset](using/alpha-1.0-posix.md), [supported commands](using/alpha-1.0-surface.md), release limitations of [1.0.1](release-notes/alpha-1.0.1.md) and [1.0](release-notes/alpha-1.0.md) |

`efsd` runs on storage servers, `efs-fuse` mounts the filesystem, and
`efs-mgmt` reports status and administers the cluster. `efs-bench` is a
[developer benchmark tool](using/benchmarks.md).

## Develop EFS

- [Development guide](how-it-works/developing.md) — find the owner, its contract and its tests.
- [Testing](how-it-works/testing.md) and [verification](how-it-works/verification.md) — checks, fault tests and measurement.
- [Binaries on test hosts](how-it-works/build-on-hosts.md) — build a commit once per host group and copy it.
- [Architecture](how-it-works/architecture.md) — accepted design and links to protocol details; includes targets beyond alpha 1.0.
- [Alpha 1.1 performance design](status/alpha-1.1-performance-design.md) — client I/O, fragment layout, metadata scale and candidate evidence.
- [Alpha release roadmap](status/release-roadmap.md) — releases 1.1 to 1.4 and beta, with the [1.2](status/alpha-1.2-checklist.md) and [1.3](status/alpha-1.3-checklist.md) checklists.
- [Alpha 1.4 metadata replication proposal](status/alpha-1.4-metadata-replication.md) — isolate metadata and test whether a dedicated AppendEntries connection would help.
- [Current-design performance investigation](status/archive/current-design-performance.md) — general dirty-cache and durability improvements; review before code, no Alpha 1.1 features.
- [I/O amplification proposal](how-it-works/io-amplification-proposal.md) — unimplemented design options, durable-log placement and workload tradeoffs.
- [Current work](status/README.md) and [handoff](status/archive/in-flight.md) — selected tasks, defects and owed gates.
- [Decisions](status/decisions.md) and [backlog](backlog/README.md) — accepted choices and future work.

Implemented behavior and qualified behavior are different. Use the user guide
for the product surface and the status pages for acceptance; the architecture
is not a certificate that every design target is implemented.

## Evidence and maintenance

[Historical records](archive/README.md), [measurement runbooks](operations/runbooks.md)
and the [documentation review](reviews/devel-doc-review-20261112.md) retain
source-specific results and review limits. Historical passes do not qualify
a later build.

`how-it-works/architecture-full.md` and `how-it-works/architecture.html` are
generated. Edit their source pages, run `python3 docs/gen-architecture-full.py`,
then `make docs-check`; do not edit the generated copies.
