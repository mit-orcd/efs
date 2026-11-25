#!/bin/bash
# Build ior 4.0.0 as the current user under $HOME/efs-tools (nothing system-wide) with the
# MPICH of ~/anaconda3 (the home directory is shared by node9900 and fstor007).
# usage: build_ior.sh TARBALL EXPECTED_SHA256   (the release page publishes no checksum: pass the sha256 recorded
# on docs/status/2026-11/ior-scaling-baseline-20261124.md, taken from the tarball downloaded over TLS)
# The tarball is ior-4.0.0.tar.gz from https://github.com/hpc/ior/releases/tag/4.0.0 (363141 bytes).
set -euo pipefail
tar_=$1; want=$2
got=$(sha256sum "$tar_" | cut -d' ' -f1)
echo "tarball sha256: got=$got want=$want"
[ "$got" = "$want" ] || { echo "sha256 mismatch: not building" >&2; exit 1; }
P=$HOME/efs-tools/ior-4.0.0; mkdir -p "$HOME/efs-tools"
B=$(mktemp -d "${TMPDIR:-/tmp}/efs-p1-iorbuild.XXXXXX")   # a fresh directory: nothing is removed before the build
tar -xzf "$tar_" -C "$B"
export PATH=$HOME/anaconda3/bin:$PATH MPICH_CC=gcc
cd "$B/ior-4.0.0"
./configure --prefix="$P" CC="$HOME/anaconda3/bin/mpicc" >configure.log 2>&1 || { tail -30 configure.log; exit 1; }
make -j8 >make.log 2>&1 || { tail -30 make.log; exit 1; }
make install >/dev/null
{ gcc --version | head -1; "$HOME/anaconda3/bin/mpichversion" | sed -n 1p; "$P/bin/ior" -h 2>&1 | sed -n 1p; sha256sum "$P/bin/ior"; } | tee "$P/BUILD-INFO.txt"
~/bin/edelete --force --delete "$B"
