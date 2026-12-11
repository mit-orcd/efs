#!/usr/bin/env bash
# The one libfuse of this host: build the version in scripts/deps/libfuse.version once into
# its fixed directory, do nothing when it is there, print version, path and the host's
# fusermount3 and kernel. Never copy a build to a host of another system. A host without
# internet: LIBFUSE_TARBALL=/path/fuse-3.X.Y.tar.gz (docs/how-it-works/libfuse.md).
#   scripts/deploy-libfuse.sh            build if missing, then report
#   LIBFUSE_ROOT=dir scripts/deploy-libfuse.sh   another root (tests)
# Root: ~/efs/libfuse on the fcstor hosts (NFS home, shared with the hosts that build there),
# /data1/efs/libfuse everywhere else; the directory is <root>/<version>.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd -P)
version=${LIBFUSE_VERSION:-$(cat "$here/scripts/deps/libfuse.version")}
case $(hostname -s) in fcstor*) root=$HOME/efs/libfuse ;; *) root=/data1/efs/libfuse ;; esac
root=${LIBFUSE_ROOT:-$root}
prefix=$root/$version
mkdir -p "$root" 2>/dev/null || { echo "deploy-libfuse: cannot create $root; create $root with this host's admin rights (e.g. sudo mkdir -p $root; sudo chown $(id -un) $root), then rerun" >&2; exit 1; }
LIBFUSE_VERSION=$version LIBFUSE_PREFIX=$prefix LIBFUSE_FORCE=${LIBFUSE_FORCE:-} bash "$here/scripts/deps/build_libfuse.sh"
have=$(sed -n 's/^Version: *//p' "$prefix/lib/pkgconfig/fuse3.pc")
[ "$have" = "$version" ] || { echo "deploy-libfuse: $prefix holds libfuse ${have:-nothing}, not $version" >&2; exit 1; }
lib=$(ls "$prefix"/lib/libfuse3.so.*.* 2>/dev/null | head -n 1)
# A marker written before the io_uring line existed: read it from the library, once.
if ! grep -q '^io_uring=' "$prefix/.efs-libfuse"; then
    dyn=$(readelf -d "$lib")
    if printf '%s\n' "$dyn" | grep -q '(NEEDED).*\[liburing\.so'; then yn=yes; else yn=no; fi
    echo "io_uring=$yn" >> "$prefix/.efs-libfuse"
fi
uring=$(sed -n 's/^io_uring=//p' "$prefix/.efs-libfuse")
echo "libfuse $version at $prefix io_uring=$uring"
[ "$uring" = yes ] || echo "  no io_uring transport: -o io_uring is refused here; for it install liburing-devel (liburing-dev) and numactl-devel, then LIBFUSE_FORCE=1 scripts/deploy-libfuse.sh"
echo "  library $lib sha256 $(sha256sum "$lib" 2>/dev/null | cut -d' ' -f1)"
echo "  host $(hostname -s) kernel $(uname -r) fusermount3 $(fusermount3 --version 2>&1 | head -n 1) at $(command -v fusermount3 || echo none) (recorded, not pinned)"
