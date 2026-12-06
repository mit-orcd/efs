#!/usr/bin/env bash
# `make libfuse`: build a private libfuse 3 without root (D84: 3.18.0 or newer, default the latest 3.18.x).
#
# Environment (the Makefile target passes its variables through):
#   LIBFUSE_VERSION  3.X.Y to build (3.18.0 or newer); empty = the latest fuse-3.18.Y release tag
#   LIBFUSE_PREFIX   install path; default deps/libfuse in the source tree
#   LIBFUSE_FORCE    1 = replace an existing libfuse prefix
#   LIBFUSE_TARBALL  offline route: a fuse-3.X.Y.tar.gz with a pinned sha256
#   LIBFUSE_REMOTE   a file:// git repository to read tags from (tests only)
# Without -Dutils no fusermount3 is built: the system helper performs the mount.
set -euo pipefail

die() { echo "build_libfuse: $*" >&2; exit 1; }
say() { echo "build_libfuse: $*"; }

# Meson and Ninja for the private venv when the host has none. meson 1.11.2 is
# the newest release that still runs on Python 3.9 (RHEL 9); 1.12 needs 3.10.
MESON_PIP=meson==1.11.2
NINJA_PIP=ninja==1.13.2

root=$(cd "$(dirname "$0")/../.." && pwd -P)
deps=$root/deps
MIN=3.18.0
SERIES=3.18   # the default version is the latest release of this series
remote=https://github.com/libfuse/libfuse.git
if [ -n "${LIBFUSE_REMOTE:-}" ]; then
    case $LIBFUSE_REMOTE in file://*) remote=$LIBFUSE_REMOTE ;; *) die "LIBFUSE_REMOTE must be a file:// URL (tests only)" ;; esac
