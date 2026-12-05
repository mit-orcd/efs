#!/usr/bin/env bash
# `make libfuse`: build a private libfuse 3 without root (D81: 3.17.4 or newer).
#
# Environment (the Makefile target passes its variables through):
#   LIBFUSE_VERSION  3.X.Y to build; empty = the latest fuse-3.X.Y release tag
#   LIBFUSE_PREFIX   install path; default deps/libfuse in the source tree
#   LIBFUSE_FORCE    1 = replace an existing prefix
#   LIBFUSE_TARBALL  offline route: a fuse-3.X.Y.tar.gz with a pinned sha256
#   LIBFUSE_REMOTE   git repository to read tags from (tests only)
# Without -Dutils no fusermount3 is built: the system helper performs the mount.
set -euo pipefail

die() { echo "build_libfuse: $*" >&2; exit 1; }
say() { echo "build_libfuse: $*"; }

root=$(cd "$(dirname "$0")/../.." && pwd)
MIN=3.17.4
remote=${LIBFUSE_REMOTE:-https://github.com/libfuse/libfuse.git}
version=${LIBFUSE_VERSION:-}
prefix=${LIBFUSE_PREFIX:-$root/deps/libfuse}
case $prefix in /*) ;; *) prefix=$PWD/$prefix ;; esac
tarball=${LIBFUSE_TARBALL:-}

# Release tags the project has checked: tag -> commit id. A clone of a listed
# tag that resolves to another commit is refused.
checked_commit() {
    case $1 in
        fuse-3.17.4) echo ddcb1a075995500bd6c91327a1dfcee346acd075 ;;
        fuse-3.18.3) echo 3dbcfce64ba0dd529cec7b94305662e7901a991b ;;
    esac
}
# Release tarballs for the offline route: version -> sha256.
pinned_sha256() {
    case $1 in
        3.17.4) echo df9e40ae927b73dc702d0bce7925c0c618af47ad0b13204fbf2be66e54d8528b ;;
    esac
}

is_version() { [[ $1 =~ ^3\.[0-9]+\.[0-9]+$ ]]; }
# ver_lt A B: true if version A orders before B (numeric per field).
ver_lt() {
    local IFS=.
    local -a a=($1) b=($2)
    local i
    for i in 0 1 2; do
        (( 10#${a[i]} < 10#${b[i]} )) && return 0
        (( 10#${a[i]} > 10#${b[i]} )) && return 1
    done
    return 1
}
sha256() {
    if command -v sha256sum >/dev/null; then sha256sum "$1"; else shasum -a 256 "$1"; fi | cut -d' ' -f1
}
pc_version() { sed -n "s/^Version: *//p" "$1/lib/pkgconfig/fuse3.pc" 2>/dev/null || true; }
remove_tree() {
    if [ -x ~/bin/edelete ]; then ~/bin/edelete --force --delete "$1" >/dev/null; else rm -rf "$1"; fi
}

if [ -n "$version" ]; then
    is_version "$version" || die "LIBFUSE_VERSION=$version is not a 3.X.Y release version"
    ! ver_lt "$version" "$MIN" || die "libfuse $version is below the minimum $MIN (D81)"
fi
if [ -n "$tarball" ]; then
    name=$(basename "$tarball")
    [[ $name =~ ^fuse-(3\.[0-9]+\.[0-9]+)\.tar\.gz$ ]] || die "LIBFUSE_TARBALL $name is not named fuse-3.X.Y.tar.gz"
    tver=${BASH_REMATCH[1]}
    [ -z "$version" ] || [ "$version" = "$tver" ] || die "LIBFUSE_VERSION=$version but the tarball is $tver"
    version=$tver
    ! ver_lt "$version" "$MIN" || die "libfuse $version is below the minimum $MIN (D81)"
    want=$(pinned_sha256 "$version")
    [ -n "$want" ] || die "no pinned sha256 for fuse-$version.tar.gz; use the git route or a pinned version"
fi

# An existing prefix: a no-op if good enough, replaced only with LIBFUSE_FORCE=1.
if [ -e "$prefix" ] && [ "${LIBFUSE_FORCE:-}" != 1 ]; then
    have=$(pc_version "$prefix")
    is_version "$have" || die "$prefix exists but holds no libfuse 3 (no lib/pkgconfig/fuse3.pc); LIBFUSE_FORCE=1 replaces it"
    ! ver_lt "$have" "$MIN" || die "$prefix holds libfuse $have, below the minimum $MIN; LIBFUSE_FORCE=1 replaces it"
    [ -z "$version" ] || [ "$version" = "$have" ] || die "$prefix holds libfuse $have, not $version; LIBFUSE_FORCE=1 replaces it"
    say "$prefix already holds libfuse $have (minimum $MIN); nothing to do, LIBFUSE_FORCE=1 rebuilds"
    exit 0
fi

build=${TMPDIR:-/tmp}/efs-libfuse-$$
[ ! -e "$build" ] || die "build directory $build already exists"
mkdir "$build"
trap 'remove_tree "$build"' EXIT

if [ -n "$tarball" ]; then
    [ -f "$tarball" ] || die "$tarball not found"
    got=$(sha256 "$tarball")
    [ "$got" = "$want" ] || die "sha256 mismatch for $tarball: want $want, got $got"
    tar -xzf "$tarball" -C "$build"
    say "source: $tarball (sha256 $got)"
else
    if [ -z "$version" ]; then
        tags=$(git ls-remote --tags "$remote" 'refs/tags/fuse-3.*') || die "cannot list tags of $remote"
        for t in $(printf '%s\n' "$tags" | sed -n 's|^[0-9a-f]*[[:space:]]*refs/tags/fuse-\(3\.[0-9]*\.[0-9]*\)$|\1|p'); do
            if [ -z "$version" ] || ver_lt "$version" "$t"; then version=$t; fi
        done
        [ -n "$version" ] || die "no fuse-3.X.Y release tag in $remote"
        say "latest release in $remote: fuse-$version"
        ! ver_lt "$version" "$MIN" || die "latest release $version is below the minimum $MIN (D81)"
    fi
    tag=fuse-$version
    git -c advice.detachedHead=false clone -q --depth 1 --branch "$tag" "$remote" "$build/fuse-$version" \
        || die "cannot clone $tag from $remote"
    commit=$(git -C "$build/fuse-$version" rev-parse HEAD)
    say "source: $tag at commit $commit"
    checked=$(checked_commit "$tag")
    if [ -z "$checked" ]; then
        say "$tag is not in the checked table"
    elif [ "$checked" != "$commit" ]; then
        die "$tag resolves to $commit, but the checked table says $checked"
    fi
fi

# Meson and Ninja: the host's, else a private venv under deps/.
if ! command -v meson >/dev/null || ! { command -v ninja || command -v ninja-build; } >/dev/null; then
    venv=$root/deps/meson-venv
    if [ ! -x "$venv/bin/meson" ] || [ ! -x "$venv/bin/ninja" ]; then
        say "meson or ninja missing: installing both with pip into $venv"
        python3 -m venv "$venv" || die "python3 -m venv $venv failed"
        "$venv/bin/pip" install -q meson ninja || die "pip install meson ninja into $venv failed"
    else
        say "meson or ninja missing: using $venv"
    fi
    PATH=$venv/bin:$PATH
fi
ninja=$(command -v ninja || command -v ninja-build)

meson setup "$build/build" "$build/fuse-$version" --prefix="$prefix" --libdir=lib \
    -Dexamples=false -Dtests=false -Dutils=false -Duseroot=false --wrap-mode=nodownload
"$ninja" -C "$build/build"
if [ -e "$prefix" ]; then
    say "LIBFUSE_FORCE=1: replacing $prefix (held libfuse $(pc_version "$prefix"))"
    remove_tree "$prefix"
fi
meson install -C "$build/build" || die "meson install failed; $prefix may be partial, LIBFUSE_FORCE=1 replaces it"

installed=$(PKG_CONFIG_LIBDIR=$prefix/lib/pkgconfig pkg-config --modversion fuse3) || die "pkg-config finds no fuse3 in $prefix"
lib=$prefix/lib/libfuse3.so.$version
[ -f "$lib" ] || die "$lib not installed"
say "installed fuse3 $installed in $prefix"
say "sha256 $(sha256 "$lib")  $lib"
[ "$installed" = "$version" ] || die "installed version $installed, want $version"
