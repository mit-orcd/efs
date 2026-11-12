# efs

**Alpha 1.0 scope:** 2+1 on 3 to 16 nodes. Larger clusters add capacity,
not two-node-loss protection. The longer-term protection requirement is
[separate from alpha acceptance](docs/how-it-works/failure-tolerance.md).

A distributed filesystem in C with a Linux FUSE client, Raft metadata and
2+1 erasure-coded storage. Supports TCP, InfiniBand/RoCE RDMA, multiple
storage roots, quotas, garbage collection, and direct (`O_DIRECT`) fragment I/O.
The current runtime supports 3 to 16 servers and two metadata Raft groups. Each
group keeps three voters on nodes 1–4; data, including packed small files, uses
every server.

**Pre-alpha:** verified recovery after an unclean stop is implemented (K36):
a recovering root refuses COMMIT until verification succeeds. This does not
establish power-loss durability or acceptance of the separate W123 recovery
work. Online member removal, rebalancing existing data and authentication on
daemon ports remain outside this alpha. Session fencing and rebuild on return
are implemented, with remaining qualification and defects tracked in the
[current status](docs/status/README.md).
Use disposable data; see the [alpha limitations](docs/release-notes/alpha-1.0.md)
and [current defect register](docs/status/alpha-1.0-2plus1-checklist.md).

## Build and start

Requires Linux, a C compiler, `make`, `pkg-config`, Python ≥3.9,
**libfuse3 ≥3.12** and **libibverbs** development libraries. Build on the
machine class that runs the binaries (`-march=native`).

```bash
make
make test        # fast test group
make test-long   # long test group; make test-all runs both
make docs-check
```

Start with the [three-node quick start](docs/using/quickstart.md).
[Configuration](docs/using/power-user.md) covers transport, storage and cache settings;
[operations](docs/operations/operations.md) covers management and safe shutdown.

## Portal preview

![External AMD cluster portal showing four servers and two FUSE mounts](docs/images/cluster-portal-amd.png)

**The portal is maintained separately and is not yet included in this repository.**
The picture shows illustrative values on one AMD host using RXE software RoCE;
it is not a benchmark or a live health report.

## Tested checkpoint

**[v0.2.0-pre-alpha](https://github.com/mit-orcd/efs/tree/v0.2.0-pre-alpha)**
passed POSIX, two-client and cold-remount suites on AMD for all four combinations
of that time: direct/buffered fragment I/O × TCP/RXE RDMA (buffered fragment
I/O has since been removed, D42). Each passed 216 POSIX tests
(one unsupported mmap skip), 64 peer tests and 26 cold-verification tests.
These runs do not establish hardware power-loss durability or cross-host RDMA acceptance.
[Results and evidence](docs/status/v020-amd-release.md).

## Documentation

- [Docs index](docs/README.md) — tools and guides.
- [Architecture](docs/how-it-works/architecture.md) — accepted design.
- [Current status](docs/status/README.md) — remaining work and acceptance gates.
- [Testing](docs/how-it-works/testing.md) — suites, profiling and measurement.

Development continues on `devel`; tags identify tested checkpoints.

MIT. See [LICENSE](LICENSE).
