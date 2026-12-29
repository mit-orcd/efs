# efs

EFS is a distributed filesystem for Linux. It combines storage from several
servers into one filesystem that applications access through a FUSE mount.
Data is spread across the servers, with two data fragments and one parity
fragment per chunk (2+1 erasure coding).

**Alpha 1.0.3: use disposable data on a trusted network.** It supports
3 to 16 servers over TCP or RDMA. Larger clusters add capacity, not protection
against two simultaneous node losses. Power-loss durability is not yet
qualified, and daemon ports have no authentication.

You can add servers online. Small files are packed automatically in the
background, and directory-local `.efs` commands provide listings, search and
statistics. Removing servers and redistributing existing data are not
supported in this alpha. Read the [1.0.3 release notes](docs/release-notes/alpha-1.0.3.md) and
the limitations of [1.0](docs/release-notes/alpha-1.0.md), [1.0.1](docs/release-notes/alpha-1.0.1.md) and
[1.0.2](docs/release-notes/alpha-1.0.2.md) before choosing a workload.

## Build and start

Requires Linux, a C compiler, `make`, `pkg-config`, Python ≥3.9,
**libibverbs** development libraries; uses one exact private **libfuse 3.18.3**, built once per host with `scripts/deploy-libfuse.sh` (git and internet access to github.com; see [the one libfuse](docs/how-it-works/libfuse.md)), never the system fuse3. Build on the
machine class that runs the binaries (`-march=native`).

```bash
make
make test        # fast test group
```

For development, [choose tests by component and behavior](docs/how-it-works/testing.md#choose-tests-for-a-change).
For distributed runs, see [Testing across hosts](docs/how-it-works/testing.md#testing-across-hosts).

Follow the **[three-node quick start](docs/using/quickstart.md)** to create a
local demo, mount it, write a file and stop it safely.

## Documentation

- [User guide](docs/using/alpha-1.0-guide.md) — configuration, adding nodes and everyday operation.
- [Illustrated tour](docs/illustrated/index.html) — see placement, reads, writes and failures; open locally in a browser.
- [Documentation index](docs/README.md) — command references, architecture and developer guides.
- [Current status](docs/status/README.md) — unresolved defects and release qualification.

## Portal preview

![External AMD cluster portal showing four servers and two FUSE mounts](docs/images/cluster-portal-amd.png)

The portal is maintained separately and is not included in this repository.
This is an illustrative screenshot, not a live health report or benchmark.

## Tested checkpoint

[Historical checkpoint results](docs/status/v020-amd-release.md) record what
passed on that build; they do not qualify current devel. Development continues
on `devel`. Contributor checks and measurement methods are in
[Testing](docs/how-it-works/testing.md).

MIT. See [LICENSE](LICENSE).