fi
version=${LIBFUSE_VERSION:-}
default_prefix=$deps/libfuse
prefix=${LIBFUSE_PREFIX:-$default_prefix}
case $prefix in /*) ;; *) prefix=$PWD/$prefix ;; esac
case /$prefix/ in */./*|*/../*) die "LIBFUSE_PREFIX $prefix has a . or .. component; give a plain path" ;; esac
# Every install writes this file at the prefix's top: LIBFUSE_FORCE replaces
# only a prefix that carries it.
MARKER=.efs-libfuse
tarball=${LIBFUSE_TARBALL:-}

# Release tags the project has checked: tag -> commit id. A clone of a listed
# tag that resolves to another commit is refused.
checked_commit() {
    case $1 in
        fuse-3.18.3) echo 3dbcfce64ba0dd529cec7b94305662e7901a991b ;;
    esac
}
# Release tarballs for the offline route: version -> sha256.
pinned_sha256() {
    case $1 in
        # No 3.18 release tarball sha256 is pinned yet: the tarball route refuses every version.
        none) ;;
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
# canon PATH: PATH with its existing leading part resolved (symlinks, ..).
canon() {
    local p=$1 rest= r
    while [ ! -d "$p" ]; do rest=/$(basename "$p")$rest; p=$(dirname "$p"); done
    p=$(cd "$p" && pwd -P)
    r=${p%/}$rest
    echo "${r:-/}"
}

# Inputs first: nothing below touches the disk before they are valid.
if [ -n "$version" ]; then
    is_version "$version" || die "LIBFUSE_VERSION=$version is not a 3.X.Y release version"
    ! ver_lt "$version" "$MIN" || die "libfuse $version is below the minimum $MIN (D84)"
fi
if [ -n "$tarball" ]; then
    name=$(basename "$tarball")
    [[ $name =~ ^fuse-(3\.[0-9]+\.[0-9]+)\.tar\.gz$ ]] || die "LIBFUSE_TARBALL $name is not named fuse-3.X.Y.tar.gz"
    tver=${BASH_REMATCH[1]}
    [ -z "$version" ] || [ "$version" = "$tver" ] || die "LIBFUSE_VERSION=$version but the tarball is $tver"
    version=$tver
    ! ver_lt "$version" "$MIN" || die "libfuse $version is below the minimum $MIN (D84)"
    want=$(pinned_sha256 "$version")
    [ -n "$want" ] || die "no pinned sha256 for fuse-$version.tar.gz; use the git route or a pinned version"
fi

# The prefix: never /, $HOME, the source tree, deps/ or a parent of one of them.
prefix=$(canon "$prefix")
for keep in / "$HOME" "$root" "$deps"; do
    k=$(canon "$keep")
    case "${k%/}/" in "${prefix%/}/"*) die "LIBFUSE_PREFIX $prefix is $keep or a parent of it; choose a directory of its own" ;; esac
done

# One run at a time per source tree.
mkdir -p "$deps"
lock=$deps/.libfuse.lock
if ! mkdir "$lock" 2>/dev/null; then
    die "another make libfuse holds $lock (pid $(cat "$lock/pid" 2>/dev/null || echo unknown)); if that process is gone, remove the directory"
fi
echo $$ > "$lock/pid"
build= stage=
cleanup() {
    [ -z "$build" ] || [ ! -e "$build" ] || remove_tree "$build"
    [ -z "$stage" ] || [ ! -e "$stage" ] || remove_tree "$stage"
    rm -f "$lock/pid"; rmdir "$lock"
}
trap cleanup EXIT

# An existing prefix: a good libfuse prefix is a no-op; LIBFUSE_FORCE=1
# replaces only one this script installed (marker); an empty directory is used;
# anything else is refused.
replace=0
if [ -L "$prefix" ] || { [ -e "$prefix" ] && [ ! -d "$prefix" ]; }; then
    die "LIBFUSE_PREFIX $prefix exists and is not a directory; remove it yourself"
elif [ -d "$prefix" ] && [ -n "$(ls -A "$prefix")" ]; then
    have=$(pc_version "$prefix")
    if [ "${LIBFUSE_FORCE:-}" = 1 ]; then
        [ -f "$prefix/$MARKER" ] || die "LIBFUSE_PREFIX $prefix was not installed by make libfuse (no $MARKER); LIBFUSE_FORCE replaces only such a prefix, remove it yourself"
        extra=$(ls -A "$prefix" | grep -vx -e include -e lib -e "$MARKER" || true)
        [ -z "$extra" ] || die "LIBFUSE_PREFIX $prefix holds more than make libfuse installed ($(echo $extra)); LIBFUSE_FORCE will not replace it, remove it yourself"
        replace=1
    else
        if [ -f "$prefix/$MARKER" ]; then hint="LIBFUSE_FORCE=1 replaces it"; else hint="make libfuse did not install it, so LIBFUSE_FORCE=1 will not replace it"; fi
        is_version "$have" || die "LIBFUSE_PREFIX $prefix is not empty and holds no libfuse 3 (no lib/pkgconfig/fuse3.pc); remove it yourself"
        ! ver_lt "$have" "$MIN" || die "$prefix holds libfuse $have, below the minimum $MIN; $hint"
        [ -z "$version" ] || [ "$version" = "$have" ] || die "$prefix holds libfuse $have, not $version; $hint"
        say "$prefix already holds libfuse $have (minimum $MIN); nothing to do ($hint)"
        exit 0
    fi
fi

build=${TMPDIR:-/tmp}/efs-libfuse-$$
[ ! -e "$build" ] || die "build directory $build already exists"
mkdir "$build"

if [ -n "$tarball" ]; then
    [ -f "$tarball" ] || die "$tarball not found"
    got=$(sha256 "$tarball")
    [ "$got" = "$want" ] || die "sha256 mismatch for $tarball: want $want, got $got"
    tar -xzf "$tarball" -C "$build"
    say "source: $tarball (sha256 $got)"
    origin="fuse-$version tarball sha256 $got"
else
    tags=$(git ls-remote --tags -- "$remote" 'refs/tags/fuse-3.*') || die "cannot list tags of $remote"
    if [ -z "$version" ]; then
        sre=${SERIES//./\\.}
        for t in $(printf '%s\n' "$tags" | sed -n "s|^[0-9a-f]*[[:space:]]*refs/tags/fuse-\\($sre\\.[0-9]*\\)\$|\\1|p"); do
            if [ -z "$version" ] || ver_lt "$version" "$t"; then version=$t; fi
        done
        [ -n "$version" ] || die "no fuse-$SERIES.Y release tag in $remote"
        say "latest $SERIES release in $remote: fuse-$version"
    fi
    tag=fuse-$version
    # The commit the tag names: its peeled (^{}) line, else the tag line itself.
    tagged=$(printf '%s\n' "$tags" | awk -v r="refs/tags/$tag" '$2 == r "^{}" {p = $1} $2 == r {t = $1} END {print (p != "" ? p : t)}')
    [ -n "$tagged" ] || die "$remote has no tag $tag"
    git -c advice.detachedHead=false clone -q --depth 1 --branch "$tag" -- "$remote" "$build/fuse-$version" \
        || die "cannot clone $tag from $remote"
    commit=$(git -C "$build/fuse-$version" rev-parse HEAD)
    say "source: $tag at commit $commit"
    origin="$tag commit $commit"
    [ "$commit" = "$tagged" ] || die "the clone of $tag is at $commit, but the tag names $tagged (a branch of the same name?)"
    checked=$(checked_commit "$tag")
    if [ -z "$checked" ]; then
        say "$tag is not in the checked table"
    elif [ "$checked" != "$commit" ]; then
        die "$tag resolves to $commit, but the checked table says $checked"
    fi
fi

# Meson and Ninja: the host's, else a private venv under deps/.
if ! command -v meson >/dev/null || ! { command -v ninja || command -v ninja-build; } >/dev/null; then
    venv=$deps/meson-venv
    if [ ! -x "$venv/bin/meson" ] || [ ! -x "$venv/bin/ninja" ]; then
        say "meson or ninja missing: installing $MESON_PIP and $NINJA_PIP with pip into $venv"
        python3 -m venv "$venv" || die "python3 -m venv $venv failed"
        "$venv/bin/pip" install -q --no-cache-dir "$MESON_PIP" "$NINJA_PIP" || die "pip install into $venv failed"
    else
        say "meson or ninja missing: using $venv"
    fi
    PATH=$venv/bin:$PATH
fi
ninja=$(command -v ninja || command -v ninja-build)

meson setup "$build/build" "$build/fuse-$version" --prefix="$prefix" --libdir=lib \
    -Dexamples=false -Dtests=false -Dutils=false -Duseroot=false --wrap-mode=nodownload
"$ninja" -C "$build/build"
# --destdir keeps fuse3.pc (prefix=) and every recorded path at the final
# prefix; the stage sits beside it, so the move into place is a rename.
mkdir -p "$(dirname "$prefix")"
stage=$(dirname "$prefix")/.libfuse-stage-$$
meson install -C "$build/build" --destdir "$stage" >/dev/null || die "meson install failed; $prefix is unchanged"
staged=$stage$prefix

# Only the staged fuse3.pc: make exports PKG_CONFIG_PATH with the prefix in use.
installed=$(PKG_CONFIG_PATH= PKG_CONFIG_LIBDIR=$staged/lib/pkgconfig pkg-config --modversion fuse3) || die "pkg-config finds no fuse3 in the staged install"
[ "$installed" = "$version" ] || die "installed version $installed, want $version; $prefix is unchanged"
libdir=$(PKG_CONFIG_PATH= PKG_CONFIG_LIBDIR=$staged/lib/pkgconfig pkg-config --variable=libdir fuse3)
libs=$(find "$stage$libdir" -maxdepth 1 -type f -name 'libfuse3.so.*')
[ -n "$libs" ] && [ "$(printf '%s\n' "$libs" | wc -l)" -eq 1 ] || die "want one libfuse3.so.* file in $libdir, found: ${libs:-none}"
dynamic=$(readelf -d "$libs")
soname=$(printf '%s\n' "$dynamic" | sed -n 's/.*(SONAME).*\[\(.*\)\]/\1/p')
# The io_uring transport (libfuse 3.18 on) is built only with liburing: read it
# from the library's own NEEDED entries, not from what Meson was asked for.
if printf '%s\n' "$dynamic" | grep -q '(NEEDED).*\[liburing\.so'; then
    uring="built (the library links liburing)"
elif ver_lt "$version" 3.18.0; then
    uring="not built (libfuse $version has none; it comes with 3.18)"
else
    uring="not built (no liburing in the library; install the liburing development files, then make libfuse LIBFUSE_FORCE=1)"
fi
[ -n "$soname" ] || die "no soname in $libs"
lib=$libdir/$(basename "$libs")
sum=$(sha256 "$libs")
echo "$origin" > "$staged/$MARKER"

was_empty=0
if [ $replace = 1 ]; then
    say "LIBFUSE_FORCE=1: replacing $prefix (held libfuse $(pc_version "$prefix"))"
    mv "$prefix" "$stage/old"
elif [ -d "$prefix" ]; then
    rmdir "$prefix"   # the empty directory checked above
    was_empty=1
fi
if ! mv "$staged" "$prefix"; then
    # Put back what was there before the exit trap removes the stage.
    if [ $replace = 1 ]; then mv "$stage/old" "$prefix"; elif [ $was_empty = 1 ]; then mkdir "$prefix"; fi
    die "cannot move the new install into $prefix; $prefix is unchanged"
fi
say "installed fuse3 $installed in $prefix"
say "library $lib soname $soname sha256 $sum"
say "io_uring transport: $uring"
if [ "$prefix" != "$(canon "$default_prefix")" ]; then
    say "make needs EFS_FUSE_PREFIX=$prefix to build against it"
fi
