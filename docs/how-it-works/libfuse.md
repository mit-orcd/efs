# The one libfuse

Every `efs-fuse` build, gate and measurement uses the same libfuse: the exact
version in `scripts/deps/libfuse.version` (3.18.3 today), a private build, never
the system fuse3. The system library is refused whatever its version
(`EFS_FUSE_PREFIX=` empty fails the build).

## Where it is

Built once per host, outside every source tree:

| Hosts | Directory |
|---|---|
| every host except fcstor | `/data1/efs/libfuse/<version>/` |
| fcstor003 to 015 (NFS home, shared with the hosts that build there) | `~/efs/libfuse/<version>/` |

The fcstor servers run `efsd`, which does not link libfuse, so they need none
at run time. Client hosts (including node9900, node9901 and fstor007, which share
the fcstor NFS home) always get a local deploy under `/data1/efs/libfuse`; the NFS
copy exists only for building on fcstor. An `efs-fuse` links its RUNPATH with
`/data1/efs/libfuse/<version>/lib` first, so a binary built over NFS loads the
local copy where it runs. `make` finds the directory by itself (the first of the
two that holds `<version>`); no tree builds or fetches its own copy.

## Getting it on a host (once)

```bash
scripts/deploy-libfuse.sh
```

It needs a source tree on the host (its lock and the meson venv live under that
tree's `deps/`). It builds the pinned version into the directory above, does
nothing if that version is already there, and prints version, path,
`io_uring=yes|no`, library sha256, the host's `fusermount3` and kernel (recorded,
not pinned). If `/data1/efs` is not writable it says what to create with admin rights. It needs git and github.com;
Meson and Ninja come from the host or from a pip venv under `deps/`. Build on
each host or on a group of identical hosts; never copy a build to a host of
another system (aarch64, Ubuntu, Rocky, RHEL differ).

Without internet, copy the release tarball and name it:
`LIBFUSE_TARBALL=/path/fuse-3.18.3.tar.gz scripts/deploy-libfuse.sh` (sha256
`bcd19582c5e30f7fe45dd86a5540e998590aa01903afc7ebcbeea6c8ac5421ee`, from
`https://github.com/libfuse/libfuse/releases/download/fuse-3.18.3/fuse-3.18.3.tar.gz`;
its tree equals tag `fuse-3.18.3`). The script still needs Meson and Ninja or pip.
The private build has the io_uring transport only if `liburing-devel` and
`numactl-devel` were on the host at that time; the script's output and the marker
file `<dir>/.efs-libfuse` (`io_uring=yes|no`) say which, and a rebuild is
`LIBFUSE_FORCE=1 scripts/deploy-libfuse.sh`. Deploys differ by host in this one
respect only; `efs-fuse -o io_uring` is refused on a host whose marker says no.

## Building against it

Nothing to set: `make` uses the fixed directory and fails with
"efs needs libfuse X, but ... holds no fuse3.pc; run: scripts/deploy-libfuse.sh"
when it is missing or another version. `EFS_FUSE_PREFIX=<dir>` names another
prefix, whose `fuse3.pc` must still say exactly the pinned version. The binary
records the path as its rpath, so the directory must exist at that path on every
host where the binary runs.

## Checking it

```bash
./efs-fuse --version     # line 2: "libfuse 3.18.3 io_uring=no", the library loaded at run time
ldd ./efs-fuse | grep fuse3
```

`scripts/make_test_summary.sh` (and so `scripts/wave_gate.sh`) writes that line
to `libfuse.log` and fails the run on a mismatch; `scripts/candidate_run.py`
does the same for both trees (which must report the same line, io_uring included)
and keeps `logs/libfuse.log`.

## Changing the version

A deliberate step on all hosts at once, never per host: put the new `3.X.Y`
(3.18.0 or newer; the newest release at that moment) in
`scripts/deps/libfuse.version`, add its tag's commit to `checked_commit` and
its tarball sha256 to `pinned_sha256` in `scripts/deps/build_libfuse.sh`, merge,
then run `scripts/deploy-libfuse.sh` on every host (a new `<version>`
directory; the old one can go). Until a host has it, builds there fail with the
message above. `make libfuse LIBFUSE_VERSION=3.X.Y LIBFUSE_PREFIX=<dir>` builds
a different version only on request, for an experiment; gates still refuse it.
