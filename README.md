# efs

EFS is a distributed filesystem for Linux. It combines storage from several
servers into one filesystem that applications access through a FUSE mount.
Data is spread across the servers, with two data fragments and one parity
fragment per chunk (2+1 erasure coding).

**Alpha 1.0.5.0 (tag `v1.0.5.0-alpha`) is the current release. Use disposable data
on a trusted network.** Power loss and host failure were not tested. What its
release tests ran and what did not pass is in the
[release notes](docs/release-notes/alpha-1.0.5.0.md#what-was-tested).

Where to start:

- **Trying EFS:** the [quick start](docs/using/quickstart.md) runs three servers
  and one mount on one Linux machine.
- **Coming from 1.0.4 or earlier:** 1.0.5.0 does not open those stores. Format a
  new cluster; see the
  [1.0.5.0 upgrade notes](docs/release-notes/alpha-1.0.5.0.md#upgrading-from-104).
- **Upgrading from 1.0.3 to 1.0.4:** a 1.0.3 store opens in 1.0.4; all servers and mounts
  change together, with no rolling upgrade. Follow the
  [1.0.4 upgrade steps](docs/release-notes/alpha-1.0.4.md#upgrading-from-103).
- **Upgrading from 1.0.2 to 1.0.3:** 1.0.3 uses its stores; follow the
  [1.0.3 upgrade steps](docs/release-notes/alpha-1.0.3.md#upgrading-from-102).
- **Upgrading from 1.0.1 to 1.0.2:** your stores are taken over; all servers and mounts
  change together, with no rolling upgrade and no way back. Follow the
  [1.0.2 upgrade steps](docs/release-notes/alpha-1.0.2.md#upgrading-from-101).
- **Upgrading from 1.0 to 1.0.1:** read the
  [1.0.1 upgrade steps](docs/operations/operations.md#upgrade-steps) and the
  [1.0.1 release notes](docs/release-notes/alpha-1.0.1.md#upgrading-from-10).
- **Choosing a workload:** read the known limits of
  [1.0.5.0](docs/release-notes/alpha-1.0.5.0.md#known-issues), of
  [1.0.4](docs/release-notes/alpha-1.0.4.md#known-limits), of
  [1.0.3](docs/release-notes/alpha-1.0.3.md), of
  [1.0.2](docs/release-notes/alpha-1.0.2.md), of
  [1.0.1](docs/release-notes/alpha-1.0.1.md#known-limits) and of
  [1.0](docs/release-notes/alpha-1.0.md#limitations) first.

As in [1.0](docs/release-notes/alpha-1.0.md): 3 to 16 servers over TCP or RDMA
(the 1.0.1 release suites ran with three, some single tests with more); more servers do not protect against the loss of two; the daemon ports have no
authentication. Servers can be added online but not removed. Small files are
packed in the background, and the `.efs` directory commands give listings,
search and statistics.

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

## Tested

The 1.0.1 release tests ran on commit `e94194048dd9` on December 27 and 28, 2026;
the tag differs from it in documents only. Every part ran, but the run did not
pass as a whole. In part 4 one `close()` returned `EIO`. In part 7c, a server
restarted while all are at their connection limit, five `open()` calls with
`O_TRUNC` returned `EBUSY` where four failed calls are allowed. Both are released
as known limits (D224). In part 5 all 29 groups passed, but its network card
check failed because one group had run on the host's other RDMA card; that group
passed again on the named card. Not tested: power loss, host failure and the upgrade over RDMA; the
suites with six and nine servers were left out.
[What was tested](docs/release-notes/alpha-1.0.1.md#what-was-tested) ·
[D224](docs/status/decisions.md).

History: the [1.0 release notes](docs/release-notes/alpha-1.0.md) and the
[v0.2.0 checkpoint](docs/status/archive/v020-amd-release.md); neither is a result for
1.0.1. Development continues on `devel`. Contributor checks and measurement
methods are in [Testing](docs/how-it-works/testing.md).

MIT. See [LICENSE](LICENSE).
