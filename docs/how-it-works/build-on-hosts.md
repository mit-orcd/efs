# Get a commit's binaries onto test hosts

[Test hosts](test-hosts.md) · [Where things go (D114)](../status/decisions.md#d114--where-things-go-on-the-test-hosts-fcstor-are-servers-only-per-commit-source-binaries-and-logs-user-dec-11)

EFS is built with `-march=native`, so binaries are copied only between hosts of
the same "CPU generations and OS" (the user's rule). One command, on the Mac:

```sh
scripts/efs-build.sh 09c13c9be4b0 xefs1 xefs2 xefs3
```

It builds once per group on the group's build host, copies to the other hosts
you name, and does nothing for a host that already has that commit. Check the
hosts **and the build host** out of the tracker first.

| Group | Hosts | Build host |
| --- | --- | --- |
| A, RHEL 9 | fcstor003 to 013, fstor007, node9900, node9901 | fcstor003 |
| B, Rocky 10, Core Ultra | intel1, intel2 | intel1 |
| C, Fedora 42 x86_64 | xefs1, xefs2, xefs3 | xefs1 |
| D, Fedora 42 aarch64 | efs1, efs2, efs3 | efs1 |
| none | amd, nuc, xorinox, windows | itself |

| | fcstor | every other host |
| --- | --- | --- |
| source | `~/efs/src/<commit>/` (NFS, shared) | `/data1/efs/src/<commit>/` |
| compiled in | `/tmp/efs/build/<commit>/` on fcstor003 | the source directory |
| binaries | `/tmp/efs/bin/<commit>/` | `/data1/efs/bin/<commit>/` |

The binaries are `efsd`, `efs-fuse`, `efs-mgmt` and `efs-bench`. `BUILD_OK`
beside them is written last, after each one ran there and printed the same
`--version` as on the build host. `<commit>` is 12 characters.

**libfuse.** `efs-fuse` needs libfuse on the target at the path it has on the
build host. The build uses `/data1/efs/libfuse/<version>/` where the build host
has it; otherwise the tree's own `deps/libfuse`, which exists only on the build
host, so every other host is refused (`REFUSED ... efs-fuse needs libfuse at`):
it gets the other three binaries and no `BUILD_OK`.

**Local changes:** `scripts/efs-build.sh --suffix k329 <tree> <host>...` builds
the tree's uncommitted changes (new files must be `git add`ed) into
`<commit>-k329`. Changed again? Use another suffix. Other options: `--jobs N`,
`--dry-run`.

**Add a host:** one row in [`scripts/build-groups.tsv`](../../scripts/build-groups.tsv).
Give it an existing group's build host only if it has the same architecture,
distribution major version and glibc, and the build host's CPU flags are a
subset of its own; otherwise make it its own build host. fcstor014 and 015 were
down when the groups were computed and have no row.

Check without any host: `python3 tests/test_efs_build.py`.
