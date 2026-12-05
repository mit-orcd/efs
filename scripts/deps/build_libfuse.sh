#!/usr/bin/env bash
# Build a private libfuse from a pinned release tarball, without root (D81).
#
# Usage: EFS_DEPS_SRC=<dir> scripts/deps/build_libfuse.sh [--fetch] VERSION PREFIX
#   EFS_DEPS_SRC  directory holding fuse-VERSION.tar.gz (required)
#   --fetch       download the tarball from the libfuse GitHub release first
#   PREFIX        absolute install path; must not exist yet
# Then: make EFS_FUSE_PREFIX=PREFIX ...   (efs-fuse links an rpath to PREFIX)
# No setuid helper is built: the system fusermount3 performs the mount.
set -euo pipefail

die() { echo "build_libfuse: $*" >&2; exit 1; }

fetch=0
if [ "${1:-}" = --fetch ]; then fetch=1; shift; fi
[ $# -eq 2 ] || die "usage: EFS_DEPS_SRC=<dir> $0 [--fetch] VERSION PREFIX"
version=$1 prefix=$2

# Pinned release tarballs: version -> sha256. Unknown versions are refused.
case $version in
    3.17.4) want=df9e40ae927b73dc702d0bce7925c0c618af47ad0b13204fbf2be66e54d8528b ;;
    *) die "version $version is not in the pinned table (known: 3.17.4)" ;;
esac

[ -n "${EFS_DEPS_SRC:-}" ] || die "EFS_DEPS_SRC is not set (directory holding fuse-$version.tar.gz)"
[ -d "$EFS_DEPS_SRC" ] || die "EFS_DEPS_SRC=$EFS_DEPS_SRC is not a directory"
case $prefix in /*) ;; *) die "PREFIX must be an absolute path: $prefix" ;; esac
[ ! -e "$prefix" ] || die "PREFIX $prefix already exists; remove it or choose another"

sha256() {
    if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1
}

tarball=$EFS_DEPS_SRC/fuse-$version.tar.gz
if [ $fetch = 1 ]; then
    if [ -e "$tarball" ]; then
        echo "build_libfuse: $tarball exists, not fetching"
    else
        command -v curl >/dev/null || die "curl is missing; cannot --fetch"
        url=https://github.com/libfuse/libfuse/releases/download/fuse-$version/fuse-$version.tar.gz
        part=$tarball.part.$$
        curl -fL --proto '=https' -o "$part" "$url" || { rm -f "$part"; die "download of $url failed"; }
        mv "$part" "$tarball"
    fi
fi
[ -f "$tarball" ] || die "$tarball not found (copy it there, or pass --fetch)"

got=$(sha256 "$tarball")
[ "$got" = "$want" ] || die "sha256 mismatch for $tarball: want $want, got $got"

command -v meson >/dev/null || die "meson is missing; install meson and ninja first (nothing installed)"
ninja=$(command -v ninja || command -v ninja-build) || die "ninja is missing; install ninja first (nothing installed)"

build=${TMPDIR:-/tmp}/efs-libfuse-$version-$$
[ ! -e "$build" ] || die "build directory $build already exists"
mkdir "$build"
cleanup() {
    if [ -x ~/bin/edelete ]; then ~/bin/edelete --force --delete "$build"; else rm -rf "$build"; fi
}
trap cleanup EXIT

tar -xzf "$tarball" -C "$build"
meson setup "$build/build" "$build/fuse-$version" --prefix="$prefix" --libdir=lib \
    -Dexamples=false -Dtests=false -Dutils=false -Duseroot=false --wrap-mode=nodownload
"$ninja" -C "$build/build"
meson install -C "$build/build" || die "meson install failed; $prefix may be partial, remove it before a retry"

installed=$(PKG_CONFIG_LIBDIR=$prefix/lib/pkgconfig pkg-config --modversion fuse3) || die "pkg-config finds no fuse3 in $prefix"
lib=$prefix/lib/libfuse3.so.$version
[ -f "$lib" ] || die "$lib not installed"
echo "installed fuse3 $installed in $prefix"
echo "sha256 $(sha256 "$lib")  $lib"
[ "$installed" = "$version" ] || die "installed version $installed, want $version"
